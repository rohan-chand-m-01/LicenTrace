"""
LicenTrace — Engine-Grounded Test Generation Agent
===========================================================
Generates boundary test cases for a draft Rule Pack.

CRITICAL: All ``expected`` outcomes are computed by the Phase 2
Deterministic Evaluator — NEVER by the LLM.  If the LLM's predicted
outcome disagrees with the engine's computed outcome, the case is flagged
for HITL review as a potential rule logic contradiction.

Test case categories
--------------------
* THRESHOLD_AT       — input exactly at a threshold value
* THRESHOLD_BELOW    — input just below a threshold
* THRESHOLD_ABOVE    — input just above a threshold
* DATE_BOUNDARY      — on, before, and after an effective date
* MISSING_INPUT      — required input absent (expects NEEDS_INFO)
* BLOCKED_CREDIT     — GST blocked-credit scenarios
* PAN_MISSING        — TDS higher-rate scenarios
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from typing import Any

from services.agents.agent_trace import AgentTrace
from services.knowledge.rule_engine.evaluator import Outcome, evaluate_rule
from services.knowledge.rulepack_schema import Rule, RulePack, RuleTest

logger = logging.getLogger("test_gen_agent")


@dataclass
class GeneratedTestCase:
    test_id: str
    rule_id: str
    category: str
    description: str
    inputs: dict[str, Any]
    engine_expected: dict        # computed by Phase 2 evaluator — ground truth
    llm_predicted: dict | None   # LLM's prediction (may disagree)
    contradiction: bool = False  # True if LLM disagrees with engine
    as_of: date | None = None

    def to_rule_test(self) -> RuleTest:
        return RuleTest(
            test_id=self.test_id,
            description=self.description,
            inputs={k: float(v) if isinstance(v, Decimal) else v
                    for k, v in self.inputs.items()},
            expected=self.engine_expected,
            tags=[self.category],
        )


@dataclass
class TestGenResult:
    pack_id: str
    rule_id: str
    cases: list[GeneratedTestCase] = field(default_factory=list)
    contradictions: list[GeneratedTestCase] = field(default_factory=list)
    trace: AgentTrace | None = None

    @property
    def contradiction_count(self) -> int:
        return len(self.contradictions)

    def as_rule_tests(self) -> list[RuleTest]:
        return [c.to_rule_test() for c in self.cases]


class BoundaryTestGenAgent:
    """
    Generates boundary test cases for a Rule Pack, computing expected
    outcomes deterministically via the Phase 2 engine.

    Usage::

        agent = TestGenAgent()
        result = agent.generate(pack)
        # Attach result.as_rule_tests() to the rule before publishing
    """

    def __init__(self, as_of: date | None = None) -> None:
        self._as_of = as_of or date.today()

    def generate(self, pack: RulePack) -> TestGenResult:
        trace = AgentTrace(agent_name="test_gen_agent")
        all_cases: list[GeneratedTestCase] = []
        contradictions: list[GeneratedTestCase] = []

        for rule in pack.rules:
            step = trace.add_step(f"generate_tests_{rule.rule_id}")
            step.start()

            cases = self._generate_for_rule(rule)
            all_cases.extend(cases)

            # Identify contradictions
            rule_contras = [c for c in cases if c.contradiction]
            contradictions.extend(rule_contras)

            step.outputs_summary = (
                f"{len(cases)} cases, {len(rule_contras)} contradictions"
            )
            step.finish(success=True)

        trace.finish()

        return TestGenResult(
            pack_id=pack.pack_id,
            rule_id=pack.rules[0].rule_id if pack.rules else "",
            cases=all_cases,
            contradictions=contradictions,
            trace=trace,
        )

    def _generate_for_rule(self, rule: Rule) -> list[GeneratedTestCase]:
        cases: list[GeneratedTestCase] = []
        tid = 0

        def _tc_id() -> str:
            nonlocal tid
            tid += 1
            return f"{rule.rule_id}_tc{tid:03d}"

        # --- Threshold boundary cases ---
        for thresh in rule.thresholds:
            val = thresh.value
            # At threshold
            cases.append(self._make_case(
                rule, _tc_id(), "THRESHOLD_AT",
                f"At threshold {thresh.name}={val}",
                self._first_numeric_input(rule, val),
            ))
            # Just below
            below = val - Decimal("1")
            cases.append(self._make_case(
                rule, _tc_id(), "THRESHOLD_BELOW",
                f"Just below {thresh.name} ({val - 1})",
                self._first_numeric_input(rule, below),
            ))
            # Just above
            above = val + Decimal("1")
            cases.append(self._make_case(
                rule, _tc_id(), "THRESHOLD_ABOVE",
                f"Just above {thresh.name} ({val + 1})",
                self._first_numeric_input(rule, above),
            ))

        # --- Date boundary cases ---
        eff = rule.effective_from
        for delta_days, label in [
            (-1, "day_before_effective"),
            (0, "on_effective_date"),
            (1, "day_after_effective"),
        ]:
            eval_date = eff + timedelta(days=delta_days)
            if rule.inputs:
                first_inp = rule.inputs[0]
                inputs = {first_inp.name: Decimal("10000")}
                expected = self._engine_evaluate(rule, inputs, eval_date)
                cases.append(GeneratedTestCase(
                    test_id=_tc_id(),
                    rule_id=rule.rule_id,
                    category="DATE_BOUNDARY",
                    description=f"Rule {label}: {eval_date.isoformat()}",
                    inputs=inputs,
                    engine_expected=expected,
                    llm_predicted=None,
                    as_of=eval_date,
                ))

        # --- Missing required input ---
        if rule.inputs:
            empty_inputs: dict = {}
            expected_missing = self._engine_evaluate(rule, empty_inputs, self._as_of)
            cases.append(GeneratedTestCase(
                test_id=_tc_id(),
                rule_id=rule.rule_id,
                category="MISSING_INPUT",
                description="No inputs provided — should return NEEDS_INFO",
                inputs=empty_inputs,
                engine_expected=expected_missing,
                llm_predicted=None,
            ))

        # --- PAN missing — TDS higher rate ---
        if "tds" in rule.rule_id.lower() or "194" in rule.rule_id:
            pan_inputs = {
                "payment_amount": Decimal("100000"),
                "pan_available": False,
            }
            expected_pan = self._engine_evaluate(rule, pan_inputs, self._as_of)
            cases.append(GeneratedTestCase(
                test_id=_tc_id(),
                rule_id=rule.rule_id,
                category="PAN_MISSING",
                description="PAN missing — Section 206AA higher rate should apply",
                inputs=pan_inputs,
                engine_expected=expected_pan,
                llm_predicted=None,
            ))

        # --- LLM contradiction check (ask LLM to predict, compare to engine) ---
        self._check_llm_predictions(rule, cases)

        return cases

    def _make_case(
        self,
        rule: Rule,
        test_id: str,
        category: str,
        description: str,
        inputs: dict,
    ) -> GeneratedTestCase:
        expected = self._engine_evaluate(rule, inputs, self._as_of)
        return GeneratedTestCase(
            test_id=test_id,
            rule_id=rule.rule_id,
            category=category,
            description=description,
            inputs=inputs,
            engine_expected=expected,
            llm_predicted=None,
        )

    def _engine_evaluate(
        self, rule: Rule, inputs: dict, as_of: date
    ) -> dict:
        """Run Phase 2 evaluator — ground truth, never LLM."""
        result = evaluate_rule(rule, inputs, as_of)
        return {
            "outcome": result.outcome.value,
            "value": str(result.value) if result.value is not None else None,
            "missing_evidence": result.missing_evidence,
        }

    def _first_numeric_input(self, rule: Rule, value: Decimal) -> dict:
        """Build an inputs dict with the first numeric input set to value."""
        if not rule.inputs:
            return {}
        for inp in rule.inputs:
            if inp.type.value in ("decimal", "number", "integer"):
                return {inp.name: value}
        return {rule.inputs[0].name: value}

    def _check_llm_predictions(
        self, rule: Rule, cases: list[GeneratedTestCase]
    ) -> None:
        """
        Ask the LLM to predict outcomes, then compare to engine ground truth.
        Flag any disagreement as a potential rule logic contradiction.
        """
        # Limit to THRESHOLD_AT cases to keep token count low
        threshold_cases = [c for c in cases if c.category == "THRESHOLD_AT"]
        if not threshold_cases:
            return

        try:
            from services.knowledge.llm_router import get_router, DataClass
            from services.knowledge.llm_provider import wrap_document_safe

            router = get_router()

            for case in threshold_cases:
                input_desc = ", ".join(f"{k}={v}" for k, v in case.inputs.items())
                prompt = (
                    f"Rule: {rule.rule_id} v{rule.version}\n"
                    f"Title: {rule.title}\n"
                    f"Inputs: {input_desc}\n\n"
                    f"Predict the outcome. Reply with JSON: "
                    f'{{ "outcome": "true"|"false"|"unknown", "value": null_or_string }}'
                )
                schema = {
                    "type": "object",
                    "required": ["outcome"],
                    "properties": {
                        "outcome": {"type": "string"},
                        "value": {"type": "string"},
                    },
                }
                llm_pred = router.generate_structured(
                    prompt=prompt,
                    schema=schema,
                    data_class=DataClass.REGULATORY,
                    task="test_gen_prediction",
                    max_retries=1,
                )
                case.llm_predicted = llm_pred

                # Compare — contradiction if outcome differs
                engine_outcome = case.engine_expected.get("outcome")
                llm_outcome = llm_pred.get("outcome")
                if llm_outcome and engine_outcome and llm_outcome != engine_outcome:
                    case.contradiction = True
                    logger.warning(
                        "[TestGen] CONTRADICTION on %s: engine=%s llm=%s",
                        case.test_id, engine_outcome, llm_outcome
                    )

        except Exception as exc:
            logger.debug("LLM prediction check skipped: %s", exc)
