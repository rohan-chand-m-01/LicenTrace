"""
test_drca.py — DRCA ML Rail B & Comparator tests
================================================
Tests the ML-backed DRCA Rail B (TF-IDF+LogReg query classifier and
HistGradientBoosting compliance classifier) and the DRCAComparator.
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
# Rail B — ML classify_query
# ---------------------------------------------------------------------------

class TestRailBClassifier:
    def test_due_date_query(self):
        rb = RailB()
        assert rb.classify_query("What is the GST filing due date?") == "due_date_query"

    def test_rate_query(self):
        rb = RailB()
        assert rb.classify_query("What is the TDS rate percentage on payment?") == "rate_query"

    def test_threshold_query(self):
        rb = RailB()
        assert rb.classify_query("Is GST registration threshold mandatory at 40 lakh turnover?") == "threshold_query"

    def test_procedure_query(self):
        rb = RailB()
        assert rb.classify_query("How do we file and reconcile GSTR returns?") == "procedure_query"


# ---------------------------------------------------------------------------
# Rail B — ML generate_response
# ---------------------------------------------------------------------------

class TestRailBMLModel:
    def test_compliant_profile_response(self):
        rb = RailB()
        profile = {
            "state": "MH",
            "business_type": "it_services",
            "annual_turnover": 1_500_000,
            "employee_count": 8,
            "basic_salary": 25_000,
            "gross_salary": 35_000,
            "gst_registered": False,
            "pf_registered": False,
            "esi_registered": False,
            "days_late": 0,
            "has_pan": True,
            "has_irn": True,
        }
        result = rb.generate_response("What is the GST filing due date?", profile, {"domain": "gst", "taxable_value": 50000, "gst_rate": 18, "claimed_tax": 9000})
        assert result["is_ml_model"] is True
        assert result["is_deterministic"] is False
        assert result["predicted_class"] == "compliant"
        assert 0.0 <= result["confidence"] <= 1.0
        assert sum(result["probabilities"].values()) == pytest.approx(1.0, abs=0.01)

    def test_non_compliant_tax_mismatch_or_late(self):
        rb = RailB()
        profile = {
            "state": "MH",
            "business_type": "manufacturing",
            "annual_turnover": 8_000_000,
            "employee_count": 40,
            "gst_registered": True,
            "days_late": 12,
        }
        portal_data = {"domain": "gst", "taxable_value": 100_000, "gst_rate": 18, "claimed_tax": 21_500}
        result = rb.generate_response("Check GST compliance and late fee", profile, portal_data)
        assert result["is_ml_model"] is True
        assert result["predicted_class"] == "non_compliant"
        assert result["confidence"] > 0.7

    def test_evaluate_with_pack_uses_ml(self):
        rb = RailB()
        result = rb.evaluate_with_pack(
            "payroll_pf.employee_contribution",
            {
                "basic_salary": Decimal("15000"),
                "gross_salary": Decimal("22000"),
                "employee_count": 30,
                "pf_registered": True,
                "days_late": 0,
            },
            as_of=date(2026, 4, 1),
        )
        assert "ml:hist_gradient_boosting->" in result.matched_condition
        assert result.applied_rule_version == "ml-1.0.0"


# ---------------------------------------------------------------------------
# Comparator — Dual Rail (LLM Rail A vs ML Rail B)
# ---------------------------------------------------------------------------

class TestComparatorDualML:
    def test_agreement_when_both_compliant_and_confident(self):
        comp = DRCAComparator()
        rail_a = {"response": "Business is compliant with GST filings.", "confidence": 0.9}
        rail_b = {
            "is_ml_model": True,
            "predicted_class": "compliant",
            "result": "compliant",
            "confidence": 0.92,
        }
        res = comp.compare_rails(rail_a, rail_b)
        assert res["rail_agreement"] is True
        assert res["hitl_required"] is False
        assert res["consensus"] is True

    def test_divergence_escalates_to_hitl(self):
        comp = DRCAComparator()
        rail_a = {"response": "Everything looks compliant.", "confidence": 0.85}
        rail_b = {
            "is_ml_model": True,
            "predicted_class": "non_compliant",
            "result": "non_compliant",
            "confidence": 0.94,
        }
        res = comp.compare_rails(rail_a, rail_b)
        assert res["rail_agreement"] is False
        assert res["hitl_required"] is True
        assert res["consensus"] is False


# ---------------------------------------------------------------------------
# Legacy RuleEngine module still works independently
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
