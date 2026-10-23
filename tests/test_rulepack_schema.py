"""
tests/test_rulepack_schema.py
==============================
Unit tests for the LicenTrace Rule Pack schema.

Coverage targets
----------------
* Hash stability — same input always produces same SHA-256 content_id
* Ed25519 sign / verify round-trips
* Invalid schema rejection (bad rule_id, bad semver, bad supersedes, etc.)
* Semantic diffing — added / removed / changed rules, field-level changes
* Backwards-compatibility — existing ObligationNode + CrossDomainEdge imports
* GraphVersioner — update_node, sign_pack, verify_pack, diff_packs wrappers
* JSON AST — valid and invalid node structures
* Canonical JSON — Decimal normalisation, date normalisation, key ordering
"""

from __future__ import annotations

import hashlib
import json
from copy import deepcopy
from datetime import date, datetime
from decimal import Decimal

import pytest
from pydantic import ValidationError

# ---------------------------------------------------------------------------
# Import the schema module
# ---------------------------------------------------------------------------
import sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

from services.knowledge.rulepack_schema import (
    AndNode,
    BetweenNode,
    Calculation,
    ChangelogEntry,
    Citation,
    Condition,
    ConfidenceRecord,
    ConstNode,
    DateAddNode,
    Domain,
    Ed25519Signature,
    FieldChange,
    GtNode,
    InputVariable,
    InputType,
    Jurisdiction,
    LegalReference,
    LteNode,
    MulNode,
    Penalty,
    Provenance,
    ReviewRecord,
    RoundNode,
    RoundingMode,
    Rule,
    RulePack,
    RulePackDiff,
    RuleStatus,
    RuleTest,
    SectionAlias,
    SubNode,
    Threshold,
    VarNode,
    canonical_json,
    compute_content_id,
    compute_rule_hash,
    diff_rulepacks,
    generate_keys,
    sign_rulepack,
    verify_rulepack,
)

# ---------------------------------------------------------------------------
# Backwards-compat imports from the obligation_graph package
# ---------------------------------------------------------------------------
from services.knowledge.obligation_graph.node_schema import (
    CrossDomainEdge,
    ObligationNode,
    RulePack as RulePackFromNodeSchema,
    Rule as RuleFromNodeSchema,
    Domain as DomainFromNodeSchema,
)
from services.knowledge.obligation_graph.versioner import GraphVersioner


# ---------------------------------------------------------------------------
# Helpers / fixtures
# ---------------------------------------------------------------------------

def _make_var(name: str) -> VarNode:
    return VarNode(op="var", name=name)


def _make_const(value) -> ConstNode:
    return ConstNode(op="const", value=value)


def _minimal_rule(
    rule_id: str = "gst.late_fee.gstr3b",
    version: str = "1.0.0",
) -> Rule:
    """Return the smallest valid Rule instance."""
    return Rule(
        rule_id=rule_id,
        version=version,
        jurisdiction=Jurisdiction.IN,
        domain=Domain.GST,
        title="GST Late Fee — GSTR-3B",
        effective_from=date(2026, 4, 1),
        status=RuleStatus.ACTIVE,
    )


def _minimal_pack(
    pack_id: str = "gst-2026-q1",
    rules: list[Rule] | None = None,
) -> RulePack:
    """Return the smallest valid RulePack instance."""
    return RulePack(
        pack_id=pack_id,
        domain=Domain.GST,
        title="GST Rule Pack Q1 2026",
        effective_date=date(2026, 4, 1),
        rules=rules or [_minimal_rule()],
    )


# ===========================================================================
# 1. Model construction — happy paths
# ===========================================================================

class TestRuleConstruction:
    def test_minimal_rule_valid(self):
        rule = _minimal_rule()
        assert rule.rule_id == "gst.late_fee.gstr3b"
        assert rule.domain == Domain.GST
        assert rule.status == RuleStatus.ACTIVE

    def test_rule_with_inputs_and_thresholds(self):
        rule = Rule(
            rule_id="payroll_pf.employee_contribution",
            version="1.0.0",
            jurisdiction=Jurisdiction.IN,
            domain=Domain.PAYROLL_PF,
            title="PF Employee Contribution",
            effective_from=date(2014, 9, 1),
            inputs=[
                InputVariable(name="basic_wage", type=InputType.DECIMAL, unit="INR"),
                InputVariable(name="da", type=InputType.DECIMAL, unit="INR"),
            ],
            thresholds=[
                Threshold(
                    name="pf_wage_ceiling",
                    value=Decimal("15000"),
                    unit="INR",
                    legal_basis="Section 2(b), EPF Act 1952",
                )
            ],
        )
        assert rule.thresholds[0].value == Decimal("15000")
        assert rule.inputs[0].name == "basic_wage"

    def test_rule_with_section_alias(self):
        alias = SectionAlias(
            old_act="Income-tax Act 1961",
            old_section="194C",
            new_act="Income-tax Act 2025",
            new_section="194C",
            effective_date=date(2026, 4, 1),
        )
        ref = LegalReference(
            act="Income-tax Act 1961",
            section="194C",
            aliases=[alias],
        )
        rule = Rule(
            rule_id="income_tax_tds.194c",
            version="2.0.0",
            jurisdiction=Jurisdiction.IN,
            domain=Domain.INCOME_TAX_TDS,
            title="TDS on Contracts — Section 194C",
            effective_from=date(2026, 4, 1),
            legal_references=[ref],
        )
        assert rule.legal_references[0].aliases[0].new_act == "Income-tax Act 2025"

    def test_rule_with_ast_condition(self):
        cond = Condition(
            label="Applicable when wage <= ceiling",
            when=LteNode(
                op="lte",
                left=_make_var("basic_wage"),
                right=_make_const(15000),
            ),
            outcome={"rate": "12%", "basis": "pf_wage_ceiling"},
        )
        rule = Rule(
            rule_id="payroll_pf.rate",
            version="1.0.0",
            jurisdiction=Jurisdiction.IN,
            domain=Domain.PAYROLL_PF,
            title="PF Contribution Rate",
            effective_from=date(2014, 9, 1),
            conditions=[cond],
        )
        assert rule.conditions[0].when.op == "lte"

    def test_rule_with_calculation(self):
        calc = Calculation(
            name="net_contribution",
            expression=RoundNode(
                op="round",
                value=MulNode(
                    op="mul",
                    args=[_make_var("basic_wage"), _make_const(0.12)],
                ),
                decimals=0,
                mode=RoundingMode.HALF_UP,
            ),
            unit="INR",
        )
        rule = _minimal_rule()
        rule2 = rule.model_copy(update={"calculations": [calc]})
        assert rule2.calculations[0].name == "net_contribution"


class TestRulePackConstruction:
    def test_minimal_pack_valid(self):
        pack = _minimal_pack()
        assert pack.domain == Domain.GST
        assert len(pack.content_id) == 64  # SHA-256 hex

    def test_content_id_auto_computed(self):
        pack = _minimal_pack()
        assert pack.content_id != ""
        assert len(pack.content_id) == 64

    def test_pack_with_multiple_rules(self):
        rules = [
            _minimal_rule("gst.late_fee.gstr3b"),
            _minimal_rule("gst.late_fee.gstr1"),
        ]
        pack = _minimal_pack(rules=rules)
        assert len(pack.rules) == 2

    def test_pack_with_citations(self):
        citation = Citation(
            source_title="CGST (Amendment) Act 2023",
            issuing_authority="Ministry of Finance",
            notification_number="GST/2023/001",
            issue_date=date(2023, 10, 1),
            url="https://cbic-gst.gov.in/",
            quote_span="Late fee shall not exceed five thousand rupees",
        )
        pack = RulePack(
            pack_id="gst-2023",
            domain=Domain.GST,
            title="GST 2023 Pack",
            effective_date=date(2023, 10, 1),
            citations=[citation],
        )
        assert pack.citations[0].issuing_authority == "Ministry of Finance"


# ===========================================================================
# 2. Validation — rejection of invalid inputs
# ===========================================================================

class TestSchemaValidation:
    def test_invalid_rule_id_rejects(self):
        with pytest.raises(ValidationError) as exc_info:
            Rule(
                rule_id="INVALID ID with spaces!",
                version="1.0.0",
                jurisdiction=Jurisdiction.IN,
                domain=Domain.GST,
                title="Bad",
                effective_from=date(2026, 1, 1),
            )
        # Pydantic v2 includes the field name in the error location
        errors = exc_info.value.errors()
        assert any(e["loc"] == ("rule_id",) for e in errors)

    def test_invalid_semver_rejects(self):
        with pytest.raises(ValidationError) as exc_info:
            Rule(
                rule_id="gst.test",
                version="1.0",  # not semver
                jurisdiction=Jurisdiction.IN,
                domain=Domain.GST,
                title="Bad version",
                effective_from=date(2026, 1, 1),
            )
        errors = exc_info.value.errors()
        assert any(e["loc"] == ("version",) for e in errors)

    def test_supersedes_without_at_rejects(self):
        with pytest.raises(ValidationError) as exc_info:
            Rule(
                rule_id="gst.test",
                version="2.0.0",
                jurisdiction=Jurisdiction.IN,
                domain=Domain.GST,
                title="Superseder",
                effective_from=date(2026, 1, 1),
                supersedes="gst.test_1.0.0",  # missing @
            )
        errors = exc_info.value.errors()
        assert any(e["loc"] == ("supersedes",) for e in errors)

    def test_supersedes_with_at_valid(self):
        rule = Rule(
            rule_id="gst.late_fee.gstr3b",
            version="2.0.0",
            jurisdiction=Jurisdiction.IN,
            domain=Domain.GST,
            title="GST Late Fee v2",
            effective_from=date(2026, 4, 1),
            supersedes="gst.late_fee.gstr3b@1.0.0",
        )
        assert rule.supersedes == "gst.late_fee.gstr3b@1.0.0"

    def test_invalid_input_variable_name_rejects(self):
        with pytest.raises(ValidationError):
            InputVariable(name="1bad_name", type=InputType.INTEGER)

    def test_confidence_score_out_of_range_rejects(self):
        with pytest.raises(ValidationError):
            ConfidenceRecord(score=1.5)

    def test_missing_required_fields_rejects(self):
        with pytest.raises(ValidationError):
            # missing domain, title, effective_from
            Rule(rule_id="gst.test", version="1.0.0", jurisdiction=Jurisdiction.IN)

    def test_and_node_requires_two_args(self):
        with pytest.raises(ValidationError):
            AndNode(op="and", args=[_make_const(True)])  # only 1 arg

    def test_rounding_mode_enum_valid(self):
        r = RoundNode(
            op="round",
            value=_make_var("x"),
            decimals=2,
            mode=RoundingMode.HALF_UP,
        )
        assert r.mode == RoundingMode.HALF_UP


# ===========================================================================
# 3. Canonical JSON & hash stability
# ===========================================================================

class TestCanonicalHashStability:
    def test_same_pack_same_hash(self):
        pack_a = _minimal_pack()
        pack_b = _minimal_pack()
        assert pack_a.content_id == pack_b.content_id

    def test_different_packs_different_hash(self):
        pack_a = _minimal_pack("gst-2026-q1")
        pack_b = _minimal_pack("gst-2026-q2")  # different pack_id
        assert pack_a.content_id != pack_b.content_id

    def test_content_id_excludes_content_id_field(self):
        """content_id must not be included in its own hash input."""
        pack = _minimal_pack()
        # Manually compute hash without content_id
        raw = pack.model_dump(mode="python")
        raw.pop("content_id")
        raw.pop("signature", None)

        def norm(v):
            import json as _json
            from decimal import Decimal as D
            from datetime import date as _date, datetime as _dt
            from enum import Enum as _E
            if isinstance(v, D):
                return str(v.quantize(D("0.00000000")))
            if isinstance((_date, _dt).__class__, type) and isinstance(v, (_date, _dt)):
                return v.isoformat()
            if isinstance(v, _E):
                return v.value
            if isinstance(v, dict):
                return {str(k): norm(val) for k, val in sorted(v.items())}
            if isinstance(v, list):
                return [norm(i) for i in v]
            return v

        from services.knowledge.rulepack_schema import _normalise_value
        normalised = _normalise_value(raw)
        expected = hashlib.sha256(
            json.dumps(normalised, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
        ).hexdigest()
        assert pack.content_id == expected

    def test_canonical_json_sorted_keys(self):
        pack = _minimal_pack()
        data = canonical_json(pack)
        decoded = json.loads(data)
        keys = list(decoded.keys())
        assert keys == sorted(keys)

    def test_hash_stable_across_calls(self):
        pack = _minimal_pack()
        cid1 = compute_content_id(pack)
        cid2 = compute_content_id(pack)
        assert cid1 == cid2

    def test_rule_hash_stable(self):
        rule = _minimal_rule()
        h1 = compute_rule_hash(rule)
        h2 = compute_rule_hash(rule)
        assert h1 == h2
        assert len(h1) == 64

    def test_decimal_normalisation_stable(self):
        """Two Decimals that represent the same number must hash the same."""
        thresh_a = Threshold(name="t", value=Decimal("15000"), unit="INR")
        thresh_b = Threshold(name="t", value=Decimal("15000.00"), unit="INR")
        rule_a = Rule(
            rule_id="pf.test",
            version="1.0.0",
            jurisdiction=Jurisdiction.IN,
            domain=Domain.PAYROLL_PF,
            title="PF Test",
            effective_from=date(2026, 1, 1),
            thresholds=[thresh_a],
        )
        rule_b = Rule(
            rule_id="pf.test",
            version="1.0.0",
            jurisdiction=Jurisdiction.IN,
            domain=Domain.PAYROLL_PF,
            title="PF Test",
            effective_from=date(2026, 1, 1),
            thresholds=[thresh_b],
        )
        assert compute_rule_hash(rule_a) == compute_rule_hash(rule_b)


# ===========================================================================
# 4. Ed25519 sign / verify round-trips
# ===========================================================================

class TestEd25519SignVerify:
    def test_generate_keys_returns_32_bytes(self):
        priv, pub = generate_keys()
        assert len(priv) == 32
        assert len(pub) == 32

    def test_sign_and_verify_success(self):
        priv, _pub = generate_keys()
        pack = _minimal_pack()
        signed = sign_rulepack(pack, priv)
        assert signed.signature is not None
        assert verify_rulepack(signed) is True

    def test_verify_unsigned_raises(self):
        pack = _minimal_pack()
        with pytest.raises(ValueError, match="no signature"):
            verify_rulepack(pack)

    def test_tampered_pack_fails_verify(self):
        priv, _pub = generate_keys()
        pack = _minimal_pack()
        signed = sign_rulepack(pack, priv)
        # Tamper: change the title after signing
        tampered = signed.model_copy(update={"title": "TAMPERED"})
        assert verify_rulepack(tampered) is False

    def test_signed_pack_has_signature_block(self):
        """Signing adds a populated Ed25519Signature block."""
        priv, pub = generate_keys()
        pack = _minimal_pack()
        assert pack.signature is None
        signed = sign_rulepack(pack, priv)
        assert signed.signature is not None
        assert signed.signature.public_key_hex == pub.hex()
        assert len(signed.signature.signature_hex) == 128  # 64 bytes hex

    def test_different_keys_produce_different_signatures(self):
        priv_a, _ = generate_keys()
        priv_b, _ = generate_keys()
        pack = _minimal_pack()
        signed_a = sign_rulepack(pack, priv_a)
        signed_b = sign_rulepack(pack, priv_b)
        assert signed_a.signature.signature_hex != signed_b.signature.signature_hex

    def test_sign_preserves_pack_content(self):
        priv, _ = generate_keys()
        pack = _minimal_pack()
        signed = sign_rulepack(pack, priv)
        # Core fields are preserved
        assert signed.domain == pack.domain
        assert signed.title == pack.title
        assert signed.effective_date == pack.effective_date
        assert signed.rules == pack.rules

    def test_verify_with_wrong_key_fails(self):
        priv_a, _ = generate_keys()
        priv_b, pub_b = generate_keys()
        pack = _minimal_pack()
        signed_a = sign_rulepack(pack, priv_a)
        # Substitute wrong public key in signature
        bad_sig = Ed25519Signature(
            public_key_hex=pub_b.hex(),
            signature_hex=signed_a.signature.signature_hex,
            signed_at=signed_a.signature.signed_at,
        )
        tampered = signed_a.model_copy(update={"signature": bad_sig})
        assert verify_rulepack(tampered) is False

    def test_graphversioner_wrappers(self):
        v = GraphVersioner()
        priv, _ = v.generate_pack_keys()
        pack = _minimal_pack()
        signed = v.sign_pack(pack, priv)
        assert v.verify_pack(signed) is True

    def test_graphversioner_diff_packs_wrapper(self):
        v = GraphVersioner()
        pack_a = _minimal_pack()
        pack_b = _minimal_pack("gst-2026-q2")
        diff = v.diff_packs(pack_a, pack_b)
        assert isinstance(diff, RulePackDiff)


# ===========================================================================
# 5. Semantic diffing
# ===========================================================================

class TestSemanticDiff:
    def test_identical_packs_identical(self):
        pack = _minimal_pack()
        diff = diff_rulepacks(pack, pack)
        assert diff.identical is True
        assert diff.added_rules == []
        assert diff.removed_rules == []
        assert diff.changed_rules == []
        assert diff.field_changes == []

    def test_added_rule_detected(self):
        pack_a = _minimal_pack(rules=[_minimal_rule("gst.late_fee.gstr3b")])
        pack_b = _minimal_pack(
            rules=[
                _minimal_rule("gst.late_fee.gstr3b"),
                _minimal_rule("gst.late_fee.gstr1"),
            ]
        )
        diff = diff_rulepacks(pack_a, pack_b)
        assert "gst.late_fee.gstr1" in diff.added_rules
        assert diff.removed_rules == []

    def test_removed_rule_detected(self):
        pack_a = _minimal_pack(
            rules=[
                _minimal_rule("gst.late_fee.gstr3b"),
                _minimal_rule("gst.late_fee.gstr1"),
            ]
        )
        pack_b = _minimal_pack(rules=[_minimal_rule("gst.late_fee.gstr3b")])
        diff = diff_rulepacks(pack_a, pack_b)
        assert "gst.late_fee.gstr1" in diff.removed_rules
        assert diff.added_rules == []

    def test_changed_rule_detected(self):
        rule_v1 = _minimal_rule()
        rule_v2 = rule_v1.model_copy(update={"version": "1.0.1", "title": "Updated Title"})
        pack_a = _minimal_pack(rules=[rule_v1])
        pack_b = _minimal_pack(rules=[rule_v2])
        diff = diff_rulepacks(pack_a, pack_b)
        assert "gst.late_fee.gstr3b" in diff.changed_rules

    def test_field_change_has_path(self):
        rule_v1 = _minimal_rule()
        rule_v2 = rule_v1.model_copy(update={"title": "New Title"})
        pack_a = _minimal_pack(rules=[rule_v1])
        pack_b = _minimal_pack(rules=[rule_v2])
        diff = diff_rulepacks(pack_a, pack_b)
        paths = [fc.path for fc in diff.field_changes]
        assert any("title" in p for p in paths)

    def test_field_change_old_new_values(self):
        rule_v1 = _minimal_rule()
        rule_v2 = rule_v1.model_copy(update={"title": "New Title"})
        pack_a = _minimal_pack(rules=[rule_v1])
        pack_b = _minimal_pack(rules=[rule_v2])
        diff = diff_rulepacks(pack_a, pack_b)
        title_changes = [fc for fc in diff.field_changes if "title" in fc.path and "rules" in fc.path]
        assert len(title_changes) == 1
        assert title_changes[0].old_value == "GST Late Fee — GSTR-3B"
        assert title_changes[0].new_value == "New Title"

    def test_pack_level_field_change_detected(self):
        pack_a = _minimal_pack()
        pack_b = RulePack(
            pack_id="gst-2026-q1",
            domain=Domain.GST,
            title="Updated Pack Title",  # changed
            effective_date=date(2026, 4, 1),
            rules=[_minimal_rule()],
        )
        diff = diff_rulepacks(pack_a, pack_b)
        title_changes = [fc for fc in diff.field_changes if fc.path.endswith("/title")]
        assert any(fc.new_value == "Updated Pack Title" for fc in title_changes)

    def test_diff_not_identical_when_rules_differ(self):
        pack_a = _minimal_pack(rules=[_minimal_rule("gst.a")])
        pack_b = _minimal_pack(rules=[_minimal_rule("gst.b")])
        diff = diff_rulepacks(pack_a, pack_b)
        assert diff.identical is False

    def test_diff_result_model_is_frozen(self):
        pack = _minimal_pack()
        diff = diff_rulepacks(pack, pack)
        with pytest.raises(Exception):
            diff.identical = False  # type: ignore


# ===========================================================================
# 6. JSON AST — valid and invalid nodes
# ===========================================================================

class TestASTNodes:
    def test_var_node(self):
        n = VarNode(op="var", name="basic_wage")
        assert n.op == "var"

    def test_const_node_int(self):
        n = ConstNode(op="const", value=15000)
        assert n.value == 15000

    def test_const_node_none(self):
        n = ConstNode(op="const", value=None)
        assert n.value is None

    def test_between_node(self):
        n = BetweenNode(
            op="between",
            value=_make_var("salary"),
            low=_make_const(0),
            high=_make_const(21000),
        )
        assert n.op == "between"

    def test_date_add_node(self):
        n = DateAddNode(op="date_add", base=_make_var("period_end"), days=20)
        assert n.days == 20

    def test_and_requires_min_2_args(self):
        with pytest.raises(ValidationError):
            AndNode(op="and", args=[_make_const(True)])

    def test_nested_ast(self):
        """Test deeply nested AST (and(lte(var, const), gt(var, const)))."""
        ast = AndNode(
            op="and",
            args=[
                LteNode(op="lte", left=_make_var("wage"), right=_make_const(15000)),
                GtNode(op="gt", left=_make_var("wage"), right=_make_const(0)),
            ],
        )
        assert ast.args[0].op == "lte"
        assert ast.args[1].op == "gt"

    def test_mul_node(self):
        n = MulNode(op="mul", args=[_make_var("wage"), _make_const(0.12)])
        assert len(n.args) == 2

    def test_sub_node(self):
        n = SubNode(op="sub", left=_make_var("gross"), right=_make_var("deductions"))
        assert n.op == "sub"


# ===========================================================================
# 7. Backwards compatibility — obligation_graph imports
# ===========================================================================

class TestBackwardsCompatibility:
    def test_obligation_node_still_constructible(self):
        node = ObligationNode(
            node_id="gst-reg-001",
            domain="gst",
            title="GST Registration",
            description="Mandatory GST registration",
            regulation_id="REG-001",
            threshold_type="turnover",
            threshold_value=4000000,
            threshold_operator=">=",
            applies_to_business_types=["all"],
            applies_to_states=["all"],
            due_date_rule="30_days_from_threshold_breach",
            amount_formula="fixed",
            version=1,
            effective_date="2017-07-01",
            source_portal="gstn",
        )
        assert node.node_id == "gst-reg-001"

    def test_cross_domain_edge_still_constructible(self):
        edge = CrossDomainEdge(
            source_node_id="pf-001",
            target_node_id="esi-001",
            trigger_event="employee_count_change",
            edge_type="cascade",
            description="PF registration triggers ESI check",
        )
        assert edge.edge_type == "cascade"

    def test_rulepack_importable_from_node_schema(self):
        """RulePack must be importable from the old node_schema path."""
        pack = RulePackFromNodeSchema(
            pack_id="compat-test",
            domain=DomainFromNodeSchema.GST,
            title="Compat Test Pack",
            effective_date=date(2026, 1, 1),
        )
        assert pack.domain == Domain.GST

    def test_rule_importable_from_node_schema(self):
        rule = RuleFromNodeSchema(
            rule_id="gst.compat_test",
            version="1.0.0",
            jurisdiction=Jurisdiction.IN,
            domain=Domain.GST,
            title="Compat Test Rule",
            effective_from=date(2026, 1, 1),
        )
        assert rule.rule_id == "gst.compat_test"

    def test_graphversioner_update_node_unchanged(self):
        node = ObligationNode(
            node_id="pf-001",
            domain="payroll_pf",
            title="PF Wage Ceiling",
            description="PF wage ceiling rule",
            regulation_id="PF-CEIL-001",
            threshold_type="wage",
            threshold_value=15000,
            threshold_operator="<=",
            applies_to_business_types=["all"],
            applies_to_states=["all"],
            due_date_rule="15th_of_next_month",
            amount_formula="12_percent_of_basic",
            version=1,
            effective_date="2014-09-01",
            source_portal="epfo",
        )
        versioner = GraphVersioner()
        delta = versioner.update_node(node, "threshold_value", 21000, "PF-CEIL-002", "epfo")
        assert delta["old_value"] == 15000
        assert delta["new_value"] == 21000
        assert node.threshold_value == 21000
        assert node.version == 2

    def test_graphversioner_get_history(self):
        node = ObligationNode(
            node_id="pf-002",
            domain="payroll_pf",
            title="PF Test",
            description="",
            regulation_id="REG",
            threshold_type="wage",
            threshold_value=15000,
            threshold_operator="<=",
            applies_to_business_types=[],
            applies_to_states=[],
            due_date_rule="",
            amount_formula="",
            version=1,
            effective_date="2024-01-01",
            source_portal="epfo",
        )
        v = GraphVersioner()
        v.update_node(node, "threshold_value", 18000, "REG-V2", "epfo")
        v.update_node(node, "threshold_value", 21000, "REG-V3", "epfo")
        history = v.get_history("pf-002")
        assert len(history) == 2
        assert history[0]["snapshot"]["threshold_value"] == 15000
        assert history[1]["snapshot"]["threshold_value"] == 18000


# ===========================================================================
# 8. Schema export sanity check
# ===========================================================================

class TestSchemaExport:
    def test_rulepack_json_schema_has_required_keys(self):
        schema = RulePack.model_json_schema()
        assert "properties" in schema
        assert "pack_id" in schema["properties"]
        assert "domain" in schema["properties"]
        assert "rules" in schema["properties"]
        assert "content_id" in schema["properties"]

    def test_rule_json_schema_has_required_keys(self):
        schema = Rule.model_json_schema()
        assert "properties" in schema
        for key in ("rule_id", "version", "domain", "jurisdiction", "title", "effective_from"):
            assert key in schema["properties"], f"Missing: {key}"

    def test_export_script_runs(self, tmp_path):
        """Run the export script and check the output file is valid JSON."""
        import subprocess, sys, os
        import pathlib
        repo_root = pathlib.Path(__file__).resolve().parent.parent
        script = repo_root / "scripts" / "export_schema.py"
        env = os.environ.copy()
        env["PYTHONIOENCODING"] = "utf-8"
        result = subprocess.run(
            [sys.executable, str(script)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            env=env,
        )
        assert result.returncode == 0, result.stderr
        out_file = repo_root / "docs" / "schema" / "rulepack.schema.json"
        assert out_file.exists()
        with out_file.open(encoding="utf-8") as f:
            schema = json.load(f)
        assert schema.get("$schema") == "https://json-schema.org/draft/2020-12/schema"
        assert "properties" in schema
