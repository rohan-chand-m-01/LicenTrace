"""
Obligation Graph — Versioner
==============================
Tracks obligation node version history and, from Phase 1 onwards, provides
canonical hashing, Ed25519 signing, and semantic diffing for Rule Packs.

Backwards-compatible API
-------------------------
``GraphVersioner.update_node()`` is unchanged and continues to work exactly
as before.  The new Rule Pack helpers are additive.
"""

from __future__ import annotations

from dataclasses import asdict
from datetime import datetime, timezone
from typing import Any

from .node_schema import (
    ObligationNode,
    # Rule Pack helpers — re-exported from rulepack_schema via node_schema
    RulePack,
    canonical_json,
    compute_content_id,
    diff_rulepacks,
    generate_keys,
    sign_rulepack,
    verify_rulepack,
)

__all__ = [
    "GraphVersioner",
    # Re-export Pack helpers so callers can do:
    #   from services.knowledge.obligation_graph.versioner import sign_rulepack
    "canonical_json",
    "compute_content_id",
    "diff_rulepacks",
    "generate_keys",
    "sign_rulepack",
    "verify_rulepack",
]


class GraphVersioner:
    """
    Tracks version history for obligation graph nodes and provides
    Rule Pack content-addressing utilities.

    Usage (unchanged)::

        versioner = GraphVersioner()
        delta = versioner.update_node(node, "threshold_value", 21000, "REG-001", "epfo")

    Rule Pack usage (new)::

        priv, pub = versioner.generate_pack_keys()
        signed_pack = versioner.sign_pack(my_pack, priv)
        ok = versioner.verify_pack(signed_pack)
        diff = versioner.diff_packs(pack_v1, pack_v2)
    """

    def __init__(self) -> None:
        self.version_history: dict[str, list[dict[str, Any]]] = {}

    # ------------------------------------------------------------------
    # Obligation node versioning  (unchanged from pre-Phase-1)
    # ------------------------------------------------------------------

    def update_node(
        self,
        node: ObligationNode,
        changed_field: str,
        new_value: Any,
        regulation_id: str,
        portal: str,
    ) -> dict[str, Any]:
        """
        Apply an in-place update to an ObligationNode, record history, and
        return a delta dict describing the change.
        """
        old_value = getattr(node, changed_field)
        previous_snapshot = asdict(node)

        node.version += 1
        setattr(node, changed_field, new_value)

        self.version_history.setdefault(node.node_id, []).append(
            {
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "version": node.version - 1,
                "snapshot": previous_snapshot,
                "regulation_id": regulation_id,
                "portal": portal,
            }
        )

        return {
            "node_id": node.node_id,
            "old_value": old_value,
            "new_value": new_value,
            "changed_field": changed_field,
            "version": node.version,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "regulation_id": regulation_id,
            "source_portal": portal,
        }

    def get_history(self, node_id: str) -> list[dict[str, Any]]:
        """Return the full version history for a node."""
        return self.version_history.get(node_id, [])

    # ------------------------------------------------------------------
    # Rule Pack helpers  (Phase 1 additions — thin wrappers for convenience)
    # ------------------------------------------------------------------

    @staticmethod
    def generate_pack_keys() -> tuple[bytes, bytes]:
        """Generate a fresh Ed25519 key pair for Rule Pack signing."""
        return generate_keys()

    @staticmethod
    def sign_pack(pack: RulePack, private_key_bytes: bytes) -> RulePack:
        """Sign a Rule Pack and return the signed copy."""
        return sign_rulepack(pack, private_key_bytes)

    @staticmethod
    def verify_pack(pack: RulePack) -> bool:
        """Verify the Ed25519 signature on a Rule Pack."""
        return verify_rulepack(pack)

    @staticmethod
    def pack_content_id(pack: RulePack) -> str:
        """Return (or recompute) the SHA-256 content id of a Rule Pack."""
        return compute_content_id(pack)

    @staticmethod
    def diff_packs(pack_a: RulePack, pack_b: RulePack):
        """Return a structured semantic diff between two Rule Pack versions."""
        return diff_rulepacks(pack_a, pack_b)
