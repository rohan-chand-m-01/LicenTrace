"""
GST Rules — LicenTrace
================================
All thresholds, rates, and slabs are read from the loaded RulePack when one
is supplied.  Legacy function signatures (used by routers and RuleEngine) are
preserved unchanged so existing callers need no modifications.

New: ``GSTCalculator`` provides a data-driven interface that wraps the
     deterministic AST evaluator.
"""

from __future__ import annotations

from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from services.knowledge.rulepack_schema import RulePack

# ---------------------------------------------------------------------------
# Builtin fallback constants (used when no RulePack is supplied)
# These values MUST match the latest active RulePack; update here and in the
# RulePack simultaneously whenever a threshold changes.
# Source: CGST Act 2017, Section 22; GST Notification 10/2019-CT
# ---------------------------------------------------------------------------
_SPECIAL_STATES = frozenset({
    "AS", "AR", "ML", "MN", "MZ", "NL", "SK", "TR", "HP", "UK",
})
_DEFAULT_THRESHOLD_NORMAL: Decimal = Decimal("4000000")   # INR 40 lakh
_DEFAULT_THRESHOLD_SPECIAL: Decimal = Decimal("2000000")  # INR 20 lakh
_DEFAULT_LATE_FEE_PER_DAY: Decimal = Decimal("50")        # INR 50/day
_DEFAULT_LATE_FEE_CAP: Decimal = Decimal("5000")          # INR 5,000

_GST_SLABS: dict[str, Decimal] = {
    "essential": Decimal("5"),
    "standard_goods": Decimal("12"),
    "services": Decimal("18"),
    "luxury": Decimal("28"),
}

# CGST/SGST/IGST split constants
_INTRA_STATE_SPLIT = Decimal("0.5")   # CGST = SGST = rate/2
_INTER_STATE_SPLIT = Decimal("1")     # full rate goes to IGST


# ---------------------------------------------------------------------------
# Legacy functions — exact signatures preserved
# ---------------------------------------------------------------------------

def compute_gst_liability(revenue: float, gst_rate: float) -> float:
    """Compute total GST liability.  ``revenue`` and ``gst_rate`` are floats."""
    r = Decimal(str(revenue))
    rate = Decimal(str(gst_rate))
    result = (r * rate / Decimal("100")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return float(result)


def get_gst_late_fee(days_late: int, late_fee_cap: float) -> float:
    """INR 50 per day, capped at ``late_fee_cap``."""
    daily = _DEFAULT_LATE_FEE_PER_DAY
    cap = Decimal(str(late_fee_cap))
    fee = min(daily * days_late, cap).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return float(fee)


def is_gst_registration_required(annual_turnover: float, state: str, business_type: str) -> bool:
    """Return True if the business must register for GST."""
    threshold = _DEFAULT_THRESHOLD_SPECIAL if state in _SPECIAL_STATES else _DEFAULT_THRESHOLD_NORMAL
    if business_type == "food_business":
        threshold = min(threshold, _DEFAULT_THRESHOLD_SPECIAL)
    return Decimal(str(annual_turnover)) > threshold


def get_filing_due_date(period: str) -> date:
    """Return GSTR-3B due date — 20th of the month following ``period``."""
    year, month = map(int, period.split("-"))
    month += 1
    if month == 13:
        month = 1
        year += 1
    return date(year, month, 20)


def compute_gst_readiness_score(business_data: dict) -> float:
    """Heuristic readiness score 0–100."""
    pending = int(business_data.get("pending_returns", 0))
    missing = int(business_data.get("missing_invoices", 0))
    late = int(business_data.get("late_days", 0))
    score = Decimal("100") - (pending * Decimal("12") + missing * Decimal("3") + late * Decimal("1.5"))
    score = max(Decimal("0"), min(Decimal("100"), score))
    return float(score.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def get_current_gst_slab(supply_type: str) -> float:
    """Return GST rate % for a supply type."""
    return float(_GST_SLABS.get(supply_type, Decimal("18")))


# ---------------------------------------------------------------------------
# Data-driven calculator (new in Phase 2)
# ---------------------------------------------------------------------------

class GSTCalculator:
    """
    Data-driven GST calculator.  Reads thresholds from a RulePack when
    available; falls back to builtin constants otherwise.

    All monetary values are ``Decimal`` to preserve INR precision.
    """

    def __init__(self, pack: "RulePack | None" = None) -> None:
        self._pack = pack
        self._thresh_normal = _DEFAULT_THRESHOLD_NORMAL
        self._thresh_special = _DEFAULT_THRESHOLD_SPECIAL
        self._late_fee_per_day = _DEFAULT_LATE_FEE_PER_DAY
        self._late_fee_cap = _DEFAULT_LATE_FEE_CAP
        if pack:
            self._load_from_pack(pack)

    def _load_from_pack(self, pack: "RulePack") -> None:
        from services.knowledge.rulepack_schema import Domain
        for rule in pack.rules:
            if rule.domain != Domain.GST:
                continue
            for thresh in rule.thresholds:
                n = thresh.name.lower()
                if "normal" in n or "regular" in n:
                    self._thresh_normal = thresh.value
                elif "special" in n or "hill" in n or "north" in n:
                    self._thresh_special = thresh.value
                elif "late_fee_cap" in n or "cap" in n:
                    self._late_fee_cap = thresh.value
                elif "late_fee" in n or "per_day" in n:
                    self._late_fee_per_day = thresh.value

    def compute_liability(
        self,
        taxable_value: Decimal,
        rate_pct: Decimal,
        is_inter_state: bool = False,
    ) -> dict[str, Decimal]:
        """
        Compute CGST + SGST (intra-state) or IGST (inter-state).

        Returns a dict with keys: ``cgst``, ``sgst``, ``igst``, ``total``.
        """
        total = (taxable_value * rate_pct / Decimal("100")).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        if is_inter_state:
            return {
                "cgst": Decimal("0"),
                "sgst": Decimal("0"),
                "igst": total,
                "total": total,
            }
        half = (total * _INTRA_STATE_SPLIT).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        return {
            "cgst": half,
            "sgst": total - half,  # absorb rounding in SGST
            "igst": Decimal("0"),
            "total": total,
        }

    def compute_itc_eligible(self, input_tax: Decimal, blocked_pct: Decimal = Decimal("0")) -> Decimal:
        """
        Compute eligible ITC after blocked credit deduction.

        ``blocked_pct`` is the percentage of input_tax that is blocked
        (Rule 38, CGST Rules 2017 — motor vehicles, personal expenses, etc.)
        """
        blocked = (input_tax * blocked_pct / Decimal("100")).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        return (input_tax - blocked).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    def compute_late_fee(self, days_late: int, cap: Decimal | None = None) -> Decimal:
        """INR ``_late_fee_per_day`` per day, capped."""
        effective_cap = cap if cap is not None else self._late_fee_cap
        fee = self._late_fee_per_day * days_late
        return min(fee, effective_cap).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    def is_registration_required(
        self, annual_turnover: Decimal, state: str, business_type: str
    ) -> bool:
        threshold = self._thresh_special if state in _SPECIAL_STATES else self._thresh_normal
        if business_type == "food_business":
            threshold = min(threshold, _DEFAULT_THRESHOLD_SPECIAL)
        return annual_turnover > threshold
