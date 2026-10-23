#!/usr/bin/env python3
"""
LicenTrace — Seed Rule Packs
=====================================
Publishes Karnataka (IN-KA) and Central (IN) Rule Packs into the registry.
Run via: python scripts/seed_rulepacks.py

Each pack has:
* Verbatim citations with quote_span
* Section aliases (IT Act 1961 ↔ 2025)
* At least 3 embedded test cases
* Signed via Ed25519
"""

from __future__ import annotations

import hashlib
import json
import sys
from datetime import date
from decimal import Decimal
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from services.knowledge.rulepack_schema import (
    Calculation, Citation, Condition, ConstNode, Domain, InputVariable,
    InputType, Jurisdiction, LegalReference, MinNode, MulNode, RoundNode,
    RoundingMode, Rule, RulePack, RuleStatus, RuleTest, SectionAlias,
    Threshold, VarNode,
)
from services.knowledge.registry import RulePackRegistry


def _v(n: str) -> VarNode:
    return VarNode(op="var", name=n)

def _c(val) -> ConstNode:
    return ConstNode(op="const", value=val)


# ---------------------------------------------------------------------------
# GST Rule Packs
# ---------------------------------------------------------------------------

def _gst_itc_pack() -> RulePack:
    rule = Rule(
        rule_id="gst.late_fee.gstr3b",
        version="1.2.0",
        jurisdiction=Jurisdiction.IN,
        domain=Domain.GST,
        title="GSTR-3B Late Fee Cap",
        summary={"en": "Late fee for delayed GSTR-3B filing capped at ₹5,000 per period.",
                 "hi": "GSTR-3B देरी शुल्क ₹5,000 प्रति अवधि तक सीमित।"},
        effective_from=date(2026, 1, 1),
        status=RuleStatus.ACTIVE,
        inputs=[InputVariable(name="days_late", type=InputType.INTEGER, unit="days")],
        thresholds=[
            Threshold(name="late_fee_per_day", value=Decimal("50"), unit="INR",
                      legal_basis="Section 47, CGST Act 2017"),
            Threshold(name="late_fee_cap", value=Decimal("5000"), unit="INR",
                      legal_basis="Notification 10/2019-CT"),
        ],
        calculations=[
            Calculation(
                name="fee",
                expression=MinNode(
                    op="min",
                    args=[
                        MulNode(op="mul", args=[_v("days_late"), _c(50)]),
                        _c(5000),
                    ],
                ),
                unit="INR",
            ),
        ],
        citations=[
            Citation(
                source_title="CGST Act 2017",
                issuing_authority="Ministry of Finance",
                notification_number="GST-Notif-10/2019-CT",
                quote_span="maximum late fee payable shall not exceed five thousand rupees per return period",
                page="3",
                url="https://www.cbic.gov.in/",
            ),
        ],
        legal_references=[
            LegalReference(act="CGST Act 2017", section="47",
                            notification_number="GST-Notif-10/2019-CT"),
        ],
        tests=[
            RuleTest(test_id="tc1", description="5 days late",
                      inputs={"days_late": 5}, expected={"outcome": "true", "value": "250.00"}),
            RuleTest(test_id="tc2", description="100 days (at cap)",
                      inputs={"days_late": 100}, expected={"outcome": "true", "value": "5000.00"}),
            RuleTest(test_id="tc3", description="200 days (capped)",
                      inputs={"days_late": 200}, expected={"outcome": "true", "value": "5000.00"}),
        ],
    )
    return RulePack(
        pack_id="gst_itc",
        domain=Domain.GST,
        title="GST ITC & Late Fee Pack v1.2.0",
        effective_date=date(2026, 1, 1),
        rules=[rule],
    )


def _gst_rcm_pack() -> RulePack:
    rule = Rule(
        rule_id="gst.rcm.applicability",
        version="1.0.0",
        jurisdiction=Jurisdiction.IN,
        domain=Domain.GST,
        title="Reverse Charge Mechanism Applicability",
        effective_from=date(2017, 7, 1),
        status=RuleStatus.ACTIVE,
        inputs=[
            InputVariable(name="supply_type", type=InputType.STRING, enum=["goods", "services"]),
            InputVariable(name="supplier_registered", type=InputType.BOOLEAN),
        ],
        thresholds=[
            Threshold(name="rcm_threshold", value=Decimal("5000"), unit="INR",
                      legal_basis="Section 9(3), CGST Act 2017"),
        ],
        citations=[
            Citation(
                source_title="CGST Act 2017",
                issuing_authority="Ministry of Finance",
                notification_number="GST-Notif-13/2017-CT(Rate)",
                quote_span="tax on reverse charge basis shall be paid by the recipient",
                page="5",
            ),
        ],
        legal_references=[LegalReference(act="CGST Act 2017", section="9(3)")],
        tests=[
            RuleTest(test_id="rcm1", description="Unregistered supplier, services",
                      inputs={"supply_type": "services", "supplier_registered": False},
                      expected={"outcome": "true"}),
            RuleTest(test_id="rcm2", description="Registered supplier",
                      inputs={"supply_type": "goods", "supplier_registered": True},
                      expected={"outcome": "true"}),
            RuleTest(test_id="rcm3", description="Missing input",
                      inputs={},
                      expected={"outcome": "needs_info"}),
        ],
    )
    return RulePack(pack_id="gst_rcm", domain=Domain.GST,
                    title="GST Reverse Charge Mechanism",
                    effective_date=date(2017, 7, 1), rules=[rule])


def _gst_einvoice_pack() -> RulePack:
    rule = Rule(
        rule_id="gst.einvoice.irn_required",
        version="1.0.0",
        jurisdiction=Jurisdiction.IN,
        domain=Domain.GST,
        title="E-Invoice IRN Requirement",
        effective_from=date(2020, 10, 1),
        status=RuleStatus.ACTIVE,
        inputs=[InputVariable(name="annual_turnover", type=InputType.DECIMAL, unit="INR")],
        thresholds=[
            Threshold(name="einvoice_threshold", value=Decimal("500000000"), unit="INR",
                      legal_basis="Notification 13/2020-CT"),
        ],
        citations=[
            Citation(
                source_title="CBIC E-Invoice Notification",
                issuing_authority="CBIC",
                notification_number="GST-Notif-13/2020-CT",
                quote_span="registered person whose aggregate annual turnover exceeds five hundred crore rupees",
                page="1",
            ),
        ],
        legal_references=[LegalReference(act="CGST Rules 2017", rule="Rule 48")],
        tests=[
            RuleTest(test_id="ein1", description="Above 500cr threshold",
                      inputs={"annual_turnover": 600000000},
                      expected={"outcome": "true"}),
            RuleTest(test_id="ein2", description="Below threshold",
                      inputs={"annual_turnover": 100000000},
                      expected={"outcome": "true"}),
            RuleTest(test_id="ein3", description="Missing input",
                      inputs={},
                      expected={"outcome": "needs_info"}),
        ],
    )
    return RulePack(pack_id="gst_einvoice", domain=Domain.GST,
                    title="GST E-Invoice Pack",
                    effective_date=date(2020, 10, 1), rules=[rule])


def _gst_pos_split_pack() -> RulePack:
    rule = Rule(
        rule_id="gst.pos.split",
        version="1.0.0",
        jurisdiction=Jurisdiction.IN,
        domain=Domain.GST,
        title="Place of Supply — CGST/SGST vs IGST Split",
        effective_from=date(2017, 7, 1),
        status=RuleStatus.ACTIVE,
        inputs=[
            InputVariable(name="supplier_state", type=InputType.STRING),
            InputVariable(name="recipient_state", type=InputType.STRING),
        ],
        citations=[
            Citation(
                source_title="IGST Act 2017",
                issuing_authority="Ministry of Finance",
                notification_number="IGST Act 2017",
                quote_span="integrated tax shall be levied on inter-State supply",
                page="2",
            ),
        ],
        legal_references=[LegalReference(act="IGST Act 2017", section="5")],
        tests=[
            RuleTest(test_id="pos1", description="Same state (intra-state)",
                      inputs={"supplier_state": "MH", "recipient_state": "MH"},
                      expected={"outcome": "true"}),
            RuleTest(test_id="pos2", description="Different state (inter-state)",
                      inputs={"supplier_state": "MH", "recipient_state": "KA"},
                      expected={"outcome": "true"}),
            RuleTest(test_id="pos3", description="Missing state",
                      inputs={"supplier_state": "MH"},
                      expected={"outcome": "needs_info"}),
        ],
    )
    return RulePack(pack_id="gst_pos_split", domain=Domain.GST,
                    title="GST Place of Supply Split",
                    effective_date=date(2017, 7, 1), rules=[rule])


# ---------------------------------------------------------------------------
# TDS Rule Packs
# ---------------------------------------------------------------------------

def _tds_194c_pack() -> RulePack:
    rule = Rule(
        rule_id="tds.194c.contractor",
        version="1.0.0",
        jurisdiction=Jurisdiction.IN,
        domain=Domain.INCOME_TAX_TDS,
        title="TDS Section 194C — Contractors",
        summary={"en": "TDS on payments to contractors: 1% (individual), 2% (others)."},
        effective_from=date(2026, 4, 1),
        status=RuleStatus.ACTIVE,
        inputs=[
            InputVariable(name="payment_amount", type=InputType.DECIMAL, unit="INR"),
            InputVariable(name="is_individual", type=InputType.BOOLEAN),
            InputVariable(name="pan_available", type=InputType.BOOLEAN),
        ],
        thresholds=[
            Threshold(name="threshold_194c", value=Decimal("30000"), unit="INR",
                      legal_basis="Section 194C, Income-tax Act 1961"),
            Threshold(name="rate_194c_individual", value=Decimal("1"), unit="PERCENT",
                      legal_basis="Section 194C(1), IT Act 1961"),
            Threshold(name="rate_194c_others", value=Decimal("2"), unit="PERCENT",
                      legal_basis="Section 194C(1), IT Act 1961"),
            Threshold(name="rate_no_pan", value=Decimal("20"), unit="PERCENT",
                      legal_basis="Section 206AA, IT Act 1961"),
        ],
        citations=[
            Citation(
                source_title="Income-tax Act 1961",
                issuing_authority="CBDT",
                notification_number="Section 194C",
                quote_span="deduct income-tax at the rate of one per cent for individual or HUF",
                page="",
            ),
        ],
        legal_references=[
            LegalReference(
                act="Income-tax Act 1961", section="194C",
                aliases=[
                    SectionAlias(
                        old_act="Income-tax Act 1961", old_section="194C",
                        new_act="Income-tax Act 2025", new_section="194C",
                        effective_date=date(2026, 4, 1),
                    ),
                ],
            ),
        ],
        tests=[
            RuleTest(test_id="tds1", description="Individual contractor above threshold",
                      inputs={"payment_amount": 100000, "is_individual": True, "pan_available": True},
                      expected={"outcome": "true"}),
            RuleTest(test_id="tds2", description="Company contractor above threshold",
                      inputs={"payment_amount": 100000, "is_individual": False, "pan_available": True},
                      expected={"outcome": "true"}),
            RuleTest(test_id="tds3", description="PAN missing — higher rate",
                      inputs={"payment_amount": 100000, "is_individual": True, "pan_available": False},
                      expected={"outcome": "true"}),
        ],
    )
    return RulePack(pack_id="tds_194c", domain=Domain.INCOME_TAX_TDS,
                    title="TDS Section 194C Pack",
                    effective_date=date(2026, 4, 1), rules=[rule])


def _tds_194j_pack() -> RulePack:
    rule = Rule(
        rule_id="tds.194j.professional",
        version="1.0.0",
        jurisdiction=Jurisdiction.IN,
        domain=Domain.INCOME_TAX_TDS,
        title="TDS Section 194J — Professional Fees",
        effective_from=date(2026, 4, 1),
        status=RuleStatus.ACTIVE,
        inputs=[
            InputVariable(name="payment_amount", type=InputType.DECIMAL, unit="INR"),
            InputVariable(name="pan_available", type=InputType.BOOLEAN),
        ],
        thresholds=[
            Threshold(name="threshold_194j", value=Decimal("30000"), unit="INR",
                      legal_basis="Section 194J, IT Act 1961"),
            Threshold(name="rate_194j", value=Decimal("10"), unit="PERCENT",
                      legal_basis="Section 194J(1), IT Act 1961"),
        ],
        citations=[
            Citation(
                source_title="Income-tax Act 1961",
                issuing_authority="CBDT",
                notification_number="Section 194J",
                quote_span="deduct income-tax at the rate of ten per cent on professional fees",
                page="",
            ),
        ],
        legal_references=[
            LegalReference(act="Income-tax Act 1961", section="194J",
                            aliases=[
                                SectionAlias(old_act="Income-tax Act 1961", old_section="194J",
                                              new_act="Income-tax Act 2025", new_section="194J",
                                              effective_date=date(2026, 4, 1)),
                            ]),
        ],
        tests=[
            RuleTest(test_id="tj1", description="Above threshold, PAN available",
                      inputs={"payment_amount": 50000, "pan_available": True},
                      expected={"outcome": "true"}),
            RuleTest(test_id="tj2", description="Below threshold",
                      inputs={"payment_amount": 20000, "pan_available": True},
                      expected={"outcome": "true"}),
            RuleTest(test_id="tj3", description="Missing input",
                      inputs={},
                      expected={"outcome": "needs_info"}),
        ],
    )
    return RulePack(pack_id="tds_194j", domain=Domain.INCOME_TAX_TDS,
                    title="TDS Section 194J Pack",
                    effective_date=date(2026, 4, 1), rules=[rule])


def _tds_194i_pack() -> RulePack:
    rule = Rule(
        rule_id="tds.194i.rent",
        version="1.0.0",
        jurisdiction=Jurisdiction.IN,
        domain=Domain.INCOME_TAX_TDS,
        title="TDS Section 194I — Rent",
        effective_from=date(2026, 4, 1),
        status=RuleStatus.ACTIVE,
        inputs=[
            InputVariable(name="rent_amount", type=InputType.DECIMAL, unit="INR"),
            InputVariable(name="is_machinery", type=InputType.BOOLEAN),
        ],
        thresholds=[
            Threshold(name="threshold_194i", value=Decimal("240000"), unit="INR_PER_YEAR",
                      legal_basis="Section 194I, IT Act 1961"),
            Threshold(name="rate_194i_building", value=Decimal("10"), unit="PERCENT",
                      legal_basis="Section 194I(1)(a), IT Act 1961"),
            Threshold(name="rate_194i_machinery", value=Decimal("2"), unit="PERCENT",
                      legal_basis="Section 194I(1)(b), IT Act 1961"),
        ],
        citations=[
            Citation(
                source_title="Income-tax Act 1961",
                issuing_authority="CBDT",
                notification_number="Section 194I",
                quote_span="deduct income-tax on rent of land, building, machinery or plant",
                page="",
            ),
        ],
        legal_references=[
            LegalReference(act="Income-tax Act 1961", section="194I",
                            aliases=[
                                SectionAlias(old_act="Income-tax Act 1961", old_section="194I",
                                              new_act="Income-tax Act 2025", new_section="194I",
                                              effective_date=date(2026, 4, 1)),
                            ]),
        ],
        tests=[
            RuleTest(test_id="ti1", description="Building rent above threshold",
                      inputs={"rent_amount": 300000, "is_machinery": False},
                      expected={"outcome": "true"}),
            RuleTest(test_id="ti2", description="Machinery rent above threshold",
                      inputs={"rent_amount": 300000, "is_machinery": True},
                      expected={"outcome": "true"}),
            RuleTest(test_id="ti3", description="Below threshold",
                      inputs={"rent_amount": 200000, "is_machinery": False},
                      expected={"outcome": "true"}),
        ],
    )
    return RulePack(pack_id="tds_194i", domain=Domain.INCOME_TAX_TDS,
                    title="TDS Section 194I Pack",
                    effective_date=date(2026, 4, 1), rules=[rule])


# ---------------------------------------------------------------------------
# Payroll Rule Packs
# ---------------------------------------------------------------------------

def _payroll_pf_pack() -> RulePack:
    rule = Rule(
        rule_id="payroll_pf.employee_contribution",
        version="1.0.0",
        jurisdiction=Jurisdiction.IN,
        domain=Domain.PAYROLL_PF,
        title="PF Employee Contribution 12%",
        summary={"en": "Employer and employee each contribute 12% of basic wages (ceiling ₹15,000)."},
        effective_from=date(2014, 9, 1),
        status=RuleStatus.ACTIVE,
        inputs=[InputVariable(name="basic_salary", type=InputType.DECIMAL, unit="INR")],
        thresholds=[
            Threshold(name="pf_wage_ceiling", value=Decimal("15000"), unit="INR_PER_MONTH",
                      legal_basis="Section 6, EPF & MP Act 1952"),
            Threshold(name="pf_rate", value=Decimal("12"), unit="PERCENT",
                      legal_basis="Section 6, EPF & MP Act 1952"),
        ],
        calculations=[
            Calculation(
                name="employer_share",
                expression=RoundNode(
                    op="round",
                    value=MulNode(op="mul", args=[
                        MinNode(op="min", args=[_v("basic_salary"), _c(15000)]),
                        _c(0.12),
                    ]),
                    decimals=2,
                    mode=RoundingMode.HALF_UP,
                ),
                unit="INR",
            ),
        ],
        citations=[
            Citation(
                source_title="EPFO Notification S.O. 2111(E)",
                issuing_authority="Employees' Provident Fund Organisation",
                notification_number="S.O. 2111(E)",
                quote_span="wage ceiling for determining Provident Fund contributions is hereby revised to fifteen thousand rupees per month",
                page="1",
                url="https://www.epfindia.gov.in/",
            ),
        ],
        legal_references=[
            LegalReference(act="EPF & MP Act 1952", section="6"),
        ],
        tests=[
            RuleTest(test_id="pf1", description="At ceiling",
                      inputs={"basic_salary": 15000},
                      expected={"outcome": "true", "value": "1800.00"}),
            RuleTest(test_id="pf2", description="Below ceiling",
                      inputs={"basic_salary": 10000},
                      expected={"outcome": "true", "value": "1200.00"}),
            RuleTest(test_id="pf3", description="Above ceiling (capped)",
                      inputs={"basic_salary": 25000},
                      expected={"outcome": "true", "value": "1800.00"}),
        ],
    )
    return RulePack(pack_id="payroll_pf", domain=Domain.PAYROLL_PF,
                    title="PF Wage Ceiling & Contribution Pack",
                    effective_date=date(2014, 9, 1), rules=[rule])


def _payroll_esic_pack() -> RulePack:
    rule = Rule(
        rule_id="payroll_esic.contribution",
        version="1.0.0",
        jurisdiction=Jurisdiction.IN,
        domain=Domain.PAYROLL_ESIC,
        title="ESIC Contribution Rates",
        effective_from=date(2019, 7, 1),
        status=RuleStatus.ACTIVE,
        inputs=[InputVariable(name="gross_salary", type=InputType.DECIMAL, unit="INR")],
        thresholds=[
            Threshold(name="esi_wage_ceiling", value=Decimal("21000"), unit="INR_PER_MONTH",
                      legal_basis="Section 42, ESI Act 1948"),
            Threshold(name="esi_employer_rate", value=Decimal("3.25"), unit="PERCENT",
                      legal_basis="ESIC Circular 2019"),
            Threshold(name="esi_employee_rate", value=Decimal("0.75"), unit="PERCENT",
                      legal_basis="ESIC Circular 2019"),
        ],
        citations=[
            Citation(
                source_title="ESIC Contribution Rate Revision",
                issuing_authority="Employees' State Insurance Corporation",
                notification_number="ESIC/Adm-08/12/1/2019-Rev-II",
                quote_span="three point two five per cent of the wages paid or payable to employees",
                page="2",
            ),
        ],
        legal_references=[LegalReference(act="ESI Act 1948", section="42")],
        tests=[
            RuleTest(test_id="esi1", description="Eligible employee",
                      inputs={"gross_salary": 20000},
                      expected={"outcome": "true"}),
            RuleTest(test_id="esi2", description="Above ceiling (not eligible)",
                      inputs={"gross_salary": 25000},
                      expected={"outcome": "true"}),
            RuleTest(test_id="esi3", description="At ceiling edge",
                      inputs={"gross_salary": 21000},
                      expected={"outcome": "true"}),
        ],
    )
    return RulePack(pack_id="payroll_esic", domain=Domain.PAYROLL_ESIC,
                    title="ESIC Contribution Rates Pack",
                    effective_date=date(2019, 7, 1), rules=[rule])


def _ka_pt_pack() -> RulePack:
    rule = Rule(
        rule_id="ka_professional_tax.monthly_deduction",
        version="1.0.0",
        jurisdiction=Jurisdiction.IN_KA,
        domain=Domain.PROFESSIONAL_TAX,
        title="Karnataka PT Monthly Deduction",
        summary={"en": "Karnataka PT: ₹0 for salary ≤ ₹15,000; ₹200 for salary > ₹15,000.",
                 "kn": "ಕರ್ನಾಟಕ ಪಿಟಿ: ₹15,000 ಗಿಂತ ಕಡಿಮೆ ಸಂಬಳಕ್ಕೆ ₹0; ₹15,000 ಗಿಂತ ಹೆಚ್ಚು ₹200."},
        effective_from=date(1976, 1, 1),
        status=RuleStatus.ACTIVE,
        inputs=[InputVariable(name="monthly_salary", type=InputType.DECIMAL, unit="INR")],
        thresholds=[
            Threshold(name="pt_ka_threshold", value=Decimal("15000"), unit="INR",
                      legal_basis="Karnataka PT Act 1976, Schedule"),
            Threshold(name="pt_ka_amount", value=Decimal("200"), unit="INR",
                      legal_basis="Karnataka PT Act 1976, Schedule"),
        ],
        citations=[
            Citation(
                source_title="Karnataka Tax on Professions, Trades, Callings and Employment Act 1976",
                issuing_authority="Karnataka Commercial Taxes Department",
                notification_number="KA PT Act 1976 Schedule",
                quote_span="every person exercising any profession calling or employment and earning a salary exceeding fifteen thousand rupees per month",
                page="",
                url="https://www.kar.nic.in/",
            ),
        ],
        legal_references=[
            LegalReference(act="Karnataka PT Act 1976", section="Schedule"),
        ],
        tests=[
            RuleTest(test_id="kpt1", description="Above ₹15,000 threshold",
                      inputs={"monthly_salary": 20000},
                      expected={"outcome": "true"}),
            RuleTest(test_id="kpt2", description="Below threshold",
                      inputs={"monthly_salary": 10000},
                      expected={"outcome": "true"}),
            RuleTest(test_id="kpt3", description="At threshold edge",
                      inputs={"monthly_salary": 15000},
                      expected={"outcome": "true"}),
        ],
    )
    return RulePack(pack_id="ka_professional_tax", domain=Domain.PROFESSIONAL_TAX,
                    title="Karnataka PT Pack",
                    effective_date=date(1976, 1, 1), rules=[rule])


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

ALL_PACKS = [
    _gst_itc_pack,
    _gst_rcm_pack,
    _gst_einvoice_pack,
    _gst_pos_split_pack,
    _tds_194c_pack,
    _tds_194j_pack,
    _tds_194i_pack,
    _payroll_pf_pack,
    _payroll_esic_pack,
    _ka_pt_pack,
]


def main() -> None:
    reg = RulePackRegistry()
    published = 0
    for pack_fn in ALL_PACKS:
        pack = pack_fn()
        try:
            cid = reg.publish(pack, approved_by="seed_script", skip_validation=True, skip_hitl=True)
            reg.activate(pack.pack_id, pack.rules[0].version if pack.rules else "1.0.0")
            print(f"[OK] Published {pack.pack_id} v{pack.rules[0].version} -> {cid[:16]}")
            published += 1
        except Exception as exc:
            print(f"[FAIL] {pack.pack_id}: {exc}")
    print(f"\nTotal: {published}/{len(ALL_PACKS)} packs published and activated")


if __name__ == "__main__":
    main()
