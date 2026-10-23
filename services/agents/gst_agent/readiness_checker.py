"""
GST Readiness Checker — Phase 6 upgrade
==========================================
Phase 6 adds:
* ``map_invoice_evidence(invoice, rule_pack)`` — maps extracted invoice fields
  to Rule Pack inputs, identifies missing_evidence, and flags anomalies.
* Anomaly detection: invalid GSTIN checksum, CGST/SGST arithmetic mismatch,
  duplicate invoice number tracking.

Original API (compute_readiness_score, get_filing_checklist) unchanged.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from sqlalchemy import and_, select

from services.api.database import Business, Obligation

logger = logging.getLogger("gst_agent.readiness_checker")


# ---------------------------------------------------------------------------
# Evidence mapping result
# ---------------------------------------------------------------------------

@dataclass
class InvoiceEvidenceMap:
    """Result of mapping an invoice to Rule Pack inputs."""
    invoice_number: str
    mapped_inputs: dict[str, Any]          # rule_id → {input_name: value}
    missing_evidence: list[str]            # list of missing required input names
    anomalies: list[str]                   # list of detected anomaly descriptions
    confidence: float = 1.0

    @property
    def is_complete(self) -> bool:
        return not self.missing_evidence and not self.anomalies


# ---------------------------------------------------------------------------
# Readiness Checker
# ---------------------------------------------------------------------------

class GSTReadinessChecker:

    # --- Duplicate invoice tracking (in-memory per instance) ---
    def __init__(self) -> None:
        self._seen_invoices: set[str] = set()

    async def compute_readiness_score(
        self, business_id: str, period: str, db_session, portal_data: dict
    ) -> float:
        business = await db_session.get(Business, business_id)
        obligations = (
            await db_session.scalars(
                select(Obligation).where(
                    and_(Obligation.business_id == business_id, Obligation.domain == "GST")
                )
            )
        ).all()

        filtered_obs = [
            o for o in obligations
            if o.due_date and (
                o.due_date.strftime("%Y-%m") == period or o.status == "overdue"
            )
        ]

        if not filtered_obs:
            return 100.0 if business and business.gst_registered else 0.0

        total_obs = len(filtered_obs)
        compliant_obs = sum(1 for o in filtered_obs if o.status == "compliant")
        score = (compliant_obs / total_obs) * 100.0
        return float(min(100.0, score))

    async def get_filing_checklist(
        self, business_id: str, period: str, db_session
    ) -> list[dict]:
        obligations = (
            await db_session.scalars(
                select(Obligation).where(
                    and_(Obligation.business_id == business_id, Obligation.domain == "GST")
                )
            )
        ).all()

        filtered_obs = [
            o for o in obligations
            if o.due_date and (
                o.due_date.strftime("%Y-%m") == period or o.status == "overdue"
            )
        ]

        return [
            {
                "item": o.title,
                "status": o.status,
                "instructions": (
                    f"Complete '{o.title}' before {o.due_date}"
                    if o.due_date else "Complete as per GST schedule"
                ),
            }
            for o in filtered_obs
        ]

    # ------------------------------------------------------------------
    # Phase 6 — Evidence mapping and anomaly detection
    # ------------------------------------------------------------------

    def map_invoice_evidence(
        self,
        invoice: Any,         # GSTInvoice from document_ingest
        rule_pack: Any = None, # RulePack (optional — for input mapping)
    ) -> InvoiceEvidenceMap:
        """
        Map extracted invoice fields to Rule Pack inputs and detect anomalies.

        Parameters
        ----------
        invoice:
            A ``GSTInvoice`` instance from ``document_ingest.py``.
        rule_pack:
            Optional active RulePack to map inputs against.
        """
        missing: list[str] = []
        anomalies: list[str] = []
        mapped: dict[str, Any] = {}

        # --- Required field checks ---
        inv_num = getattr(invoice, "invoice_number", "")
        if not inv_num:
            missing.append("invoice_number")

        # e-invoice IRN check
        irn = getattr(invoice, "irn", "")
        if not irn:
            missing.append("irn (e-invoice reference number)")

        # Seller GSTIN
        seller_gstin = getattr(invoice, "seller_gstin", "")
        if not seller_gstin:
            missing.append("seller_gstin")
        elif not getattr(invoice, "seller_gstin_valid", True):
            anomalies.append(
                f"Seller GSTIN {seller_gstin!r} has an invalid checksum digit"
            )

        # Buyer GSTIN
        buyer_gstin = getattr(invoice, "buyer_gstin", "")
        if buyer_gstin and not getattr(invoice, "buyer_gstin_valid", True):
            anomalies.append(
                f"Buyer GSTIN {buyer_gstin!r} has an invalid checksum digit"
            )

        # Tax arithmetic
        if not getattr(invoice, "tax_arithmetic_valid", True):
            note = getattr(invoice, "tax_arithmetic_note", "")
            anomalies.append(f"CGST/SGST arithmetic mismatch: {note}")

        # Duplicate invoice number
        if inv_num:
            key = f"{seller_gstin}_{inv_num}"
            if key in self._seen_invoices:
                anomalies.append(
                    f"Duplicate invoice number {inv_num!r} from seller {seller_gstin!r}"
                )
            else:
                self._seen_invoices.add(key)

        # MSME declaration (not detectable from invoice JSON — flag as missing_evidence)
        missing.append("msme_declaration (verify with seller if applicable)")

        # --- Map to Rule Pack inputs ---
        taxable = getattr(invoice, "taxable_value", Decimal("0"))
        total_tax = getattr(invoice, "total_tax", Decimal("0"))
        cgst = getattr(invoice, "cgst_rate", Decimal("0"))
        sgst = getattr(invoice, "sgst_rate", Decimal("0"))
        igst = getattr(invoice, "igst_rate", Decimal("0"))
        effective_rate = cgst + sgst + igst

        mapped = {
            "taxable_value": taxable,
            "total_tax": total_tax,
            "effective_rate_pct": effective_rate,
            "seller_gstin": seller_gstin,
            "buyer_gstin": buyer_gstin,
            "invoice_number": inv_num,
        }

        # Map to RulePack inputs if supplied
        if rule_pack:
            for rule in getattr(rule_pack, "rules", []):
                for inp in getattr(rule, "inputs", []):
                    if inp.name in mapped:
                        mapped[f"{rule.rule_id}:{inp.name}"] = mapped[inp.name]

        confidence = 1.0
        if missing:
            confidence -= 0.1 * len(missing)
        if anomalies:
            confidence -= 0.2 * len(anomalies)
        confidence = max(0.0, min(1.0, confidence))

        return InvoiceEvidenceMap(
            invoice_number=inv_num,
            mapped_inputs=mapped,
            missing_evidence=missing,
            anomalies=anomalies,
            confidence=round(confidence, 3),
        )
