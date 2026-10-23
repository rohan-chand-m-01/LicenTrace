"""
LicenTrace — IRDA Delta Extractor (Phase 5 upgrade)
=============================================================
Phase 5 additions
-----------------
* ``NotificationParser`` — splits a notification text into typed structural
  sections (notification_number, preamble, operative_clauses, schedules,
  provisos, effective_date) with confidence scores.
* ``SectionHasher`` — hashes each section so re-ingesting an updated
  notification only reprocesses modified clauses.
* Amendment keyword detection: substituted, inserted, omitted, with effect from.
* Backwards-compatible ``DeltaExtractor`` (existing callers unchanged).
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from datetime import date
from typing import Any


# ---------------------------------------------------------------------------
# Amendment keyword patterns
# ---------------------------------------------------------------------------

_AMENDMENT_KEYWORDS = [
    "substituted", "inserted", "omitted", "deleted",
    "with effect from", "shall be replaced", "amended to read",
    "shall stand amended", "hereby amended", "inserted after",
    "substituted by", "omitted by", "w.e.f.",
]

_AMENDMENT_RE = re.compile(
    r"\b(" + "|".join(re.escape(k) for k in _AMENDMENT_KEYWORDS) + r")\b",
    re.IGNORECASE,
)

# Notification number patterns for common Indian regulatory bodies
_NOTIF_NUM_RE = re.compile(
    r"(?:Notification\s+No\.?|Circular\s+No\.?|S\.O\.\s*|G\.S\.R\.\s*|F\.No\.)"
    r"\s*([\w\d\-/\(\)\.]+)",
    re.IGNORECASE,
)

# Effective date patterns — covers multiple Indian text formats
_EFFECTIVE_DATE_RE = re.compile(
    r"(?:with\s+effect\s+from|effective\s+from|w\.e\.f\.)\s+"
    r"(?:the\s+)?"
    r"(\d{1,2}(?:st|nd|rd|th)?\s+(?:day\s+of\s+)?\w+\s+\d{4}"
    r"|\d{1,2}[/-]\d{1,2}[/-]\d{2,4})",
    re.IGNORECASE,
)

# Section splitters
_PREAMBLE_END_RE = re.compile(
    r"(?:NOW,?\s+THEREFORE|HEREBY\s+NOTIF(?:Y|IES)|In\s+exercise\s+of)",
    re.IGNORECASE,
)
_SCHEDULE_RE = re.compile(r"\bSCHEDULE\b", re.IGNORECASE)
_PROVISO_RE = re.compile(r"\bProvided\s+that\b", re.IGNORECASE)


# ---------------------------------------------------------------------------
# Data classes
# ---------------------------------------------------------------------------

@dataclass
class NotificationSection:
    """A typed structural section of a notification."""
    section_type: str          # "preamble" | "operative" | "schedule" | "proviso" | "other"
    text: str
    section_hash: str = ""
    confidence: float = 1.0
    page_hint: int = 0         # page number from source doc (0 if unknown)

    def __post_init__(self) -> None:
        if not self.section_hash:
            self.section_hash = _hash_section(self.text)


@dataclass
class ParsedNotification:
    """Fully parsed regulatory notification."""
    notification_number: str = ""
    issue_date: str = ""
    effective_date: str = ""
    authority: str = ""
    preamble: str = ""
    operative_clauses: list[str] = field(default_factory=list)
    schedules: list[str] = field(default_factory=list)
    provisos: list[str] = field(default_factory=list)
    amendment_keywords_found: list[str] = field(default_factory=list)
    sections: list[NotificationSection] = field(default_factory=list)
    confidence: float = 1.0
    parse_warnings: list[str] = field(default_factory=list)

    def all_section_hashes(self) -> dict[str, str]:
        """Return {section_type+index: hash} for change-detection diffing."""
        return {
            f"{s.section_type}_{i}": s.section_hash
            for i, s in enumerate(self.sections)
        }


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _hash_section(text: str) -> str:
    normalised = re.sub(r"\s+", " ", text.strip().lower())
    return hashlib.sha256(normalised.encode("utf-8")).hexdigest()


def _normalise_date(raw: str) -> str:
    """Best-effort ISO date normalisation from various Indian text formats."""
    raw = raw.strip()
    # Strip "day of" artefact: "1st day of January 2026" -> "1st January 2026"
    raw = re.sub(r"\s+day\s+of\s+", " ", raw, flags=re.IGNORECASE).strip()
    # Already ISO
    if re.match(r"\d{4}-\d{2}-\d{2}", raw):
        return raw
    # dd/mm/yyyy or dd-mm-yyyy
    m = re.match(r"(\d{1,2})[/-](\d{1,2})[/-](\d{2,4})", raw)
    if m:
        d, mo, y = m.groups()
        if len(y) == 2:
            y = "20" + y
        return f"{y}-{int(mo):02d}-{int(d):02d}"
    # "1st September 2014" or "1st January 2026" style
    month_map = {
        "january": "01", "february": "02", "march": "03", "april": "04",
        "may": "05", "june": "06", "july": "07", "august": "08",
        "september": "09", "october": "10", "november": "11", "december": "12",
    }
    m2 = re.match(
        r"(\d{1,2})(?:st|nd|rd|th)?\s+(\w+)\s+(\d{4})", raw, re.IGNORECASE
    )
    if m2:
        d, mon, y = m2.groups()
        mo = month_map.get(mon.lower(), "01")
        return f"{y}-{mo}-{int(d):02d}"
    return raw


# ---------------------------------------------------------------------------
# Notification Parser
# ---------------------------------------------------------------------------

class NotificationParser:
    """
    Parse a raw regulatory notification text into structured sections.

    Usage::

        parser = NotificationParser()
        result = parser.parse(notification_text)
        print(result.notification_number)
        print(result.effective_date)
    """

    def parse(self, text: str, page_hint: int = 0) -> ParsedNotification:
        result = ParsedNotification()

        # --- Extract notification number ---
        m = _NOTIF_NUM_RE.search(text)
        if m:
            result.notification_number = m.group(0).strip()
        else:
            result.parse_warnings.append("notification_number not found")

        # --- Extract effective date ---
        m_date = _EFFECTIVE_DATE_RE.search(text)
        if m_date:
            result.effective_date = _normalise_date(m_date.group(1))
            result.confidence = 0.95
        else:
            # try a plain date near the start
            early_text = text[:500]
            date_m = re.search(r"\b(\d{1,2})[/-](\d{1,2})[/-](\d{4})\b", early_text)
            if date_m:
                d, mo, y = date_m.groups()
                result.issue_date = f"{y}-{int(mo):02d}-{int(d):02d}"
            result.confidence = 0.70
            result.parse_warnings.append("effective_date not found — using issue_date heuristic")

        # --- Amendment keywords ---
        found_kw = sorted({m.group(0).lower() for m in _AMENDMENT_RE.finditer(text)})
        result.amendment_keywords_found = found_kw

        # --- Split into structural sections ---
        sections = self._split_sections(text, page_hint)
        result.sections = sections

        # --- Populate convenience fields ---
        for sec in sections:
            if sec.section_type == "preamble":
                result.preamble = sec.text
            elif sec.section_type == "operative":
                result.operative_clauses.append(sec.text)
            elif sec.section_type == "schedule":
                result.schedules.append(sec.text)
            elif sec.section_type == "proviso":
                result.provisos.append(sec.text)

        return result

    def _split_sections(self, text: str, page_hint: int) -> list[NotificationSection]:
        sections: list[NotificationSection] = []
        paragraphs = [p.strip() for p in re.split(r"\n{2,}", text) if p.strip()]

        current_type = "preamble"
        current_paras: list[str] = []

        def _flush():
            if current_paras:
                combined = "\n\n".join(current_paras)
                sections.append(NotificationSection(
                    section_type=current_type,
                    text=combined,
                    confidence=0.9,
                    page_hint=page_hint,
                ))

        for para in paragraphs:
            if _SCHEDULE_RE.search(para[:60]):
                _flush()
                current_type = "schedule"
                current_paras = [para]
            elif _PROVISO_RE.search(para[:60]):
                _flush()
                current_type = "proviso"
                current_paras = [para]
            elif _PREAMBLE_END_RE.search(para[:120]) and current_type == "preamble":
                _flush()
                current_type = "operative"
                current_paras = [para]
            else:
                current_paras.append(para)

        _flush()

        # If we got nothing meaningful, treat whole text as one operative block
        if not sections:
            sections.append(NotificationSection(
                section_type="operative",
                text=text.strip(),
                confidence=0.6,
                page_hint=page_hint,
            ))

        return sections


# ---------------------------------------------------------------------------
# Section Hasher & Differ
# ---------------------------------------------------------------------------

class SectionHasher:
    """
    Hash-index a ParsedNotification's sections for incremental re-ingestion.

    On re-ingest, only sections whose hash has changed are reprocessed,
    saving significant computation and LLM token cost.
    """

    def build_index(self, notif: ParsedNotification) -> dict[str, str]:
        """Return {section_key: section_hash} index."""
        return notif.all_section_hashes()

    def diff(
        self,
        old_index: dict[str, str],
        new_index: dict[str, str],
    ) -> dict[str, Any]:
        """
        Compare two section hash indexes.

        Returns::

            {
                "added":   [section_keys],
                "removed": [section_keys],
                "changed": [section_keys],
                "unchanged": [section_keys],
            }
        """
        old_keys = set(old_index)
        new_keys = set(new_index)
        added = sorted(new_keys - old_keys)
        removed = sorted(old_keys - new_keys)
        common = old_keys & new_keys
        changed = sorted(k for k in common if old_index[k] != new_index[k])
        unchanged = sorted(k for k in common if old_index[k] == new_index[k])
        return {
            "added": added,
            "removed": removed,
            "changed": changed,
            "unchanged": unchanged,
        }


# ---------------------------------------------------------------------------
# Original DeltaExtractor — backwards-compatible (unchanged public API)
# ---------------------------------------------------------------------------

class DeltaExtractor:
    """
    Compares portal regulation snapshots and builds change summaries.
    Original API unchanged; Phase 5 helpers available as class attributes.
    """

    parser = NotificationParser()
    hasher = SectionHasher()

    def extract_changed_regulations(
        self, old_content: dict, new_content: dict
    ) -> list[str]:
        old_regs = {r["id"]: r for r in old_content.get("regulations", [])}
        new_regs = {r["id"]: r for r in new_content.get("regulations", [])}
        changed = []
        for reg_id, new_reg in new_regs.items():
            old_reg = old_regs.get(reg_id)
            if old_reg is None or old_reg != new_reg:
                changed.append(reg_id)
        return changed

    def build_delta_summary(
        self,
        old_content: dict,
        new_content: dict,
        changed_ids: list[str],
    ) -> dict:
        old_regs = {r["id"]: r for r in old_content.get("regulations", [])}
        new_regs = {r["id"]: r for r in new_content.get("regulations", [])}
        changes: list[dict[str, Any]] = []
        for reg_id in changed_ids:
            old_reg = old_regs.get(reg_id, {})
            new_reg = new_regs.get(reg_id, {})
            for key in sorted(set(old_reg.keys()) | set(new_reg.keys())):
                if old_reg.get(key) != new_reg.get(key):
                    impact = "financial" if key in {"value", "unit"} else "procedural"
                    changes.append({
                        "regulation_id": reg_id,
                        "field_changed": key,
                        "old_value": old_reg.get(key),
                        "new_value": new_reg.get(key),
                        "impact_category": impact,
                        # Phase 5 addition: record quote_span & page if present
                        "quote_span": new_reg.get("quote_span", ""),
                        "page": new_reg.get("page", 0),
                        "section": new_reg.get("section", ""),
                        "notification_number": new_reg.get("notification_number", ""),
                    })
        return {"changes": changes}

    def update_obligation_graph(
        self, delta_summary: dict, graph_builder
    ) -> list[str]:
        updated_nodes: list[str] = []
        for change in delta_summary.get("changes", []):
            result = graph_builder.update_node_from_portal(
                change["regulation_id"], change["new_value"]
            )
            if result and result.get("node_id"):
                updated_nodes.append(result["node_id"])
        return sorted(set(updated_nodes))

    # ------------------------------------------------------------------
    # Phase 5 — notification-level parsing helpers
    # ------------------------------------------------------------------

    def parse_notification_text(
        self, text: str, page_hint: int = 0
    ) -> ParsedNotification:
        """Parse a raw notification text into structured sections."""
        return self.parser.parse(text, page_hint=page_hint)

    def diff_notification_sections(
        self,
        old_notif: ParsedNotification,
        new_notif: ParsedNotification,
    ) -> dict[str, Any]:
        """Diff two versions of a notification at the section level."""
        old_idx = self.hasher.build_index(old_notif)
        new_idx = self.hasher.build_index(new_notif)
        return self.hasher.diff(old_idx, new_idx)
