"""
LicenTrace Python SDK — Client implementations
"""

from __future__ import annotations

import json
import sys
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

# Add repo root to path so we can import the rule engine
_REPO_ROOT = Path(__file__).resolve().parents[3]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

DISCLAIMER = "Not tax advice. Verify with a Chartered Accountant."


# ---------------------------------------------------------------------------
# Result dataclass
# ---------------------------------------------------------------------------

@dataclass
class ComplianceResult:
    """Result of a deterministic compliance check."""
    outcome: str                           # "true" | "false" | "unknown" | "needs_info"
    value: str | None                      # computed value (Decimal string)
    rule_id: str
    applied_rule_version: str
    matched_condition: str
    calculation: dict[str, str] = field(default_factory=dict)
    trace: list[dict] = field(default_factory=list)
    citations: list[dict] = field(default_factory=list)
    missing_evidence: list[str] = field(default_factory=list)
    confidence: float = 1.0
    human_review_status: str = "not_required"
    warnings: list[str] = field(default_factory=list)
    disclaimer: str = DISCLAIMER
    comparison: dict | None = None

    def to_dict(self) -> dict:
        return {
            "outcome": self.outcome,
            "value": self.value,
            "rule_id": self.rule_id,
            "applied_rule_version": self.applied_rule_version,
            "matched_condition": self.matched_condition,
            "calculation": self.calculation,
            "citations": self.citations,
            "missing_evidence": self.missing_evidence,
            "confidence": self.confidence,
            "human_review_status": self.human_review_status,
            "warnings": self.warnings,
            "disclaimer": self.disclaimer,
            "comparison": self.comparison,
        }


# ---------------------------------------------------------------------------
# Embedded Client — zero server, zero LLM
# ---------------------------------------------------------------------------

class EmbeddedClient:
    """
    In-process client that runs the Phase 2 deterministic evaluator directly.

    No network call. No LLM call. Works fully offline.
    Requires the repo to be on the Python path (automatic when importing
    from within the repo or after ``pip install -e packages/sdk_py``).
    """

    def __init__(self, rulepacks_dir: Path | None = None) -> None:
        if rulepacks_dir:
            import services.knowledge.registry as _reg_mod
            from services.knowledge.registry import RulePackRegistry
            _reg_mod.RULEPACKS_DIR = rulepacks_dir
            _reg_mod.registry = RulePackRegistry(rulepacks_dir=rulepacks_dir)
        self._packs: list | None = None  # lazy-loaded

    def _load_packs(self) -> list:
        if self._packs is not None:
            return self._packs
        from services.knowledge.registry import registry
        packs = []
        for slug in registry.list_slugs():
            try:
                packs.append(registry.get_active(slug))
            except Exception:
                pass
        self._packs = packs
        return packs

    def check(
        self,
        rule_id: str,
        inputs: dict[str, Any] | None = None,
        as_of: date | None = None,
        compare_to_version: str | None = None,
    ) -> dict:
        """
        Run a deterministic compliance check.

        Parameters
        ----------
        rule_id:
            The rule identifier, e.g. ``"gst.late_fee.gstr3b"``.
        inputs:
            Dict of input values. Numeric values are coerced to Decimal.
        as_of:
            Evaluation date. Defaults to today.
        compare_to_version:
            If provided, also evaluate this version and include a
            side-by-side comparison in the result.

        Returns
        -------
        dict
            Serializable result matching the /v1/compliance/check response.
        """
        from services.knowledge.rule_engine.evaluator import (
            evaluate_rule, resolve_active_rule,
        )

        effective_as_of = as_of or date.today()
        coerced = _coerce_inputs(inputs or {})
        packs = self._load_packs()

        rule, pack_cid = resolve_active_rule(rule_id, packs, effective_as_of)
        if rule is None:
            return {
                "outcome": "rule_not_found",
                "rule_id": rule_id,
                "error": f"Rule '{rule_id}' not found in any active pack as of {effective_as_of}",
                "disclaimer": DISCLAIMER,
            }

        result = evaluate_rule(rule, coerced, effective_as_of)

        response: dict = {
            "outcome": result.outcome.value,
            "value": str(result.value) if result.value is not None else None,
            "rule_id": rule_id,
            "applied_rule_version": rule.version,
            "matched_condition": result.matched_condition,
            "calculation": {k: str(v) for k, v in result.calculations.items()},
            "citations": result.citations,
            "missing_evidence": result.missing_evidence,
            "confidence": result.confidence,
            "human_review_status": result.human_review_status,
            "warnings": result.warnings,
            "as_of": effective_as_of.isoformat(),
            "pack_content_id": pack_cid[:16],
            "disclaimer": DISCLAIMER,
        }

        # Side-by-side comparison
        if compare_to_version:
            from services.knowledge.registry import registry
            try:
                for slug in registry.list_slugs():
                    try:
                        cmp_pack = registry.get_version(slug, compare_to_version)
                        cmp_rule = next((r for r in cmp_pack.rules if r.rule_id == rule_id), None)
                        if cmp_rule:
                            cmp_result = evaluate_rule(cmp_rule, coerced, effective_as_of)
                            response["comparison"] = {
                                "from_version": rule.version,
                                "to_version": cmp_rule.version,
                                "from_outcome": result.outcome.value,
                                "to_outcome": cmp_result.outcome.value,
                                "from_value": str(result.value) if result.value is not None else None,
                                "to_value": str(cmp_result.value) if cmp_result.value is not None else None,
                                "outcome_changed": result.outcome != cmp_result.outcome,
                                "value_changed": str(result.value) != str(cmp_result.value),
                            }
                            break
                    except Exception:
                        continue
            except Exception:
                pass

        return response

    def batch_check(self, checks: list[dict]) -> list[dict]:
        """Run multiple checks. Returns list of results."""
        return [self.check(**c) for c in checks]

    def list_rules(self, domain: str | None = None) -> list[dict]:
        """List all active rules, optionally filtered by domain."""
        packs = self._load_packs()
        results = []
        for pack in packs:
            for rule in pack.rules:
                if domain and rule.domain.value != domain:
                    continue
                results.append({
                    "rule_id": rule.rule_id,
                    "version": rule.version,
                    "domain": rule.domain.value,
                    "title": rule.title,
                    "pack_slug": pack.pack_id,
                })
        return results

    def get_citation(self, rule_id: str) -> list[dict]:
        """Return verified citations for a rule."""
        packs = self._load_packs()
        for pack in packs:
            for rule in pack.rules:
                if rule.rule_id == rule_id:
                    return [
                        {
                            "source_title": c.source_title,
                            "issuing_authority": c.issuing_authority,
                            "notification_number": c.notification_number,
                            "quote_span": c.quote_span,
                            "page": c.page,
                        }
                        for c in rule.citations
                    ]
        return []


# ---------------------------------------------------------------------------
# Remote Client — calls FastAPI /v1 over HTTP
# ---------------------------------------------------------------------------

class RemoteClient:
    """
    HTTP client that calls the LicenTrace FastAPI server at ``base_url``.

    Requires ``pip install httpx``.
    """

    def __init__(self, base_url: str = "http://localhost:8001", timeout: float = 30.0) -> None:
        self._base = base_url.rstrip("/")
        self._timeout = timeout

    def _post(self, path: str, body: dict) -> dict:
        try:
            import httpx
        except ImportError:
            raise ImportError("httpx is required for RemoteClient. Install with: pip install httpx")
        with httpx.Client(timeout=self._timeout) as client:
            resp = client.post(f"{self._base}{path}", json=body)
            resp.raise_for_status()
            return resp.json()

    def _get(self, path: str, params: dict | None = None) -> dict:
        try:
            import httpx
        except ImportError:
            raise ImportError("httpx is required for RemoteClient. Install with: pip install httpx")
        with httpx.Client(timeout=self._timeout) as client:
            resp = client.get(f"{self._base}{path}", params=params or {})
            resp.raise_for_status()
            return resp.json()

    def health(self) -> dict:
        return self._get("/v1/health")

    def check(
        self,
        rule_id: str,
        inputs: dict[str, Any] | None = None,
        as_of: date | None = None,
        compare_to_version: str | None = None,
    ) -> dict:
        body: dict = {
            "rule_id": rule_id,
            "inputs": {k: float(v) if isinstance(v, Decimal) else v
                       for k, v in (inputs or {}).items()},
        }
        if as_of:
            body["as_of"] = as_of.isoformat()
        if compare_to_version:
            body["compare_to_version"] = compare_to_version
        return self._post("/v1/compliance/check", body)

    def batch_check(self, checks: list[dict]) -> dict:
        coerced = []
        for c in checks:
            entry = dict(c)
            if "inputs" in entry:
                entry["inputs"] = {
                    k: float(v) if isinstance(v, Decimal) else v
                    for k, v in entry["inputs"].items()
                }
            coerced.append(entry)
        return self._post("/v1/compliance/check/batch", {"checks": coerced})

    def list_rules(self, domain: str | None = None) -> dict:
        params = {}
        if domain:
            params["domain"] = domain
        return self._get("/v1/rules", params)

    def get_citation(self, rule_id: str) -> dict:
        return self._get(f"/v1/rules/{rule_id}")

    def run_benchmark(self, domain_filter: str | None = None, limit: int | None = None) -> dict:
        body: dict = {"benchmark_id": "india_compliance_bench"}
        if domain_filter:
            body["domain_filter"] = domain_filter
        if limit:
            body["limit"] = limit
        return self._post("/v1/benchmarks/run", body)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _coerce_inputs(inputs: dict[str, Any]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k, v in inputs.items():
        if isinstance(v, float):
            out[k] = Decimal(str(v))
        elif isinstance(v, int) and not isinstance(v, bool):
            out[k] = Decimal(v)
        else:
            out[k] = v
    return out
