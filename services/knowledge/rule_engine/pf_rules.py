"""
PF Rules — LicenTrace
================================
Source: Employees' Provident Funds and Misc. Provisions Act 1952;
EPF Notification S.O. 2111(E) dated 22 Aug 2014 (wage ceiling ₹15,000).

Legacy function signatures preserved.  ``PFCalculator`` is data-driven.
"""

from __future__ import annotations

from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from services.knowledge.rulepack_schema import RulePack

# ---------------------------------------------------------------------------
# Builtin constants
# ---------------------------------------------------------------------------
_DEFAULT_WAGE_CEILING: Decimal = Decimal("15000")   # INR/month
_DEFAULT_EMPLOYEE_RATE: Decimal = Decimal("12")      # 12 % of wage base
_DEFAULT_EMPLOYER_RATE: Decimal = Decimal("12")      # 12 % (includes EPS share)
_PF_REGISTRATION_THRESHOLD: int = 20                 # employee count


# ---------------------------------------------------------------------------
# Legacy functions — exact signatures preserved
# ---------------------------------------------------------------------------

def compute_pf_contribution(basic_salary: float, wage_ceiling: float, rate: float) -> dict:
    """Compute employer + employee PF shares.  Returns dict with float values."""
    wage_base = min(Decimal(str(basic_salary)), Decimal(str(wage_ceiling)))
    rate_d = Decimal(str(rate))
    employer = (wage_base * rate_d / Decimal("100")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    employee = (wage_base * rate_d / Decimal("100")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    total = (employer + employee).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return {
        "employer_share": float(employer),
        "employee_share": float(employee),
        "total": float(total),
    }


def is_pf_registration_required(employee_count: int) -> bool:
    return employee_count >= _PF_REGISTRATION_THRESHOLD


def get_ecr_due_date(period: str) -> date:
    """PF ECR challan due date — 15th of month following period."""
    year, month = map(int, period.split("-"))
    month += 1
    if month == 13:
        month = 1
        year += 1
    return date(year, month, 15)


def compute_monthly_pf_challan(employees: list) -> float:
    """Aggregate employer PF contribution for a list of employee dicts."""
    total = Decimal("0")
    for emp in employees:
        basic = Decimal(str(emp.get("basic_salary", 0)))
        ceiling = Decimal(str(emp.get("wage_ceiling", float(_DEFAULT_WAGE_CEILING))))
        rate = Decimal(str(emp.get("rate", float(_DEFAULT_EMPLOYER_RATE))))
        total += min(basic, ceiling) * rate / Decimal("100")
    return float(total.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def get_current_wage_ceiling(portal_data: dict) -> float:
    """Extract wage ceiling from portal_data or return default."""
    regs = portal_data.get("regulations", [])
    for reg in regs:
        if reg.get("id") == "PF_WAGE_CEILING_001":
            return float(reg.get("value", float(_DEFAULT_WAGE_CEILING)))
    return float(_DEFAULT_WAGE_CEILING)


# ---------------------------------------------------------------------------
# Data-driven calculator (new in Phase 2)
# ---------------------------------------------------------------------------

class PFCalculator:
    """
    Data-driven PF calculator.  Reads wage ceiling and rates from a RulePack.
    All values are ``Decimal``.
    """

    def __init__(self, pack: "RulePack | None" = None) -> None:
        self.wage_ceiling = _DEFAULT_WAGE_CEILING
        self.employee_rate = _DEFAULT_EMPLOYEE_RATE
        self.employer_rate = _DEFAULT_EMPLOYER_RATE
        self.registration_threshold = _PF_REGISTRATION_THRESHOLD
        if pack:
            self._load_from_pack(pack)

    def _load_from_pack(self, pack: "RulePack") -> None:
        from services.knowledge.rulepack_schema import Domain
        for rule in pack.rules:
            if rule.domain != Domain.PAYROLL_PF:
                continue
            for thresh in rule.thresholds:
                n = thresh.name.lower()
                if "wage_ceiling" in n or "ceiling" in n:
                    self.wage_ceiling = thresh.value
                elif "employee_rate" in n or "employee_contribution" in n:
                    self.employee_rate = thresh.value
                elif "employer_rate" in n or "employer_contribution" in n:
                    self.employer_rate = thresh.value

    def compute(self, basic_salary: Decimal) -> dict[str, Decimal]:
        """Return employer_share, employee_share, total, wage_base."""
        wage_base = min(basic_salary, self.wage_ceiling)
        employer = (wage_base * self.employer_rate / Decimal("100")).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        employee = (wage_base * self.employee_rate / Decimal("100")).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        return {
            "employer_share": employer,
            "employee_share": employee,
            "total": employer + employee,
            "wage_base": wage_base,
        }

    def is_registration_required(self, employee_count: int) -> bool:
        return employee_count >= self.registration_threshold
