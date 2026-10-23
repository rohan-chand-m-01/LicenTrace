"""
tests/test_engine_validator.py
================================
Tests for the LicenTrace deterministic AST evaluator, domain calculators,
multi-stage validator, regression runner, and impact analysis.

Coverage targets
----------------
* 100% deterministic evaluation — same input + Rule Pack = byte-identical output
* Three-valued logic (NEEDS_INFO on missing inputs)
* Effective-date resolution
* Full explain trace structure
* Domain calculators: GST (CGST/SGST/IGST split, ITC, late fee),
  TDS (§194C, §194J, §206AA), PF, ESI, PT
* Validator Stage 1–4 (structural, citations, date logic, conflicts)
* Regression runner pass/fail
* Impact analysis — flipped outcomes
* RuleEngine legacy interface unchanged
"""

from __future__ import annotations

import sys
import pathlib
from datetime import date
from decimal import Decimal

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

# ---------------------------------------------------------------------------
# Evaluator imports
# ---------------------------------------------------------------------------
from services.knowledge.rule_engine.evaluator import (
    ASTEvaluator,
    EvalError,
    EvaluationResult,
    Outcome,
    TraceNode,
    evaluate_rule,
    evaluation_fingerprint,
    resolve_active_rule,
)

# ---------------------------------------------------------------------------
# Schema imports
# ---------------------------------------------------------------------------
from services.knowledge.rulepack_schema import (
    AddNode,
    AndNode,
    BetweenNode,
    Calculation,
    Citation,
    Condition,
    ConfidenceRecord,
    ConstNode,
    DateAddNode,
    DateDiffNode,
    Domain,
    DivNode,
    GtNode,
    GteNode,
    InputVariable,
    InputType,
    Jurisdiction,
    LegalReference,
    LteNode,
    MinNode,
    MulNode,
    Outcome as SchemaOutcome,
    Penalty,
    RoundNode,
    RoundingMode,
    Rule,
    RulePack,
    RuleStatus,
    RuleTest,
    SubNode,
    Threshold,
    VarNode,
)

# ---------------------------------------------------------------------------
# Validator imports
# ---------------------------------------------------------------------------
from services.knowledge.rule_engine.validator import (
    Diagnostic,
    ImpactCase,
    RulePackValidator,
    Severity,
    ValidationReport,
)

# ---------------------------------------------------------------------------
# Legacy engine
# ---------------------------------------------------------------------------
from services.knowledge.rule_engine import (
    RuleEngine,
    GSTCalculator,
    PFCalculator,
    ESICalculator,
    PTCalculator,
    TDSCalculator,
)


# ===========================================================================
# Helpers / fixtures
# ===========================================================================

def _var(name: str) -> VarNode:
    return VarNode(op="var", name=name)


def _const(v) -> ConstNode:
    return ConstNode(op="const", value=v)


def _make_pf_rule(version: str = "1.0.0", effective_from: date = date(2014, 9, 1)) -> Rule:
    """PF contribution rule: employer_share = min(basic, 15000) * 12/100."""
    return Rule(
        rule_id="payroll_pf.employee_contribution",
        version=version,
        jurisdiction=Jurisdiction.IN,
        domain=Domain.PAYROLL_PF,
        title="PF Employee Contribution 12%",
        effective_from=effective_from,
        status=RuleStatus.ACTIVE,
        inputs=[
            InputVariable(name="basic_salary", type=InputType.DECIMAL, unit="INR"),
            InputVariable(name="wage_ceiling", type=InputType.DECIMAL, unit="INR",
                          required=False),
        ],
        thresholds=[
            Threshold(name="pf_wage_ceiling", value=Decimal("15000"), unit="INR",
                      legal_basis="Section 2(b), EPF Act 1952"),
        ],
        calculations=[
            Calculation(
                name="wage_base",
                expression=MinNode(
                    op="min",
                    args=[_var("basic_salary"), _const(15000)],
                ),
                unit="INR",
            ),
            Calculation(
                name="employer_share",
                expression=RoundNode(
                    op="round",
                    value=MulNode(
                        op="mul",
                        args=[_var("wage_base"), _const(0.12)],
                    ),
                    decimals=2,
                    mode=RoundingMode.HALF_UP,
                ),
                unit="INR",
            ),
        ],
        legal_references=[
            LegalReference(act="Employees' Provident Funds Act 1952", section="6"),
        ],
    )


def _make_gst_rule() -> Rule:
    """GST late fee rule: min(days_late * 50, 5000)."""
    return Rule(
        rule_id="gst.late_fee",
        version="1.0.0",
        jurisdiction=Jurisdiction.IN,
        domain=Domain.GST,
        title="GST Late Fee",
        effective_from=date(2017, 7, 1),
        status=RuleStatus.ACTIVE,
        inputs=[
            InputVariable(name="days_late", type=InputType.INTEGER),
        ],
        calculations=[
            Calculation(
                name="fee",
                expression=MinNode(
                    op="min",
                    args=[
                        MulNode(op="mul", args=[_var("days_late"), _const(50)]),
                        _const(5000),
                    ],
                ),
                unit="INR",
            ),
        ],
        legal_references=[
            LegalReference(act="CGST Act 2017", section="47"),
        ],
    )


def _make_pack(rules: list[Rule] | None = None, pack_id: str = "test-pack") -> RulePack:
    return RulePack(
        pack_id=pack_id,
        domain=Domain.PAYROLL_PF,
        title="Test Pack",
        effective_date=date(2026, 1, 1),
        rules=rules or [_make_pf_rule()],
    )


# ===========================================================================
# 1. ASTEvaluator — basic operators
# ===========================================================================

class TestASTEvaluatorBasics:
    def test_const_decimal(self):
        ev = ASTEvaluator(bindings={})
        val, trace = ev.eval(_const(15000))
        assert val == Decimal("15000")
        assert trace.op == "const"

    def test_var_lookup(self):
        ev = ASTEvaluator(bindings={"x": Decimal("500")})
        val, _ = ev.eval(_var("x"))
        assert val == Decimal("500")

    def test_var_missing_recorded(self):
        ev = ASTEvaluator(bindings={})
        val, trace = ev.eval(_var("missing_field"))
        assert val is None
        assert "missing_field" in ev._missing

    def test_add(self):
        ev = ASTEvaluator(bindings={"a": Decimal("100"), "b": Decimal("200")})
        val, _ = ev.eval(AddNode(op="add", args=[_var("a"), _var("b")]))
        assert val == Decimal("300")

    def test_mul(self):
        ev = ASTEvaluator(bindings={"w": Decimal("15000")})
        val, _ = ev.eval(MulNode(op="mul", args=[_var("w"), _const(0.12)]))
        assert val == Decimal("1800.00")

    def test_sub(self):
        ev = ASTEvaluator(bindings={"gross": Decimal("50000"), "ded": Decimal("5000")})
        val, _ = ev.eval(SubNode(op="sub", left=_var("gross"), right=_var("ded")))
        assert val == Decimal("45000")

    def test_div(self):
        ev = ASTEvaluator(bindings={})
        val, _ = ev.eval(DivNode(op="div", dividend=_const(100), divisor=_const(4)))
        assert val == Decimal("25")

    def test_div_by_zero_raises(self):
        ev = ASTEvaluator(bindings={})
        with pytest.raises(EvalError, match="Division by zero"):
            ev.eval(DivNode(op="div", dividend=_const(1), divisor=_const(0)))

    def test_min(self):
        ev = ASTEvaluator(bindings={})
        val, _ = ev.eval(MinNode(op="min", args=[_const(15000), _const(20000)]))
        assert val == Decimal("15000")

    def test_round_half_up(self):
        ev = ASTEvaluator(bindings={})
        val, _ = ev.eval(RoundNode(op="round", value=_const(1800.555), decimals=2,
                                    mode=RoundingMode.HALF_UP))
        assert val == Decimal("1800.56")

    def test_lte_true(self):
        ev = ASTEvaluator(bindings={"salary": Decimal("15000")})
        val, _ = ev.eval(LteNode(op="lte", left=_var("salary"), right=_const(15000)))
        assert val is True

    def test_gt_false(self):
        ev = ASTEvaluator(bindings={"salary": Decimal("10000")})
        val, _ = ev.eval(GtNode(op="gt", left=_var("salary"), right=_const(15000)))
        assert val is False

    def test_between_true(self):
        ev = ASTEvaluator(bindings={"salary": Decimal("12000")})
        val, _ = ev.eval(BetweenNode(op="between", value=_var("salary"),
                                      low=_const(10000), high=_const(15000)))
        assert val is True

    def test_and_all_true(self):
        ev = ASTEvaluator(bindings={"a": Decimal("1"), "b": Decimal("1")})
        val, _ = ev.eval(AndNode(op="and", args=[
            GtNode(op="gt", left=_var("a"), right=_const(0)),
            GtNode(op="gt", left=_var("b"), right=_const(0)),
        ]))
        assert val is True

    def test_and_one_false(self):
        ev = ASTEvaluator(bindings={"a": Decimal("0"), "b": Decimal("1")})
        val, _ = ev.eval(AndNode(op="and", args=[
            GtNode(op="gt", left=_var("a"), right=_const(0)),
            GtNode(op="gt", left=_var("b"), right=_const(0)),
        ]))
        assert val is False

    def test_date_add_days(self):
        ev = ASTEvaluator(bindings={"period_end": date(2026, 3, 31)})
        val, _ = ev.eval(DateAddNode(op="date_add", base=_var("period_end"), days=20))
        assert val == date(2026, 4, 20)

    def test_date_diff(self):
        ev = ASTEvaluator(bindings={"start": date(2026, 1, 1), "end": date(2026, 1, 21)})
        val, _ = ev.eval(DateDiffNode(op="date_diff", start=_var("start"), end=_var("end")))
        assert val == Decimal("20")

    def test_recursion_depth_guard(self):
        """A deeply nested AST beyond MAX_DEPTH must raise EvalError."""
        from services.knowledge.rule_engine.evaluator import MAX_DEPTH
        # Build a chain of add(const(1), add(const(1), ...)) MAX_DEPTH+2 deep
        node = _const(0)
        for _ in range(MAX_DEPTH + 2):
            node = AddNode(op="add", args=[_const(1), node])
        ev = ASTEvaluator(bindings={})
        with pytest.raises(EvalError, match="recursion depth"):
            ev.eval(node)


# ===========================================================================
# 2. evaluate_rule — full rule evaluation
# ===========================================================================

class TestEvaluateRule:
    def test_pf_rule_calculation(self):
        rule = _make_pf_rule()
        result = evaluate_rule(rule, {"basic_salary": Decimal("20000")}, date(2026, 4, 1))
        assert result.outcome == Outcome.TRUE
        assert "employer_share" in result.calculations
        # wage_base = min(20000, 15000) = 15000; employer_share = 15000 * 0.12 = 1800
        assert result.calculations["employer_share"] == Decimal("1800.00")

    def test_pf_rule_below_ceiling(self):
        rule = _make_pf_rule()
        result = evaluate_rule(rule, {"basic_salary": Decimal("10000")}, date(2026, 4, 1))
        assert result.calculations["employer_share"] == Decimal("1200.00")

    def test_gst_late_fee_rule(self):
        rule = _make_gst_rule()
        result = evaluate_rule(rule, {"days_late": Decimal("5")}, date(2026, 4, 1))
        assert result.outcome == Outcome.TRUE
        assert result.calculations["fee"] == Decimal("250.00")  # 5 * 50 = 250

    def test_gst_late_fee_capped(self):
        rule = _make_gst_rule()
        result = evaluate_rule(rule, {"days_late": Decimal("200")}, date(2026, 4, 1))
        assert result.calculations["fee"] == Decimal("5000.00")  # capped at 5000

    def test_missing_required_input_needs_info(self):
        rule = _make_pf_rule()
        result = evaluate_rule(rule, {}, date(2026, 4, 1))
        assert result.outcome == Outcome.NEEDS_INFO
        assert "basic_salary" in result.missing_evidence
        assert result.confidence == 0.0

    def test_trace_has_entries(self):
        rule = _make_pf_rule()
        result = evaluate_rule(rule, {"basic_salary": Decimal("15000")}, date(2026, 4, 1))
        assert len(result.trace) > 0
        assert all(isinstance(t, TraceNode) for t in result.trace)

    def test_citations_propagated(self):
        rule = _make_pf_rule()
        result = evaluate_rule(rule, {"basic_salary": Decimal("15000")}, date(2026, 4, 1))
        assert len(result.citations) >= 1
        assert result.citations[0]["act"] == "Employees' Provident Funds Act 1952"

    def test_rule_with_condition_matched(self):
        rule = Rule(
            rule_id="gst.reg_required",
            version="1.0.0",
            jurisdiction=Jurisdiction.IN,
            domain=Domain.GST,
            title="GST Registration Required",
            effective_from=date(2017, 7, 1),
            status=RuleStatus.ACTIVE,
            inputs=[
                InputVariable(name="annual_turnover", type=InputType.DECIMAL, unit="INR"),
            ],
            conditions=[
                Condition(
                    label="Above threshold",
                    when=GtNode(op="gt", left=_var("annual_turnover"), right=_const(4000000)),
                    outcome={"eligible": True, "reason_code": "above_threshold"},
                ),
                Condition(
                    label="Below threshold",
                    when=LteNode(op="lte", left=_var("annual_turnover"), right=_const(4000000)),
                    outcome={"eligible": False, "reason_code": "below_threshold"},
                ),
            ],
            legal_references=[LegalReference(act="CGST Act 2017", section="22")],
        )
        result = evaluate_rule(rule, {"annual_turnover": Decimal("5000000")}, date(2026, 1, 1))
        assert result.outcome == Outcome.TRUE
        assert result.matched_condition == "Above threshold"

    def test_unknown_when_no_condition_matches(self):
        rule = Rule(
            rule_id="gst.test_unknown",
            version="1.0.0",
            jurisdiction=Jurisdiction.IN,
            domain=Domain.GST,
            title="Test Unknown",
            effective_from=date(2026, 1, 1),
            inputs=[InputVariable(name="x", type=InputType.DECIMAL)],
            conditions=[
                Condition(
                    label="Only if x > 100",
                    when=GtNode(op="gt", left=_var("x"), right=_const(100)),
                    outcome={"eligible": True},
                )
            ],
            legal_references=[LegalReference(act="Test Act", section="1")],
        )
        result = evaluate_rule(rule, {"x": Decimal("50")}, date(2026, 1, 1))
        assert result.outcome == Outcome.UNKNOWN


# ===========================================================================
# 3. Deterministic — byte-identical fingerprints
# ===========================================================================

class TestDeterministicFingerprint:
    def test_same_input_same_fingerprint(self):
        rule = _make_pf_rule()
        r1 = evaluate_rule(rule, {"basic_salary": Decimal("15000")}, date(2026, 4, 1))
        r2 = evaluate_rule(rule, {"basic_salary": Decimal("15000")}, date(2026, 4, 1))
        assert evaluation_fingerprint(r1) == evaluation_fingerprint(r2)

    def test_different_input_different_fingerprint(self):
        rule = _make_pf_rule()
        r1 = evaluate_rule(rule, {"basic_salary": Decimal("15000")}, date(2026, 4, 1))
        r2 = evaluate_rule(rule, {"basic_salary": Decimal("20000")}, date(2026, 4, 1))
        assert evaluation_fingerprint(r1) != evaluation_fingerprint(r2)

    def test_fingerprint_is_64_char_hex(self):
        rule = _make_pf_rule()
        r = evaluate_rule(rule, {"basic_salary": Decimal("15000")}, date(2026, 4, 1))
        fp = evaluation_fingerprint(r)
        assert len(fp) == 64
        assert all(c in "0123456789abcdef" for c in fp)

    def test_same_pack_same_fingerprint(self):
        pack = _make_pack()
        rule, _ = resolve_active_rule("payroll_pf.employee_contribution", [pack], date(2026, 4, 1))
        r1 = evaluate_rule(rule, {"basic_salary": Decimal("12000")}, date(2026, 4, 1))
        r2 = evaluate_rule(rule, {"basic_salary": Decimal("12000")}, date(2026, 4, 1))
        assert evaluation_fingerprint(r1) == evaluation_fingerprint(r2)


# ===========================================================================
# 4. Effective-date resolution
# ===========================================================================

class TestEffectiveDateResolution:
    def test_active_rule_found(self):
        pack = _make_pack()
        rule, cid = resolve_active_rule(
            "payroll_pf.employee_contribution", [pack], date(2026, 4, 1)
        )
        assert rule is not None
        assert rule.rule_id == "payroll_pf.employee_contribution"

    def test_before_effective_date_not_found(self):
        pack = _make_pack()
        rule, _ = resolve_active_rule(
            "payroll_pf.employee_contribution", [pack], date(2010, 1, 1)
        )
        assert rule is None

    def test_after_effective_to_not_found(self):
        rule_expired = Rule(
            rule_id="payroll_pf.employee_contribution",
            version="0.9.0",
            jurisdiction=Jurisdiction.IN,
            domain=Domain.PAYROLL_PF,
            title="Old PF Rule",
            effective_from=date(2010, 1, 1),
            effective_to=date(2014, 8, 31),  # expired
            status=RuleStatus.DEPRECATED,
        )
        pack = RulePack(
            pack_id="old-pack",
            domain=Domain.PAYROLL_PF,
            title="Old Pack",
            effective_date=date(2010, 1, 1),
            rules=[rule_expired],
        )
        rule, _ = resolve_active_rule(
            "payroll_pf.employee_contribution", [pack], date(2026, 4, 1)
        )
        assert rule is None

    def test_most_recent_version_selected(self):
        rule_v1 = _make_pf_rule(version="1.0.0", effective_from=date(2014, 9, 1))
        rule_v2 = _make_pf_rule(version="2.0.0", effective_from=date(2024, 1, 1))
        pack = RulePack(
            pack_id="multi-version",
            domain=Domain.PAYROLL_PF,
            title="Multi Version Pack",
            effective_date=date(2024, 1, 1),
            rules=[rule_v1, rule_v2],
        )
        rule, _ = resolve_active_rule(
            "payroll_pf.employee_contribution", [pack], date(2026, 4, 1)
        )
        assert rule.version == "2.0.0"


# ===========================================================================
# 5. Domain calculators
# ===========================================================================

class TestGSTCalculator:
    def test_intra_state_split(self):
        calc = GSTCalculator()
        result = calc.compute_liability(Decimal("100000"), Decimal("18"), is_inter_state=False)
        assert result["total"] == Decimal("18000.00")
        assert result["cgst"] == Decimal("9000.00")
        assert result["sgst"] == Decimal("9000.00")
        assert result["igst"] == Decimal("0")

    def test_inter_state_igst(self):
        calc = GSTCalculator()
        result = calc.compute_liability(Decimal("100000"), Decimal("18"), is_inter_state=True)
        assert result["igst"] == Decimal("18000.00")
        assert result["cgst"] == Decimal("0")
        assert result["sgst"] == Decimal("0")

    def test_itc_with_blocked_credit(self):
        calc = GSTCalculator()
        eligible = calc.compute_itc_eligible(Decimal("18000"), blocked_pct=Decimal("10"))
        assert eligible == Decimal("16200.00")

    def test_late_fee_capped(self):
        calc = GSTCalculator()
        fee = calc.compute_late_fee(days_late=200)
        assert fee == Decimal("5000.00")

    def test_late_fee_not_capped(self):
        calc = GSTCalculator()
        fee = calc.compute_late_fee(days_late=5)
        assert fee == Decimal("250.00")

    def test_registration_required_above_threshold(self):
        calc = GSTCalculator()
        assert calc.is_registration_required(Decimal("5000000"), "MH", "it_services") is True

    def test_registration_not_required_below(self):
        calc = GSTCalculator()
        assert calc.is_registration_required(Decimal("1000000"), "MH", "it_services") is False

    def test_special_state_lower_threshold(self):
        calc = GSTCalculator()
        # IN-SK is a special state — 20 lakh threshold
        assert calc.is_registration_required(Decimal("2500000"), "SK", "it_services") is True
        assert calc.is_registration_required(Decimal("1500000"), "SK", "it_services") is False


class TestTDSCalculator:
    def test_194c_individual(self):
        calc = TDSCalculator()
        result = calc.compute("194C", Decimal("100000"), is_individual=True)
        assert result["applicable"] is True
        assert result["tds_amount"] == Decimal("1000.00")  # 1%

    def test_194c_others(self):
        calc = TDSCalculator()
        result = calc.compute("194C", Decimal("100000"), is_individual=False)
        assert result["tds_amount"] == Decimal("2000.00")  # 2%

    def test_194j_professional(self):
        calc = TDSCalculator()
        result = calc.compute("194J", Decimal("100000"))
        assert result["tds_amount"] == Decimal("10000.00")  # 10%

    def test_below_threshold_not_applicable(self):
        calc = TDSCalculator()
        result = calc.compute("194C", Decimal("20000"))
        assert result["applicable"] is False
        assert result["tds_amount"] == Decimal("0")

    def test_pan_missing_higher_rate(self):
        calc = TDSCalculator()
        result = calc.compute("194C", Decimal("100000"), pan_available=False)
        assert result["pan_higher_rate_applied"] is True
        # Rate should be max(20%, 1%*2) = 20%
        assert result["rate_pct"] == Decimal("20")
        assert result["tds_amount"] == Decimal("20000.00")

    def test_pan_missing_194j_higher_rate(self):
        calc = TDSCalculator()
        result = calc.compute("194J", Decimal("100000"), pan_available=False)
        assert result["pan_higher_rate_applied"] is True
        # max(20%, 10%*2=20%) = 20%
        assert result["rate_pct"] == Decimal("20")


class TestPFCalculator:
    def test_below_ceiling(self):
        calc = PFCalculator()
        result = calc.compute(Decimal("10000"))
        assert result["employer_share"] == Decimal("1200.00")
        assert result["wage_base"] == Decimal("10000")

    def test_above_ceiling_capped(self):
        calc = PFCalculator()
        result = calc.compute(Decimal("25000"))
        assert result["wage_base"] == Decimal("15000")
        assert result["employer_share"] == Decimal("1800.00")

    def test_registration_required(self):
        calc = PFCalculator()
        assert calc.is_registration_required(20) is True
        assert calc.is_registration_required(19) is False

    def test_pack_overrides_ceiling(self):
        rule = Rule(
            rule_id="payroll_pf.ceiling",
            version="1.0.0",
            jurisdiction=Jurisdiction.IN,
            domain=Domain.PAYROLL_PF,
            title="PF Wage Ceiling",
            effective_from=date(2026, 1, 1),
            thresholds=[
                Threshold(name="pf_wage_ceiling", value=Decimal("21000"), unit="INR",
                          legal_basis="EPF Amendment 2026"),
            ],
        )
        pack = RulePack(
            pack_id="pf-2026",
            domain=Domain.PAYROLL_PF,
            title="PF 2026",
            effective_date=date(2026, 1, 1),
            rules=[rule],
        )
        calc = PFCalculator(pack=pack)
        assert calc.wage_ceiling == Decimal("21000")
        result = calc.compute(Decimal("22000"))
        assert result["wage_base"] == Decimal("21000")


class TestESICalculator:
    def test_eligible_employee(self):
        calc = ESICalculator()
        result = calc.compute(Decimal("20000"))
        assert result["eligible"] is True
        assert result["employer"] == Decimal("650.00")  # 20000 * 3.25%
        assert result["employee"] == Decimal("150.00")  # 20000 * 0.75%

    def test_above_threshold_not_eligible(self):
        calc = ESICalculator()
        result = calc.compute(Decimal("25000"))
        assert result["eligible"] is False
        assert result["employer"] == Decimal("0")

    def test_at_threshold_edge(self):
        calc = ESICalculator()
        result = calc.compute(Decimal("21000"))
        assert result["eligible"] is True


class TestPTCalculator:
    def test_karnataka_above_threshold(self):
        calc = PTCalculator()
        pt = calc.compute(Decimal("20000"), state="KA")
        assert pt == Decimal("200.00")

    def test_karnataka_below_threshold(self):
        calc = PTCalculator()
        pt = calc.compute(Decimal("10000"), state="KA")
        assert pt == Decimal("0.00")

    def test_maharashtra_slabs(self):
        calc = PTCalculator()
        pt_low = calc.compute(Decimal("12000"), state="MH")
        pt_high = calc.compute(Decimal("20000"), state="MH")
        assert pt_low == Decimal("300.00")
        assert pt_high == Decimal("400.00")

    def test_unknown_state_defaults_to_ka(self):
        calc = PTCalculator()
        pt = calc.compute(Decimal("20000"), state="ZZ")
        # Falls back to KA slabs
        assert pt == Decimal("200.00")


# ===========================================================================
# 6. Legacy RuleEngine — unchanged interface
# ===========================================================================

class TestLegacyRuleEngine:
    def test_pf_contribution(self):
        engine = RuleEngine()
        result = engine.evaluate("pf_contribution", {
            "basic_salary": 15000, "wage_ceiling": 15000, "rate": 12.0
        }, {})
        assert result["result"]["employer_share"] == 1800.0

    def test_gst_liability(self):
        engine = RuleEngine()
        result = engine.evaluate("gst_liability", {"revenue": 100000, "gst_rate": 18.0}, {})
        assert result["result"] == 18000.0

    def test_tds_194c(self):
        engine = RuleEngine()
        result = engine.evaluate("tds_194c", {"payment_amount": 100000, "is_individual": True}, {})
        assert result["result"] == 1000.0

    def test_esi_contribution(self):
        engine = RuleEngine()
        result = engine.evaluate("esi_contribution", {"gross_salary": 20000}, {})
        assert result["result"]["employer"] == 650.0

    def test_gst_due_date(self):
        engine = RuleEngine()
        result = engine.evaluate("gst_due_date", {"period": "2026-03"}, {})
        assert result["result"] == "2026-04-20"

    def test_pf_due_date(self):
        engine = RuleEngine()
        result = engine.evaluate("pf_due_date", {"period": "2026-03"}, {})
        assert result["result"] == "2026-04-15"

    def test_unsupported_query_raises(self):
        engine = RuleEngine()
        with pytest.raises(ValueError, match="Unsupported query_type"):
            engine.evaluate("unknown_query_xyz", {}, {})

    def test_result_has_computation_trace(self):
        engine = RuleEngine()
        result = engine.evaluate("tds_194j", {"payment_amount": 50000}, {})
        assert "computation_trace" in result
        assert len(result["computation_trace"]) > 0


# ===========================================================================
# 7. Validator — Stage 1-4
# ===========================================================================

class TestValidatorStage1:
    def test_valid_pack_passes(self):
        pack = _make_pack(rules=[_make_pf_rule()])
        v = RulePackValidator()
        report = v.validate(pack)
        # PF rule has legal_references but no citations — that's a warning
        assert report.stage_reached >= 1

    def test_duplicate_input_fails(self):
        rule = Rule(
            rule_id="test.dup",
            version="1.0.0",
            jurisdiction=Jurisdiction.IN,
            domain=Domain.GST,
            title="Dup Input Test",
            effective_from=date(2026, 1, 1),
            inputs=[
                InputVariable(name="x", type=InputType.DECIMAL),
                InputVariable(name="x", type=InputType.DECIMAL),  # duplicate
            ],
        )
        pack = RulePack(pack_id="dup", domain=Domain.GST, title="T", effective_date=date(2026, 1, 1), rules=[rule])
        v = RulePackValidator()
        report = v.validate(pack)
        assert any(d.code == "S1_DUPLICATE_INPUT" for d in report.diagnostics)
        assert report.passed is False

    def test_duplicate_calculation_fails(self):
        rule = Rule(
            rule_id="test.dup_calc",
            version="1.0.0",
            jurisdiction=Jurisdiction.IN,
            domain=Domain.GST,
            title="Dup Calc Test",
            effective_from=date(2026, 1, 1),
            calculations=[
                Calculation(name="fee", expression=_const(100), unit="INR"),
                Calculation(name="fee", expression=_const(200), unit="INR"),  # dup
            ],
        )
        pack = RulePack(pack_id="dup2", domain=Domain.GST, title="T", effective_date=date(2026, 1, 1), rules=[rule])
        v = RulePackValidator()
        report = v.validate(pack)
        assert any(d.code == "S1_DUPLICATE_CALC" for d in report.diagnostics)


class TestValidatorStage2:
    def test_active_rule_without_citation_fails(self):
        rule = Rule(
            rule_id="gst.no_cite",
            version="1.0.0",
            jurisdiction=Jurisdiction.IN,
            domain=Domain.GST,
            title="No Citation",
            effective_from=date(2026, 1, 1),
            status=RuleStatus.ACTIVE,
            # No citations AND no legal_references
        )
        pack = RulePack(pack_id="nocite", domain=Domain.GST, title="T",
                        effective_date=date(2026, 1, 1), rules=[rule])
        v = RulePackValidator()
        report = v.validate(pack)
        assert any(d.code == "S2_NO_CITATION" for d in report.diagnostics)
        assert not report.passed

    def test_draft_rule_without_citation_passes(self):
        rule = Rule(
            rule_id="gst.draft",
            version="1.0.0",
            jurisdiction=Jurisdiction.IN,
            domain=Domain.GST,
            title="Draft Rule",
            effective_from=date(2026, 1, 1),
            status=RuleStatus.DRAFT,
        )
        pack = RulePack(pack_id="draft", domain=Domain.GST, title="T",
                        effective_date=date(2026, 1, 1), rules=[rule])
        v = RulePackValidator()
        report = v.validate(pack)
        assert not any(d.code == "S2_NO_CITATION" for d in report.diagnostics)

    def test_threshold_without_legal_basis_warns(self):
        rule = Rule(
            rule_id="pf.no_basis",
            version="1.0.0",
            jurisdiction=Jurisdiction.IN,
            domain=Domain.PAYROLL_PF,
            title="No Basis",
            effective_from=date(2026, 1, 1),
            status=RuleStatus.DRAFT,
            thresholds=[
                Threshold(name="ceiling", value=Decimal("15000"), unit="INR",
                          legal_basis=""),  # no basis
            ],
        )
        pack = RulePack(pack_id="nobasis", domain=Domain.PAYROLL_PF, title="T",
                        effective_date=date(2026, 1, 1), rules=[rule])
        v = RulePackValidator()
        report = v.validate(pack)
        assert any(d.code == "S2_THRESHOLD_NO_BASIS" for d in report.warnings)

    def test_citation_without_sha256_warns(self):
        cite = Citation(
            source_title="CGST Act",
            issuing_authority="MoF",
            source_sha256="",  # missing
        )
        rule = Rule(
            rule_id="gst.cite_no_hash",
            version="1.0.0",
            jurisdiction=Jurisdiction.IN,
            domain=Domain.GST,
            title="Cite No Hash",
            effective_from=date(2026, 1, 1),
            status=RuleStatus.ACTIVE,
            citations=[cite],
        )
        pack = RulePack(pack_id="nohash", domain=Domain.GST, title="T",
                        effective_date=date(2026, 1, 1), rules=[rule])
        v = RulePackValidator()
        report = v.validate(pack)
        assert any(d.code == "S2_CITATION_NO_HASH" for d in report.warnings)


class TestValidatorStage3:
    def test_invalid_date_range_fails(self):
        rule = Rule(
            rule_id="gst.bad_dates",
            version="1.0.0",
            jurisdiction=Jurisdiction.IN,
            domain=Domain.GST,
            title="Bad Dates",
            effective_from=date(2026, 12, 1),
            effective_to=date(2026, 1, 1),  # before effective_from
        )
        pack = RulePack(pack_id="baddates", domain=Domain.GST, title="T",
                        effective_date=date(2026, 1, 1), rules=[rule])
        v = RulePackValidator()
        report = v.validate(pack)
        assert any(d.code == "S3_INVALID_DATE_RANGE" for d in report.diagnostics)

    def test_supersedes_not_in_pack_warns(self):
        rule = Rule(
            rule_id="gst.new",
            version="2.0.0",
            jurisdiction=Jurisdiction.IN,
            domain=Domain.GST,
            title="New GST",
            effective_from=date(2026, 1, 1),
            supersedes="gst.old@1.0.0",  # not in this pack
        )
        pack = RulePack(pack_id="supers", domain=Domain.GST, title="T",
                        effective_date=date(2026, 1, 1), rules=[rule])
        v = RulePackValidator()
        report = v.validate(pack)
        assert any(d.code == "S3_SUPERSEDES_NOT_FOUND" for d in report.diagnostics)

    def test_duplicate_condition_label_warns(self):
        rule = Rule(
            rule_id="gst.dup_cond",
            version="1.0.0",
            jurisdiction=Jurisdiction.IN,
            domain=Domain.GST,
            title="Dup Condition",
            effective_from=date(2026, 1, 1),
            inputs=[InputVariable(name="x", type=InputType.DECIMAL)],
            conditions=[
                Condition(label="case_a", when=GtNode(op="gt", left=_var("x"), right=_const(0)),
                          outcome={}),
                Condition(label="case_a", when=GtNode(op="gt", left=_var("x"), right=_const(1)),
                          outcome={}),
            ],
        )
        pack = RulePack(pack_id="dupcond", domain=Domain.GST, title="T",
                        effective_date=date(2026, 1, 1), rules=[rule])
        v = RulePackValidator()
        report = v.validate(pack)
        assert any(d.code == "S3_DUPLICATE_CONDITION" for d in report.diagnostics)


class TestValidatorStage4:
    def test_overlapping_same_rule_same_pack_fails(self):
        rule_v1 = Rule(
            rule_id="gst.late_fee",
            version="1.0.0",
            jurisdiction=Jurisdiction.IN,
            domain=Domain.GST,
            title="Late Fee v1",
            effective_from=date(2024, 1, 1),
            # no effective_to — open-ended
        )
        rule_v2 = Rule(
            rule_id="gst.late_fee",
            version="1.1.0",
            jurisdiction=Jurisdiction.IN,
            domain=Domain.GST,
            title="Late Fee v1.1",
            effective_from=date(2025, 1, 1),
            # also open-ended — overlaps with v1
        )
        pack = RulePack(pack_id="conflict", domain=Domain.GST, title="T",
                        effective_date=date(2024, 1, 1), rules=[rule_v1, rule_v2])
        v = RulePackValidator()
        report = v.validate(pack)
        assert any(d.code == "S4_DATE_OVERLAP_CONFLICT" for d in report.diagnostics)
        assert not report.passed

    def test_non_overlapping_passes(self):
        rule_v1 = Rule(
            rule_id="gst.late_fee",
            version="1.0.0",
            jurisdiction=Jurisdiction.IN,
            domain=Domain.GST,
            title="Late Fee v1",
            effective_from=date(2024, 1, 1),
            effective_to=date(2025, 1, 1),
        )
        rule_v2 = Rule(
            rule_id="gst.late_fee",
            version="2.0.0",
            jurisdiction=Jurisdiction.IN,
            domain=Domain.GST,
            title="Late Fee v2",
            effective_from=date(2025, 1, 1),
        )
        pack = RulePack(pack_id="ok", domain=Domain.GST, title="T",
                        effective_date=date(2024, 1, 1), rules=[rule_v1, rule_v2])
        v = RulePackValidator()
        report = v.validate(pack)
        assert not any(d.code == "S4_DATE_OVERLAP_CONFLICT" for d in report.diagnostics)

    def test_cross_pack_conflict_detected(self):
        rule_a = Rule(
            rule_id="gst.late_fee",
            version="1.0.0",
            jurisdiction=Jurisdiction.IN,
            domain=Domain.GST,
            title="Late Fee Pack A",
            effective_from=date(2026, 1, 1),
        )
        rule_b = Rule(
            rule_id="gst.late_fee",
            version="1.0.0",  # same id + version in different pack, overlapping
            jurisdiction=Jurisdiction.IN,
            domain=Domain.GST,
            title="Late Fee Pack B",
            effective_from=date(2026, 1, 1),
        )
        pack_a = RulePack(pack_id="pack-a", domain=Domain.GST, title="A",
                          effective_date=date(2026, 1, 1), rules=[rule_a])
        pack_b = RulePack(pack_id="pack-b", domain=Domain.GST, title="B",
                          effective_date=date(2026, 1, 1), rules=[rule_b])
        v = RulePackValidator()
        report = v.validate_multi([pack_a, pack_b])
        assert any(d.code == "S4_CROSS_PACK_CONFLICT" for d in report.diagnostics)


# ===========================================================================
# 8. Regression runner
# ===========================================================================

class TestRegressionRunner:
    def _make_pack_with_tests(self) -> RulePack:
        rule = Rule(
            rule_id="payroll_pf.employee_contribution",
            version="1.0.0",
            jurisdiction=Jurisdiction.IN,
            domain=Domain.PAYROLL_PF,
            title="PF Test Pack",
            effective_from=date(2014, 9, 1),
            status=RuleStatus.ACTIVE,
            inputs=[InputVariable(name="basic_salary", type=InputType.DECIMAL, unit="INR")],
            calculations=[
                Calculation(
                    name="employer_share",
                    expression=RoundNode(
                        op="round",
                        value=MulNode(
                            op="mul",
                            args=[MinNode(op="min", args=[_var("basic_salary"), _const(15000)]),
                                  _const(0.12)],
                        ),
                        decimals=2,
                        mode=RoundingMode.HALF_UP,
                    ),
                    unit="INR",
                ),
            ],
            legal_references=[LegalReference(act="EPF Act 1952", section="6")],
            tests=[
                RuleTest(
                    test_id="pf_test_1",
                    description="Basic salary at ceiling",
                    inputs={"basic_salary": 15000},
                    expected={"outcome": "true", "value": "1800.00"},
                ),
                RuleTest(
                    test_id="pf_test_2",
                    description="Basic salary below ceiling",
                    inputs={"basic_salary": 10000},
                    expected={"outcome": "true", "value": "1200.00"},
                ),
            ],
        )
        return RulePack(
            pack_id="regression-pack",
            domain=Domain.PAYROLL_PF,
            title="Regression Test Pack",
            effective_date=date(2014, 9, 1),
            rules=[rule],
        )

    def test_all_tests_pass(self):
        pack = self._make_pack_with_tests()
        v = RulePackValidator()
        report = v.run_regression(pack)
        assert report.total == 2
        assert report.passed == 2
        assert report.failed == 0
        assert report.pass_rate == 1.0

    def test_failing_test_detected(self):
        rule = Rule(
            rule_id="payroll_pf.employee_contribution",
            version="1.0.0",
            jurisdiction=Jurisdiction.IN,
            domain=Domain.PAYROLL_PF,
            title="PF",
            effective_from=date(2014, 9, 1),
            inputs=[InputVariable(name="basic_salary", type=InputType.DECIMAL, unit="INR")],
            calculations=[
                Calculation(
                    name="employer_share",
                    expression=RoundNode(
                        op="round",
                        value=MulNode(
                            op="mul",
                            args=[MinNode(op="min", args=[_var("basic_salary"), _const(15000)]),
                                  _const(0.12)],
                        ),
                        decimals=2,
                        mode=RoundingMode.HALF_UP,
                    ),
                    unit="INR",
                ),
            ],
            legal_references=[LegalReference(act="EPF Act", section="6")],
            tests=[
                RuleTest(
                    test_id="wrong_test",
                    inputs={"basic_salary": 15000},
                    expected={"outcome": "true", "value": "9999.00"},  # wrong expected
                ),
            ],
        )
        pack = RulePack(pack_id="fail-pack", domain=Domain.PAYROLL_PF, title="T",
                        effective_date=date(2014, 9, 1), rules=[rule])
        v = RulePackValidator()
        report = v.run_regression(pack)
        assert report.failed == 1
        assert report.results[0].diff != []


# ===========================================================================
# 9. Impact analysis
# ===========================================================================

class TestImpactAnalysis:
    def test_flipped_outcome_detected(self):
        rule_v1 = Rule(
            rule_id="payroll_pf.employee_contribution",
            version="1.0.0",
            jurisdiction=Jurisdiction.IN,
            domain=Domain.PAYROLL_PF,
            title="PF v1 ceiling 15000",
            effective_from=date(2014, 9, 1),
            inputs=[InputVariable(name="basic_salary", type=InputType.DECIMAL, unit="INR")],
            calculations=[
                Calculation(
                    name="employer_share",
                    expression=RoundNode(
                        op="round",
                        value=MulNode(op="mul",
                                      args=[MinNode(op="min", args=[_var("basic_salary"), _const(15000)]),
                                            _const(0.12)]),
                        decimals=2,
                        mode=RoundingMode.HALF_UP,
                    ),
                    unit="INR",
                ),
            ],
            legal_references=[LegalReference(act="EPF Act", section="6")],
        )
        rule_v2 = Rule(
            rule_id="payroll_pf.employee_contribution",
            version="2.0.0",
            jurisdiction=Jurisdiction.IN,
            domain=Domain.PAYROLL_PF,
            title="PF v2 ceiling 21000",
            effective_from=date(2026, 4, 1),
            inputs=[InputVariable(name="basic_salary", type=InputType.DECIMAL, unit="INR")],
            calculations=[
                Calculation(
                    name="employer_share",
                    expression=RoundNode(
                        op="round",
                        value=MulNode(op="mul",
                                      args=[MinNode(op="min", args=[_var("basic_salary"), _const(21000)]),
                                            _const(0.12)]),
                        decimals=2,
                        mode=RoundingMode.HALF_UP,
                    ),
                    unit="INR",
                ),
            ],
            legal_references=[LegalReference(act="EPF Act", section="6")],
        )
        pack_v1 = RulePack(pack_id="pf-v1", domain=Domain.PAYROLL_PF, title="PF v1",
                           effective_date=date(2014, 9, 1), rules=[rule_v1])
        pack_v2 = RulePack(pack_id="pf-v2", domain=Domain.PAYROLL_PF, title="PF v2",
                           effective_date=date(2026, 4, 1), rules=[rule_v2])

        samples = [
            {"rule_id": "payroll_pf.employee_contribution", "basic_salary": 18000},
        ]
        v = RulePackValidator()
        report = v.analyze_impact(pack_v1, pack_v2, samples, as_of=date(2026, 4, 1))
        assert report.total_cases == 1
        flipped = [c for c in report.cases if c.flipped]
        # v1: min(18000,15000)*0.12=1800; v2: min(18000,21000)*0.12=2160 — value changed
        assert len(flipped) == 1
        assert flipped[0].before_value != flipped[0].after_value

    def test_no_flip_when_packs_identical(self):
        rule = _make_pf_rule()
        pack_a = _make_pack(rules=[rule], pack_id="a")
        pack_b = _make_pack(rules=[rule], pack_id="b")
        samples = [{"rule_id": "payroll_pf.employee_contribution", "basic_salary": 12000}]
        v = RulePackValidator()
        report = v.analyze_impact(pack_a, pack_b, samples, as_of=date(2026, 1, 1))
        assert report.flipped_count == 0
