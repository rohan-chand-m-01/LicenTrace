"""
DRCA — Rail A
==============
Rail A has two operation modes:

1. **Deterministic mode** (``deterministic=True``, default for all
   compliance calculations) — executes the pure AST evaluator against a
   loaded RulePack.  **Zero LLM calls ever happen in this path.**

2. **LLM-assisted mode** (``deterministic=False``, for open-ended questions) —
   falls back to Groq / local Gemma 4 via the RAG pipeline.

The DRCA comparator always runs the deterministic path first.
"""

from __future__ import annotations

import logging
from datetime import date
from decimal import Decimal
from typing import Any

logger = logging.getLogger("drca.rail_a")


class RailA:
    """
    Dual-Rail compliance assessor — Rail A.

    Deterministic path
    ------------------
    ``evaluate_deterministic(rule_id, inputs, packs, as_of)``
    wraps the ASTEvaluator and returns an ``EvaluationResult``.
    No LLM, no RAG, no network call.

    LLM-assisted path (backwards compat)
    -------------------------------------
    ``generate_response(query, business_profile, portal_data)`` —
    retains the original signature used by ``DRCAComparator`` and routers.
    """

    def __init__(self) -> None:
        from services.knowledge.obligation_graph.graph_builder import ObligationGraphBuilder
        from services.knowledge.rag.groq_client import GroqComplianceClient, SYSTEM_PROMPT

        self.graph_builder = ObligationGraphBuilder()
        self.graph_builder.build_graph()
        self._llm = GroqComplianceClient()
        self._system_prompt = SYSTEM_PROMPT
        self._packs: list = []   # loaded RulePacks; empty = no pack loaded

    # ------------------------------------------------------------------
    # Deterministic evaluation path (no LLM)
    # ------------------------------------------------------------------

    def load_packs(self, packs: list) -> None:
        """Load RulePack objects for deterministic evaluation."""
        self._packs = packs

    def evaluate_deterministic(
        self,
        rule_id: str,
        inputs: dict[str, Any],
        packs: list | None = None,
        as_of: date | None = None,
    ) -> "EvaluationResult":  # type: ignore[name-defined]
        """
        Evaluate a rule deterministically from the Rule Pack.

        Returns an ``EvaluationResult``.  No LLM call is ever made here.
        If the rule is not found in any pack, returns ``Outcome.UNKNOWN``.
        """
        from services.knowledge.rule_engine.evaluator import (
            EvaluationResult,
            Outcome,
            evaluate_rule,
            resolve_active_rule,
        )

        effective_packs = packs or self._packs
        effective_as_of = as_of or date.today()

        # Coerce raw float/int inputs to Decimal
        coerced: dict[str, Any] = {}
        for k, v in inputs.items():
            if isinstance(v, float):
                coerced[k] = Decimal(str(v))
            elif isinstance(v, int) and not isinstance(v, bool):
                coerced[k] = Decimal(v)
            else:
                coerced[k] = v

        rule, pack_cid = resolve_active_rule(rule_id, effective_packs, effective_as_of)
        if rule is None:
            return EvaluationResult(
                outcome=Outcome.UNKNOWN,
                value=None,
                applied_rule_id=rule_id,
                applied_rule_version="",
                matched_condition="",
                warnings=[f"Rule '{rule_id}' not found in any loaded RulePack for {effective_as_of}"],
            )

        result = evaluate_rule(rule, coerced, effective_as_of)
        return result

    def compute_rail_a_confidence(self, retrieved_docs: list, query: str) -> float:
        if not retrieved_docs:
            return 0.35
        strong_hits = sum(1 for d in retrieved_docs if (d.get("distance") or 1.0) < 0.5)
        score = min(0.95, 0.55 + strong_hits * 0.08)
        return round(score, 3)

    # ------------------------------------------------------------------
    # LLM-assisted path (backwards compat)
    # ------------------------------------------------------------------

    def generate_response(self, query: str, business_profile: dict, portal_data: dict) -> dict:
        """
        Original Rail A LLM response generator.  Used by comparator in
        open-ended chat mode.  Not called by the deterministic compliance path.
        """
        from services.knowledge.rag.groq_client import SYSTEM_PROMPT

        retrieved = []
        try:
            from services.knowledge.rag.retriever import retrieve_relevant_regulations, build_context_prompt
            retrieved = retrieve_relevant_regulations(query, business_profile, n_results=5)
        except Exception as exc:
            logger.warning("RAG retrieval failed, falling back to direct LLM: %s", exc)

        obligations = self.graph_builder.get_applicable_obligations(business_profile)

        if retrieved:
            from services.knowledge.rag.retriever import build_context_prompt
            context = build_context_prompt(query, retrieved, business_profile)
        else:
            context = (
                f"Business: {business_profile.get('name', 'Unknown Business')}\n"
                f"Query: {query}\n"
                "No RAG documents available — answer from general compliance knowledge."
            )

        context += "\n\nApplicable obligations:\n" + "\n".join(
            [f"- {o.node_id}: {o.title} ({o.regulation_id})" for o in obligations[:10]]
        )

        try:
            llm_out = self._llm.generate_compliance_response(SYSTEM_PROMPT, query, context)
        except Exception as exc:
            logger.error("LLM call failed: %s", exc)
            return {
                "response": (
                    "I'm currently unable to generate a response. "
                    "The AI model service is temporarily unavailable. "
                    "Please try again shortly."
                ),
                "confidence": 0.0,
                "sources": [],
                "regulation_ids": [],
                "domain": "ERROR",
            }

        regulation_ids = [doc["id"] for doc in retrieved]
        sources = [doc.get("metadata", {}).get("source", "unknown") for doc in retrieved]
        domain = retrieved[0].get("metadata", {}).get("domain", "GENERAL") if retrieved else "GENERAL"
        return {
            "response": llm_out["response"],
            "confidence": self.compute_rail_a_confidence(retrieved, query),
            "sources": sources,
            "regulation_ids": regulation_ids,
            "domain": domain,
        }
