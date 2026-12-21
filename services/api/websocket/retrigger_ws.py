"""
LicenTrace — Unified Event Bus
========================================
Serves both WebSocket clients and Server-Sent Events (SSE) consumers.
Also hosts the ``ActiveRuleSet`` — an in-memory immutable snapshot of loaded
Rule Packs that can be hot-swapped with zero downtime via atomic reference
replacement.

WebSocket endpoint : /ws/retrigger       (existing — unchanged)
SSE endpoint       : /v1/events          (new — Last-Event-ID replay)

ActiveRuleSet
-------------
Concurrent compliance-check readers hold a reference to the current
``ActiveRuleSet`` instance.  Hot-reload replaces the module-level
``_ACTIVE`` reference atomically (single CPython bytecode STORE_NAME).
Readers that are mid-evaluation finish against the old snapshot; new
readers pick up the new one.  No locks needed for reads.

Hot-reload watcher
------------------
``start_rulepack_watcher(rulepacks_dir)`` spawns a background asyncio task
that polls ``rulepacks/refs.json`` for changes every 500 ms.  On change:
  1. Load changed packs from disk.
  2. Validate (Stage 1-4).
  3. Run embedded regression tests.
  4. If OK   → swap ``_ACTIVE``, emit ``rulepack.activated``.
  5. If FAIL → keep old snapshot, emit ``validation.failed``.

Standard events emitted
-----------------------
ingest.started       ingest.progress      ingest.completed
draft.created        validation.failed    validation.passed
review.approved      review.rejected
rulepack.activated   rulepack.rolled_back
regulation_change    hitl_escalation      compliance_update  pending_alerts
"""

from __future__ import annotations

import asyncio
import json
import os
import threading
from asyncio import Queue
from collections import deque
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import StreamingResponse
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from services.api.config import settings

try:
    from database import ComplianceAlert
except ImportError:
    from services.api.database import ComplianceAlert  # type: ignore[no-redef]


# ---------------------------------------------------------------------------
# ActiveRuleSet — immutable in-memory snapshot
# ---------------------------------------------------------------------------

class ActiveRuleSet:
    """
    Immutable snapshot of loaded Rule Packs.

    ``packs`` is a dict mapping slug → ``RulePack`` (frozen Pydantic model).
    All reads are lock-free because this object is never mutated after
    construction; hot-reload replaces the module-level reference instead.
    """

    def __init__(
        self,
        packs: dict,               # slug → RulePack
        loaded_at: datetime | None = None,
        version_map: dict | None = None,   # slug → content_id
    ) -> None:
        self._packs = dict(packs)
        self.loaded_at = loaded_at or datetime.now(timezone.utc)
        self.version_map = version_map or {}

    def get(self, slug: str):
        return self._packs.get(slug)

    def all_packs(self) -> list:
        return list(self._packs.values())

    def slugs(self) -> list[str]:
        return list(self._packs.keys())

    def __len__(self) -> int:
        return len(self._packs)


# Module-level singleton — replaced atomically on hot-reload
_ACTIVE: ActiveRuleSet = ActiveRuleSet(packs={})


def get_active_ruleset() -> ActiveRuleSet:
    """Return the currently active RuleSet snapshot (lock-free read)."""
    return _ACTIVE


def _swap_active(new_ruleset: ActiveRuleSet) -> None:
    """Atomically swap the active RuleSet reference."""
    global _ACTIVE
    _ACTIVE = new_ruleset


# ---------------------------------------------------------------------------
# Event bus — in-memory ring buffer + SSE subscriber queues
# ---------------------------------------------------------------------------

_EVENT_HISTORY: deque[dict] = deque(maxlen=500)  # replay buffer
_SSE_SUBSCRIBERS: list[Queue] = []
_SSE_LOCK = threading.Lock()
_EVENT_COUNTER = 0


def _next_event_id() -> str:
    global _EVENT_COUNTER
    _EVENT_COUNTER += 1
    return str(_EVENT_COUNTER)


async def _publish_event(event_type: str, data: dict) -> None:
    """Internal: add event to history and push to all SSE queues + WS manager."""
    evt = {
        "id": _next_event_id(),
        "event": event_type,
        "data": data,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }
    _EVENT_HISTORY.append(evt)

    # Push to SSE subscribers
    with _SSE_LOCK:
        dead: list[Queue] = []
        for q in _SSE_SUBSCRIBERS:
            try:
                q.put_nowait(evt)
            except asyncio.QueueFull:
                dead.append(q)
        for q in dead:
            _SSE_SUBSCRIBERS.remove(q)

    # Also broadcast over WebSocket (backwards compat)
    await manager.broadcast({"event": event_type, **data,
                              "timestamp": evt["timestamp"]})


# ---------------------------------------------------------------------------
# ConnectionManager (WebSocket — unchanged public API)
# ---------------------------------------------------------------------------

class ConnectionManager:
    def __init__(self) -> None:
        self.active_connections: list[WebSocket] = []

    async def connect(self, websocket: WebSocket) -> None:
        await websocket.accept()
        self.active_connections.append(websocket)

    def disconnect(self, websocket: WebSocket) -> None:
        if websocket in self.active_connections:
            self.active_connections.remove(websocket)

    async def broadcast(self, message: dict) -> None:
        dead: list[WebSocket] = []
        for conn in list(self.active_connections):
            try:
                await conn.send_json(message)
            except Exception:
                dead.append(conn)
        for conn in dead:
            self.disconnect(conn)


manager = ConnectionManager()
router = APIRouter()


# ---------------------------------------------------------------------------
# WebSocket endpoint (unchanged path)
# ---------------------------------------------------------------------------

@router.websocket("/ws/retrigger")
async def retrigger_ws(websocket: WebSocket) -> None:
    origin = websocket.headers.get("origin")
    if origin and origin not in settings.web_origins and origin != settings.api_base_url:
        await websocket.close(code=1008)
        return
    await manager.connect(websocket)
    try:
        await websocket.send_json({
            "event": "connected",
            "message": "Realtime retrigger channel connected.",
            "timestamp": datetime.now(timezone.utc).isoformat(),
        })
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        manager.disconnect(websocket)


# ---------------------------------------------------------------------------
# SSE endpoint
# ---------------------------------------------------------------------------

@router.get("/v1/events")
async def sse_events(request: Request) -> StreamingResponse:
    """
    Server-Sent Events stream.

    ``Last-Event-ID`` header: if provided, replay all buffered events with
    id > Last-Event-ID before streaming live events.
    """
    last_id = request.headers.get("last-event-id", "0")
    try:
        last_int = int(last_id)
    except ValueError:
        last_int = 0

    queue: Queue = Queue(maxsize=256)
    with _SSE_LOCK:
        _SSE_SUBSCRIBERS.append(queue)

    async def event_stream():
        try:
            # Replay buffered events newer than Last-Event-ID
            for evt in list(_EVENT_HISTORY):
                try:
                    if int(evt["id"]) > last_int:
                        yield _format_sse(evt)
                except (ValueError, KeyError):
                    pass

            # Stream live events
            while True:
                if await request.is_disconnected():
                    break
                try:
                    evt = await asyncio.wait_for(queue.get(), timeout=30.0)
                    yield _format_sse(evt)
                except asyncio.TimeoutError:
                    # Keep-alive comment
                    yield ": keepalive\n\n"
        finally:
            with _SSE_LOCK:
                if queue in _SSE_SUBSCRIBERS:
                    _SSE_SUBSCRIBERS.remove(queue)

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
            "Connection": "keep-alive",
        },
    )


def _format_sse(evt: dict) -> str:
    data = json.dumps(evt.get("data", {}), ensure_ascii=False)
    lines = [
        f"id: {evt['id']}",
        f"event: {evt['event']}",
        f"data: {data}",
        "",  # blank line terminates the event
        "",
    ]
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Standard broadcast helpers (existing + new Phase 3 events)
# ---------------------------------------------------------------------------

async def send_pending_alerts_count(db: AsyncSession) -> None:
    pending_count = await db.scalar(
        select(func.count(ComplianceAlert.id)).where(ComplianceAlert.is_read.is_(False))
    )
    await _publish_event("pending_alerts", {
        "pending_count": pending_count or 0,
    })


async def broadcast_regulation_change(
    portal: str, affected_count: int, delta_id: str, message: str
) -> None:
    await _publish_event("regulation_change", {
        "portal": portal,
        "affected_count": affected_count,
        "delta_id": delta_id,
        "message": message,
    })


async def broadcast_hitl_escalation(item_id: str, business_id: str) -> None:
    await _publish_event("hitl_escalation", {
        "item_id": item_id,
        "business_id": business_id,
    })


async def broadcast_compliance_update(business_id: str, summary: str) -> None:
    await _publish_event("compliance_update", {
        "business_id": business_id,
        "message": summary,
    })


# Phase 3 — rulepack lifecycle events
async def emit_ingest_started(slug: str, source: str = "") -> None:
    await _publish_event("ingest.started", {"slug": slug, "source": source})


async def emit_ingest_progress(slug: str, pct: int, message: str = "") -> None:
    await _publish_event("ingest.progress", {"slug": slug, "pct": pct, "message": message})


async def emit_ingest_completed(slug: str, content_id: str) -> None:
    await _publish_event("ingest.completed", {"slug": slug, "content_id": content_id})


async def emit_draft_created(slug: str, content_id: str) -> None:
    await _publish_event("draft.created", {"slug": slug, "content_id": content_id})


async def emit_validation_failed(slug: str, errors: list[str]) -> None:
    await _publish_event("validation.failed", {"slug": slug, "errors": errors})


async def emit_validation_passed(slug: str, content_id: str) -> None:
    await _publish_event("validation.passed", {"slug": slug, "content_id": content_id})


async def emit_review_approved(slug: str, reviewer: str) -> None:
    await _publish_event("review.approved", {"slug": slug, "reviewer": reviewer})


async def emit_review_rejected(slug: str, reviewer: str, reason: str = "") -> None:
    await _publish_event("review.rejected", {
        "slug": slug, "reviewer": reviewer, "reason": reason
    })


async def emit_rulepack_activated(slug: str, version: str, content_id: str) -> None:
    await _publish_event("rulepack.activated", {
        "slug": slug, "version": version, "content_id": content_id,
    })


async def emit_rulepack_rolled_back(slug: str, from_version: str, to_version: str) -> None:
    await _publish_event("rulepack.rolled_back", {
        "slug": slug, "from_version": from_version, "to_version": to_version,
    })


# ---------------------------------------------------------------------------
# Zero-downtime hot-reload watcher
# ---------------------------------------------------------------------------

_WATCHER_TASK: asyncio.Task | None = None
_REFS_MTIME: float = 0.0


async def start_rulepack_watcher(
    rulepacks_dir: Path | None = None,
    debounce_ms: int = 500,
) -> None:
    """
    Start the background asyncio task that watches ``rulepacks/refs.json``
    and hot-reloads Rule Packs on change.

    Safe to call multiple times — only one watcher runs.
    """
    global _WATCHER_TASK
    if _WATCHER_TASK and not _WATCHER_TASK.done():
        return
    _WATCHER_TASK = asyncio.create_task(
        _watch_loop(rulepacks_dir, debounce_ms),
        name="rulepack-hot-reload",
    )


async def _watch_loop(rulepacks_dir: Path | None, debounce_ms: int) -> None:
    global _REFS_MTIME

    from services.knowledge.registry import REFS_FILE, RulePackRegistry, _load_refs, _load_object
    from services.knowledge.rule_engine.validator import RulePackValidator

    if rulepacks_dir:
        from services.knowledge.registry import RULEPACKS_DIR
        refs_path = rulepacks_dir / "refs.json"
    else:
        refs_path = REFS_FILE

    validator = RulePackValidator()
    debounce = debounce_ms / 1000.0

    while True:
        await asyncio.sleep(debounce)
        try:
            if not refs_path.exists():
                continue
            mtime = refs_path.stat().st_mtime
            if mtime <= _REFS_MTIME:
                continue
            _REFS_MTIME = mtime

            # Load all active packs
            refs = _load_refs()
            new_packs: dict = {}
            new_version_map: dict = {}
            load_errors: list[str] = []

            for slug, info in refs.items():
                active_cid = info.get("active")
                if not active_cid:
                    continue
                try:
                    pack = _load_object(active_cid)
                    new_packs[slug] = pack
                    new_version_map[slug] = active_cid
                except Exception as exc:
                    load_errors.append(f"{slug}: {exc}")

            if load_errors:
                await emit_validation_failed("*", load_errors)
                continue

            # Validate each loaded pack
            all_valid = True
            for slug, pack in new_packs.items():
                report = validator.validate(pack)
                if not report.passed:
                    errors = [d.message for d in report.errors]
                    await emit_validation_failed(slug, errors)
                    all_valid = False
                    break
                else:
                    await emit_validation_passed(slug, pack.content_id)

            if not all_valid:
                # Keep old snapshot
                continue

            # Run regression tests
            regression_failures: list[str] = []
            for slug, pack in new_packs.items():
                reg_report = validator.run_regression(pack)
                if reg_report.failed > 0:
                    regression_failures.append(
                        f"{slug}: {reg_report.failed}/{reg_report.total} tests failed"
                    )

            if regression_failures:
                await emit_validation_failed("*regression*", regression_failures)
                continue

            # Swap ActiveRuleSet
            new_ruleset = ActiveRuleSet(
                packs=new_packs,
                version_map=new_version_map,
            )
            _swap_active(new_ruleset)

            for slug, cid in new_version_map.items():
                await emit_rulepack_activated(slug, version=cid[:8], content_id=cid)

        except asyncio.CancelledError:
            break
        except Exception:
            pass  # watcher must not crash the server
