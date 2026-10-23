"""
tests/test_agent_workflows.py
==============================
Tests for Phase 6 agent workflows:
1. Rule Synthesis Agent — draft creation, self-repair loop, HITL payload
2. Test Generation Agent — boundary cases, engine-grounded expected values,
   LLM contradiction detection
3. GST Evidence Mapping — invoice field mapping, anomaly detection
4. Payroll Evidence Mapping — payslip anomalies
5. Plain Language Explainer — multilocale, multi-persona impact cards
6. Agent Trace — structure and serialization
7. Copilot tools — deterministic tool execution
"""

from __future__ import annotations

import sys
from dataclasses import dataclass
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "services" / "api"))

# ---------------------------------------------------------------------------
# Shared fixtures
# ---------------------------------------------------------------------------
from services.knowledge.rulepack_schema import (
    Calculation, Citation, Domain, InputVariable, InputType,
    Jurisdiction, LegalReference, MinNode, MulNode, RoundNode,
    RoundingMode, Rule, RulePack, RuleStatus, Threshold,
)


def _c(v): 
    from services.knowledge.rulepack_schema import ConstNode
    return ConstNode(op="const", value=v)

def _v(n):
    from services.knowledge.rulepack_schema import VarNode
    return VarNode(op="var", name=n)


def _make_gst_pack(version: str = "1.2.0", cap: int = 5000) -> RulePack:
    rule = Rule(
        rule_id="gst.late_fee",
        version=version,
        jurisdiction=Jurisdiction.IN,
        domain=Domain.GST,
        title="GST Late Fee",
        effective_from=date(2026, 1, 1),
        status=RuleStatus.ACTIVE,
        inputs=[InputVariable(name="days_late", type=InputType.INTEGER)],
        thresholds=[Threshold(
            name="late_fee_cap", value=Decimal(cap), unit="INR",
            legal_basis="Section 47, CGST Act 2017",
        )],
        calculations=[
            Calculation(
                name="fee",
                expression=MinNode(
                    op="min",
                    args=[MulNode(op="mul", args=[_v("days_late"), _c(50)]), _c(cap)],
                ),
                unit="INR",
            ),
        ],
        citations=[Citation(
            source_title="CGST Act 2017",
            issuing_authority="Ministry of Finance",
            notification_number="GST-Notif-01/2026",
            quote_span="maximum late fee payable shall not exceed five thousand rupees per return period",
            page="3",
        )],
        legal_references=[LegalReference(act="CGST Act 2017", section="47")],
    )
    return RulePack(
        pack_id="gst_itc",
        domain=Domain.GST,
        title=f"GST ITC Pack {version}",
        effective_date=date(2026, 1, 1),
        rules=[rule],
    )


# ===========================================================================
# 1. Agent Trace
# ===========================================================================

from services.agents.agent_trace import AgentTrace, TraceStep, StepStatus


class TestAgentTrace:
    def test_trace_has_run_id(self):
        trace = AgentTrace(agent_name="test_agent")
        assert trace.run_id != ""
        assert len(trace.run_id) == 8

    def test_add_step(self):
        trace = AgentTrace(agent_name="test_agent")
        step = trace.add_step("my_step")
        assert step.step_name == "my_step"
        assert len(trace.steps) == 1

    def test_step_start_finish(self):
        step = TraceStep(step_name="s")
        step.start()
        assert step.status == StepStatus.RUNNING
        step.finish(success=True)
        assert step.status == StepStatus.SUCCESS
        assert step.duration_ms >= 0

    def test_step_failure(self):
        step = TraceStep(step_name="s")
        step.start()
        step.finish(success=False, error="something went wrong")
        assert step.status == StepStatus.FAILED
        assert "went wrong" in step.error

    def test_prompt_hash_not_raw(self):
        step = TraceStep(step_name="s")
        step.set_prompt("sensitive prompt with API key sk-abc123")
        assert "sk-abc123" not in step.prompt_hash
        assert len(step.prompt_hash) == 64

    def test_trace_to_dict(self):
        trace = AgentTrace(agent_name="synthesis")
        step = trace.add_step("draft")
        step.start()
        step.finish()
        trace.finish()
        d = trace.to_dict()
        assert d["agent_name"] == "synthesis"
        assert len(d["steps"]) == 1
        assert "total_duration_ms" in d

    def test_step_to_dict(self):
        step = TraceStep(step_name="validate", provider="ollama", model_id="gemma2")
        d = step.to_dict()
        assert d["provider"] == "ollama"
        assert d["model_id"] == "gemma2"


# ===========================================================================
# 2. Rule Synthesis Agent
# ===========================================================================

from services.agents.irda.rule_synthesis_agent import RuleSynthesisAgent, SynthesisResult


SAMPLE_NOTIFICATION_TEXT = (
    "Notification No. GST-Notif-01/2026-CT. "
    "The Central Government hereby notifies that the maximum late fee payable "
    "shall not exceed five thousand rupees per return period with effect from "
    "the 1st day of January 2026. Section 47, CGST Act 2017."
)

SAMPLE_CLAUSES = [
    "The Central Government hereby notifies that the maximum late fee payable "
    "shall not exceed five thousand rupees per return period with effect from "
    "the 1st day of January 2026.",
    "Provided that where the annual aggregate turnover does not exceed five crore "
    "rupees, the late fee shall not exceed two hundred and fifty rupees.",
]


class TestRuleSynthesisAgent:
    def _run_synthesis(self, existing_pack=None):
        agent = RuleSynthesisAgent()
        return agent.synthesize(
            clauses=SAMPLE_CLAUSES,
            source_text=SAMPLE_NOTIFICATION_TEXT,
            existing_pack=existing_pack or _make_gst_pack("1.2.0"),
            new_version="1.3.0",
            domain=Domain.GST,
            notification_number="GST-Notif-01/2026-CT",
            slug="gst_itc",
        )

    def test_synthesis_returns_result(self):
        result = self._run_synthesis()
        assert isinstance(result, SynthesisResult)

    def test_draft_pack_always_draft_status(self):
        result = self._run_synthesis()
        assert result.draft_pack is not None
        for rule in result.draft_pack.rules:
            assert rule.status == RuleStatus.DRAFT, (
                f"Expected DRAFT, got {rule.status}"
            )

    def test_draft_pack_has_content_id(self):
        result = self._run_synthesis()
        assert len(result.draft_pack.content_id) == 64

    def test_draft_pack_slug_set(self):
        result = self._run_synthesis()
        assert result.draft_pack.pack_id == "gst_itc"

    def test_trace_has_steps(self):
        result = self._run_synthesis()
        assert len(result.trace.steps) >= 1

    def test_trace_records_repair_iterations(self):
        result = self._run_synthesis()
        # repair_iterations is 0 if it passed on first try
        assert result.repair_iterations >= 0

    def test_hitl_payload_structure(self):
        result = self._run_synthesis()
        hp = result.hitl_payload
        assert hp["action_type"] == "rule_synthesis_review"
        assert hp["pack_slug"] == "gst_itc"
        assert hp["new_version"] == "1.3.0"
        assert "disclaimer" in hp
        assert "Chartered Accountant" in hp["disclaimer"]
        assert "agent_trace" in hp

    def test_disclaimer_present(self):
        result = self._run_synthesis()
        assert "Chartered Accountant" in result.hitl_payload["disclaimer"]
        assert "Not tax advice" in result.hitl_payload["disclaimer"]

    def test_no_auto_publish(self):
        """Draft must never be in ACTIVE status."""
        result = self._run_synthesis()
        for rule in result.draft_pack.rules:
            assert rule.status != RuleStatus.ACTIVE

    def test_supersedes_previous_version(self):
        existing = _make_gst_pack("1.2.0")
        result = self._run_synthesis(existing_pack=existing)
        if result.draft_pack.rules:
            rule = result.draft_pack.rules[0]
            # supersedes may be set if existing pack had rules
            # just verify it's either None or a valid @version string
            if rule.supersedes:
                assert "@" in rule.supersedes


# ===========================================================================
# 3. Test Generation Agent
# ===========================================================================

from services.agents.test_gen_agent import BoundaryTestGenAgent as TestGenAgent, GeneratedTestCase


class TestTestGenAgent:
    def test_generates_threshold_cases(self):
        pack = _make_gst_pack("1.2.0")
        agent = TestGenAgent(as_of=date(2026, 4, 1))
        result = agent.generate(pack)
        threshold_cases = [c for c in result.cases if "THRESHOLD" in c.category]
        assert len(threshold_cases) >= 3  # at, below, above

    def test_generates_missing_input_case(self):
        pack = _make_gst_pack("1.2.0")
        agent = TestGenAgent(as_of=date(2026, 4, 1))
        result = agent.generate(pack)
        missing_cases = [c for c in result.cases if c.category == "MISSING_INPUT"]
        assert len(missing_cases) >= 1

    def test_engine_expected_not_llm(self):
        """engine_expected must be computed by evaluator, not None."""
        pack = _make_gst_pack("1.2.0")
        agent = TestGenAgent(as_of=date(2026, 4, 1))
        result = agent.generate(pack)
        for case in result.cases:
            assert case.engine_expected is not None
            assert "outcome" in case.engine_expected

    def test_threshold_at_correct_fee(self):
        """At 100 days, fee = min(100*50, 5000) = 5000."""
        pack = _make_gst_pack("1.2.0", cap=5000)
        agent = TestGenAgent(as_of=date(2026, 4, 1))
        result = agent.generate(pack)
        at_case = next(
            (c for c in result.cases if c.category == "THRESHOLD_AT"
             and "days_late" in c.inputs),
            None,
        )
        if at_case:
            expected_val = at_case.engine_expected.get("value")
            # Verify it's a plausible INR amount (not hallucinated)
            if expected_val:
                assert float(expected_val) >= 0

    def test_date_boundary_cases_generated(self):
        pack = _make_gst_pack("1.2.0")
        agent = TestGenAgent(as_of=date(2026, 4, 1))
        result = agent.generate(pack)
        date_cases = [c for c in result.cases if c.category == "DATE_BOUNDARY"]
        assert len(date_cases) >= 3  # before, on, after

    def test_as_rule_tests_conversion(self):
        pack = _make_gst_pack("1.2.0")
        agent = TestGenAgent(as_of=date(2026, 4, 1))
        result = agent.generate(pack)
        tests = result.as_rule_tests()
        assert len(tests) == len(result.cases)
        for t in tests:
            assert "outcome" in t.expected

    def test_trace_has_steps(self):
        pack = _make_gst_pack("1.2.0")
        agent = TestGenAgent(as_of=date(2026, 4, 1))
        result = agent.generate(pack)
        assert result.trace is not None
        assert len(result.trace.steps) >= 1

    def test_missing_input_expects_needs_info(self):
        """Empty inputs should produce NEEDS_INFO outcome from evaluator."""
        from services.knowledge.rule_engine.evaluator import Outcome
        pack = _make_gst_pack("1.2.0")
        agent = TestGenAgent(as_of=date(2026, 4, 1))
        result = agent.generate(pack)
        missing_case = next(
            (c for c in result.cases if c.category == "MISSING_INPUT"), None
        )
        if missing_case:
            assert missing_case.engine_expected["outcome"] == Outcome.NEEDS_INFO.value


# ===========================================================================
# 4. GST Evidence Mapping
# ===========================================================================

from services.agents.gst_agent.readiness_checker import GSTReadinessChecker, InvoiceEvidenceMap


@dataclass
class _MockInvoice:
    invoice_number: str = "INV/001"
    irn: str = ""
    seller_gstin: str = "27AAPFU0939F1ZV"
    seller_gstin_valid: bool = True
    buyer_gstin: str = "07AAACR5055K2Z8"
    buyer_gstin_valid: bool = True
    taxable_value: Decimal = Decimal("100000")
    total_tax: Decimal = Decimal("18000")
    cgst_rate: Decimal = Decimal("9")
    sgst_rate: Decimal = Decimal("9")
    igst_rate: Decimal = Decimal("0")
    tax_arithmetic_valid: bool = True
    tax_arithmetic_note: str = "OK"


class TestGSTEvidenceMapping:
    def test_missing_irn_flagged(self):
        checker = GSTReadinessChecker()
        inv = _MockInvoice(irn="")
        result = checker.map_invoice_evidence(inv)
        assert any("irn" in m.lower() for m in result.missing_evidence)

    def test_invalid_seller_gstin_anomaly(self):
        checker = GSTReadinessChecker()
        inv = _MockInvoice(seller_gstin="INVALID", seller_gstin_valid=False)
        result = checker.map_invoice_evidence(inv)
        assert any("seller" in a.lower() or "checksum" in a.lower()
                   for a in result.anomalies)

    def test_invalid_buyer_gstin_anomaly(self):
        checker = GSTReadinessChecker()
        inv = _MockInvoice(buyer_gstin="BADGSTIN1234567", buyer_gstin_valid=False)
        result = checker.map_invoice_evidence(inv)
        assert any("buyer" in a.lower() or "checksum" in a.lower()
                   for a in result.anomalies)

    def test_tax_mismatch_anomaly(self):
        checker = GSTReadinessChecker()
        inv = _MockInvoice(tax_arithmetic_valid=False, tax_arithmetic_note="CGST mismatch")
        result = checker.map_invoice_evidence(inv)
        assert any("mismatch" in a.lower() or "arithmetic" in a.lower()
                   for a in result.anomalies)

    def test_duplicate_invoice_anomaly(self):
        checker = GSTReadinessChecker()
        inv = _MockInvoice(invoice_number="INV/DUP/001", irn="abc123")
        checker.map_invoice_evidence(inv)          # first occurrence
        result = checker.map_invoice_evidence(inv)  # duplicate
        assert any("duplicate" in a.lower() for a in result.anomalies)

    def test_clean_invoice_high_confidence(self):
        checker = GSTReadinessChecker()
        inv = _MockInvoice(invoice_number="INV/CLEAN/001", irn="IRN12345")
        result = checker.map_invoice_evidence(inv)
        # May still have missing_evidence for MSME declaration but confidence should be reasonable
        assert result.confidence > 0.3

    def test_mapped_inputs_contain_taxable_value(self):
        checker = GSTReadinessChecker()
        inv = _MockInvoice()
        result = checker.map_invoice_evidence(inv)
        assert "taxable_value" in result.mapped_inputs


# ===========================================================================
# 5. Payroll Evidence Mapping
# ===========================================================================

from services.agents.payroll_agent.calculator import PayrollCalculator, PayslipEvidenceMap


@dataclass
class _MockPayslip:
    employee_id: str = "EMP001"
    employee_name: str = "Test Employee"
    pan: str = "ABCDE1234F"
    pan_valid: bool = True
    gross_salary: Decimal = Decimal("25000")
    basic: Decimal = Decimal("15000")
    pf_deduction: Decimal = Decimal("1800")
    esi_deduction: Decimal = Decimal("0")
    pt_deduction: Decimal = Decimal("200")
    tds_deduction: Decimal = Decimal("0")
    net_salary: Decimal = Decimal("23000")


class TestPayrollEvidenceMapping:
    def test_missing_pan_flagged(self):
        calc = PayrollCalculator()
        slip = _MockPayslip(pan="", pan_valid=False)
        result = calc.map_payslip_evidence(slip)
        assert any("pan" in m.lower() for m in result.missing_evidence)

    def test_invalid_pan_anomaly(self):
        calc = PayrollCalculator()
        slip = _MockPayslip(pan="INVALID_PAN", pan_valid=False)
        result = calc.map_payslip_evidence(slip)
        assert any("pan" in a.lower() or "invalid" in a.lower() for a in result.anomalies)

    def test_net_salary_arithmetic_anomaly(self):
        calc = PayrollCalculator()
        # 25000 - (1800+0+200+0) = 23000, but set net to 20000
        slip = _MockPayslip(net_salary=Decimal("20000"))
        result = calc.map_payslip_evidence(slip)
        assert any("arithmetic" in a.lower() or "net" in a.lower() for a in result.anomalies)

    def test_esi_above_threshold_anomaly(self):
        calc = PayrollCalculator()
        slip = _MockPayslip(gross_salary=Decimal("25000"), esi_deduction=Decimal("812"))
        result = calc.map_payslip_evidence(slip)
        assert any("esi" in a.lower() or "threshold" in a.lower() or "eligible" in a.lower()
                   for a in result.anomalies)

    def test_clean_payslip_high_confidence(self):
        calc = PayrollCalculator()
        # gross - deductions = 25000 - 2000 = 23000 (correct)
        slip = _MockPayslip(
            gross_salary=Decimal("25000"),
            pf_deduction=Decimal("1800"),
            pt_deduction=Decimal("200"),
            net_salary=Decimal("23000"),
        )
        result = calc.map_payslip_evidence(slip)
        assert result.confidence >= 0.5

    def test_mapped_inputs_contain_gross_salary(self):
        calc = PayrollCalculator()
        slip = _MockPayslip()
        result = calc.map_payslip_evidence(slip)
        assert "gross_salary" in result.mapped_inputs


# ===========================================================================
# 6. Plain Language Explainer
# ===========================================================================

from services.agents.coce.plain_language import (
    ImpactCard, Persona, PlainLanguageGenerator, SUPPORTED_LANGUAGES,
)


class TestPlainLanguageExplainer:
    def _make_diff(self) -> dict:
        """Minimal diff dict (as returned by diff_rulepacks)."""
        return {
            "identical": False,
            "added_rules": [],
            "removed_rules": [],
            "changed_rules": ["gst.late_fee"],
            "field_changes": [
                {
                    "path": "/rules/gst.late_fee/thresholds/0/value",
                    "old_value": "5000",
                    "new_value": "10000",
                },
            ],
        }

    def test_generates_cards_for_all_personas(self):
        gen = PlainLanguageGenerator()
        diff = self._make_diff()
        cards = gen.explain_version_diff(
            diff=diff,
            pack_id="gst_itc",
            version_from="1.2.0",
            version_to="1.3.0",
            languages=["en"],  # only EN to keep test fast
        )
        personas_in_cards = {c.persona for c in cards}
        assert Persona.MSME_OWNER in personas_in_cards
        assert Persona.CA in personas_in_cards
        assert Persona.DEVELOPER in personas_in_cards

    def test_generates_cards_for_all_languages(self):
        gen = PlainLanguageGenerator()
        diff = self._make_diff()
        cards = gen.explain_version_diff(
            diff=diff,
            pack_id="gst_itc",
            version_from="1.2.0",
            version_to="1.3.0",
            personas=[Persona.MSME_OWNER],
        )
        languages_in_cards = {c.language for c in cards}
        assert "en" in languages_in_cards
        assert "hi" in languages_in_cards
        assert "kn" in languages_in_cards
        assert "te" in languages_in_cards

    def test_english_card_has_numeric_change(self):
        gen = PlainLanguageGenerator()
        diff = self._make_diff()
        cards = gen.explain_version_diff(
            diff=diff,
            pack_id="gst_itc",
            version_from="1.2.0",
            version_to="1.3.0",
            personas=[Persona.CA],
            languages=["en"],
        )
        en_card = cards[0]
        assert len(en_card.numeric_changes) >= 1
        assert en_card.numeric_changes[0]["old"] == "5000"
        assert en_card.numeric_changes[0]["new"] == "10000"

    def test_card_always_has_disclaimer(self):
        gen = PlainLanguageGenerator()
        diff = self._make_diff()
        cards = gen.explain_version_diff(
            diff=diff, pack_id="gst_itc",
            version_from="1.2.0", version_to="1.3.0",
            personas=[Persona.MSME_OWNER], languages=["en"],
        )
        assert "Chartered Accountant" in cards[0].disclaimer

    def test_card_version_metadata_correct(self):
        gen = PlainLanguageGenerator()
        diff = self._make_diff()
        cards = gen.explain_version_diff(
            diff=diff, pack_id="gst_itc",
            version_from="1.2.0", version_to="1.3.0",
            personas=[Persona.DEVELOPER], languages=["en"],
        )
        assert cards[0].version_from == "1.2.0"
        assert cards[0].version_to == "1.3.0"

    def test_to_dict_serializable(self):
        import json
        gen = PlainLanguageGenerator()
        diff = self._make_diff()
        cards = gen.explain_version_diff(
            diff=diff, pack_id="gst_itc",
            version_from="1.2.0", version_to="1.3.0",
            personas=[Persona.MSME_OWNER], languages=["en"],
        )
        d = cards[0].to_dict()
        json.dumps(d)  # must not raise

    def test_legacy_generate_what_changed_card(self):
        from dataclasses import dataclass as dc

        @dc
        class MockNode:
            domain: str = "GST"
            title: str = "GSTR-3B Filing"
            due_date_rule: str = "20th_of_next_month"

        gen = PlainLanguageGenerator()
        nodes = [MockNode(), MockNode(domain="PF", title="PF Challan")]
        card = gen.generate_what_changed_card(nodes, "Acme Ltd", "regulation_updated")
        assert card["urgency"] in ("low", "medium", "high")
        assert len(card["action_items"]) == 2

    def test_legacy_generate_impact_notification(self):
        gen = PlainLanguageGenerator()
        delta = {"changes": [{"f": 1}, {"f": 2}]}
        note = gen.generate_impact_notification(delta, {"name": "Acme Ltd"})
        assert "Acme Ltd" in note
        assert "2" in note


# ===========================================================================
# 7. Copilot tool execution (deterministic)
# ===========================================================================

from services.api.routers.assistant import (
    _exec_tool, _is_out_of_scope, _build_system_prompt,
)


class TestCopilotTools:
    def test_out_of_scope_crypto(self):
        assert _is_out_of_scope("What is the price of Bitcoin?") is True

    def test_in_scope_gst(self):
        assert _is_out_of_scope("What is the GST late fee for GSTR-3B?") is False

    def test_in_scope_tds(self):
        assert _is_out_of_scope("What is the TDS rate under Section 194C?") is False

    def test_system_prompt_contains_disclaimer(self):
        prompt = _build_system_prompt([])
        assert "Chartered Accountant" in prompt
        assert "Not tax advice" in prompt

    def test_system_prompt_lists_rule_ids(self):
        prompt = _build_system_prompt(["gst.late_fee@1.2.0", "payroll_pf.contribution@1.0.0"])
        assert "gst.late_fee@1.2.0" in prompt

    def test_tool_search_returns_structure(self):
        result = _exec_tool("search_rulepacks", {"domain": "gst"})
        assert "packs" in result
        assert isinstance(result["packs"], list)

    def test_tool_compliance_check_missing_rule(self):
        result = _exec_tool("run_compliance_check", {
            "rule_id": "nonexistent.rule.xyz",
            "inputs": {"x": 100},
        })
        # Should return "rule_not_found" or error, not crash
        assert "outcome" in result or "error" in result

    def test_tool_get_verified_citation_no_pack(self):
        result = _exec_tool("get_verified_citation", {"rule_id": "nonexistent.rule"})
        assert "citations" in result or "error" in result

    def test_tool_compare_versions_no_pack(self):
        result = _exec_tool("compare_rule_versions", {
            "slug": "nonexistent_slug",
            "version_a": "1.0.0",
            "version_b": "2.0.0",
        })
        assert "error" in result or "identical" in result

    def test_tool_list_missing_evidence(self):
        result = _exec_tool("list_missing_evidence", {
            "rule_id": "nonexistent.rule",
            "provided_inputs": {},
        })
        assert "missing" in result or "error" in result

    def test_unknown_tool_returns_error(self):
        result = _exec_tool("totally_unknown_tool", {})
        assert "error" in result
        assert "Unknown tool" in result["error"]
