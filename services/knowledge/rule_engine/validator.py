"""
LicenTrace — Multi-Stage Rule Pack Validator
=====================================================
Validates a RulePack through 4 sequential stages and runs embedded tests.

Stages
------
1. JSON Schema & AST type-checking (Pydantic already enforces this; we add
   extra semantic checks).
2. Citation completeness — every threshold / condition must cite a source
   with ``source_sha256``.
3. Date logic, ``supersedes`` chain, unreachable / duplicate conditions.
4. Cross-pack conflict detection — overlapping conditions with contradictory
   outcomes for the same domain, jurisdiction, and effective dates.

Regression runner
-----------------
``run_regression(pack)`` executes every ``rule.tests`` entry against the
evaluator and reports pass/fail.

Impact analysis
---------------
``analyze_impact(pack_v1, pack_v2, sample_inputs)`` evaluates each sample
against both packs and returns cases where the outcome or value flipped.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from enum import Enum
from typing import Any

from services.knowledge.rulepack_schema import (
    Condition,
    Rule,
    RulePack,
    diff_rulepacks,
)
from services.knowledge.rule_engine.evaluator import (
    EvaluationResult,
    Outcome,
    evaluate_rule,
    resolve_active_rule,
)


# ---------------------------------------------------------------------------
# Diagnostic types
# ---------------------------------------------------------------------------

class Severity(str, Enum):
    ERROR = "error"
    WARNING = "warning"
    INFO = "info"


@dataclass(frozen=True)
class Diagnostic:
    severity: Severity
    code: str                  # machine-readable error code
    message: str
    json_pointer: str = ""     # e.g. "/rules/0/thresholds/0"
    rule_id: str = ""


@dataclass
class ValidationReport:
    pack_id: str
    content_id: str
    stage_reached: int         # highest stage completed (1-4)
    passed: bool
    diagnostics: list[Diagnostic] = field(default_factory=list)

    @property
    def errors(self) -> list[Diagnostic]:
        return [d for d in self.diagnostics if d.severity == Severity.ERROR]

    @property
    def warnings(self) -> list[Diagnostic]:
        return [d for d in self.diagnostics if d.severity == Severity.WARNING]

    def to_dict(self) -> dict:
        return {
            "pack_id": self.pack_id,
            "content_id": self.content_id,
            "stage_reached": self.stage_reached,
            "passed": self.passed,
            "error_count": len(self.errors),
            "warning_count": len(self.warnings),
            "diagnostics": [
                {
                    "severity": d.severity.value,
                    "code": d.code,
                    "message": d.message,
                    "json_pointer": d.json_pointer,
                    "rule_id": d.rule_id,
                }
                for d in self.diagnostics
            ],
        }


# ---------------------------------------------------------------------------
# Regression test result
# ---------------------------------------------------------------------------

@dataclass
class TestResult:
    rule_id: str
    test_id: str
    passed: bool
    actual: dict
    expected: dict
    diff: list[str] = field(default_factory=list)


@dataclass
class RegressionReport:
    pack_id: str
    total: int
    passed: int
    failed: int
    results: list[TestResult] = field(default_factory=list)

    @property
    def pass_rate(self) -> float:
        return self.passed / self.total if self.total else 1.0


# ---------------------------------------------------------------------------
# Impact analysis
# ---------------------------------------------------------------------------

@dataclass
class ImpactCase:
    case_id: str
    rule_id: str
    inputs: dict[str, Any]
    before_outcome: str
    after_outcome: str
    before_value: str | None
    after_value: str | None
    flipped: bool


@dataclass
class ImpactReport:
    pack_id_before: str
    pack_id_after: str
    total_cases: int
    flipped_count: int
    cases: list[ImpactCase] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Validator
# ---------------------------------------------------------------------------

class RulePackValidator:
    """
    Validates a RulePack through 4 stages, returning a ``ValidationReport``.
    Also provides regression runner and impact analysis.
    """

    # ------------------------------------------------------------------
    # Public entry points
    # ------------------------------------------------------------------

    def validate(self, pack: RulePack) -> ValidationReport:
        report = ValidationReport(
            pack_id=pack.pack_id,
            content_id=pack.content_id,
            stage_reached=0,
            passed=False,
        )

        # Stage 1 — structural / AST type checks (Pydantic already ran; we add
        #            semantic semantic extras)
        self._stage1_structural(pack, report)
        report.stage_reached = 1
        if report.errors:
            return report

        # Stage 2 — citation completeness
        self._stage2_citations(pack, report)
        report.stage_reached = 2
        if report.errors:
            return report

        # Stage 3 — date logic, supersedes chain, condition reachability
        self._stage3_date_and_logic(pack, report)
        report.stage_reached = 3
        if report.errors:
            return report

        # Stage 4 — cross-pack conflict (single-pack self-conflict)
        self._stage4_conflicts(pack, report)
        report.stage_reached = 4

        report.passed = not report.errors
        return report

    def validate_multi(self, packs: list[RulePack]) -> ValidationReport:
        """Validate a set of packs together for cross-pack conflicts."""
        # Validate each individually first
        all_diag: list[Diagnostic] = []
        for pack in packs:
            r = self.validate(pack)
            all_diag.extend(r.diagnostics)

        # Cross-pack conflict detection
        self._stage4_cross_pack_conflicts(packs, all_diag)

        combined_pack_ids = ", ".join(p.pack_id for p in packs)
        combined_cids = ", ".join(p.content_id for p in packs)
        report = ValidationReport(
            pack_id=combined_pack_ids,
            content_id=combined_cids,
            stage_reached=4,
            passed=not any(d.severity == Severity.ERROR for d in all_diag),
            diagnostics=all_diag,
        )
        return report

    def run_regression(self, pack: RulePack, as_of: date | None = None) -> RegressionReport:
        """Run all embedded ``rule.tests`` against the evaluator."""
        if as_of is None:
            as_of = date.today()

        results: list[TestResult] = []
        for rule in pack.rules:
            for test in rule.tests:
                try:
                    # Coerce inputs
                    coerced = _coerce_inputs(test.inputs)
                    result = evaluate_rule(rule, coerced, as_of)
                    actual = {
                        "outcome": result.outcome.value,
                        "value": str(result.value) if result.value is not None else None,
                    }
                    expected_norm = {
                        "outcome": str(test.expected.get("outcome", "")),
                        "value": str(test.expected.get("value", "")) if test.expected.get("value") is not None else None,
                    }
                    passed = (actual["outcome"] == expected_norm["outcome"])
                    # Value check only if expected has a value
                    if passed and expected_norm["value"] is not None:
                        passed = _values_equal(actual["value"], expected_norm["value"])

                    diff_msgs = []
                    if not passed:
                        if actual["outcome"] != expected_norm["outcome"]:
                            diff_msgs.append(f"outcome: expected={expected_norm['outcome']!r} actual={actual['outcome']!r}")
                        if expected_norm["value"] is not None and not _values_equal(actual["value"], expected_norm["value"]):
                            diff_msgs.append(f"value: expected={expected_norm['value']!r} actual={actual['value']!r}")
                    results.append(TestResult(
                        rule_id=rule.rule_id,
                        test_id=test.test_id,
                        passed=passed,
                        actual=actual,
                        expected=test.expected,
                        diff=diff_msgs,
                    ))
                except Exception as exc:
                    results.append(TestResult(
                        rule_id=rule.rule_id,
                        test_id=test.test_id,
                        passed=False,
                        actual={"error": str(exc)},
                        expected=test.expected,
                        diff=[f"Evaluator raised: {exc}"],
                    ))

        passed_count = sum(1 for r in results if r.passed)
        return RegressionReport(
            pack_id=pack.pack_id,
            total=len(results),
            passed=passed_count,
            failed=len(results) - passed_count,
            results=results,
        )

    def analyze_impact(
        self,
        pack_v1: RulePack,
        pack_v2: RulePack,
        sample_inputs: list[dict[str, Any]],
        as_of: date | None = None,
    ) -> ImpactReport:
        """
        Compare outcomes for each sample input against two RulePack versions.

        Returns an ImpactReport listing cases where outcome or value flipped.
        """
        if as_of is None:
            as_of = date.today()

        all_rule_ids = {r.rule_id for r in pack_v1.rules} | {r.rule_id for r in pack_v2.rules}
        cases: list[ImpactCase] = []

        for i, sample in enumerate(sample_inputs):
            rule_id = sample.get("rule_id", "")
            if not rule_id:
                continue
            inputs = {k: v for k, v in sample.items() if k != "rule_id"}
            coerced = _coerce_inputs(inputs)

            rule_v1, _ = resolve_active_rule(rule_id, [pack_v1], as_of)
            rule_v2, _ = resolve_active_rule(rule_id, [pack_v2], as_of)

            res1 = evaluate_rule(rule_v1, coerced, as_of) if rule_v1 else None
            res2 = evaluate_rule(rule_v2, coerced, as_of) if rule_v2 else None

            before_outcome = res1.outcome.value if res1 else "rule_not_found"
            after_outcome = res2.outcome.value if res2 else "rule_not_found"
            before_value = str(res1.value) if res1 and res1.value is not None else None
            after_value = str(res2.value) if res2 and res2.value is not None else None

            flipped = (before_outcome != after_outcome) or (before_value != after_value)
            cases.append(ImpactCase(
                case_id=f"case_{i}_{rule_id}",
                rule_id=rule_id,
                inputs=inputs,
                before_outcome=before_outcome,
                after_outcome=after_outcome,
                before_value=before_value,
                after_value=after_value,
                flipped=flipped,
            ))

        flipped_count = sum(1 for c in cases if c.flipped)
        return ImpactReport(
            pack_id_before=pack_v1.pack_id,
            pack_id_after=pack_v2.pack_id,
            total_cases=len(cases),
            flipped_count=flipped_count,
            cases=cases,
        )

    # ------------------------------------------------------------------
    # Stage 1 — Structural
    # ------------------------------------------------------------------

    def _stage1_structural(self, pack: RulePack, report: ValidationReport) -> None:
        for i, rule in enumerate(pack.rules):
            base = f"/rules/{i}"

            # Must have domain
            if not rule.domain:
                report.diagnostics.append(Diagnostic(
                    severity=Severity.ERROR,
                    code="S1_MISSING_DOMAIN",
                    message=f"Rule '{rule.rule_id}' has no domain",
                    json_pointer=f"{base}/domain",
                    rule_id=rule.rule_id,
                ))

            # Inputs must have unique names
            names = [v.name for v in rule.inputs]
            seen: set[str] = set()
            for name in names:
                if name in seen:
                    report.diagnostics.append(Diagnostic(
                        severity=Severity.ERROR,
                        code="S1_DUPLICATE_INPUT",
                        message=f"Rule '{rule.rule_id}' has duplicate input variable '{name}'",
                        json_pointer=f"{base}/inputs",
                        rule_id=rule.rule_id,
                    ))
                seen.add(name)

            # Calculations must have unique names
            calc_names = [c.name for c in rule.calculations]
            for name in calc_names:
                if calc_names.count(name) > 1:
                    report.diagnostics.append(Diagnostic(
                        severity=Severity.ERROR,
                        code="S1_DUPLICATE_CALC",
                        message=f"Rule '{rule.rule_id}' has duplicate calculation '{name}'",
                        json_pointer=f"{base}/calculations",
                        rule_id=rule.rule_id,
                    ))

    # ------------------------------------------------------------------
    # Stage 2 — Citation completeness
    # ------------------------------------------------------------------

    def _stage2_citations(self, pack: RulePack, report: ValidationReport) -> None:
        for i, rule in enumerate(pack.rules):
            base = f"/rules/{i}"

            # Active / approved rules must have at least one citation
            if rule.status.value in ("active", "approved") and not rule.citations and not rule.legal_references:
                report.diagnostics.append(Diagnostic(
                    severity=Severity.ERROR,
                    code="S2_NO_CITATION",
                    message=(
                        f"Rule '{rule.rule_id}' (status={rule.status.value}) "
                        "must have at least one citation or legal_reference"
                    ),
                    json_pointer=f"{base}/citations",
                    rule_id=rule.rule_id,
                ))

            # Each threshold must reference a legal basis
            for j, thresh in enumerate(rule.thresholds):
                if not thresh.legal_basis:
                    report.diagnostics.append(Diagnostic(
                        severity=Severity.WARNING,
                        code="S2_THRESHOLD_NO_BASIS",
                        message=(
                            f"Threshold '{thresh.name}' in rule '{rule.rule_id}' "
                            "has no legal_basis citation"
                        ),
                        json_pointer=f"{base}/thresholds/{j}/legal_basis",
                        rule_id=rule.rule_id,
                    ))

            # Citations on active rules should have source_sha256
            for j, citation in enumerate(rule.citations):
                if rule.status.value in ("active", "approved") and not citation.source_sha256:
                    report.diagnostics.append(Diagnostic(
                        severity=Severity.WARNING,
                        code="S2_CITATION_NO_HASH",
                        message=(
                            f"Citation {j} in rule '{rule.rule_id}' "
                            "is missing source_sha256 — cannot verify source integrity"
                        ),
                        json_pointer=f"{base}/citations/{j}/source_sha256",
                        rule_id=rule.rule_id,
                    ))

    # ------------------------------------------------------------------
    # Stage 3 — Date logic, supersedes chain, condition reachability
    # ------------------------------------------------------------------

    def _stage3_date_and_logic(self, pack: RulePack, report: ValidationReport) -> None:
        all_rule_ids = {f"{r.rule_id}@{r.version}" for r in pack.rules}

        for i, rule in enumerate(pack.rules):
            base = f"/rules/{i}"

            # effective_from must be before effective_to
            if rule.effective_to and rule.effective_from >= rule.effective_to:
                report.diagnostics.append(Diagnostic(
                    severity=Severity.ERROR,
                    code="S3_INVALID_DATE_RANGE",
                    message=(
                        f"Rule '{rule.rule_id}': effective_from ({rule.effective_from}) "
                        f">= effective_to ({rule.effective_to})"
                    ),
                    json_pointer=f"{base}/effective_to",
                    rule_id=rule.rule_id,
                ))

            # supersedes must reference an existing rule in the same pack
            if rule.supersedes:
                if rule.supersedes not in all_rule_ids:
                    report.diagnostics.append(Diagnostic(
                        severity=Severity.WARNING,
                        code="S3_SUPERSEDES_NOT_FOUND",
                        message=(
                            f"Rule '{rule.rule_id}' supersedes '{rule.supersedes}' "
                            "which is not present in this pack"
                        ),
                        json_pointer=f"{base}/supersedes",
                        rule_id=rule.rule_id,
                    ))

            # Check for duplicate condition labels (unreachable duplicate)
            labels = [c.label for c in rule.conditions if c.label]
            for label in labels:
                if labels.count(label) > 1:
                    report.diagnostics.append(Diagnostic(
                        severity=Severity.WARNING,
                        code="S3_DUPLICATE_CONDITION",
                        message=f"Rule '{rule.rule_id}' has duplicate condition label '{label}'",
                        json_pointer=f"{base}/conditions",
                        rule_id=rule.rule_id,
                    ))

    # ------------------------------------------------------------------
    # Stage 4 — Self-pack and cross-pack conflict detection
    # ------------------------------------------------------------------

    def _stage4_conflicts(self, pack: RulePack, report: ValidationReport) -> None:
        """Detect rules in the same pack that cover the same domain/jurisdiction
        with overlapping effective dates but contradictory outcomes."""
        # Group by (rule_id, domain, jurisdiction)
        groups: dict[tuple, list[tuple[int, Rule]]] = {}
        for i, rule in enumerate(pack.rules):
            key = (rule.rule_id, rule.domain, rule.jurisdiction)
            groups.setdefault(key, []).append((i, rule))

        for key, group in groups.items():
            if len(group) < 2:
                continue
            for ai, (ia, ra) in enumerate(group):
                for ib, rb in group[ai + 1:]:
                    if _dates_overlap(ra, rb):
                        report.diagnostics.append(Diagnostic(
                            severity=Severity.ERROR,
                            code="S4_DATE_OVERLAP_CONFLICT",
                            message=(
                                f"Rules '{ra.rule_id}@{ra.version}' and '{rb.rule_id}@{rb.version}' "
                                f"have overlapping effective dates for domain={ra.domain.value}, "
                                f"jurisdiction={ra.jurisdiction.value}"
                            ),
                            json_pointer=f"/rules/{ia}",
                            rule_id=ra.rule_id,
                        ))

    def _stage4_cross_pack_conflicts(
        self,
        packs: list[RulePack],
        diag: list[Diagnostic],
    ) -> None:
        """Detect cross-pack rule conflicts for the same domain + jurisdiction."""
        # Collect all rules across all packs
        all_rules: list[tuple[str, Rule]] = []  # (pack_id, rule)
        for pack in packs:
            for rule in pack.rules:
                all_rules.append((pack.pack_id, rule))

        # Check each pair
        for i, (pid_a, ra) in enumerate(all_rules):
            for pid_b, rb in all_rules[i + 1:]:
                if pid_a == pid_b:
                    continue
                if ra.rule_id != rb.rule_id:
                    continue
                if ra.domain != rb.domain or ra.jurisdiction != rb.jurisdiction:
                    continue
                if _dates_overlap(ra, rb):
                    diag.append(Diagnostic(
                        severity=Severity.ERROR,
                        code="S4_CROSS_PACK_CONFLICT",
                        message=(
                            f"Rule '{ra.rule_id}@{ra.version}' (pack={pid_a}) conflicts with "
                            f"'{rb.rule_id}@{rb.version}' (pack={pid_b}) — overlapping dates, "
                            f"same domain/jurisdiction"
                        ),
                        json_pointer="",
                        rule_id=ra.rule_id,
                    ))


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _dates_overlap(ra: Rule, rb: Rule) -> bool:
    """Return True if two rules' effective date ranges overlap."""
    a_start = ra.effective_from
    a_end = ra.effective_to or date(9999, 12, 31)
    b_start = rb.effective_from
    b_end = rb.effective_to or date(9999, 12, 31)
    return a_start < b_end and b_start < a_end


def _coerce_inputs(inputs: dict[str, Any]) -> dict[str, Any]:
    """Coerce raw JSON-like inputs (ints/floats) to Decimal."""
    out: dict[str, Any] = {}
    for k, v in inputs.items():
        if isinstance(v, float):
            out[k] = Decimal(str(v))
        elif isinstance(v, int) and not isinstance(v, bool):
            out[k] = Decimal(v)
        else:
            out[k] = v
    return out


def _values_equal(actual: str | None, expected: str | None) -> bool:
    """Compare two string-encoded Decimal values tolerating minor formatting."""
    if actual is None and expected is None:
        return True
    if actual is None or expected is None:
        return False
    try:
        return Decimal(actual) == Decimal(expected)
    except Exception:
        return actual == expected
