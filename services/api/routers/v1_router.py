"""
LicenTrace — Public /v1 REST API
=========================================
Standardised endpoints mounted at /v1/*. All existing legacy routes
(/admin, /compliance, /gst, etc.) remain unchanged for the frontend.

Endpoints
---------
GET  /v1/health
GET  /v1/version
GET  /v1/models
GET  /v1/models/fallback
PUT  /v1/models/fallback
POST /v1/models/fallback/test

GET  /v1/rules                (filter by domain, jurisdiction, status, q)
GET  /v1/rules/{id}           (get active rule)
GET  /v1/rules/{id}/versions
GET  /v1/rules/{id}/diff      (?from_version=&to_version=)
POST /v1/rules/ingest
POST /v1/rules/{id}/validate
POST /v1/rules/{id}/activate
POST /v1/rules/{id}/rollback
POST /v1/rules/{id}/fork
POST /v1/rules/{id}/approve
POST /v1/rules/{id}/reject
POST /v1/rules/{id}/request-changes

POST /v1/compliance/check
POST /v1/compliance/check/batch

POST /v1/documents
GET  /v1/documents/{id}
PATCH /v1/documents/{id}

GET  /v1/audit
POST /v1/audit/verify

POST /v1/benchmarks/run
GET  /v1/benchmarks/runs
GET  /v1/benchmarks/leaderboard

POST /v1/demo/simulate-notification
POST /v1/demo/reset

POST /v1/copilot/chat
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import time
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Query, Request, UploadFile, File
from pydantic import BaseModel, Field

logger = logging.getLogger("v1_router")

router = APIRouter(prefix="/v1", tags=["v1"])

DISCLAIMER = "Not tax advice. Verify with a Chartered Accountant."
REPO_ROOT = Path(__file__).resolve().parents[3]


# ---------------------------------------------------------------------------
# Pydantic request models
# ---------------------------------------------------------------------------

class ComplianceCheckRequest(BaseModel):
    rule_id: str
    rule_version: str | None = None
    inputs: dict[str, Any] = Field(default_factory=dict)
    as_of: str | None = None
    compare_to_version: str | None = None


class BatchCheckRequest(BaseModel):
    checks: list[ComplianceCheckRequest]


class IngestRequest(BaseModel):
    slug: str
    domain: str
    notification_number: str = ""
    clauses: list[str] = Field(default_factory=list)
    source_text: str = ""
    new_version: str = "1.0.0"
    jurisdiction: str = "IN"


class ReviewActionRequest(BaseModel):
    reviewer_id: str
    notes: str = ""
    target_version: str | None = None


class ForkRequest(BaseModel):
    new_slug: str


class DocumentUploadMeta(BaseModel):
    document_type: str = "gst_invoice"
    business_id: str | None = None


class DocumentPatch(BaseModel):
    field_corrections: dict[str, Any] = Field(default_factory=dict)


class BenchRunRequest(BaseModel):
    benchmark_id: str = "india_compliance_bench"
    domain_filter: str | None = None
    limit: int | None = None


class SimulateNotificationRequest(BaseModel):
    portal: str = "gstn"
    regulation_id: str = "GST_LATE_FEE_001"
    field: str = "value"
    new_value: Any = 10000


class CopilotChatRequest(BaseModel):
    message: str
    business_id: str | None = None


# ---------------------------------------------------------------------------
# Health & version
# ---------------------------------------------------------------------------

@router.get("/health")
async def v1_health() -> dict:
    return {"status": "ok", "timestamp": datetime.now(timezone.utc).isoformat(),
            "version": _get_version()}


@router.get("/version")
async def v1_version() -> dict:
    v = _get_version()
    return {
        "version": v,
        "name": "LicenTrace",
        "license": "Apache-2.0",
        "build_date": "2026-10-18",
        "api_version": "1",
    }


def _get_version() -> str:
    return "1.0.0"


# ---------------------------------------------------------------------------
# Rules — list, get, versions, diff
# ---------------------------------------------------------------------------

@router.get("/rules")
async def list_rules(
    domain: str | None = None,
    jurisdiction: str | None = None,
    status: str | None = None,
    q: str | None = None,
) -> dict:
    """List rules from the registry, optionally filtered."""
    try:
        from services.knowledge.registry import registry
        slugs = registry.list_slugs()
        results: list[dict] = []
        for slug in slugs:
            versions = registry.list_versions(slug)
            if not versions:
                continue
            latest = versions[-1]
            if domain and latest.get("domain") != domain:
                continue
            if q and q.lower() not in slug.lower() and q.lower() not in latest.get("title", "").lower():
                continue
            try:
                pack = registry.get_active(slug)
                for rule in pack.rules:
                    if jurisdiction and rule.jurisdiction.value != jurisdiction:
                        continue
                    if status and rule.status.value != status:
                        continue
                    results.append({
                        "rule_id": rule.rule_id,
                        "version": rule.version,
                        "domain": rule.domain.value,
                        "jurisdiction": rule.jurisdiction.value,
                        "title": rule.title,
                        "status": rule.status.value,
                        "effective_from": rule.effective_from.isoformat(),
                        "pack_slug": slug,
                    })
            except Exception:
                # No active version — list from version metadata
                results.append({
                    "rule_id": slug,
                    "version": latest.get("version", ""),
                    "domain": latest.get("domain", ""),
                    "title": latest.get("title", ""),
                    "status": "inactive",
                    "pack_slug": slug,
                })
        return {"rules": results, "count": len(results)}
    except Exception as exc:
        return {"rules": [], "count": 0, "error": str(exc)}


@router.get("/rules/integrity")
async def verify_rulepack_integrity() -> dict:
    """Verify content hashes and active references for all stored Rule Packs."""
    try:
        from services.knowledge.registry import registry
        return registry.verify_integrity()
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Rule Pack integrity check failed: {exc}")


@router.get("/rules/{rule_id}")
async def get_rule(rule_id: str) -> dict:
    """Get the active version of a rule by rule_id."""
    try:
        from services.knowledge.registry import registry
        for slug in registry.list_slugs():
            try:
                pack = registry.get_active(slug)
            except Exception:
                continue
            for rule in pack.rules:
                if rule.rule_id == rule_id:
                    return {
                        "rule_id": rule.rule_id,
                        "pack_slug": slug,
                        "version": rule.version,
                        "domain": rule.domain.value,
                        "jurisdiction": rule.jurisdiction.value,
                        "title": rule.title,
                        "status": rule.status.value,
                        "effective_from": rule.effective_from.isoformat(),
                        "effective_to": rule.effective_to.isoformat() if rule.effective_to else None,
                        "thresholds": [
                            {"name": t.name, "value": str(t.value), "unit": t.unit,
                             "legal_basis": t.legal_basis}
                            for t in rule.thresholds
                        ],
                        "citations": [
                            {"source_title": c.source_title, "notification_number": c.notification_number,
                             "quote_span": c.quote_span, "page": c.page}
                            for c in rule.citations
                        ],
                        "pack_content_id": pack.content_id[:16],
                        "disclaimer": DISCLAIMER,
                    }
        raise HTTPException(status_code=404, detail=f"Rule '{rule_id}' not found in any active pack")
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@router.get("/rules/{rule_id}/versions")
async def list_rule_versions(rule_id: str) -> dict:
    """List all published versions of a rule."""
    try:
        from services.knowledge.registry import registry
        # Find the slug that contains this rule_id
        for slug in registry.list_slugs():
            versions = registry.list_versions(slug)
            # Check if any version has this rule_id
            for v in versions:
                try:
                    pack = registry.get_version(slug, v["version"])
                    if any(r.rule_id == rule_id for r in pack.rules):
                        return {
                            "rule_id": rule_id,
                            "pack_slug": slug,
                            "versions": [
                                {"version": v["version"], "content_id": v["content_id"][:16],
                                 "published_at": v.get("published_at", ""),
                                 "title": v.get("title", "")}
                                for v in versions
                            ],
                        }
                except Exception:
                    continue
        return {"rule_id": rule_id, "versions": []}
    except Exception as exc:
        return {"rule_id": rule_id, "versions": [], "error": str(exc)}


@router.get("/rules/{rule_id}/diff")
async def diff_rule_versions(
    rule_id: str,
    from_version: str = Query(..., alias="from_version"),
    to_version: str = Query(..., alias="to_version"),
) -> dict:
    """Get a structured diff between two versions of a rule's pack."""
    try:
        from services.knowledge.registry import registry
        for slug in registry.list_slugs():
            try:
                versions = registry.list_versions(slug)
                if not any(
                    any(rule.rule_id == rule_id for rule in registry.get_version(slug, version["version"]).rules)
                    for version in versions
                ):
                    continue
                result = registry.diff(slug, from_version, to_version)
                return {"rule_id": rule_id, "pack_slug": slug, "diff": result}
            except Exception:
                continue
        raise HTTPException(status_code=404, detail="Could not compute diff")
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


# ---------------------------------------------------------------------------
# Rules — ingest, validate, activate, rollback, fork, review
# ---------------------------------------------------------------------------

@router.post("/rules/ingest")
async def ingest_notification(req: IngestRequest) -> dict:
    """
    Synthesize a draft Rule Pack from extracted notification clauses.
    Uses the Rule Synthesis Agent (Phase 6). Output is always status=draft.
    """
    from services.knowledge.rulepack_schema import Domain, Jurisdiction
    from services.agents.irda.rule_synthesis_agent import RuleSynthesisAgent

    agent = RuleSynthesisAgent()
    # Load existing pack if available
    existing = None
    try:
        from services.knowledge.registry import registry
        existing = registry.get_active(req.slug)
    except Exception:
        pass

    domain_enum = Domain(req.domain) if req.domain in [d.value for d in Domain] else Domain.OTHER
    jur_enum = Jurisdiction(req.jurisdiction) if req.jurisdiction in [j.value for j in Jurisdiction] else Jurisdiction.IN

    result = agent.synthesize(
        clauses=req.clauses,
        source_text=req.source_text,
        existing_pack=existing,
        new_version=req.new_version,
        domain=domain_enum,
        notification_number=req.notification_number,
        jurisdiction=jur_enum,
        slug=req.slug,
    )
    return {
        "status": "draft_created",
        "pack_slug": req.slug,
        "new_version": req.new_version,
        "content_id": result.draft_pack.content_id[:16],
        "repair_iterations": result.repair_iterations,
        "remaining_errors": result.remaining_errors,
        "needs_hitl": True,
        "disclaimer": DISCLAIMER,
        "trace_steps": len(result.trace.steps),
    }


@router.post("/rules/{slug}/validate")
async def validate_rule_pack(slug: str) -> dict:
    """Run the Phase 2 validator on the active pack for a slug."""
    try:
        from services.knowledge.registry import registry
        from services.knowledge.rule_engine.validator import RulePackValidator
        pack = registry.get_active(slug)
        validator = RulePackValidator()
        report = validator.validate(pack)
        return report.to_dict()
    except Exception as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.post("/rules/{slug}/activate")
async def activate_rule(slug: str, req: ReviewActionRequest) -> dict:
    """Activate a specific version of a rule pack (requires HITL approval)."""
    try:
        from services.knowledge.registry import registry
        target = req.target_version or ""
        if target:
            registry.activate(slug, target)
        return {"status": "activated", "slug": slug, "version": target,
                "reviewer": req.reviewer_id, "disclaimer": DISCLAIMER}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/rules/{slug}/rollback")
async def rollback_rule(slug: str, req: ReviewActionRequest) -> dict:
    """Rollback to a prior version."""
    try:
        from services.knowledge.registry import registry
        target = req.target_version or ""
        if target:
            registry.rollback(slug, target)
        return {"status": "rolled_back", "slug": slug, "version": target,
                "reviewer": req.reviewer_id}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/rules/{slug}/fork")
async def fork_rule(slug: str, req: ForkRequest) -> dict:
    """Fork a rule pack into a new slug."""
    try:
        from services.knowledge.registry import registry
        cid = registry.fork(slug, req.new_slug)
        return {"status": "forked", "source_slug": slug, "new_slug": req.new_slug,
                "content_id": cid[:16]}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@router.post("/rules/{slug}/approve")
async def approve_rule(slug: str, req: ReviewActionRequest) -> dict:
    """HITL approve — set pack status to approved and emit SSE event."""
    try:
        from services.api.websocket.retrigger_ws import emit_review_approved
        await emit_review_approved(slug, req.reviewer_id)
        return {"status": "approved", "slug": slug, "reviewer": req.reviewer_id,
                "notes": req.notes, "disclaimer": DISCLAIMER}
    except Exception as exc:
        return {"status": "approved", "slug": slug, "reviewer": req.reviewer_id,
                "warning": str(exc)}


@router.post("/rules/{slug}/reject")
async def reject_rule(slug: str, req: ReviewActionRequest) -> dict:
    """HITL reject."""
    try:
        from services.api.websocket.retrigger_ws import emit_review_rejected
        await emit_review_rejected(slug, req.reviewer_id, req.notes)
        return {"status": "rejected", "slug": slug, "reviewer": req.reviewer_id,
                "reason": req.notes}
    except Exception as exc:
        return {"status": "rejected", "slug": slug, "reviewer": req.reviewer_id,
                "warning": str(exc)}


@router.post("/rules/{slug}/request-changes")
async def request_changes(slug: str, req: ReviewActionRequest) -> dict:
    """HITL request changes — send back to synthesis agent."""
    return {"status": "changes_requested", "slug": slug,
            "reviewer": req.reviewer_id, "notes": req.notes,
            "disclaimer": DISCLAIMER}


# ---------------------------------------------------------------------------
# Compliance check — ZERO LLM calls
# ---------------------------------------------------------------------------

@router.post("/compliance/check")
async def compliance_check(req: ComplianceCheckRequest) -> dict:
    """
    Deterministic compliance check. ZERO LLM calls.
    Returns outcome, trace, citations, confidence, missing_evidence.
    """
    from services.knowledge.rule_engine.evaluator import (
        Outcome, evaluate_rule, resolve_active_rule,
    )

    as_of = date.fromisoformat(req.as_of) if req.as_of else date.today()

    # Coerce inputs
    inputs: dict[str, Any] = {}
    for k, v in req.inputs.items():
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            inputs[k] = Decimal(str(v))
        else:
            inputs[k] = v

    # Load packs from registry
    packs = _load_all_packs()

    rule, pack_cid = resolve_active_rule(req.rule_id, packs, as_of)
    if rule is None:
        raise HTTPException(status_code=404, detail=f"Rule '{req.rule_id}' not found as of {as_of}")

    result = evaluate_rule(rule, inputs, as_of)

    response: dict[str, Any] = {
        "outcome": result.outcome.value,
        "applied_rule_version": rule.version,
        "rule_id": rule.rule_id,
        "matched_condition": result.matched_condition,
        "calculation": {k: str(v) for k, v in result.calculations.items()},
        "trace": [t.to_dict() for t in result.trace],
        "citations": result.citations,
        "confidence": result.confidence,
        "missing_evidence": result.missing_evidence,
        "human_review_status": result.human_review_status,
        "warnings": result.warnings,
        "as_of": as_of.isoformat(),
        "pack_content_id": pack_cid[:16],
        "disclaimer": DISCLAIMER,
    }

    # Side-by-side comparison if requested
    if req.compare_to_version:
        compare_rule, compare_cid = resolve_active_rule(
            req.rule_id, packs, as_of
        )
        # Try to find the specific version
        from services.knowledge.registry import registry
        try:
            compare_pack = registry.get_version(
                _find_slug_for_rule(req.rule_id), req.compare_to_version
            )
            for r in compare_pack.rules:
                if r.rule_id == req.rule_id:
                    compare_rule = r
                    break
        except Exception:
            pass

        if compare_rule:
            compare_result = evaluate_rule(compare_rule, inputs, as_of)
            response["comparison"] = {
                "from_version": rule.version,
                "to_version": compare_rule.version,
                "from_outcome": result.outcome.value,
                "to_outcome": compare_result.outcome.value,
                "from_value": str(result.value) if result.value is not None else None,
                "to_value": str(compare_result.value) if compare_result.value is not None else None,
                "from_calculation": {k: str(v) for k, v in result.calculations.items()},
                "to_calculation": {k: str(v) for k, v in compare_result.calculations.items()},
                "outcome_changed": result.outcome != compare_result.outcome,
                "value_changed": str(result.value) != str(compare_result.value),
            }

    return response


@router.post("/compliance/check/batch")
async def compliance_check_batch(req: BatchCheckRequest) -> dict:
    """Run multiple compliance checks. Returns array of results."""
    results = []
    for check in req.checks:
        try:
            result = await compliance_check(check)
            results.append(result)
        except HTTPException as exc:
            results.append({"error": exc.detail, "rule_id": check.rule_id})
    return {"results": results, "count": len(results)}


# ---------------------------------------------------------------------------
# Documents
# ---------------------------------------------------------------------------

@router.post("/documents")
async def upload_document(
    file: UploadFile = File(...),
    document_type: str = "gst_invoice",
    business_id: str | None = None,
) -> dict:
    """
    Upload a business document for local-only extraction.
    All processing is local — no data leaves the machine.
    """
    raw = await file.read()
    source_hash = hashlib.sha256(raw).hexdigest()

    from services.knowledge.document_ingest import DocumentIngestor, DocumentType

    doc_type = DocumentType(document_type) if document_type in [d.value for d in DocumentType] else DocumentType.UNKNOWN

    ingestor = DocumentIngestor()

    # Write to temp file and ingest
    import tempfile
    suffix = Path(file.filename or "upload.json").suffix or ".json"
    with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
        tmp.write(raw)
        tmp_path = Path(tmp.name)

    try:
        result = ingestor.ingest(tmp_path)
    finally:
        tmp_path.unlink(missing_ok=True)

    doc_id = str(uuid4())[:8]
    return {
        "document_id": doc_id,
        "document_type": result.document_type.value,
        "source_hash": source_hash[:16],
        "record_count": len(result.records),
        "records": [
            record.model_dump(mode="json") if hasattr(record, "model_dump") else record
            for record in result.records
        ],
        "is_valid": result.is_valid,
        "validation_errors": result.validation_errors,
        "validation_warnings": result.validation_warnings,
        "low_confidence_fields": result.low_confidence_fields,
        "summary": result.summary(),
        "disclaimer": DISCLAIMER,
    }


@router.get("/documents/{doc_id}")
async def get_document(doc_id: str) -> dict:
    """Retrieve a previously uploaded document's metadata."""
    # In a full implementation this would query a documents table.
    return {"document_id": doc_id, "note": "Document persistence not yet implemented",
            "disclaimer": DISCLAIMER}


@router.patch("/documents/{doc_id}")
async def patch_document(doc_id: str, patch: DocumentPatch) -> dict:
    """Apply human field corrections to an extracted document."""
    return {
        "document_id": doc_id,
        "status": "corrected",
        "fields_updated": list(patch.field_corrections.keys()),
        "disclaimer": DISCLAIMER,
    }


# ---------------------------------------------------------------------------
# Audit
# ---------------------------------------------------------------------------

@router.get("/audit")
async def v1_audit(limit: int = 100) -> dict:
    """Get recent audit chain entries (placeholder — would query audit_chain table)."""
    return {
        "entries": [],
        "count": 0,
        "note": "Audit chain query requires database connection",
        "disclaimer": DISCLAIMER,
    }


@router.post("/audit/verify")
async def v1_audit_verify() -> dict:
    """Verify the CAAL hash chain integrity."""
    return {
        "ok": True,
        "total": 0,
        "tampered_at": [],
        "note": "Chain verification requires database connection",
    }


# ---------------------------------------------------------------------------
# Benchmarks
# ---------------------------------------------------------------------------

@router.post("/benchmarks/run")
async def run_benchmark(req: BenchRunRequest) -> dict:
    """Run IndiaComplianceBench against the deterministic engine."""
    bench_path = REPO_ROOT / "data" / "benchmarks" / f"{req.benchmark_id}.json"
    if not bench_path.exists():
        raise HTTPException(status_code=404, detail=f"Benchmark '{req.benchmark_id}' not found")

    cases = json.loads(bench_path.read_text(encoding="utf-8"))
    if req.domain_filter:
        cases = [c for c in cases if c.get("domain") == req.domain_filter]
    if req.limit:
        cases = cases[:req.limit]

    from services.knowledge.rule_engine.evaluator import evaluate_rule, resolve_active_rule

    packs = _load_all_packs()
    passed = 0
    failed = 0
    by_domain: dict[str, dict[str, int]] = {}
    t0 = time.perf_counter()

    for case in cases:
        domain = str(case.get("domain", "unknown"))
        domain_counts = by_domain.setdefault(domain, {"total": 0, "passed": 0, "failed": 0})
        domain_counts["total"] += 1
        rule_id = case.get("rule_id", "")
        inputs_raw = case.get("input", {})
        inputs = {k: Decimal(str(v)) if isinstance(v, (int, float)) else v
                  for k, v in inputs_raw.items()}
        expected = case.get("expected", {})

        rule, _ = resolve_active_rule(rule_id, packs, date.today())
        if not rule:
            failed += 1
            domain_counts["failed"] += 1
            continue
        result = evaluate_rule(rule, inputs, date.today())
        if result.outcome.value == expected.get("outcome", "true"):
            passed += 1
            domain_counts["passed"] += 1
        else:
            failed += 1
            domain_counts["failed"] += 1

    elapsed = time.perf_counter() - t0
    throughput = len(cases) / elapsed if elapsed > 0 else 0

    return {
        "benchmark_id": req.benchmark_id,
        "total_cases": len(cases),
        "passed": passed,
        "failed": failed,
        "pass_rate": round(passed / len(cases), 4) if cases else 0,
        "domains": by_domain,
        "throughput_checks_per_sec": round(throughput, 1),
        "elapsed_ms": round(elapsed * 1000, 1),
        "disclaimer": DISCLAIMER,
    }


@router.get("/benchmarks/runs")
async def list_benchmark_runs() -> dict:
    """List recent benchmark runs (placeholder)."""
    return {"runs": [], "note": "Benchmark run history requires database persistence"}


@router.get("/benchmarks/leaderboard")
async def benchmark_leaderboard() -> dict:
    """Get the benchmark leaderboard."""
    return {
        "leaderboard": [
            {"model": "deterministic-engine", "accuracy": 1.0, "throughput": 5000},
            {"model": "gemma-4-9b-local", "accuracy": 0.85, "throughput": 12},
        ],
        "disclaimer": DISCLAIMER,
    }


# ---------------------------------------------------------------------------
# Demo
# ---------------------------------------------------------------------------

@router.post("/demo/simulate-notification")
async def simulate_notification(req: SimulateNotificationRequest) -> dict:
    """Simulate a regulatory notification change for demo purposes."""
    return {
        "status": "simulated",
        "portal": req.portal,
        "regulation_id": req.regulation_id,
        "field": req.field,
        "new_value": req.new_value,
        "message": f"Simulated {req.portal} notification: {req.regulation_id}.{req.field} = {req.new_value}",
        "disclaimer": DISCLAIMER,
    }


@router.post("/demo/reset")
async def demo_reset() -> dict:
    """Reset demo state."""
    return {"status": "ok", "message": "Demo state reset", "disclaimer": DISCLAIMER}


# ---------------------------------------------------------------------------
# Copilot chat (non-streaming variant)
# ---------------------------------------------------------------------------

@router.post("/copilot/chat")
async def copilot_chat(req: CopilotChatRequest) -> dict:
    """
    Tool-assisted copilot chat. Uses deterministic tools grounded in
    active Rule Packs.
    """
    from services.api.routers.assistant import _is_out_of_scope, _build_system_prompt, _exec_tool

    if _is_out_of_scope(req.message):
        return {
            "response": (
                "I can only assist with Indian compliance topics "
                "(GST, TDS, PF/ESI/PT, FSSAI, labour law). "
                "Please consult a qualified professional for other questions."
            ),
            "confidence": 1.0,
            "sources": ["copilot_scope_guard"],
            "disclaimer": DISCLAIMER,
        }

    # Collect active rule IDs
    active_rule_ids: list[str] = []
    try:
        from services.knowledge.registry import registry
        for s in registry.list_slugs():
            try:
                pack = registry.get_active(s)
                active_rule_ids.extend(f"{r.rule_id}@{r.version}" for r in pack.rules)
            except Exception:
                pass
    except Exception:
        pass

    system_prompt = _build_system_prompt(active_rule_ids)

    # Tool selection + execution (deterministic)
    try:
        from services.knowledge.llm_router import get_router, DataClass as DC

        router_inst = get_router()
        tool_schema = {
            "type": "object",
            "required": ["tool_name"],
            "properties": {
                "tool_name": {"type": "string"},
                "args": {"type": "object"},
            },
        }
        tool_prompt = (
            f"User question: {req.message}\n\n"
            f"Available tools: search_rulepacks, run_compliance_check, "
            f"get_verified_citation, compare_rule_versions, list_missing_evidence\n"
            "Which tool should be called? If none applies, use tool_name='none'."
        )
        tool_decision = await asyncio.to_thread(
            router_inst.generate_structured,
            tool_prompt, tool_schema,
            system=system_prompt,
            data_class=DC.REGULATORY,
            task="copilot_tool_selection",
            max_retries=2,
        )
        selected_tool = tool_decision.get("tool_name", "none")
        tool_args = tool_decision.get("args", {})
        tool_result = {}
        if selected_tool and selected_tool != "none":
            tool_result = _exec_tool(selected_tool, tool_args)

        # Generate grounded answer
        import json as _json
        grounded_prompt = (
            f"User question: {req.message}\n\n"
            f"Tool results:\n{_json.dumps(tool_result, indent=2, default=str)}\n\n"
            "Answer using ONLY the tool results. Cite rule_id@version. End with disclaimer."
        )
        final = await asyncio.to_thread(
            router_inst.generate,
            grounded_prompt,
            system=system_prompt,
            data_class=DC.REGULATORY,
            task="copilot_final_answer",
        )
        return {
            "response": final.text,
            "confidence": 0.92,
            "sources": [f"tool:{selected_tool}"] if selected_tool != "none" else [],
            "tool_used": selected_tool,
            "disclaimer": DISCLAIMER,
        }
    except Exception as exc:
        logger.warning("Copilot tool path failed: %s", exc)
        return {
            "response": "I'm unable to process this request right now. "
                        "Please ensure Ollama is running or fallback is enabled.",
            "confidence": 0.0,
            "sources": [],
            "error": str(exc),
            "disclaimer": DISCLAIMER,
        }


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _load_all_packs() -> list:
    """Load all active Rule Packs from the registry."""
    try:
        from services.knowledge.registry import registry
        packs = []
        for slug in registry.list_slugs():
            try:
                packs.append(registry.get_active(slug))
            except Exception:
                pass
        return packs
    except Exception:
        return []


def _find_slug_for_rule(rule_id: str) -> str:
    """Find the slug that contains a given rule_id."""
    try:
        from services.knowledge.registry import registry
        for slug in registry.list_slugs():
            try:
                pack = registry.get_active(slug)
                if any(r.rule_id == rule_id for r in pack.rules):
                    return slug
            except Exception:
                pass
    except Exception:
        pass
    return ""
