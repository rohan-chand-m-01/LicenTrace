"""
CAAL — Hash-Chained Ledger Writer
====================================
Phase 3: every entry is cryptographically chained.

Chain rule
----------
    entry_hash = SHA-256(prev_hash || agent_did || timestamp_utc || JSON(payload))

The genesis entry (first ever) uses ``GENESIS_HASH`` (64 zeros) as prev_hash.
Any tampering with a stored entry invalidates every subsequent hash.

Backwards compat
----------------
``write_entry`` signature is unchanged except for two new *optional* kwargs:
    rule_pack_slug: str | None = None
    rule_pack_version: str | None = None
All existing callers work without modification.
"""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import func, select, text

from services.agents.caal.agent_identity import GENESIS_HASH, AgentIdentity
from services.api.database import CAALLedger


class LedgerWriter:
    def __init__(self) -> None:
        self.identity = AgentIdentity()

    # ------------------------------------------------------------------
    # Core write path
    # ------------------------------------------------------------------

    async def write_entry(
        self,
        agent_name: str,
        action_type: str,
        business_id: str | None,
        obligation_id: str | None,
        action_payload: dict,
        confidence_score: float,
        rail_agreement: bool,
        regulation_ids: list,
        business_state_snapshot: dict,
        source_citations: list,
        db_session,
        # New optional kwargs (Phase 3)
        rule_pack_slug: str | None = None,
        rule_pack_version: str | None = None,
    ) -> str:
        agent_did = self.identity.get_did(agent_name)
        ts = datetime.now(timezone.utc)
        ts_iso = ts.isoformat()

        # Fetch the hash of the most recent entry to build the chain
        prev_hash = await self._get_prev_hash(db_session)

        # Compute action fingerprint (legacy — unchanged)
        action_hash = self.identity.sign_action(agent_name, action_payload, ts_iso)

        # Compute chain entry hash (NEW Phase 3)
        chain_entry_hash = self.identity.chain_hash(
            prev_hash, agent_did, ts_iso, action_payload
        )

        # Build ORM entry — use chain_entry_hash as action_hash so the column
        # holds the chain-verifiable value; raw action fingerprint is stored
        # inside action_payload for backwards compat.
        action_payload_stored = {
            **action_payload,
            "_action_fingerprint": action_hash,  # original fingerprint preserved
        }

        # Build kwargs — add Phase 3 fields only if the column exists
        entry_kwargs: dict = {
            "agent_did": agent_did,
            "agent_name": agent_name,
            "action_type": action_type,
            "business_id": business_id,
            "obligation_id": obligation_id,
            "regulation_ids": regulation_ids,
            "regulation_version": str(action_payload.get("version", "1")),
            "business_state_snapshot": business_state_snapshot,
            "action_payload": action_payload_stored,
            "confidence_score": confidence_score,
            "rail_agreement": rail_agreement,
            "human_approved": bool(action_payload.get("human_approved", False)),
            "human_approver_id": action_payload.get("human_approver_id"),
            "action_hash": chain_entry_hash,   # chain hash stored here
            "source_citations": {"items": source_citations},
            "timestamp": ts,
        }

        # Conditionally add columns that may not exist yet (pre-migration)
        if _has_column(CAALLedger, "prev_hash"):
            entry_kwargs["prev_hash"] = prev_hash
        if _has_column(CAALLedger, "rule_pack_slug") and rule_pack_slug:
            entry_kwargs["rule_pack_slug"] = rule_pack_slug
        if _has_column(CAALLedger, "rule_pack_version") and rule_pack_version:
            entry_kwargs["rule_pack_version"] = rule_pack_version

        entry = CAALLedger(**entry_kwargs)
        db_session.add(entry)
        await db_session.commit()
        await db_session.refresh(entry)
        return str(entry.id)

    # ------------------------------------------------------------------
    # Chain verification
    # ------------------------------------------------------------------

    async def verify_audit_chain(self, db_session) -> dict:
        """
        Recompute every entry hash from genesis and detect tampering.

        Returns::

            {
                "ok": bool,
                "total": int,
                "tampered_at": [entry_id, ...]   # empty if ok
            }
        """
        rows = (
            await db_session.scalars(
                select(CAALLedger).order_by(CAALLedger.timestamp.asc())
            )
        ).all()

        tampered: list[str] = []
        expected_prev = GENESIS_HASH

        for row in rows:
            agent_did = row.agent_did
            ts_iso = row.timestamp.isoformat()
            # Reconstruct original action_payload (strip our internal key)
            payload = dict(row.action_payload or {})
            payload.pop("_action_fingerprint", None)

            expected_hash = self.identity.chain_hash(
                expected_prev, agent_did, ts_iso, payload
            )
            if row.action_hash != expected_hash:
                tampered.append(str(row.id))

            # Next entry's prev_hash should equal this entry's computed hash
            expected_prev = expected_hash

        return {
            "ok": len(tampered) == 0,
            "total": len(rows),
            "tampered_at": tampered,
        }

    # ------------------------------------------------------------------
    # Read helpers (unchanged signature)
    # ------------------------------------------------------------------

    async def get_entries_for_business(
        self, business_id: str, db_session, limit: int = 50
    ) -> list[dict]:
        rows = await db_session.scalars(
            select(CAALLedger)
            .where(CAALLedger.business_id == business_id)
            .order_by(CAALLedger.timestamp.desc())
            .limit(limit)
        )
        return [r.__dict__ for r in rows.all()]

    async def get_all_entries(
        self, db_session, page: int, page_size: int
    ) -> dict:
        total = await db_session.scalar(select(func.count(CAALLedger.id)))
        rows = await db_session.scalars(
            select(CAALLedger)
            .order_by(CAALLedger.timestamp.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        return {
            "entries": [r.__dict__ for r in rows.all()],
            "pagination": {
                "page": page,
                "page_size": page_size,
                "total": total or 0,
            },
        }

    # ------------------------------------------------------------------
    # Private helpers
    # ------------------------------------------------------------------

    @staticmethod
    async def _get_prev_hash(db_session) -> str:
        """Fetch the action_hash of the most recently inserted CAAL entry."""
        try:
            latest = await db_session.scalar(
                select(CAALLedger.action_hash)
                .order_by(CAALLedger.timestamp.desc())
                .limit(1)
            )
            return latest or GENESIS_HASH
        except Exception:
            return GENESIS_HASH


def _has_column(model_cls, col_name: str) -> bool:
    """Check whether a SQLAlchemy model has a mapped column by name."""
    return col_name in {c.key for c in model_cls.__table__.columns}
