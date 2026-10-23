"""
LicenTrace — Local Business Document Ingestion
=========================================================
Classifies and extracts data from local business documents into typed
Pydantic models.  All processing is strictly local — no data leaves the
machine.

Supported formats
-----------------
* GST Invoice     — e-invoice JSON (IRN-linked)
* Payroll         — CSV
* GSTR-2B         — JSON

PDF and image extraction are not wired into this upload flow yet.

Validation performed
--------------------
* GSTIN: 15-char format check + checksum digit verification (Luhn-style)
* PAN:   10-char regex validation
* Invoice tax arithmetic: taxable_value × rate ≈ tax_amount (within 1 paisa)
* Per-field confidence scores

Human-correction hook
---------------------
Any field with confidence < 0.80 is flagged in ``low_confidence_fields``.
Callers can register a ``correction_callback`` to receive those fields for
manual review before the document is committed to the vault.
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import re
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from enum import Enum
from pathlib import Path
from typing import Any, Callable

from pydantic import BaseModel, Field, field_validator, model_validator


# ---------------------------------------------------------------------------
# GSTIN validation
# ---------------------------------------------------------------------------

_GSTIN_RE = re.compile(
    r"^(\d{2})([A-Z]{5}\d{4}[A-Z])(\d)([A-Z])([A-Z\d])$"
)

_GSTIN_CHARS = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"


def _gstin_checksum(gstin: str) -> bool:
    """
    Validate the GSTIN checksum digit (position 15, 0-indexed position 14).
    Algorithm (GSTN specification):
      - Each of the first 14 chars maps to its index in _GSTIN_CHARS (0-35).
      - Multiply each value by a weight: alternating 1 for odd positions
        (1,3,5,...) and 2 for even positions (2,4,6,...) when 1-indexed.
      - Each product: p = val * weight; contribution = (p // 36) + (p % 36).
      - Sum all contributions mod 36.
      - Checksum = (36 - (sum % 36)) % 36; map back through _GSTIN_CHARS.
    """
    if len(gstin) != 15:
        return False
    total = 0
    for i, ch in enumerate(gstin[:14]):
        idx = _GSTIN_CHARS.find(ch)
        if idx == -1:
            return False
        # weight: odd i (0,2,4...) -> 1; even i (1,3,5...) -> 2
        weight = 1 if i % 2 == 0 else 2
        product = idx * weight
        total += (product // 36) + (product % 36)
    expected_idx = (36 - (total % 36)) % 36
    return _GSTIN_CHARS[expected_idx] == gstin[14]


def validate_gstin(gstin: str) -> tuple[bool, str]:
    """
    Returns (is_valid, reason).

    Checks:
    1. 15-character length.
    2. Structural regex (2-digit state + PAN + entity + Z + checksum).
    3. Checksum digit.
    """
    gstin = gstin.strip().upper()
    if len(gstin) != 15:
        return False, f"GSTIN must be 15 characters, got {len(gstin)}"
    if not _GSTIN_RE.match(gstin):
        return False, "GSTIN format invalid (expected: 2-digit state + PAN + entity + Z + checksum)"
    if not _gstin_checksum(gstin):
        return False, "GSTIN checksum digit is invalid"
    return True, "valid"


# ---------------------------------------------------------------------------
# PAN validation
# ---------------------------------------------------------------------------

_PAN_RE = re.compile(r"^[A-Z]{5}\d{4}[A-Z]$")


def validate_pan(pan: str) -> tuple[bool, str]:
    """
    Validate Indian PAN (Permanent Account Number).
    Format: AAAAA9999A (5 letters + 4 digits + 1 letter).
    4th character encodes entity type.
    """
    pan = pan.strip().upper()
    if len(pan) != 10:
        return False, f"PAN must be 10 characters, got {len(pan)}"
    if not _PAN_RE.match(pan):
        return False, "PAN format invalid (expected: 3 letters + entity type + letter + 4 digits + letter)"
    return True, "valid"


# ---------------------------------------------------------------------------
# Invoice tax arithmetic check
# ---------------------------------------------------------------------------

def validate_tax_arithmetic(
    taxable_value: Decimal,
    rate_pct: Decimal,
    claimed_tax: Decimal,
    tolerance: Decimal = Decimal("0.02"),
) -> tuple[bool, str]:
    """
    Verify that taxable_value × (rate_pct/100) ≈ claimed_tax within tolerance.
    Tolerance default: 2 paise (₹0.02), accommodating rounding differences.
    """
    computed = (taxable_value * rate_pct / Decimal("100")).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )
    diff = abs(computed - claimed_tax)
    if diff <= tolerance:
        return True, f"OK (computed={computed}, claimed={claimed_tax}, diff={diff})"
    return False, (
        f"Tax arithmetic mismatch: {taxable_value} × {rate_pct}% = {computed}, "
        f"but invoice claims {claimed_tax} (diff={diff} > tolerance {tolerance})"
    )


# ---------------------------------------------------------------------------
# Document type enum
# ---------------------------------------------------------------------------

class DocumentType(str, Enum):
    GST_INVOICE = "gst_invoice"
    PAYSLIP = "payslip"
    PAYROLL_CSV = "payroll_csv"
    GSTR2B = "gstr2b"
    UNKNOWN = "unknown"


# ---------------------------------------------------------------------------
# Pydantic models for extracted data
# ---------------------------------------------------------------------------

class GSTInvoice(BaseModel):
    irn: str = ""                           # Invoice Reference Number (e-invoice)
    invoice_number: str
    invoice_date: str
    seller_gstin: str
    buyer_gstin: str
    seller_name: str = ""
    buyer_name: str = ""
    taxable_value: Decimal
    cgst_rate: Decimal = Decimal("0")
    sgst_rate: Decimal = Decimal("0")
    igst_rate: Decimal = Decimal("0")
    cgst_amount: Decimal = Decimal("0")
    sgst_amount: Decimal = Decimal("0")
    igst_amount: Decimal = Decimal("0")
    total_tax: Decimal = Decimal("0")
    invoice_total: Decimal = Decimal("0")
    hsn_code: str = ""
    description: str = ""
    # Validation results
    seller_gstin_valid: bool = False
    buyer_gstin_valid: bool = False
    tax_arithmetic_valid: bool = False
    tax_arithmetic_note: str = ""
    low_confidence_fields: list[str] = Field(default_factory=list)
    field_confidence: dict[str, float] = Field(default_factory=dict)

    model_config = {"arbitrary_types_allowed": True}

    @field_validator("seller_gstin", "buyer_gstin", mode="before")
    @classmethod
    def _upper_gstin(cls, v: str) -> str:
        return v.strip().upper() if v else v


class PayslipRecord(BaseModel):
    employee_id: str = ""
    employee_name: str
    period: str                              # "YYYY-MM"
    gross_salary: Decimal
    basic: Decimal = Decimal("0")
    da: Decimal = Decimal("0")
    hra: Decimal = Decimal("0")
    pf_deduction: Decimal = Decimal("0")
    esi_deduction: Decimal = Decimal("0")
    pt_deduction: Decimal = Decimal("0")
    tds_deduction: Decimal = Decimal("0")
    net_salary: Decimal
    pan: str = ""
    pan_valid: bool = False
    low_confidence_fields: list[str] = Field(default_factory=list)
    field_confidence: dict[str, float] = Field(default_factory=dict)

    model_config = {"arbitrary_types_allowed": True}


class PayrollRow(BaseModel):
    employee_id: str
    employee_name: str
    period: str
    gross_salary: Decimal
    pf_applicable: bool = True
    esi_applicable: bool = False
    pan: str = ""
    pan_valid: bool = False

    model_config = {"arbitrary_types_allowed": True}


class GSTR2BRecord(BaseModel):
    """A single ITC record from GSTR-2B."""
    supplier_gstin: str
    invoice_number: str
    invoice_date: str
    taxable_value: Decimal
    igst: Decimal = Decimal("0")
    cgst: Decimal = Decimal("0")
    sgst: Decimal = Decimal("0")
    cess: Decimal = Decimal("0")
    itc_available: bool = True
    supplier_gstin_valid: bool = False

    model_config = {"arbitrary_types_allowed": True}


# ---------------------------------------------------------------------------
# Extraction result wrapper
# ---------------------------------------------------------------------------

@dataclass
class IngestResult:
    document_type: DocumentType
    source_hash: str
    records: list[Any] = field(default_factory=list)
    validation_errors: list[str] = field(default_factory=list)
    validation_warnings: list[str] = field(default_factory=list)
    low_confidence_fields: list[str] = field(default_factory=list)

    @property
    def is_valid(self) -> bool:
        return len(self.validation_errors) == 0

    def summary(self) -> dict:
        return {
            "document_type": self.document_type.value,
            "source_hash": self.source_hash,
            "record_count": len(self.records),
            "is_valid": self.is_valid,
            "error_count": len(self.validation_errors),
            "warning_count": len(self.validation_warnings),
            "low_confidence_field_count": len(self.low_confidence_fields),
        }


# ---------------------------------------------------------------------------
# Document classifier
# ---------------------------------------------------------------------------

def classify_document(path: Path) -> DocumentType:
    """Infer document type from file extension and name."""
    name = path.name.lower()
    suffix = path.suffix.lower()
    if suffix == ".json":
        if "gstr2b" in name or "2b" in name:
            return DocumentType.GSTR2B
        return DocumentType.GST_INVOICE
    if suffix == ".csv":
        return DocumentType.PAYROLL_CSV
    return DocumentType.UNKNOWN


# ---------------------------------------------------------------------------
# Main Ingestor
# ---------------------------------------------------------------------------

class DocumentIngestor:
    """
    Local-only business document extractor and validator.

    Usage::

        ingestor = DocumentIngestor()
        result = ingestor.ingest(Path("invoice.json"))
        if result.is_valid:
            invoice = result.records[0]
    """

    def __init__(
        self,
        correction_callback: Callable[[list[str], Any], None] | None = None,
    ) -> None:
        self._on_correction = correction_callback

    def ingest(self, path: Path) -> IngestResult:
        """Auto-classify and ingest a business document."""
        doc_type = classify_document(path)
        raw = path.read_bytes()
        source_hash = hashlib.sha256(raw).hexdigest()

        result = IngestResult(document_type=doc_type, source_hash=source_hash)

        if doc_type == DocumentType.GST_INVOICE:
            self._ingest_invoice_json(raw, result)
        elif doc_type == DocumentType.GSTR2B:
            self._ingest_gstr2b_json(raw, result)
        elif doc_type == DocumentType.PAYROLL_CSV:
            self._ingest_payroll_csv(raw, result)
        else:
            result.validation_errors.append(f"Unknown document type for: {path.name}")

        return result

    def ingest_dict(self, data: dict, doc_type: DocumentType) -> IngestResult:
        """Ingest from an already-parsed dict (e.g. from an API upload)."""
        raw = json.dumps(data, sort_keys=True).encode()
        source_hash = hashlib.sha256(raw).hexdigest()
        result = IngestResult(document_type=doc_type, source_hash=source_hash)

        if doc_type == DocumentType.GST_INVOICE:
            self._extract_invoice(data, result)
        elif doc_type == DocumentType.GSTR2B:
            self._extract_gstr2b(data, result)
        else:
            result.validation_warnings.append(f"ingest_dict: {doc_type.value} not yet supported")
        return result

    # ------------------------------------------------------------------
    # GST Invoice
    # ------------------------------------------------------------------

    def _ingest_invoice_json(self, raw: bytes, result: IngestResult) -> None:
        try:
            data = json.loads(raw)
        except Exception as exc:
            result.validation_errors.append(f"JSON parse error: {exc}")
            return
        self._extract_invoice(data, result)

    def _extract_invoice(self, data: dict, result: IngestResult) -> None:
        def _dec(v: Any) -> Decimal:
            try:
                return Decimal(str(v))
            except InvalidOperation:
                return Decimal("0")

        inv = GSTInvoice(
            irn=str(data.get("irn", "")),
            invoice_number=str(data.get("invoice_number", data.get("doc_no", ""))),
            invoice_date=str(data.get("invoice_date", data.get("doc_date", ""))),
            seller_gstin=str(data.get("seller_gstin", data.get("gstin", ""))),
            buyer_gstin=str(data.get("buyer_gstin", data.get("buyer_gstin", ""))),
            seller_name=str(data.get("seller_name", "")),
            buyer_name=str(data.get("buyer_name", "")),
            taxable_value=_dec(data.get("taxable_value", data.get("ass_val", 0))),
            cgst_rate=_dec(data.get("cgst_rate", 0)),
            sgst_rate=_dec(data.get("sgst_rate", 0)),
            igst_rate=_dec(data.get("igst_rate", 0)),
            cgst_amount=_dec(data.get("cgst_amount", 0)),
            sgst_amount=_dec(data.get("sgst_amount", 0)),
            igst_amount=_dec(data.get("igst_amount", 0)),
            total_tax=_dec(data.get("total_tax", 0)),
            invoice_total=_dec(data.get("invoice_total", data.get("tot_inv_val", 0))),
            hsn_code=str(data.get("hsn_code", "")),
            description=str(data.get("description", "")),
        )

        # --- GSTIN validation ---
        seller_valid, seller_msg = validate_gstin(inv.seller_gstin)
        inv.seller_gstin_valid = seller_valid
        if not seller_valid:
            result.validation_errors.append(f"Seller GSTIN invalid: {seller_msg}")

        if inv.buyer_gstin:
            buyer_valid, buyer_msg = validate_gstin(inv.buyer_gstin)
            inv.buyer_gstin_valid = buyer_valid
            if not buyer_valid:
                result.validation_errors.append(f"Buyer GSTIN invalid: {buyer_msg}")

        # --- Tax arithmetic ---
        effective_rate = inv.cgst_rate + inv.sgst_rate + inv.igst_rate
        if effective_rate > 0 and inv.total_tax > 0:
            ok, note = validate_tax_arithmetic(
                inv.taxable_value, effective_rate, inv.total_tax
            )
            inv.tax_arithmetic_valid = ok
            inv.tax_arithmetic_note = note
            if not ok:
                result.validation_errors.append(f"Invoice tax arithmetic: {note}")
        else:
            inv.tax_arithmetic_note = "Tax rate/amount not provided — arithmetic check skipped"

        # --- Confidence ---
        low_conf: list[str] = []
        for f_name in ("invoice_number", "invoice_date", "taxable_value"):
            val = getattr(inv, f_name, None)
            conf = 1.0 if val and str(val) not in ("", "0") else 0.5
            inv.field_confidence[f_name] = conf
            if conf < 0.80:
                low_conf.append(f_name)

        inv.low_confidence_fields = low_conf
        result.low_confidence_fields.extend(low_conf)
        result.records.append(inv)

        # --- Human-correction hook ---
        if low_conf and self._on_correction:
            self._on_correction(low_conf, inv)

    # ------------------------------------------------------------------
    # GSTR-2B
    # ------------------------------------------------------------------

    def _ingest_gstr2b_json(self, raw: bytes, result: IngestResult) -> None:
        try:
            data = json.loads(raw)
        except Exception as exc:
            result.validation_errors.append(f"JSON parse error: {exc}")
            return
        self._extract_gstr2b(data, result)

    def _extract_gstr2b(self, data: dict, result: IngestResult) -> None:
        # GSTR-2B structure varies; support both flat and nested formats
        entries = data.get("data", data.get("itcData", data.get("records", [])))
        if isinstance(data, list):
            entries = data

        for i, entry in enumerate(entries):
            def _dec(v: Any) -> Decimal:
                try:
                    return Decimal(str(v))
                except InvalidOperation:
                    return Decimal("0")

            gstin = str(entry.get("supplier_gstin", entry.get("sgstin", "")))
            valid, msg = validate_gstin(gstin)
            if not valid:
                result.validation_warnings.append(f"GSTR-2B record {i}: supplier GSTIN {msg}")

            rec = GSTR2BRecord(
                supplier_gstin=gstin,
                invoice_number=str(entry.get("invoice_number", entry.get("inv_no", ""))),
                invoice_date=str(entry.get("invoice_date", entry.get("inv_dt", ""))),
                taxable_value=_dec(entry.get("taxable_value", entry.get("txval", 0))),
                igst=_dec(entry.get("igst", entry.get("iamt", 0))),
                cgst=_dec(entry.get("cgst", entry.get("camt", 0))),
                sgst=_dec(entry.get("sgst", entry.get("samt", 0))),
                cess=_dec(entry.get("cess", entry.get("csamt", 0))),
                itc_available=bool(entry.get("itc_available", True)),
                supplier_gstin_valid=valid,
            )
            result.records.append(rec)

    # ------------------------------------------------------------------
    # Payroll CSV
    # ------------------------------------------------------------------

    def _ingest_payroll_csv(self, raw: bytes, result: IngestResult) -> None:
        text = raw.decode("utf-8", errors="replace")
        reader = csv.DictReader(io.StringIO(text))
        for i, row in enumerate(reader):
            try:
                pan = str(row.get("pan", "")).strip().upper()
                pan_valid = validate_pan(pan)[0] if pan else False

                def _dec(k: str) -> Decimal:
                    try:
                        return Decimal(str(row.get(k, 0)).replace(",", ""))
                    except InvalidOperation:
                        return Decimal("0")

                rec = PayrollRow(
                    employee_id=str(row.get("employee_id", row.get("emp_id", f"EMP{i:04d}"))),
                    employee_name=str(row.get("employee_name", row.get("name", ""))),
                    period=str(row.get("period", "")),
                    gross_salary=_dec("gross_salary"),
                    pf_applicable=str(row.get("pf_applicable", "true")).lower() == "true",
                    esi_applicable=str(row.get("esi_applicable", "false")).lower() == "true",
                    pan=pan,
                    pan_valid=pan_valid,
                )
                if pan and not pan_valid:
                    result.validation_warnings.append(f"Row {i}: invalid PAN {pan!r}")
                result.records.append(rec)
            except Exception as exc:
                result.validation_errors.append(f"CSV row {i} parse error: {exc}")
