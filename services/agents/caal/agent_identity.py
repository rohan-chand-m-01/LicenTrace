"""
CAAL — Agent Identity & Hash Utilities
========================================
Provides deterministic DID generation and cryptographic hash helpers for the
Cryptographic Agent Action Ledger.

Phase 3 additions
-----------------
* ``chain_hash(prev_hash, agent_did, timestamp, payload)`` — the canonical
  hash-chain entry hash:
      entry_hash = sha256(prev_hash || agent_did || timestamp || JSON(payload))
  The genesis entry uses ``GENESIS_HASH`` as prev_hash.
* ``sign_action`` is preserved (unchanged) for backwards compat; it computes
  the action-level fingerprint without chain linkage.
"""

import hashlib
import json
from datetime import datetime, timezone

# Sentinel used as prev_hash for the very first (genesis) entry in any chain
GENESIS_HASH = "0" * 64


def _stable_suffix(agent_name: str) -> str:
    return hashlib.sha256(agent_name.encode("utf-8")).hexdigest()[:8]


AGENT_REGISTRY = {
    "irda": f"did:licentrace:irda-agent-{_stable_suffix('irda')}",
    "drca": f"did:licentrace:drca-agent-{_stable_suffix('drca')}",
    "coce": f"did:licentrace:coce-agent-{_stable_suffix('coce')}",
    "hitl": f"did:licentrace:hitl-agent-{_stable_suffix('hitl')}",
    "gst_agent": f"did:licentrace:gst-agent-{_stable_suffix('gst_agent')}",
    "payroll_agent": f"did:licentrace:payroll-agent-{_stable_suffix('payroll_agent')}",
    "dpdp_agent": f"did:licentrace:dpdp-agent-{_stable_suffix('dpdp_agent')}",
    "registry": f"did:licentrace:registry-agent-{_stable_suffix('registry')}",
}


class AgentIdentity:
    def get_did(self, agent_name: str) -> str:
        if agent_name not in AGENT_REGISTRY:
            AGENT_REGISTRY[agent_name] = f"did:licentrace:{agent_name}-{_stable_suffix(agent_name)}"
        return AGENT_REGISTRY[agent_name]

    def sign_action(
        self,
        agent_name: str,
        action_payload: dict,
        timestamp_iso: str | None = None,
    ) -> str:
        """
        Original action fingerprint (unchanged).
        Returns SHA-256 of ``{agent_did}{timestamp}{JSON(payload)}``.
        """
        agent_did = self.get_did(agent_name)
        timestamp = timestamp_iso or datetime.now(timezone.utc).isoformat()
        payload = json.dumps(action_payload, sort_keys=True, separators=(",", ":"))
        raw = f"{agent_did}{timestamp}{payload}"
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()

    @staticmethod
    def chain_hash(
        prev_hash: str,
        agent_did: str,
        timestamp_iso: str,
        action_payload: dict,
    ) -> str:
        """
        Compute a hash-chain entry hash.

            entry_hash = SHA-256(prev_hash || agent_did || timestamp || JSON(payload))

        ``prev_hash`` for the genesis entry must be ``GENESIS_HASH`` (64 zeros).
        Any modification to any prior entry will produce a different hash for
        all subsequent entries — detectable by ``verify_audit_chain()``.
        """
        payload_str = json.dumps(action_payload, sort_keys=True, separators=(",", ":"))
        raw = f"{prev_hash}{agent_did}{timestamp_iso}{payload_str}"
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()
