"""
DRCA — Rail B (Deterministic Rule Engine)
==========================================
Rail B wraps the RuleEngine for structured compliance queries and the new
AST-based evaluator for RulePack-driven queries.

``generate_response`` preserves the original signature.
``evaluate_with_pack`` is the new deterministic path.
"""

from __future__ import annotations

import logging
from datetime import date
from decimal import Decimal
from typing import Any

from services.knowledge.rule_engine import RuleEngine

logger = logging.getLogger("drca.rail_b")


class RailB:
    """
    Rail B — deterministic compliance assessor.

    Uses the legacy ``RuleEngine`` for query_type dispatch, and the new
    AST evaluator when RulePacks are loaded.
    """

    def __init__(self) -> None:
        self.engine = RuleEngine()
        self._packs: list = []

    def load_packs(self, packs: list) -> None:
        """Load RulePack objects for AST-based evaluation."""
        self._packs = packs

    def classify_query(self, query: str) -> str:
        q = query.lower()
        if "due date" in q or "deadline" in q:
            return "due_date_query"
        if "rate" in q or "percentage" in q:
            return "rate_query"
        if "threshold" in q or "minimum" in q:
            return "threshold_query"
        return "procedure_query"

    def generate_response(self, query: str, business_profile: dict, portal_data: dict) -> dict:
        """Original Rail B response — unchanged signature."""
        query_type = self.classify_query(query)
        if query_type == "due_date_query":
            result = self.engine.evaluate("gst_due_date", {"period": "2026-04"}, portal_data)
            result["is_deterministic"] = True
            return result
        if query_type == "rate_query":
            result = self.engine.evaluate("tds_194j", {"payment_amount": 100000}, portal_data)
            result["is_deterministic"] = True
            return result
        if query_type == "threshold_query":
            result = self.engine.evaluate(
                "gst_registration_required",
                {
                    "annual_turnover": float(business_profile.get("annual_turnover", 0)),
                    "state": business_profile.get("state", "MH"),
                    "business_type": business_profile.get("business_type", "it_services"),
                },
                portal_data,
            )
            result["is_deterministic"] = True
            return result
        return {
            "result": "Rule engine abstains for procedural interpretation",
            "rule_used": "abstain_procedure_query",
            "computation_trace": ["No deterministic formula selected for this query."],
            "is_deterministic": False,
        }

    def evaluate_with_pack(
        self,
        rule_id: str,
        inputs: dict[str, Any],
        packs: list | None = None,
        as_of: date | None = None,
    ) -> "EvaluationResult":  # type: ignore[name-defined]
        """
        Deterministic AST evaluation against a RulePack.
        No LLM calls — ever.
        """
        from services.knowledge.rule_engine.evaluator import (
            EvaluationResult,
            Outcome,
            evaluate_rule,
            resolve_active_rule,
        )

        effective_packs = packs or self._packs
        effective_as_of = as_of or date.today()

        coerced: dict[str, Any] = {}
        for k, v in inputs.items():
            if isinstance(v, float):
                coerced[k] = Decimal(str(v))
            elif isinstance(v, int) and not isinstance(v, bool):
                coerced[k] = Decimal(v)
            else:
                coerced[k] = v

        rule, _ = resolve_active_rule(rule_id, effective_packs, effective_as_of)
        if rule is None:
            return EvaluationResult(
                outcome=Outcome.UNKNOWN,
                value=None,
                applied_rule_id=rule_id,
                applied_rule_version="",
                matched_condition="",
                warnings=[f"Rule '{rule_id}' not found in any loaded RulePack"],
            )
        return evaluate_rule(rule, coerced, effective_as_of)
