"""
TDS Rules — LicenTrace
================================
Sources: Income-tax Act 1961 (as amended); also aliased to Income-tax Act 2025
effective 1 April 2026.

Legacy function signatures preserved.  ``TDSCalculator`` is the new
data-driven interface.
"""

from __future__ import annotations

from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from services.knowledge.rulepack_schema import RulePack

# ---------------------------------------------------------------------------
# Builtin constants
# Source: IT Act 1961 §194C, §194J, Finance Act 2024
# ---------------------------------------------------------------------------

# Section 194C
_RATE_194C_INDIVIDUAL: Decimal = Decimal("1")    # 1 % for individuals/HUF
_RATE_194C_OTHERS: Decimal = Decimal("2")        # 2 % for others
_THRESHOLD_194C: Decimal = Decimal("30000")      # per-payment threshold

# Section 194J
_RATE_194J: Decimal = Decimal("10")              # 10 %
_THRESHOLD_194J: Decimal = Decimal("30000")      # per-payment threshold

# Higher rate for missing PAN (Section 206AA)
_RATE_NO_PAN: Decimal = Decimal("20")            # 20 % or twice normal, whichever is higher

# Quarterly return due dates (AY 2026-27)
_QUARTERLY_DATES: dict[str, date] = {
    "Q1": date(2026, 7, 31),
    "Q2": date(2026, 10, 31),
    "Q3": date(2027, 1, 31),
    "Q4": date(2027, 5, 31),
}


# ---------------------------------------------------------------------------
# Legacy functions — exact signatures preserved
# ---------------------------------------------------------------------------

def compute_tds_194c(payment_amount: float, is_individual: bool) -> float:
    rate = _RATE_194C_INDIVIDUAL if is_individual else _RATE_194C_OTHERS
    result = (Decimal(str(payment_amount)) * rate / Decimal("100")).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )
    return float(result)


def compute_tds_194j(payment_amount: float) -> float:
    result = (Decimal(str(payment_amount)) * _RATE_194J / Decimal("100")).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )
    return float(result)


def get_tds_quarterly_return_date(quarter: str) -> date:
    return _QUARTERLY_DATES.get(quarter, date(2026, 7, 31))


def is_tds_applicable(transaction_type: str, amount: float) -> bool:
    if transaction_type in {"194C", "contractor"}:
        return Decimal(str(amount)) > _THRESHOLD_194C
    if transaction_type in {"194J", "professional"}:
        return Decimal(str(amount)) > _THRESHOLD_194J
    return False


# ---------------------------------------------------------------------------
# Data-driven calculator (new in Phase 2)
# ---------------------------------------------------------------------------

class TDSCalculator:
    """
    Data-driven TDS calculator.  Reads rates and thresholds from a RulePack.

    Supports:
    * §194C — contractors (individual / others split)
    * §194J — professional / technical services
    * §206AA — higher rate when PAN is absent
    """

    def __init__(self, pack: "RulePack | None" = None) -> None:
        self._rate_194c_individual = _RATE_194C_INDIVIDUAL
        self._rate_194c_others = _RATE_194C_OTHERS
        self._threshold_194c = _THRESHOLD_194C
        self._rate_194j = _RATE_194J
        self._threshold_194j = _THRESHOLD_194J
        self._rate_no_pan = _RATE_NO_PAN
        if pack:
            self._load_from_pack(pack)

    def _load_from_pack(self, pack: "RulePack") -> None:
        from services.knowledge.rulepack_schema import Domain
        for rule in pack.rules:
            if rule.domain != Domain.INCOME_TAX_TDS:
                continue
            for thresh in rule.thresholds:
                n = thresh.name.lower()
                if "194c_individual" in n or ("194c" in n and "individual" in n):
                    self._rate_194c_individual = thresh.value
                elif "194c" in n:
                    self._rate_194c_others = thresh.value
                elif "194j" in n and ("rate" in n or "pct" in n):
                    self._rate_194j = thresh.value
                elif "194c_threshold" in n or ("194c" in n and "threshold" in n):
                    self._threshold_194c = thresh.value
                elif "194j_threshold" in n or ("194j" in n and "threshold" in n):
                    self._threshold_194j = thresh.value
                elif "no_pan" in n or "206aa" in n:
                    self._rate_no_pan = thresh.value

    def compute(
        self,
        section: str,
        payment_amount: Decimal,
        is_individual: bool = False,
        pan_available: bool = True,
    ) -> dict[str, Decimal | str | bool]:
        """
        Compute TDS for a given section.

        Returns dict with: ``tds_amount``, ``rate_pct``, ``section``,
        ``pan_higher_rate_applied``, ``applicable``.
        """
        section_upper = section.upper()

        if section_upper in ("194C", "CONTRACTOR"):
            threshold = self._threshold_194c
            base_rate = self._rate_194c_individual if is_individual else self._rate_194c_others
        elif section_upper in ("194J", "PROFESSIONAL"):
            threshold = self._threshold_194j
            base_rate = self._rate_194j
        else:
            return {
                "tds_amount": Decimal("0"),
                "rate_pct": Decimal("0"),
                "section": section,
                "pan_higher_rate_applied": False,
                "applicable": False,
                "reason": f"Section {section} not supported",
            }

        if payment_amount <= threshold:
            return {
                "tds_amount": Decimal("0"),
                "rate_pct": Decimal("0"),
                "section": section_upper,
                "pan_higher_rate_applied": False,
                "applicable": False,
                "reason": f"Payment {payment_amount} does not exceed threshold {threshold}",
            }

        # Apply higher rate if PAN missing (§206AA)
        pan_higher = False
        effective_rate = base_rate
        if not pan_available:
            higher = max(self._rate_no_pan, base_rate * 2)
            effective_rate = higher
            pan_higher = True

        tds = (payment_amount * effective_rate / Decimal("100")).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        return {
            "tds_amount": tds,
            "rate_pct": effective_rate,
            "section": section_upper,
            "pan_higher_rate_applied": pan_higher,
            "applicable": True,
        }
