"""
ESI Rules — LicenTrace
================================
Source: Employees' State Insurance Act 1948; ESI (Central) Rules 1950.
Rates per ESIC circular (effective 1 Jul 2019): employer 3.25 %, employee 0.75 %.
Wage ceiling: INR 21,000/month.

Legacy function signatures preserved.  ``ESICalculator`` is data-driven.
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
_DEFAULT_WAGE_THRESHOLD: Decimal = Decimal("21000")   # INR/month
_EMPLOYER_RATE: Decimal = Decimal("3.25")             # % of gross salary
_EMPLOYEE_RATE: Decimal = Decimal("0.75")             # % of gross salary


# ---------------------------------------------------------------------------
# Legacy functions — exact signatures preserved
# ---------------------------------------------------------------------------

def is_esi_eligible(monthly_salary: float, threshold: float) -> bool:
    return Decimal(str(monthly_salary)) <= Decimal(str(threshold))


def compute_esi_contribution(gross_salary: float) -> dict:
    """Return employer + employee shares as floats."""
    gross = Decimal(str(gross_salary))
    employer = (gross * _EMPLOYER_RATE / Decimal("100")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    employee = (gross * _EMPLOYEE_RATE / Decimal("100")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    total = (employer + employee).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return {"employer": float(employer), "employee": float(employee), "total": float(total)}


def compute_monthly_esi_challan(employees: list, esi_threshold: float) -> float:
    total = Decimal("0")
    threshold = Decimal(str(esi_threshold))
    for emp in employees:
        gross = Decimal(str(emp.get("gross_salary", 0)))
        if gross <= threshold:
            total += gross * _EMPLOYER_RATE / Decimal("100")
    return float(total.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def get_esi_due_date(period: str) -> date:
    """ESI challan due date — 15th of month following period."""
    year, month = map(int, period.split("-"))
    month += 1
    if month == 13:
        month = 1
        year += 1
    return date(year, month, 15)


# ---------------------------------------------------------------------------
# Data-driven calculator (new in Phase 2)
# ---------------------------------------------------------------------------

class ESICalculator:
    """
    Data-driven ESI calculator.  Reads wage threshold and rates from a RulePack.
    """

    def __init__(self, pack: "RulePack | None" = None) -> None:
        self.wage_threshold = _DEFAULT_WAGE_THRESHOLD
        self.employer_rate = _EMPLOYER_RATE
        self.employee_rate = _EMPLOYEE_RATE
        if pack:
            self._load_from_pack(pack)

    def _load_from_pack(self, pack: "RulePack") -> None:
        from services.knowledge.rulepack_schema import Domain
        for rule in pack.rules:
            if rule.domain != Domain.PAYROLL_ESIC:
                continue
            for thresh in rule.thresholds:
                n = thresh.name.lower()
                if "wage_threshold" in n or "ceiling" in n or "eligibility" in n:
                    self.wage_threshold = thresh.value
                elif "employer" in n:
                    self.employer_rate = thresh.value
                elif "employee" in n:
                    self.employee_rate = thresh.value

    def is_eligible(self, gross_salary: Decimal) -> bool:
        return gross_salary <= self.wage_threshold

    def compute(self, gross_salary: Decimal) -> dict[str, Decimal | bool]:
        """Return employer, employee, total, eligible."""
        eligible = self.is_eligible(gross_salary)
        if not eligible:
            return {
                "employer": Decimal("0"),
                "employee": Decimal("0"),
                "total": Decimal("0"),
                "eligible": False,
            }
        employer = (gross_salary * self.employer_rate / Decimal("100")).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        employee = (gross_salary * self.employee_rate / Decimal("100")).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        return {
            "employer": employer,
            "employee": employee,
            "total": employer + employee,
            "eligible": True,
        }
