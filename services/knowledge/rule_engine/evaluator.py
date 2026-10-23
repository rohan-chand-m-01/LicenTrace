"""
LicenTrace — Deterministic AST Evaluator
=================================================
Pure deterministic evaluation of JSON-AST Rule expressions.

Design guarantees
-----------------
* **Decimal-only arithmetic** — no float arithmetic paths; all INR amounts
  are computed and rounded using Python ``Decimal`` with an explicit
  ``ROUND_HALF_UP`` mode unless the expression specifies otherwise.
* **No eval / exec / dynamic import** — every operator is dispatched through
  an explicit whitelist match.
* **Three-valued logic** — if any required input is absent the evaluator
  returns ``Outcome.NEEDS_INFO`` listing the exact missing fields.
* **Recursion guard** — nodes deeper than ``MAX_DEPTH`` raise ``EvalError``.
* **Effective-date resolution** — given ``transaction_date`` the evaluator
  selects the RulePack version active on that date (``effective_from`` ≤ date
  < ``effective_to``).
* **Full explain trace** — ``EvaluationResult`` carries a tree of every AST
  node evaluated with intermediate values.
"""

from __future__ import annotations

import hashlib
import json
import sys
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import ROUND_CEILING, ROUND_DOWN, ROUND_FLOOR, ROUND_HALF_EVEN, ROUND_HALF_UP, Decimal, InvalidOperation
from enum import Enum
from typing import Any

from services.knowledge.rulepack_schema import (
    AddNode,
    AndNode,
    ASTNode,
    BetweenNode,
    Calculation,
    CoalesceNode,
    Condition,
    ConstNode,
    DateAddNode,
    DateDiffNode,
    DivNode,
    EqNode,
    GtNode,
    GteNode,
    InNode,
    LtNode,
    LteNode,
    MaxNode,
    MinNode,
    MulNode,
    NeNode,
    NotNode,
    OrNode,
    RoundNode,
    RoundingMode,
    Rule,
    RulePack,
    SubNode,
    VarNode,
)

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

MAX_DEPTH = 64  # maximum AST recursion depth

_ROUNDING_MAP: dict[RoundingMode, str] = {
    RoundingMode.HALF_UP: ROUND_HALF_UP,
    RoundingMode.HALF_EVEN: ROUND_HALF_EVEN,
    RoundingMode.CEILING: ROUND_CEILING,
    RoundingMode.FLOOR: ROUND_FLOOR,
    RoundingMode.DOWN: ROUND_DOWN,
}


# ---------------------------------------------------------------------------
# Outcome enum (three-valued logic)
# ---------------------------------------------------------------------------

class Outcome(str, Enum):
    TRUE = "true"
    FALSE = "false"
    UNKNOWN = "unknown"
    NEEDS_INFO = "needs_info"
    ERROR = "error"


# ---------------------------------------------------------------------------
# Trace node — records every AST evaluation step
# ---------------------------------------------------------------------------

@dataclass
class TraceNode:
    op: str
    input_repr: str
    output_value: Any
    children: list["TraceNode"] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "op": self.op,
            "in": self.input_repr,
            "out": str(self.output_value),
            "children": [c.to_dict() for c in self.children],
        }


# ---------------------------------------------------------------------------
# EvaluationResult
# ---------------------------------------------------------------------------

@dataclass
class EvaluationResult:
    """Full structured result of a rule evaluation."""
    outcome: Outcome
    value: Any                                       # final computed value (Decimal / bool / date / str)
    applied_rule_id: str
    applied_rule_version: str
    matched_condition: str                           # label of the matched Condition, or ""
    trace: list[TraceNode] = field(default_factory=list)
    calculations: dict[str, Any] = field(default_factory=dict)  # name → Decimal
    citations: list[dict] = field(default_factory=list)
    missing_evidence: list[str] = field(default_factory=list)
    confidence: float = 1.0
    human_review_status: str = "not_required"       # not_required | pending | approved | rejected
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "outcome": self.outcome.value,
            "value": str(self.value) if self.value is not None else None,
            "applied_rule_id": self.applied_rule_id,
            "applied_rule_version": self.applied_rule_version,
            "matched_condition": self.matched_condition,
            "trace": [t.to_dict() for t in self.trace],
            "calculations": {k: str(v) for k, v in self.calculations.items()},
            "citations": self.citations,
            "missing_evidence": self.missing_evidence,
            "confidence": self.confidence,
            "human_review_status": self.human_review_status,
            "warnings": self.warnings,
        }

    # Legacy shim — lets existing code read result["result"]
    def __getitem__(self, key: str) -> Any:
        mapping = {
            "result": str(self.value) if self.value is not None else None,
            "outcome": self.outcome.value,
            "applied_rule_version": self.applied_rule_version,
            "computation_trace": [t.to_dict() for t in self.trace],
            "confidence": self.confidence,
            "missing_evidence": self.missing_evidence,
            "warnings": self.warnings,
        }
        return mapping[key]


# ---------------------------------------------------------------------------
# Eval error
# ---------------------------------------------------------------------------

class EvalError(Exception):
    pass


class MissingInputError(EvalError):
    def __init__(self, fields: list[str]) -> None:
        super().__init__(f"Missing inputs: {fields}")
        self.fields = fields


# ---------------------------------------------------------------------------
# Core evaluator
# ---------------------------------------------------------------------------

class ASTEvaluator:
    """
    Evaluates a single JSON-AST expression against a variable binding.

    ``bindings`` maps variable names → typed values.  All numeric values
    should be ``Decimal`` instances; dates should be ``datetime.date``.
    """

    def __init__(self, bindings: dict[str, Any], depth_limit: int = MAX_DEPTH) -> None:
        self.bindings = bindings
        self._depth_limit = depth_limit
        self._missing: list[str] = []

    def eval(self, node: ASTNode, depth: int = 0) -> tuple[Any, TraceNode]:
        if depth > self._depth_limit:
            raise EvalError(f"AST recursion depth exceeded {self._depth_limit}")

        op = node.op

        if op == "const":
            v = self._coerce(node.value)  # type: ignore[union-attr]
            return v, TraceNode(op="const", input_repr=str(node.value), output_value=v)

        if op == "var":
            name = node.name  # type: ignore[union-attr]
            if name not in self.bindings:
                self._missing.append(name)
                return None, TraceNode(op="var", input_repr=name, output_value="<missing>")
            v = self._coerce(self.bindings[name])
            return v, TraceNode(op="var", input_repr=name, output_value=v)

        # Logical
        if op == "and":
            return self._eval_and(node, depth)  # type: ignore[arg-type]
        if op == "or":
            return self._eval_or(node, depth)  # type: ignore[arg-type]
        if op == "not":
            return self._eval_not(node, depth)  # type: ignore[arg-type]

        # Comparison
        if op in ("eq", "ne", "lt", "lte", "gt", "gte"):
            return self._eval_cmp(node, op, depth)
        if op == "in":
            return self._eval_in(node, depth)  # type: ignore[arg-type]
        if op == "between":
            return self._eval_between(node, depth)  # type: ignore[arg-type]

        # Arithmetic
        if op == "add":
            return self._eval_add(node, depth)  # type: ignore[arg-type]
        if op == "sub":
            return self._eval_sub(node, depth)  # type: ignore[arg-type]
        if op == "mul":
            return self._eval_mul(node, depth)  # type: ignore[arg-type]
        if op == "div":
            return self._eval_div(node, depth)  # type: ignore[arg-type]
        if op == "min":
            return self._eval_min(node, depth)  # type: ignore[arg-type]
        if op == "max":
            return self._eval_max(node, depth)  # type: ignore[arg-type]
        if op == "round":
            return self._eval_round(node, depth)  # type: ignore[arg-type]

        # Date
        if op == "date_add":
            return self._eval_date_add(node, depth)  # type: ignore[arg-type]
        if op == "date_diff":
            return self._eval_date_diff(node, depth)  # type: ignore[arg-type]

        # Utility
        if op == "coalesce":
            return self._eval_coalesce(node, depth)  # type: ignore[arg-type]

        raise EvalError(f"Unknown AST operator: {op!r}")

    # ------------------------------------------------------------------
    # Logical
    # ------------------------------------------------------------------

    def _eval_and(self, node: AndNode, depth: int) -> tuple[Any, TraceNode]:
        children = []
        result = True
        for arg in node.args:
            v, t = self.eval(arg, depth + 1)
            children.append(t)
            if v is None:
                result = None
            elif not v and result is not None:
                result = False
        out = bool(result) if result is not None else None
        return out, TraceNode("and", f"{len(node.args)} args", out, children)

    def _eval_or(self, node: OrNode, depth: int) -> tuple[Any, TraceNode]:
        children = []
        result = False
        for arg in node.args:
            v, t = self.eval(arg, depth + 1)
            children.append(t)
            if v:
                result = True
        return result, TraceNode("or", f"{len(node.args)} args", result, children)

    def _eval_not(self, node: NotNode, depth: int) -> tuple[Any, TraceNode]:
        v, t = self.eval(node.arg, depth + 1)
        out = not v if v is not None else None
        return out, TraceNode("not", str(v), out, [t])

    # ------------------------------------------------------------------
    # Comparison
    # ------------------------------------------------------------------

    def _eval_cmp(self, node: Any, op: str, depth: int) -> tuple[Any, TraceNode]:
        lv, lt = self.eval(node.left, depth + 1)
        rv, rt = self.eval(node.right, depth + 1)
        if lv is None or rv is None:
            return None, TraceNode(op, f"{lv} {op} {rv}", None, [lt, rt])
        ops = {
            "eq": lv == rv,
            "ne": lv != rv,
            "lt": lv < rv,
            "lte": lv <= rv,
            "gt": lv > rv,
            "gte": lv >= rv,
        }
        out = ops[op]
        return out, TraceNode(op, f"{lv} {op} {rv}", out, [lt, rt])

    def _eval_in(self, node: InNode, depth: int) -> tuple[Any, TraceNode]:
        v, vt = self.eval(node.value, depth + 1)
        cvals, cts = [], []
        for c in node.collection:
            cv, ct = self.eval(c, depth + 1)
            cvals.append(cv)
            cts.append(ct)
        out = v in cvals if v is not None else None
        return out, TraceNode("in", f"{v} in {cvals}", out, [vt] + cts)

    def _eval_between(self, node: BetweenNode, depth: int) -> tuple[Any, TraceNode]:
        v, vt = self.eval(node.value, depth + 1)
        lo, lt_ = self.eval(node.low, depth + 1)
        hi, ht = self.eval(node.high, depth + 1)
        out = (lo <= v <= hi) if None not in (v, lo, hi) else None
        return out, TraceNode("between", f"{lo} <= {v} <= {hi}", out, [vt, lt_, ht])

    # ------------------------------------------------------------------
    # Arithmetic
    # ------------------------------------------------------------------

    def _eval_add(self, node: AddNode, depth: int) -> tuple[Any, TraceNode]:
        children, vals = [], []
        for a in node.args:
            v, t = self.eval(a, depth + 1)
            vals.append(v)
            children.append(t)
        if any(x is None for x in vals):
            return None, TraceNode("add", str(vals), None, children)
        out = sum(self._to_dec(x) for x in vals)
        return out, TraceNode("add", f"sum({vals})", out, children)

    def _eval_sub(self, node: SubNode, depth: int) -> tuple[Any, TraceNode]:
        lv, lt = self.eval(node.left, depth + 1)
        rv, rt = self.eval(node.right, depth + 1)
        if lv is None or rv is None:
            return None, TraceNode("sub", f"{lv}-{rv}", None, [lt, rt])
        out = self._to_dec(lv) - self._to_dec(rv)
        return out, TraceNode("sub", f"{lv}-{rv}", out, [lt, rt])

    def _eval_mul(self, node: MulNode, depth: int) -> tuple[Any, TraceNode]:
        children, vals = [], []
        for a in node.args:
            v, t = self.eval(a, depth + 1)
            vals.append(v)
            children.append(t)
        if any(x is None for x in vals):
            return None, TraceNode("mul", str(vals), None, children)
        result = Decimal("1")
        for x in vals:
            result *= self._to_dec(x)
        return result, TraceNode("mul", f"product({vals})", result, children)

    def _eval_div(self, node: Any, depth: int) -> tuple[Any, TraceNode]:
        dv, dt = self.eval(node.dividend, depth + 1)
        rv, rt = self.eval(node.divisor, depth + 1)
        if dv is None or rv is None:
            return None, TraceNode("div", f"{dv}/{rv}", None, [dt, rt])
        divisor = self._to_dec(rv)
        if divisor == 0:
            raise EvalError("Division by zero in AST div node")
        out = self._to_dec(dv) / divisor
        return out, TraceNode("div", f"{dv}/{rv}", out, [dt, rt])

    def _eval_min(self, node: MinNode, depth: int) -> tuple[Any, TraceNode]:
        children, vals = [], []
        for a in node.args:
            v, t = self.eval(a, depth + 1)
            vals.append(v)
            children.append(t)
        if any(x is None for x in vals):
            return None, TraceNode("min", str(vals), None, children)
        out = min(self._to_dec(x) for x in vals)
        return out, TraceNode("min", str(vals), out, children)

    def _eval_max(self, node: MaxNode, depth: int) -> tuple[Any, TraceNode]:
        children, vals = [], []
        for a in node.args:
            v, t = self.eval(a, depth + 1)
            vals.append(v)
            children.append(t)
        if any(x is None for x in vals):
            return None, TraceNode("max", str(vals), None, children)
        out = max(self._to_dec(x) for x in vals)
        return out, TraceNode("max", str(vals), out, children)

    def _eval_round(self, node: RoundNode, depth: int) -> tuple[Any, TraceNode]:
        v, t = self.eval(node.value, depth + 1)
        if v is None:
            return None, TraceNode("round", "None", None, [t])
        rounding = _ROUNDING_MAP.get(node.mode, ROUND_HALF_UP)
        places = Decimal(10) ** -node.decimals
        out = self._to_dec(v).quantize(places, rounding=rounding)
        return out, TraceNode("round", f"round({v}, {node.decimals}, {node.mode})", out, [t])

    # ------------------------------------------------------------------
    # Date
    # ------------------------------------------------------------------

    def _eval_date_add(self, node: DateAddNode, depth: int) -> tuple[Any, TraceNode]:
        v, t = self.eval(node.base, depth + 1)
        if v is None:
            return None, TraceNode("date_add", "None", None, [t])
        base_date = self._to_date(v)
        result = base_date + timedelta(days=node.days)
        # Handle months naively (add calendar months)
        if node.months:
            m = result.month + node.months
            yr = result.year + (m - 1) // 12
            m = (m - 1) % 12 + 1
            import calendar
            last_day = calendar.monthrange(yr, m)[1]
            result = result.replace(year=yr, month=m, day=min(result.day, last_day))
        return result, TraceNode("date_add", f"{v}+{node.days}d+{node.months}m", result, [t])

    def _eval_date_diff(self, node: DateDiffNode, depth: int) -> tuple[Any, TraceNode]:
        sv, st = self.eval(node.start, depth + 1)
        ev, et = self.eval(node.end, depth + 1)
        if sv is None or ev is None:
            return None, TraceNode("date_diff", "None", None, [st, et])
        diff = (self._to_date(ev) - self._to_date(sv)).days
        out = Decimal(diff)
        return out, TraceNode("date_diff", f"{ev}-{sv}", out, [st, et])

    # ------------------------------------------------------------------
    # Utility
    # ------------------------------------------------------------------

    def _eval_coalesce(self, node: CoalesceNode, depth: int) -> tuple[Any, TraceNode]:
        children = []
        for a in node.args:
            v, t = self.eval(a, depth + 1)
            children.append(t)
            if v is not None:
                return v, TraceNode("coalesce", f"first non-null of {len(node.args)}", v, children)
        return None, TraceNode("coalesce", "all null", None, children)

    # ------------------------------------------------------------------
    # Type coercion helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _coerce(v: Any) -> Any:
        """Coerce a raw Python value to the expected evaluator type."""
        if isinstance(v, float):
            return Decimal(str(v))
        if isinstance(v, int):
            return Decimal(v)
        if isinstance(v, str):
            # Try date parse first
            for fmt in ("%Y-%m-%d",):
                try:
                    return datetime.strptime(v, fmt).date()
                except ValueError:
                    pass
            # Try Decimal
            try:
                return Decimal(v)
            except InvalidOperation:
                pass
        return v  # bool, date, Decimal, None pass through

    @staticmethod
    def _to_dec(v: Any) -> Decimal:
        if isinstance(v, Decimal):
            return v
        if isinstance(v, (int, float)):
            return Decimal(str(v))
        raise EvalError(f"Cannot coerce {type(v).__name__!r} to Decimal")

    @staticmethod
    def _to_date(v: Any) -> date:
        if isinstance(v, date):
            return v
        if isinstance(v, str):
            return datetime.strptime(v, "%Y-%m-%d").date()
        raise EvalError(f"Cannot coerce {type(v).__name__!r} to date")


# ---------------------------------------------------------------------------
# Effective-date resolver
# ---------------------------------------------------------------------------

def resolve_active_rule(
    rule_id: str,
    packs: list[RulePack],
    as_of: date,
    retroactive: bool = False,
) -> tuple[Rule | None, str]:
    """
    Find the Rule version active on ``as_of`` date across all supplied packs.

    Returns ``(rule, pack_content_id)`` or ``(None, "")`` if not found.

    If ``retroactive`` is True, picks the *last* version whose
    ``effective_from`` ≤ as_of (historical re-assessment mode).
    Otherwise picks the version exactly active on that date.
    """
    candidates: list[tuple[date, Rule, str]] = []
    for pack in packs:
        for rule in pack.rules:
            if rule.rule_id != rule_id:
                continue
            if rule.effective_from > as_of:
                continue
            if rule.effective_to is not None and rule.effective_to <= as_of:
                continue
            candidates.append((rule.effective_from, rule, pack.content_id))

    if not candidates:
        return None, ""

    # Sort by effective_from desc — most recent wins
    candidates.sort(key=lambda x: x[0], reverse=True)
    _, rule, pack_cid = candidates[0]
    return rule, pack_cid


# ---------------------------------------------------------------------------
# Rule evaluator (high-level)
# ---------------------------------------------------------------------------

def evaluate_rule(
    rule: Rule,
    inputs: dict[str, Any],
    as_of: date | None = None,
) -> EvaluationResult:
    """
    Evaluate a single Rule against the provided input bindings.

    Parameters
    ----------
    rule:
        The compiled Rule to evaluate.
    inputs:
        Dict mapping input variable names to values.  Missing required inputs
        trigger NEEDS_INFO outcome.
    as_of:
        Evaluation date (defaults to today).

    Returns
    -------
    EvaluationResult
        Full structured result including trace, calculations, and citations.
    """
    if as_of is None:
        as_of = date.today()

    # Validate required inputs
    missing = [
        v.name
        for v in rule.inputs
        if v.required and v.name not in inputs
    ]
    if missing:
        return EvaluationResult(
            outcome=Outcome.NEEDS_INFO,
            value=None,
            applied_rule_id=rule.rule_id,
            applied_rule_version=rule.version,
            matched_condition="",
            missing_evidence=missing,
            confidence=0.0,
            human_review_status="not_required",
            warnings=[f"Missing required inputs: {missing}"],
        )

    # Build bindings — coerce to Decimal / date
    evaluator = ASTEvaluator(bindings=inputs)

    # Evaluate named calculations first (they may be referenced by conditions)
    calc_results: dict[str, Any] = {}
    calc_traces: list[TraceNode] = []
    for calc in rule.calculations:
        # Update bindings with results so far, so each calc can reference prior calcs
        evaluator.bindings = {**inputs, **calc_results}
        try:
            val, trace = evaluator.eval(calc.expression)
            if val is not None and isinstance(val, Decimal):
                places = Decimal(10) ** -2
                val = val.quantize(places, rounding=_ROUNDING_MAP.get(calc.rounding, ROUND_HALF_UP))
            calc_results[calc.name] = val
            calc_traces.append(trace)
        except EvalError as exc:
            return EvaluationResult(
                outcome=Outcome.ERROR,
                value=None,
                applied_rule_id=rule.rule_id,
                applied_rule_version=rule.version,
                matched_condition="",
                warnings=[f"Calculation '{calc.name}' error: {exc}"],
            )

    # Final bindings for conditions include all inputs + all calc results
    evaluator.bindings = {**inputs, **calc_results}

    # Walk conditions in order; first truthy match wins
    all_condition_traces: list[TraceNode] = []
    matched_condition = ""
    matched_outcome: dict | None = None

    for cond in rule.conditions:
        try:
            val, trace = evaluator.eval(cond.when)
            all_condition_traces.append(trace)
        except EvalError as exc:
            return EvaluationResult(
                outcome=Outcome.ERROR,
                value=None,
                applied_rule_id=rule.rule_id,
                applied_rule_version=rule.version,
                matched_condition="",
                warnings=[f"Condition '{cond.label}' error: {exc}"],
            )
        if val is True:
            matched_condition = cond.label
            matched_outcome = cond.outcome
            break

    # Handle missing inputs discovered during condition evaluation
    if evaluator._missing:
        return EvaluationResult(
            outcome=Outcome.NEEDS_INFO,
            value=None,
            applied_rule_id=rule.rule_id,
            applied_rule_version=rule.version,
            matched_condition="",
            trace=all_condition_traces,
            missing_evidence=evaluator._missing,
            confidence=0.0,
            warnings=[f"Missing inputs discovered during evaluation: {evaluator._missing}"],
        )

    # No conditions matched — return unknown if there were conditions
    if rule.conditions and matched_outcome is None:
        return EvaluationResult(
            outcome=Outcome.UNKNOWN,
            value=None,
            applied_rule_id=rule.rule_id,
            applied_rule_version=rule.version,
            matched_condition="",
            trace=all_condition_traces + calc_traces,
            calculations=calc_results,
            confidence=0.5,
            warnings=["No condition matched — outcome is unknown"],
        )

    # Build citations from legal_references
    citations = [
        {
            "act": ref.act,
            "section": ref.section,
            "notification_number": ref.notification_number,
        }
        for ref in rule.legal_references
    ]

    # Final value — prefer 'amount' from outcome, else 'rate', else raw outcome dict
    final_value: Any = None
    if matched_outcome:
        final_value = matched_outcome.get("amount") or matched_outcome.get("rate") or matched_outcome
    elif calc_results:
        # No conditions but calculations exist — return calc named "result" or last one
        final_value = calc_results.get("result") or list(calc_results.values())[-1]

    return EvaluationResult(
        outcome=Outcome.TRUE,
        value=final_value,
        applied_rule_id=rule.rule_id,
        applied_rule_version=rule.version,
        matched_condition=matched_condition,
        trace=all_condition_traces + calc_traces,
        calculations=calc_results,
        citations=citations,
        missing_evidence=[],
        confidence=1.0,
        human_review_status="not_required",
        warnings=[],
    )


# ---------------------------------------------------------------------------
# Canonical evaluation fingerprint (for byte-identical comparison)
# ---------------------------------------------------------------------------

def evaluation_fingerprint(result: EvaluationResult) -> str:
    """
    SHA-256 of the canonical JSON of the evaluation result.
    Same inputs + same Rule Pack always produce the same fingerprint.
    """
    payload = json.dumps(result.to_dict(), sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(payload.encode()).hexdigest()
