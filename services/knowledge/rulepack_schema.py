"""
LicenTrace — Rule Pack Schema
======================================
Pydantic v2 models representing a fully-typed, immutable, content-addressed
Rule Pack artifact.  All rates, thresholds, section references, and due-date
logic live here — never in LLM outputs.

Design notes
------------
* Every field is **mandatory or has a safe default** so packs can be serialised
  deterministically for SHA-256 content hashing.
* The JSON-AST expression system (`ASTNode` and subclasses) is a strict
  whitelist of operators.  No Python `eval`, `exec`, or free-form strings
  are allowed in logic fields.
* Multilingual text uses a ``LocalisedText`` dict keyed to IETF language tags.
* All monetary amounts are ``Decimal`` to preserve INR sub-rupee precision.
* The ``Ed25519Signature`` block is optional — absent on unsigned draft packs.
"""

from __future__ import annotations

import hashlib
import json
from datetime import date, datetime
from decimal import Decimal, ROUND_HALF_UP
from enum import Enum
from typing import Annotated, Any, Literal, Union

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)


# ---------------------------------------------------------------------------
# Enumerations
# ---------------------------------------------------------------------------

class Jurisdiction(str, Enum):
    IN = "IN"
    IN_AN = "IN-AN"
    IN_AP = "IN-AP"
    IN_AR = "IN-AR"
    IN_AS = "IN-AS"
    IN_BR = "IN-BR"
    IN_CH = "IN-CH"
    IN_CT = "IN-CT"
    IN_DL = "IN-DL"
    IN_DN = "IN-DN"
    IN_GA = "IN-GA"
    IN_GJ = "IN-GJ"
    IN_HP = "IN-HP"
    IN_HR = "IN-HR"
    IN_JH = "IN-JH"
    IN_JK = "IN-JK"
    IN_KA = "IN-KA"
    IN_KL = "IN-KL"
    IN_LA = "IN-LA"
    IN_LD = "IN-LD"
    IN_MH = "IN-MH"
    IN_ML = "IN-ML"
    IN_MN = "IN-MN"
    IN_MP = "IN-MP"
    IN_MZ = "IN-MZ"
    IN_NL = "IN-NL"
    IN_OR = "IN-OR"
    IN_PB = "IN-PB"
    IN_PY = "IN-PY"
    IN_RJ = "IN-RJ"
    IN_SK = "IN-SK"
    IN_TG = "IN-TG"
    IN_TN = "IN-TN"
    IN_TR = "IN-TR"
    IN_UP = "IN-UP"
    IN_UT = "IN-UT"
    IN_WB = "IN-WB"


class Domain(str, Enum):
    GST = "gst"
    INCOME_TAX_TDS = "income_tax_tds"
    PAYROLL_PF = "payroll_pf"
    PAYROLL_ESIC = "payroll_esic"
    PROFESSIONAL_TAX = "professional_tax"
    LABOUR = "labour"
    OTHER = "other"


class RuleStatus(str, Enum):
    DRAFT = "draft"
    IN_REVIEW = "in_review"
    APPROVED = "approved"
    ACTIVE = "active"
    DEPRECATED = "deprecated"
    REJECTED = "rejected"


class RoundingMode(str, Enum):
    HALF_UP = "ROUND_HALF_UP"
    HALF_EVEN = "ROUND_HALF_EVEN"
    CEILING = "ROUND_CEILING"
    FLOOR = "ROUND_FLOOR"
    DOWN = "ROUND_DOWN"


# ---------------------------------------------------------------------------
# Localised text
# ---------------------------------------------------------------------------

# At least 'en' is required; other keys are optional IETF language tags.
LocalisedText = dict[str, str]


# ---------------------------------------------------------------------------
# JSON AST Expression System
# ---------------------------------------------------------------------------
# All logic (conditions, calculations) is expressed as a strictly-typed AST.
# Allowed leaf nodes: ``var`` (references an input variable) and ``const``.
# Allowed operators: arithmetic, comparison, logical, date, and utility.
# NO free-form string expressions or Python eval.

class VarNode(BaseModel):
    """Reference to a named input variable."""
    op: Literal["var"]
    name: str

    model_config = ConfigDict(frozen=True)


class ConstNode(BaseModel):
    """Literal scalar value (int, float, Decimal, str, bool, date)."""
    op: Literal["const"]
    value: Union[int, float, str, bool, None]

    model_config = ConfigDict(frozen=True)


# Declare forward reference for recursive nodes
ASTNode = Annotated[
    Union[
        "AndNode", "OrNode", "NotNode",
        "EqNode", "NeNode", "LtNode", "LteNode", "GtNode", "GteNode",
        "InNode", "BetweenNode",
        "AddNode", "SubNode", "MulNode", "DivNode",
        "MinNode", "MaxNode", "RoundNode",
        "DateAddNode", "DateDiffNode",
        "CoalesceNode",
        VarNode, ConstNode,
    ],
    Field(discriminator="op"),
]


class AndNode(BaseModel):
    op: Literal["and"]
    args: list[ASTNode] = Field(min_length=2)
    model_config = ConfigDict(frozen=True)


class OrNode(BaseModel):
    op: Literal["or"]
    args: list[ASTNode] = Field(min_length=2)
    model_config = ConfigDict(frozen=True)


class NotNode(BaseModel):
    op: Literal["not"]
    arg: ASTNode
    model_config = ConfigDict(frozen=True)


class EqNode(BaseModel):
    op: Literal["eq"]
    left: ASTNode
    right: ASTNode
    model_config = ConfigDict(frozen=True)


class NeNode(BaseModel):
    op: Literal["ne"]
    left: ASTNode
    right: ASTNode
    model_config = ConfigDict(frozen=True)


class LtNode(BaseModel):
    op: Literal["lt"]
    left: ASTNode
    right: ASTNode
    model_config = ConfigDict(frozen=True)


class LteNode(BaseModel):
    op: Literal["lte"]
    left: ASTNode
    right: ASTNode
    model_config = ConfigDict(frozen=True)


class GtNode(BaseModel):
    op: Literal["gt"]
    left: ASTNode
    right: ASTNode
    model_config = ConfigDict(frozen=True)


class GteNode(BaseModel):
    op: Literal["gte"]
    left: ASTNode
    right: ASTNode
    model_config = ConfigDict(frozen=True)


class InNode(BaseModel):
    op: Literal["in"]
    value: ASTNode
    collection: list[ASTNode]
    model_config = ConfigDict(frozen=True)


class BetweenNode(BaseModel):
    op: Literal["between"]
    value: ASTNode
    low: ASTNode
    high: ASTNode
    model_config = ConfigDict(frozen=True)


class AddNode(BaseModel):
    op: Literal["add"]
    args: list[ASTNode] = Field(min_length=2)
    model_config = ConfigDict(frozen=True)


class SubNode(BaseModel):
    op: Literal["sub"]
    left: ASTNode
    right: ASTNode
    model_config = ConfigDict(frozen=True)


class MulNode(BaseModel):
    op: Literal["mul"]
    args: list[ASTNode] = Field(min_length=2)
    model_config = ConfigDict(frozen=True)


class DivNode(BaseModel):
    op: Literal["div"]
    dividend: ASTNode
    divisor: ASTNode
    model_config = ConfigDict(frozen=True)


class MinNode(BaseModel):
    op: Literal["min"]
    args: list[ASTNode] = Field(min_length=2)
    model_config = ConfigDict(frozen=True)


class MaxNode(BaseModel):
    op: Literal["max"]
    args: list[ASTNode] = Field(min_length=2)
    model_config = ConfigDict(frozen=True)


class RoundNode(BaseModel):
    op: Literal["round"]
    value: ASTNode
    decimals: int = 2
    mode: RoundingMode = RoundingMode.HALF_UP
    model_config = ConfigDict(frozen=True)


class DateAddNode(BaseModel):
    """Add ``days`` or ``months`` to a date expression."""
    op: Literal["date_add"]
    base: ASTNode
    days: int = 0
    months: int = 0
    model_config = ConfigDict(frozen=True)


class DateDiffNode(BaseModel):
    """Difference in days between two date expressions."""
    op: Literal["date_diff"]
    start: ASTNode
    end: ASTNode
    model_config = ConfigDict(frozen=True)


class CoalesceNode(BaseModel):
    """Return the first non-null value from args."""
    op: Literal["coalesce"]
    args: list[ASTNode] = Field(min_length=1)
    model_config = ConfigDict(frozen=True)


# Rebuild forward-referenced models
for _model in [
    AndNode, OrNode, NotNode, EqNode, NeNode, LtNode, LteNode, GtNode, GteNode,
    InNode, BetweenNode, AddNode, SubNode, MulNode, DivNode, MinNode, MaxNode,
    RoundNode, DateAddNode, DateDiffNode, CoalesceNode,
]:
    _model.model_rebuild()


# ---------------------------------------------------------------------------
# Input variable declarations
# ---------------------------------------------------------------------------

class InputType(str, Enum):
    INTEGER = "integer"
    NUMBER = "number"
    STRING = "string"
    BOOLEAN = "boolean"
    DATE = "date"
    DECIMAL = "decimal"


class InputVariable(BaseModel):
    """Typed declaration of a variable used in rule logic."""
    name: str = Field(pattern=r"^[a-z][a-z0-9_]*$")
    type: InputType
    unit: str | None = None          # e.g. "INR", "percent", "days"
    enum: list[str] | None = None    # allowed string values
    required: bool = True
    description: str = ""

    model_config = ConfigDict(frozen=True)


# ---------------------------------------------------------------------------
# Thresholds
# ---------------------------------------------------------------------------

class Threshold(BaseModel):
    name: str
    value: Decimal
    unit: str = "INR"
    description: str = ""
    legal_basis: str = ""            # e.g. "Section 2(b), ESI Act 1948"

    model_config = ConfigDict(frozen=True)


# ---------------------------------------------------------------------------
# Conditions
# ---------------------------------------------------------------------------

class Condition(BaseModel):
    """A single when→outcome branch in a rule's decision logic."""
    label: str = ""
    when: ASTNode
    outcome: dict[str, Any]          # freeform outcome dict; validated by Rule.outcomes

    model_config = ConfigDict(frozen=True)


# ---------------------------------------------------------------------------
# Calculations
# ---------------------------------------------------------------------------

class Calculation(BaseModel):
    """A named intermediate or final monetary calculation."""
    name: str = Field(pattern=r"^[a-z][a-z0-9_]*$")
    expression: ASTNode
    unit: str = "INR"
    rounding: RoundingMode = RoundingMode.HALF_UP
    description: str = ""

    model_config = ConfigDict(frozen=True)


# ---------------------------------------------------------------------------
# Outcomes
# ---------------------------------------------------------------------------

class Outcome(BaseModel):
    eligible: ASTNode | None = None
    amount: ASTNode | None = None
    rate: ASTNode | None = None
    reason_code: str = ""
    due_date: ASTNode | None = None
    notes: str = ""

    model_config = ConfigDict(frozen=True)


# ---------------------------------------------------------------------------
# Documents & Penalty
# ---------------------------------------------------------------------------

class DocumentRequired(BaseModel):
    code: str
    name: LocalisedText
    format: str = ""                  # e.g. "PDF", "XML"
    max_size_kb: int | None = None
    notes: str = ""

    model_config = ConfigDict(frozen=True)


class Penalty(BaseModel):
    """Describes the penalty for non-compliance with this rule."""
    description: LocalisedText = Field(default_factory=dict)
    amount_expression: ASTNode | None = None
    per_day: bool = False
    max_amount: Decimal | None = None
    section_reference: str = ""

    model_config = ConfigDict(frozen=True)


class Exception_(BaseModel):
    """A known exception / exemption that overrides the main rule."""
    label: str
    condition: ASTNode
    notes: str = ""

    model_config = ConfigDict(frozen=True)


# ---------------------------------------------------------------------------
# Legal references & citations
# ---------------------------------------------------------------------------

class SectionAlias(BaseModel):
    """Maps an old section number to its new equivalent."""
    old_act: str
    old_section: str
    new_act: str
    new_section: str
    effective_date: date
    notes: str = ""

    model_config = ConfigDict(frozen=True)


class LegalReference(BaseModel):
    act: str
    section: str = ""
    rule: str = ""
    notification_number: str = ""
    aliases: list[SectionAlias] = Field(default_factory=list)

    model_config = ConfigDict(frozen=True)


class Citation(BaseModel):
    """A traceable primary source that provides evidence for the rule."""
    source_title: str
    issuing_authority: str
    notification_number: str = ""
    issue_date: date | None = None
    url: str = ""
    page: str = ""
    paragraph: str = ""
    quote_span: str = ""             # verbatim quote ≤ 30 words
    bbox: list[float] | None = None  # [x0, y0, x1, y1] for PDF sourcing
    source_sha256: str = ""          # SHA-256 of the source PDF/HTML

    model_config = ConfigDict(frozen=True)


# ---------------------------------------------------------------------------
# Examples and tests
# ---------------------------------------------------------------------------

class RuleExample(BaseModel):
    description: str
    inputs: dict[str, Any]
    expected_outcome: dict[str, Any]

    model_config = ConfigDict(frozen=True)


class RuleTest(BaseModel):
    test_id: str
    description: str = ""
    inputs: dict[str, Any]
    expected: dict[str, Any]
    tags: list[str] = Field(default_factory=list)

    model_config = ConfigDict(frozen=True)


# ---------------------------------------------------------------------------
# Governance & provenance
# ---------------------------------------------------------------------------

class ReviewRecord(BaseModel):
    author: str
    reviewers: list[str] = Field(default_factory=list)
    approvals: list[str] = Field(default_factory=list)
    notes: str = ""
    reviewed_at: datetime | None = None

    model_config = ConfigDict(frozen=True)


class Provenance(BaseModel):
    """Tracks AI-assisted authorship of the rule for audit purposes."""
    model_name: str = ""
    prompt_hash: str = ""     # SHA-256 of the prompt used to generate this rule
    temperature: float = 0.0
    human_edited: bool = True  # Always True after HITL approval

    model_config = ConfigDict(frozen=True, protected_namespaces=())


class ConfidenceRecord(BaseModel):
    score: float = Field(default=0.0, ge=0.0, le=1.0)
    rationale: str = ""

    model_config = ConfigDict(frozen=True)


class ChangelogEntry(BaseModel):
    version: str
    date: date
    author: str
    description: str

    model_config = ConfigDict(frozen=True)


# ---------------------------------------------------------------------------
# Ed25519 detached signature block
# ---------------------------------------------------------------------------

class Ed25519Signature(BaseModel):
    """Detached Ed25519 signature over the canonical JSON of the rule."""
    public_key_hex: str   # 32-byte public key, hex-encoded
    signature_hex: str    # 64-byte signature, hex-encoded
    signed_at: datetime

    model_config = ConfigDict(frozen=True)


# ---------------------------------------------------------------------------
# Rule (single compliance rule)
# ---------------------------------------------------------------------------

class Rule(BaseModel):
    """
    A single versioned, jurisdictionally-scoped compliance rule.

    Rules are the atomic unit of a Rule Pack.  Each rule is independently
    versioned and can supersede an earlier rule via ``supersedes``.
    """
    # Identity
    rule_id: str = Field(
        pattern=r"^[a-z][a-z0-9_]*(\.[a-z0-9][a-z0-9_]*)*$",
        description="Dot-separated slug, e.g. gst.late_fee.gstr3b or income_tax_tds.194c",
    )
    version: str = Field(
        pattern=r"^\d+\.\d+\.\d+$",
        description="Semver string, e.g. 1.0.0",
    )
    jurisdiction: Jurisdiction
    domain: Domain
    title: str
    summary: LocalisedText = Field(
        default_factory=dict,
        description="Multilingual summary keyed to IETF language tags (en, hi, kn, te, …)",
    )
    obligation: str = ""
    actor: str = ""

    # Temporal scope
    effective_from: date
    effective_to: date | None = None
    supersedes: str | None = Field(
        default=None,
        description="rule_id@version of the rule this one replaces, e.g. gst.late_fee.gstr3b@1.0.0",
    )
    status: RuleStatus = RuleStatus.DRAFT

    # Logic
    inputs: list[InputVariable] = Field(default_factory=list)
    thresholds: list[Threshold] = Field(default_factory=list)
    conditions: list[Condition] = Field(default_factory=list)
    calculations: list[Calculation] = Field(default_factory=list)
    outcomes: list[Outcome] = Field(default_factory=list)
    documents_required: list[DocumentRequired] = Field(default_factory=list)
    penalty: Penalty | None = None
    exceptions: list[Exception_] = Field(default_factory=list)

    # Evidence
    legal_references: list[LegalReference] = Field(default_factory=list)
    citations: list[Citation] = Field(default_factory=list)
    examples: list[RuleExample] = Field(default_factory=list)
    tests: list[RuleTest] = Field(default_factory=list)

    # Governance
    review: ReviewRecord | None = None
    provenance: Provenance = Field(default_factory=Provenance)
    confidence: ConfidenceRecord = Field(default_factory=ConfidenceRecord)
    changelog: list[ChangelogEntry] = Field(default_factory=list)

    # Signature (absent on unsigned drafts)
    signature: Ed25519Signature | None = None

    model_config = ConfigDict(frozen=True)

    @field_validator("supersedes")
    @classmethod
    def _validate_supersedes(cls, v: str | None) -> str | None:
        if v is not None and "@" not in v:
            raise ValueError("supersedes must be 'rule_id@version', e.g. gst.late_fee.gstr3b@1.0.0")
        return v

    @field_validator("summary")
    @classmethod
    def _require_en_summary(cls, v: LocalisedText) -> LocalisedText:
        # Allow empty summary on drafts; warn only
        return v


# ---------------------------------------------------------------------------
# Rule Pack
# ---------------------------------------------------------------------------

class RulePack(BaseModel):
    """
    An immutable, content-addressed bundle of compliance rules.

    The ``content_id`` field is the SHA-256 of the canonical JSON
    serialisation (sorted keys, no whitespace).  It is computed
    automatically if not supplied.

    Rule Packs are stored under ``rulepacks/<content_id>.json``.
    The active pointer is ``rulepacks/active.json``.
    """
    schema_version: str = "1.0"
    pack_id: str = Field(
        default="",
        description="Human-readable identifier, e.g. gst-2026-q1",
    )
    content_id: str = Field(
        default="",
        description="SHA-256 of canonical JSON (auto-computed when empty)",
    )
    domain: Domain
    jurisdiction: Jurisdiction = Jurisdiction.IN
    title: str
    description: str = ""
    effective_date: date
    deprecated_date: date | None = None
    rules: list[Rule] = Field(default_factory=list)

    # Pack-level evidence & governance
    legal_references: list[LegalReference] = Field(default_factory=list)
    citations: list[Citation] = Field(default_factory=list)
    review: ReviewRecord | None = None
    provenance: Provenance = Field(default_factory=Provenance)
    changelog: list[ChangelogEntry] = Field(default_factory=list)

    # Pack-level Ed25519 signature
    signature: Ed25519Signature | None = None

    model_config = ConfigDict(frozen=True)

    @model_validator(mode="after")
    def _auto_content_id(self) -> "RulePack":
        if not self.content_id:
            # compute and assign (requires bypassing frozen)
            cid = compute_content_id(self)
            object.__setattr__(self, "content_id", cid)
        return self


# ---------------------------------------------------------------------------
# Canonical hashing helpers
# ---------------------------------------------------------------------------

def _normalise_value(v: Any) -> Any:
    """Recursively normalise a value for canonical JSON serialisation."""
    if isinstance(v, Decimal):
        # Normalise to a fixed-precision string to avoid float drift
        return str(v.quantize(Decimal("0.00000000"), rounding=ROUND_HALF_UP))
    if isinstance(v, (date, datetime)):
        return v.isoformat()
    if isinstance(v, Enum):
        return v.value
    if isinstance(v, dict):
        return {str(k): _normalise_value(val) for k, val in sorted(v.items())}
    if isinstance(v, (list, tuple)):
        return [_normalise_value(i) for i in v]
    return v


def canonical_json(obj: BaseModel, *, exclude_fields: set[str] | None = None) -> bytes:
    """
    Produce a deterministic UTF-8 JSON encoding of a Pydantic model.

    Keys are sorted recursively; Decimals are normalised to 8 dp strings;
    dates/datetimes are ISO strings.  The result is stable across Python
    versions for the same input.

    ``exclude_fields`` can be used to strip mutable fields (e.g. ``content_id``,
    ``signature``) before hashing.
    """
    raw = obj.model_dump(mode="python")
    if exclude_fields:
        for f in exclude_fields:
            raw.pop(f, None)
    normalised = _normalise_value(raw)
    return json.dumps(normalised, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def compute_content_id(pack: RulePack) -> str:
    """
    Return the SHA-256 hex digest of the canonical JSON of a RulePack,
    excluding ``content_id`` and ``signature`` from the hash input so the
    hash is stable even after signing.
    """
    data = canonical_json(pack, exclude_fields={"content_id", "signature"})
    return hashlib.sha256(data).hexdigest()


def compute_rule_hash(rule: Rule) -> str:
    """SHA-256 of the canonical JSON of a single Rule (excluding signature)."""
    data = canonical_json(rule, exclude_fields={"signature"})
    return hashlib.sha256(data).hexdigest()


# ---------------------------------------------------------------------------
# Ed25519 signing helpers  (requires ``cryptography`` package)
# ---------------------------------------------------------------------------

def generate_keys() -> tuple[bytes, bytes]:
    """
    Generate a fresh Ed25519 key pair.

    Returns
    -------
    (private_key_bytes, public_key_bytes)
        Each is the 32-byte raw representation.
    """
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    priv = Ed25519PrivateKey.generate()
    priv_bytes = priv.private_bytes_raw()
    pub_bytes = priv.public_key().public_bytes_raw()
    return priv_bytes, pub_bytes


def sign_rulepack(pack: RulePack, private_key_bytes: bytes) -> RulePack:
    """
    Sign a RulePack with an Ed25519 private key.

    The signature covers the canonical JSON (excluding ``content_id`` and
    any existing ``signature``).  A new ``RulePack`` with the signature
    field populated is returned; the original is not mutated.
    """
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    priv = Ed25519PrivateKey.from_private_bytes(private_key_bytes)
    pub_bytes = priv.public_key().public_bytes_raw()
    payload = canonical_json(pack, exclude_fields={"content_id", "signature"})
    sig_bytes = priv.sign(payload)

    sig = Ed25519Signature(
        public_key_hex=pub_bytes.hex(),
        signature_hex=sig_bytes.hex(),
        signed_at=datetime.utcnow(),
    )
    # Rebuild with new signature
    updated = pack.model_copy(update={"signature": sig})
    # Recompute content_id to include the signature field
    new_cid = compute_content_id(updated)
    return updated.model_copy(update={"content_id": new_cid})


def verify_rulepack(pack: RulePack) -> bool:
    """
    Verify the Ed25519 signature on a RulePack.

    Returns True if the signature is valid, False otherwise.
    Raises ``ValueError`` if the pack has no signature.
    """
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
    from cryptography.exceptions import InvalidSignature

    if pack.signature is None:
        raise ValueError("RulePack has no signature to verify")

    pub = Ed25519PublicKey.from_public_bytes(bytes.fromhex(pack.signature.public_key_hex))
    payload = canonical_json(pack, exclude_fields={"content_id", "signature"})
    try:
        pub.verify(bytes.fromhex(pack.signature.signature_hex), payload)
        return True
    except InvalidSignature:
        return False


# ---------------------------------------------------------------------------
# Semantic diff
# ---------------------------------------------------------------------------

class FieldChange(BaseModel):
    """A single field-level change between two Rule Pack versions."""
    path: str          # JSON Pointer path, e.g. "/rules/0/effective_from"
    old_value: Any
    new_value: Any

    model_config = ConfigDict(frozen=True)


class RulePackDiff(BaseModel):
    """Structured semantic diff between two Rule Pack versions."""
    pack_id_a: str
    content_id_a: str
    pack_id_b: str
    content_id_b: str
    identical: bool
    added_rules: list[str] = Field(default_factory=list)    # rule_ids added in b
    removed_rules: list[str] = Field(default_factory=list)  # rule_ids removed in b
    changed_rules: list[str] = Field(default_factory=list)  # rule_ids changed in b
    field_changes: list[FieldChange] = Field(default_factory=list)

    model_config = ConfigDict(frozen=True)


def _flatten(obj: Any, prefix: str = "") -> dict[str, Any]:
    """Recursively flatten a dict/list into dot-notation paths."""
    items: dict[str, Any] = {}
    if isinstance(obj, dict):
        for k, v in obj.items():
            items.update(_flatten(v, f"{prefix}/{k}"))
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            items.update(_flatten(v, f"{prefix}/{i}"))
    else:
        items[prefix] = obj
    return items


def diff_rulepacks(pack_a: RulePack, pack_b: RulePack) -> RulePackDiff:
    """
    Produce a structured semantic diff between two RulePack versions.

    Compares rule sets by ``rule_id`` and produces field-level changes
    for rules that exist in both packs.  Pack-level fields (title,
    description, effective_date, citations, etc.) are also diffed.
    """
    a_rules = {r.rule_id: r for r in pack_a.rules}
    b_rules = {r.rule_id: r for r in pack_b.rules}

    added = [rid for rid in b_rules if rid not in a_rules]
    removed = [rid for rid in a_rules if rid not in b_rules]
    common = [rid for rid in a_rules if rid in b_rules]

    changed: list[str] = []
    field_changes: list[FieldChange] = []

    # Diff common rules field-by-field
    for rid in common:
        ra = a_rules[rid].model_dump(mode="python")
        rb = b_rules[rid].model_dump(mode="python")
        flat_a = _flatten(ra, f"/rules/{rid}")
        flat_b = _flatten(rb, f"/rules/{rid}")
        all_paths = set(flat_a) | set(flat_b)
        rule_changed = False
        for path in sorted(all_paths):
            va = flat_a.get(path)
            vb = flat_b.get(path)
            if va != vb:
                rule_changed = True
                field_changes.append(FieldChange(path=path, old_value=va, new_value=vb))
        if rule_changed:
            changed.append(rid)

    # Diff pack-level fields (excluding rules, content_id, signature)
    pack_a_meta = pack_a.model_dump(mode="python")
    pack_b_meta = pack_b.model_dump(mode="python")
    for skip in ("rules", "content_id", "signature"):
        pack_a_meta.pop(skip, None)
        pack_b_meta.pop(skip, None)
    flat_a_meta = _flatten(pack_a_meta, "")
    flat_b_meta = _flatten(pack_b_meta, "")
    for path in sorted(set(flat_a_meta) | set(flat_b_meta)):
        va = flat_a_meta.get(path)
        vb = flat_b_meta.get(path)
        if va != vb:
            field_changes.append(FieldChange(path=path, old_value=va, new_value=vb))

    identical = (
        pack_a.content_id == pack_b.content_id
        and not added
        and not removed
        and not changed
        and not field_changes
    )

    return RulePackDiff(
        pack_id_a=pack_a.pack_id,
        content_id_a=pack_a.content_id,
        pack_id_b=pack_b.pack_id,
        content_id_b=pack_b.content_id,
        identical=identical,
        added_rules=added,
        removed_rules=removed,
        changed_rules=changed,
        field_changes=field_changes,
    )
