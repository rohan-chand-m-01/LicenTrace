"""
DPDP Vault Manager — Phase 4 Enhanced
========================================
Phase 4 adds:
* ``redact_pii(text_or_dict)`` — deterministic PII redaction before anything
  is logged or sent outside the local trust boundary.
* ``wrap_document_safe(text)`` — XML delimiter + instruction-hierarchy
  guardrails around untrusted document text (re-exported from llm_provider).

PII patterns covered
--------------------
* Indian PAN:               [A-Z]{5}[0-9]{4}[A-Z]          → [REDACTED_PAN]
* 12-digit government IDs:  Aadhaar pattern                  → [REDACTED_GOVT_ID]
* GSTIN:                    15-char alphanum (optional)       → [REDACTED_GSTIN]
* Indian mobile numbers:    +91 or 0-prefixed 10-digit        → [REDACTED_PHONE]
* Bank account numbers:     9-18 digit sequences             → [REDACTED_BANK_ACC]
* IFSC codes:               [A-Z]{4}0[A-Z0-9]{6}            → [REDACTED_IFSC]
* Email addresses:                                            → [REDACTED_EMAIL]

Existing methods (tokenize_pii, detokenize, scrub_business_data,
get_scrubbed_payroll_summary) are preserved unchanged.
"""

from __future__ import annotations

import re
from typing import Any

from cryptography.fernet import Fernet
from sqlalchemy import select

from services.api.config import settings
from services.api.database import VaultToken

# ---------------------------------------------------------------------------
# PII regex patterns
# ---------------------------------------------------------------------------

_PII_PATTERNS: list[tuple[re.Pattern, str]] = [
    # Indian PAN  (e.g. ABCDE1234F)
    (re.compile(r"\b[A-Z]{5}[0-9]{4}[A-Z]\b"), "[REDACTED_PAN]"),
    # GSTIN (15-char: 2-digit state + PAN + 1 char + 1 digit + 1 char)
    (re.compile(r"\b[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][0-9A-Z]Z[0-9A-Z]\b"), "[REDACTED_GSTIN]"),
    # Aadhaar / 12-digit govt ID (spaced or unspaced)
    (re.compile(r"\b[2-9]{1}[0-9]{3}[\s\-]?[0-9]{4}[\s\-]?[0-9]{4}\b"), "[REDACTED_GOVT_ID]"),
    # Indian mobile +91 or 0 prefix
    (re.compile(r"(\+91[\s\-]?)?[6-9][0-9]{9}\b"), "[REDACTED_PHONE]"),
    # IFSC codes
    (re.compile(r"\b[A-Z]{4}0[A-Z0-9]{6}\b"), "[REDACTED_IFSC]"),
    # Bank account numbers (9-18 consecutive digits, not already a phone/govt ID)
    (re.compile(r"\b[0-9]{9,18}\b"), "[REDACTED_BANK_ACC]"),
    # Email addresses
    (re.compile(r"\b[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}\b"), "[REDACTED_EMAIL]"),
]

# Fields in dicts that are always redacted regardless of value
_SENSITIVE_DICT_KEYS = frozenset({
    "pan", "gstin", "aadhaar", "bank_account", "bank_acc", "ifsc",
    "mobile", "phone", "email", "account_number", "password", "api_key",
    "vault_encryption_key", "clerk_secret_key", "groq_api_key",
    "gemini_api_key", "openrouter_api_key",
})


def redact_pii(value: Any, *, redact_gstin: bool = True) -> Any:
    """
    Deterministically redact PII from a string or nested dict/list.

    Parameters
    ----------
    value:
        A ``str``, ``dict``, ``list``, or any primitive.  For dicts, known
        sensitive key names are fully replaced; for strings, all PII patterns
        are substituted.
    redact_gstin:
        If False, GSTIN values are left intact (useful for compliance lookups
        that explicitly need the GSTIN).

    Returns
    -------
    A new value with all PII replaced by placeholder tokens.  The original
    object is never mutated.
    """
    if isinstance(value, str):
        return _redact_string(value, redact_gstin=redact_gstin)
    if isinstance(value, dict):
        return _redact_dict(value, redact_gstin=redact_gstin)
    if isinstance(value, list):
        return [redact_pii(item, redact_gstin=redact_gstin) for item in value]
    return value  # int, float, bool, None — pass through


def _redact_string(text: str, *, redact_gstin: bool = True) -> str:
    result = text
    for pattern, replacement in _PII_PATTERNS:
        if not redact_gstin and replacement == "[REDACTED_GSTIN]":
            continue
        result = pattern.sub(replacement, result)
    return result


def _redact_dict(obj: dict, *, redact_gstin: bool = True) -> dict:
    out: dict = {}
    for k, v in obj.items():
        if k.lower() in _SENSITIVE_DICT_KEYS:
            # Always fully mask known sensitive keys
            if isinstance(v, str) and v:
                out[k] = "[REDACTED]"
            else:
                out[k] = v  # None / empty stays as-is
        else:
            out[k] = redact_pii(v, redact_gstin=redact_gstin)
    return out


# ---------------------------------------------------------------------------
# Prompt-injection guardrail (re-exported for convenience)
# ---------------------------------------------------------------------------

def wrap_document_safe(text: str) -> str:
    """
    Wrap untrusted document text in strict XML delimiters with
    instruction-hierarchy guardrails to prevent prompt injection.
    """
    from services.knowledge.llm_provider import wrap_document_safe as _wrap
    return _wrap(text)


# ---------------------------------------------------------------------------
# Vault Manager (existing logic — unchanged public API)
# ---------------------------------------------------------------------------

class FederatedVaultManager:
    def __init__(self) -> None:
        key = settings.vault_encryption_key
        if not key:
            key = Fernet.generate_key().decode("utf-8")
        self.fernet = Fernet(key.encode("utf-8"))

    async def tokenize_pii(
        self, business_id: str, data_type: str, raw_value: str, db_session
    ) -> str:
        encrypted = self.fernet.encrypt(raw_value.encode("utf-8")).decode("utf-8")
        token = f"TOK_{business_id.replace('-', '')[:6]}_{data_type}"
        db_session.add(
            VaultToken(
                business_id=business_id,
                token=token,
                data_type=data_type,
                encrypted_value=encrypted,
            )
        )
        await db_session.commit()
        return token

    async def detokenize(self, token: str, db_session) -> str:
        item = await db_session.scalar(
            select(VaultToken).where(VaultToken.token == token).limit(1)
        )
        if not item:
            raise ValueError("Token not found")
        return self.fernet.decrypt(item.encrypted_value.encode("utf-8")).decode("utf-8")

    def scrub_business_data(self, business_profile: dict) -> dict:
        copy = dict(business_profile)
        copy["gstin"] = "GST_REGISTERED" if copy.get("gstin") else "NOT_ON_FILE"
        copy["pan"] = "PAN_ON_FILE" if copy.get("pan") else "NOT_ON_FILE"
        turnover = float(copy.get("annual_turnover") or 0)
        if turnover < 2_000_000:
            copy["annual_turnover"] = "TURNOVER_RANGE_0_TO_20L"
        elif turnover < 10_000_000:
            copy["annual_turnover"] = "TURNOVER_RANGE_20L_TO_1CR"
        else:
            copy["annual_turnover"] = "TURNOVER_RANGE_1CR_PLUS"
        return copy

    def get_scrubbed_payroll_summary(self, employees: list) -> dict:
        if not employees:
            return {
                "avg_salary": 0,
                "employee_count": 0,
                "pf_applicable_count": 0,
                "esi_applicable_count": 0,
            }
        salaries = [float(e.get("salary", 0)) for e in employees]
        pf_count = len(employees)
        esi_count = sum(1 for s in salaries if s <= 21000)
        return {
            "avg_salary": round(sum(salaries) / len(salaries), 2),
            "employee_count": len(employees),
            "pf_applicable_count": pf_count,
            "esi_applicable_count": esi_count,
        }
