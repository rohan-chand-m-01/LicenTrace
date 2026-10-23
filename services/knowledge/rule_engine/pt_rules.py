"""
PT Rules — LicenTrace
================================
Source: Karnataka Tax on Professions, Trades, Callings and Employment Act 1976;
Maharashtra State Tax on Professions Act 1975; West Bengal PT Act 1979.

Legacy function signatures preserved.  ``PTCalculator`` is data-driven.
Default state is Karnataka (IN-KA) when no state is provided.
"""

from __future__ import annotations

from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from services.knowledge.rulepack_schema import RulePack

# ---------------------------------------------------------------------------
# Builtin slab constants
# Each slab: {"min": int, "max": int|None, "amount": Decimal}
# ---------------------------------------------------------------------------
_BUILTIN_SLABS: dict[str, list[dict]] = {
    # Karnataka: PT Act 1976 (Schedule)
    "KA": [
        {"min": 0,     "max": 15000,  "amount": Decimal("0")},
        {"min": 15001, "max": None,   "amount": Decimal("200")},
    ],
    # Maharashtra: Schedule I, PT Act 1975
    "MH": [
        {"min": 0,     "max": 7500,   "amount": Decimal("0")},
        {"min": 7501,  "max": 10000,  "amount": Decimal("175")},
        {"min": 10001, "max": 15000,  "amount": Decimal("300")},
        {"min": 15001, "max": None,   "amount": Decimal("400")},  # 2500/year => ~208/mo
    ],
    # West Bengal: Schedule II, PT Act 1979
    "WB": [
        {"min": 0,     "max": 10000,  "amount": Decimal("0")},
        {"min": 10001, "max": 15000,  "amount": Decimal("110")},
        {"min": 15001, "max": 25000,  "amount": Decimal("130")},
        {"min": 25001, "max": 40000,  "amount": Decimal("150")},
        {"min": 40001, "max": None,   "amount": Decimal("200")},
    ],
    # Andhra Pradesh / Telangana
    "AP": [
        {"min": 0,     "max": 15000,  "amount": Decimal("0")},
        {"min": 15001, "max": None,   "amount": Decimal("200")},
    ],
    "TG": [
        {"min": 0,     "max": 15000,  "amount": Decimal("0")},
        {"min": 15001, "max": None,   "amount": Decimal("200")},
    ],
}
_DEFAULT_STATE = "KA"


# ---------------------------------------------------------------------------
# Legacy functions — exact signatures preserved
# ---------------------------------------------------------------------------

def compute_pt_deduction(monthly_salary: float, state: str, pt_slabs: dict) -> float:
    slabs = pt_slabs.get(state, _BUILTIN_SLABS.get(state, _BUILTIN_SLABS[_DEFAULT_STATE]))
    salary = Decimal(str(monthly_salary))
    for slab in slabs:
        lo = Decimal(str(slab["min"]))
        hi = Decimal(str(slab["max"])) if slab["max"] is not None else Decimal("9999999")
        if lo <= salary <= hi:
            return float(slab["amount"])
    return 0.0


def get_pt_slabs(state: str, portal_data: dict) -> list:
    """Build state slabs from portal_data, falling back to builtin constants."""
    extracted: dict[str, list] = {"MH": [], "KA": [], "WB": []}
    for reg in portal_data.get("regulations", []):
        sid = reg.get("id", "")
        amount = Decimal(str(reg.get("value", 0)))
        if sid == "PT_MH_SLAB_001":
            extracted["MH"].append({"min": 10001, "max": 15000, "amount": amount})
        elif sid == "PT_MH_SLAB_002":
            extracted["MH"].append({"min": 15001, "max": None, "amount": amount})
        elif sid == "PT_KA_SLAB_001":
            extracted["KA"].append({"min": 15001, "max": None, "amount": amount})
        elif sid == "PT_WB_SLAB_001":
            extracted["WB"].append({"min": 10001, "max": 15000, "amount": amount})
    result = extracted.get(state, [])
    if not result:
        result = _BUILTIN_SLABS.get(state, _BUILTIN_SLABS[_DEFAULT_STATE])
    return result


def compute_monthly_pt_total(employees: list, state: str, portal_data: dict) -> float:
    state_slabs = {state: get_pt_slabs(state, portal_data)}
    total = Decimal("0")
    for emp in employees:
        total += Decimal(str(compute_pt_deduction(
            float(emp.get("monthly_salary", 0)), state, state_slabs
        )))
    return float(total.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def get_pt_due_date(state: str) -> date:
    today = date.today()
    return date(today.year, today.month, 20)


# ---------------------------------------------------------------------------
# Data-driven calculator (new in Phase 2)
# ---------------------------------------------------------------------------

class PTCalculator:
    """
    Data-driven PT calculator.  Reads slabs from a RulePack; falls back to
    builtin Karnataka slabs for unknown states.
    """

    def __init__(self, pack: "RulePack | None" = None, default_state: str = _DEFAULT_STATE) -> None:
        self._slabs: dict[str, list[dict]] = dict(_BUILTIN_SLABS)
        self._default_state = default_state
        if pack:
            self._load_from_pack(pack)

    def _load_from_pack(self, pack: "RulePack") -> None:
        from services.knowledge.rulepack_schema import Domain, Jurisdiction
        pack_slabs: dict[str, list[dict]] = {}
        for rule in pack.rules:
            if rule.domain != Domain.PROFESSIONAL_TAX:
                continue
            # Jurisdiction code like IN-KA -> "KA"
            state_code = rule.jurisdiction.value.replace("IN-", "") if rule.jurisdiction != Jurisdiction.IN else _DEFAULT_STATE
            for thresh in rule.thresholds:
                # Expect threshold names like "slab_0_15000", "slab_15001_above"
                pack_slabs.setdefault(state_code, []).append({
                    "name": thresh.name,
                    "amount": thresh.value,
                    "description": thresh.description,
                })
        if pack_slabs:
            # Only override states that are explicitly in the pack
            for state, slabs in pack_slabs.items():
                self._slabs[state] = slabs

    def compute(self, monthly_salary: Decimal, state: str | None = None) -> Decimal:
        """Return PT amount for the given monthly salary and state."""
        effective_state = state or self._default_state
        slabs = self._slabs.get(effective_state, self._slabs.get(self._default_state, []))
        for slab in slabs:
            lo = Decimal(str(slab.get("min", 0)))
            hi_raw = slab.get("max")
            hi = Decimal(str(hi_raw)) if hi_raw is not None else Decimal("9999999")
            if lo <= monthly_salary <= hi:
                return Decimal(str(slab["amount"])).quantize(
                    Decimal("0.01"), rounding=ROUND_HALF_UP
                )
        return Decimal("0")
