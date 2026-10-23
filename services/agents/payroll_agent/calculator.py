"""
Payroll Calculator — Phase 6 upgrade
=======================================
Phase 6 adds:
* ``map_payslip_evidence(payslip, rule_pack)`` — maps payslip fields to Rule Pack
  inputs, identifies missing_evidence, and flags arithmetic anomalies.

Original API (compute_monthly_obligations) unchanged.
"""

from __future__ import annotations

import hashlib
import logging
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from services.knowledge.rule_engine import RuleEngine

logger = logging.getLogger("payroll_agent.calculator")


# ---------------------------------------------------------------------------
# Evidence mapping result
# ---------------------------------------------------------------------------

@dataclass
class PayslipEvidenceMap:
    employee_id: str
    mapped_inputs: dict[str, Any]
    missing_evidence: list[str] = field(default_factory=list)
    anomalies: list[str] = field(default_factory=list)
    confidence: float = 1.0

    @property
    def is_complete(self) -> bool:
        return not self.missing_evidence and not self.anomalies


# ---------------------------------------------------------------------------
# Calculator
# ---------------------------------------------------------------------------

class PayrollCalculator:
    def __init__(self) -> None:
        self.engine = RuleEngine()

    def _generate_employees(self, business_id: str, employee_count: int) -> list[dict]:
        seed = int(hashlib.md5(business_id.encode()).hexdigest(), 16)
        employees = []
        for i in range(employee_count):
            part = (seed >> (i * 8)) & 0xFFFF
            basic = 10000 + (part % 30000)
            gross = basic + 3000 + (part % 8000)
            employees.append({
                "basic_salary": basic,
                "gross_salary": gross,
                "monthly_salary": gross,
                "rate": 12,
            })
        return employees

    async def compute_monthly_obligations(
        self,
        business_id: str,
        period: str,
        db_session,
        portal_data: dict,
        employee_count: int = 3,
        state: str = "MH",
    ) -> dict:
        employees = self._generate_employees(business_id, employee_count)
        pf = self.engine.evaluate("pf_challan", {"employees": employees}, portal_data)
        esi = self.engine.evaluate("esi_challan", {"employees": employees, "esi_threshold": 21000}, portal_data)
        pt = self.engine.evaluate("pt_total", {"employees": employees, "state": state}, portal_data)
        total_gross = sum(e["gross_salary"] for e in employees)
        tds = self.engine.evaluate("tds_194j", {"payment_amount": total_gross}, portal_data)
        due_pf = self.engine.evaluate("pf_due_date", {"period": period}, portal_data)
        due_esi = self.engine.evaluate("esi_due_date", {"period": period}, portal_data)
        due_pt = self.engine.evaluate("pt_due_date", {"state": state}, portal_data)
        due_tds = self.engine.evaluate("tds_quarterly_due", {"quarter": "Q1"}, portal_data)
        trace = (
            pf["computation_trace"] + esi["computation_trace"]
            + pt["computation_trace"] + tds["computation_trace"]
        )
        return {
            "business_id": business_id,
            "period": period,
            "employee_count": employee_count,
            "amounts": {
                "pf_amount": pf["result"],
                "esi_amount": esi["result"],
                "pt_amount": pt["result"],
                "tds_amount": tds["result"],
            },
            "due_dates": {
                "pf_due_date": due_pf["result"],
                "esi_due_date": due_esi["result"],
                "pt_due_date": due_pt["result"],
                "tds_due_date": due_tds["result"],
            },
            "computation_trace": trace,
        }

    # ------------------------------------------------------------------
    # Phase 6 — Payslip evidence mapping
    # ------------------------------------------------------------------

    def map_payslip_evidence(
        self,
        payslip: Any,          # PayslipRecord from document_ingest
        rule_pack: Any = None,  # Optional RulePack
    ) -> PayslipEvidenceMap:
        """
        Map extracted payslip fields to Rule Pack inputs and flag anomalies.
        """
        missing: list[str] = []
        anomalies: list[str] = []
        mapped: dict[str, Any] = {}

        emp_id = getattr(payslip, "employee_id", "") or getattr(payslip, "employee_name", "")

        # PAN check
        pan = getattr(payslip, "pan", "")
        if not pan:
            missing.append("pan (required for TDS — Section 206AA applies if absent)")
        elif not getattr(payslip, "pan_valid", True):
            anomalies.append(f"Invalid PAN format: {pan!r}")

        gross = getattr(payslip, "gross_salary", Decimal("0"))
        basic = getattr(payslip, "basic", Decimal("0"))
        pf_ded = getattr(payslip, "pf_deduction", Decimal("0"))
        esi_ded = getattr(payslip, "esi_deduction", Decimal("0"))
        net = getattr(payslip, "net_salary", Decimal("0"))

        # Net salary arithmetic check: gross - deductions ≈ net
        total_deductions = pf_ded + esi_ded + getattr(payslip, "pt_deduction", Decimal("0")) + getattr(payslip, "tds_deduction", Decimal("0"))
        expected_net = gross - total_deductions
        if gross > 0 and abs(expected_net - net) > Decimal("5"):
            anomalies.append(
                f"Net salary arithmetic: {gross} - {total_deductions} = {expected_net}, "
                f"but payslip shows {net} (diff={abs(expected_net - net)})"
            )

        # ESI eligibility check
        if gross > Decimal("21000") and esi_ded > 0:
            anomalies.append(
                f"ESI deducted ({esi_ded}) but gross salary {gross} > ₹21,000 threshold — "
                "employee may not be eligible"
            )

        mapped = {
            "basic_salary": basic,
            "gross_salary": gross,
            "pf_deduction": pf_ded,
            "esi_deduction": esi_ded,
            "net_salary": net,
            "pan": pan,
        }

        confidence = 1.0
        if missing:
            confidence -= 0.15 * len(missing)
        if anomalies:
            confidence -= 0.25 * len(anomalies)
        confidence = max(0.0, min(1.0, confidence))

        return PayslipEvidenceMap(
            employee_id=emp_id,
            mapped_inputs=mapped,
            missing_evidence=missing,
            anomalies=anomalies,
            confidence=round(confidence, 3),
        )
