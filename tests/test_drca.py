"""
test_drca.py — DRCA smoke tests
=================================
Tests the DRCA Rail B deterministic path and the comparator
without requiring a live database connection or LLM.

The original async live test (``test_live_drca``) is preserved as a
``pytest.mark.skip`` so CI passes without infrastructure.
"""

from __future__ import annotations

import sys
from datetime import date
from decimal import Decimal

import pytest

sys.path.insert(0, ".")
sys.path.insert(0, "services/api")  # needed for config, database imports

from services.agents.drca.rail_b import RailB
from services.agents.drca.comparator import DRCAComparator
from services.knowledge.rule_engine import RuleEngine


# ---------------------------------------------------------------------------
# Rail B — classify_query
# ---------------------------------------------------------------------------

class TestRailBClassifier:
    def test_due_date_query(self):
        rb = RailB()
        assert rb.classify_query("What is the GST due date?") == "due_date_query"

    def test_rate_query(self):
        rb = RailB()
        assert rb.classify_query("What is the TDS rate?") == "rate_query"

    def test_threshold_query(self):
        rb = RailB()
        assert rb.classify_query("What is the GST threshold minimum?") == "threshold_query"

    def test_procedure_query(self):
        rb = RailB()
        assert rb.classify_query("How do I file GSTR-3B?") == "procedure_query"


# ---------------------------------------------------------------------------
# Rail B — generate_response (legacy)
# ---------------------------------------------------------------------------

class TestRailBLegacy:
    def test_due_date_response_is_deterministic(self):
        rb = RailB()
        result = rb.generate_response("due date for GST", {}, {})
        assert result["is_deterministic"] is True
        assert "result" in result

    def test_threshold_query_response(self):
        rb = RailB()
        profile = {"annual_turnover": 5000000, "state": "MH", "business_type": "it_services"}
        result = rb.generate_response("What is the GST threshold?", profile, {})
        assert result["is_deterministic"] is True

    def test_procedure_query_abstains(self):
        rb = RailB()
        result = rb.generate_response("How do I file returns?", {}, {})
        assert result["is_deterministic"] is False
        assert "abstain" in result["rule_used"]


# ---------------------------------------------------------------------------
# Rail B — deterministic AST path with RulePack
# ---------------------------------------------------------------------------

class TestRailBDeterministicAST:
    def _make_pf_pack(self):
        from services.knowledge.rulepack_schema import (
            Calculation, Domain, InputVariable, InputType, Jurisdiction,
            LegalReference, MinNode, MulNode, RoundNode, RoundingMode,
            Rule, RulePack, RuleStatus, Threshold,
        )

        def _const(v):
            from services.knowledge.rulepack_schema import ConstNode
            return ConstNode(op="const", value=v)

        def _var(n):
            from services.knowledge.rulepack_schema import VarNode
            return VarNode(op="var", name=n)

        rule = Rule(
            rule_id="payroll_pf.employee_contribution",
            version="1.0.0",
            jurisdiction=Jurisdiction.IN,
            domain=Domain.PAYROLL_PF,
            title="PF Contribution",
            effective_from=date(2014, 9, 1),
            status=RuleStatus.ACTIVE,
            inputs=[InputVariable(name="basic_salary", type=InputType.DECIMAL, unit="INR")],
            calculations=[
                Calculation(
                    name="employer_share",
                    expression=RoundNode(
                        op="round",
                        value=MulNode(op="mul", args=[
                            MinNode(op="min", args=[_var("basic_salary"), _const(15000)]),
                            _const(0.12),
                        ]),
                        decimals=2,
                        mode=RoundingMode.HALF_UP,
                    ),
                    unit="INR",
                ),
            ],
            legal_references=[LegalReference(act="EPF Act 1952", section="6")],
        )
        return RulePack(
            pack_id="pf-test",
            domain=Domain.PAYROLL_PF,
            title="PF Test Pack",
            effective_date=date(2014, 9, 1),
            rules=[rule],
        )

    def test_evaluate_with_pack(self):
        rb = RailB()
        pack = self._make_pf_pack()
        result = rb.evaluate_with_pack(
            "payroll_pf.employee_contribution",
            {"basic_salary": Decimal("15000")},
            packs=[pack],
            as_of=date(2026, 4, 1),
        )
        from services.knowledge.rule_engine.evaluator import Outcome
        assert result.outcome == Outcome.TRUE
        assert result.calculations["employer_share"] == Decimal("1800.00")

    def test_unknown_rule_returns_unknown(self):
        rb = RailB()
        pack = self._make_pf_pack()
        result = rb.evaluate_with_pack(
            "nonexistent.rule",
            {},
            packs=[pack],
            as_of=date(2026, 4, 1),
        )
        from services.knowledge.rule_engine.evaluator import Outcome
        assert result.outcome == Outcome.UNKNOWN


# ---------------------------------------------------------------------------
# Comparator — deterministic compare path
# ---------------------------------------------------------------------------

class TestComparatorDeterministic:
    def _make_pack(self):
        from services.knowledge.rulepack_schema import (
            Calculation, Domain, InputVariable, InputType, Jurisdiction,
            LegalReference, MinNode, MulNode, RoundNode, RoundingMode,
            Rule, RulePack, RuleStatus,
        )

        def _const(v):
            from services.knowledge.rulepack_schema import ConstNode
            return ConstNode(op="const", value=v)

        def _var(n):
            from services.knowledge.rulepack_schema import VarNode
            return VarNode(op="var", name=n)

        rule = Rule(
            rule_id="payroll_pf.employee_contribution",
            version="1.0.0",
            jurisdiction=Jurisdiction.IN,
            domain=Domain.PAYROLL_PF,
            title="PF",
            effective_from=date(2014, 9, 1),
            status=RuleStatus.ACTIVE,
            inputs=[InputVariable(name="basic_salary", type=InputType.DECIMAL, unit="INR")],
            calculations=[
                Calculation(
                    name="employer_share",
                    expression=RoundNode(
                        op="round",
                        value=MulNode(op="mul", args=[
                            MinNode(op="min", args=[_var("basic_salary"), _const(15000)]),
                            _const(0.12),
                        ]),
                        decimals=2,
                        mode=RoundingMode.HALF_UP,
                    ),
                    unit="INR",
                ),
            ],
            legal_references=[LegalReference(act="EPF Act", section="6")],
        )
        return RulePack(pack_id="cmp-pack", domain=Domain.PAYROLL_PF, title="T",
                        effective_date=date(2014, 9, 1), rules=[rule])

    def test_identical_results_not_diverged(self):
        pack = self._make_pack()
        comp = DRCAComparator()
        result = comp.compare_deterministic(
            "payroll_pf.employee_contribution",
            {"basic_salary": Decimal("15000")},
            packs=[pack],
            as_of=date(2026, 4, 1),
        )
        assert result["diverged"] is False
        assert result["identical"] is True
        assert result["compare_mode"] == "deterministic"

    def test_result_has_fingerprints(self):
        pack = self._make_pack()
        comp = DRCAComparator()
        result = comp.compare_deterministic(
            "payroll_pf.employee_contribution",
            {"basic_salary": Decimal("15000")},
            packs=[pack],
            as_of=date(2026, 4, 1),
        )
        assert len(result["fingerprint_a"]) == 64
        assert len(result["fingerprint_b"]) == 64
        assert result["fingerprint_a"] == result["fingerprint_b"]


# ---------------------------------------------------------------------------
# Legacy engine still works
# ---------------------------------------------------------------------------

class TestLegacyEngineInDRCA:
    def test_rule_engine_pf_unchanged(self):
        engine = RuleEngine()
        result = engine.evaluate("pf_contribution", {
            "basic_salary": 15000, "wage_ceiling": 15000, "rate": 12.0
        }, {})
        assert result["result"]["employer_share"] == 1800.0
        assert "computation_trace" in result

    def test_rule_engine_gst_registration(self):
        engine = RuleEngine()
        result = engine.evaluate("gst_registration_required", {
            "annual_turnover": 5000000, "state": "MH", "business_type": "it_services"
        }, {})
        assert result["result"] is True


# ---------------------------------------------------------------------------
# Original live test preserved as skip
# ---------------------------------------------------------------------------

@pytest.mark.skip(reason="Requires live PostgreSQL + Clerk session; run manually")
def test_live_drca():
    import asyncio
    sys.path.insert(0, "/app/services/api")
    from database import AsyncSessionLocal  # type: ignore[import]

    async def _run():
        async with AsyncSessionLocal() as db:
            c = DRCAComparator()
            res = await c.run_full_drca(
                "What is GST?",
                {"id": "11111111-1111-1111-1111-111111111001"},
                {},
                db,
            )
            print(res)

    asyncio.run(_run())
