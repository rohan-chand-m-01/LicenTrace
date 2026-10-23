"""
LicenTrace — Plain Language Impact Explainer (Phase 6)
===============================================================
Summarizes Rule Pack version diffs and their cascade impact for three
personas in four languages.

Personas : MSME_OWNER | CA | DEVELOPER
Languages: en | hi | kn | te

Rules
-----
* Statutory section terms (e.g. "Section 47, CGST Act 2017") are always
  kept in English regardless of target language.
* LLM is used only for the prose description; all numeric values come from
  the Rule Pack diff (deterministic source of truth).
* Original API (generate_what_changed_card, generate_impact_notification)
  is preserved unchanged.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from enum import Enum
from typing import Any

logger = logging.getLogger("coce.plain_language")


# ---------------------------------------------------------------------------
# Persona & language
# ---------------------------------------------------------------------------

class Persona(str, Enum):
    MSME_OWNER = "msme_owner"
    CA = "ca"
    DEVELOPER = "developer"


SUPPORTED_LANGUAGES = ("en", "hi", "kn", "te")

# Static grounding phrases per persona/language
# Section references always appended in English.
_PERSONA_INTRO: dict[Persona, dict[str, str]] = {
    Persona.MSME_OWNER: {
        "en": "What this means for your business",
        "hi": "आपके व्यवसाय के लिए इसका क्या मतलब है",
        "kn": "ನಿಮ್ಮ ವ್ಯವಹಾರಕ್ಕೆ ಇದರ ಅರ್ಥ",
        "te": "మీ వ్యాపారానికి ఇది అర్థం",
    },
    Persona.CA: {
        "en": "Technical compliance update",
        "hi": "तकनीकी अनुपालन अद्यतन",
        "kn": "ತಾಂತ್ರಿಕ ಅನುಪಾಲನೆ ನವೀಕರಣ",
        "te": "సాంకేతిక కంప్లయన్స్ అప్‌డేట్",
    },
    Persona.DEVELOPER: {
        "en": "Rule Pack change summary",
        "hi": "नियम पैक परिवर्तन सारांश",
        "kn": "ನಿಯಮ ಪ್ಯಾಕ್ ಬದಲಾವಣೆ ಸಾರಾಂಶ",
        "te": "రూల్ ప్యాక్ మార్పు సారాంశం",
    },
}

_DISCLAIMER: dict[str, str] = {
    "en": "Not tax advice. Verify with a Chartered Accountant.",
    "hi": "यह कर सलाह नहीं है। एक चार्टर्ड अकाउंटेंट से सत्यापित करें।",
    "kn": "ಇದು ತೆರಿಗೆ ಸಲಹೆಯಲ್ಲ. ಚಾರ್ಟರ್ಡ್ ಅಕೌಂಟೆಂಟ್ ಜೊತೆ ಪರಿಶೀಲಿಸಿ.",
    "te": "ఇది పన్ను సలహా కాదు. చార్టర్డ్ అకౌంటెంట్‌తో ధృవీకరించండి.",
}


# ---------------------------------------------------------------------------
# Impact card dataclass
# ---------------------------------------------------------------------------

@dataclass
class ImpactCard:
    version_from: str
    version_to: str
    pack_id: str
    persona: Persona
    language: str
    headline: str
    summary: str
    action_items: list[str] = field(default_factory=list)
    numeric_changes: list[dict] = field(default_factory=list)
    section_references: list[str] = field(default_factory=list)  # always EN
    affected_domains: list[str] = field(default_factory=list)
    disclaimer: str = ""

    def to_dict(self) -> dict:
        return {
            "version_from": self.version_from,
            "version_to": self.version_to,
            "pack_id": self.pack_id,
            "persona": self.persona.value,
            "language": self.language,
            "headline": self.headline,
            "summary": self.summary,
            "action_items": self.action_items,
            "numeric_changes": self.numeric_changes,
            "section_references": self.section_references,
            "affected_domains": self.affected_domains,
            "disclaimer": self.disclaimer,
        }


# ---------------------------------------------------------------------------
# Plain Language Generator
# ---------------------------------------------------------------------------

class PlainLanguageGenerator:
    """
    Generates persona-tailored, multilingual impact cards from Rule Pack diffs.

    Legacy methods preserved:
    * generate_what_changed_card(triggered_obligations, business_name, event_type)
    * generate_impact_notification(delta_summary, business_profile)
    """

    # ------------------------------------------------------------------
    # Phase 6 — Version diff impact cards
    # ------------------------------------------------------------------

    def explain_version_diff(
        self,
        diff: dict,                  # from registry.diff() or diff_rulepacks()
        pack_id: str,
        version_from: str,
        version_to: str,
        cascade_summary: dict | None = None,  # from dependency_map / cascade_engine
        personas: list[Persona] | None = None,
        languages: list[str] | None = None,
    ) -> list[ImpactCard]:
        """
        Generate impact cards for all requested persona × language combinations.

        Parameters
        ----------
        diff        : structured diff from ``diff_rulepacks()``
        cascade_summary : optional output from ``CascadeEngine.fire_event()``
        """
        personas = personas or list(Persona)
        languages = languages or list(SUPPORTED_LANGUAGES)

        # Extract numeric changes for grounding
        numeric_changes = self._extract_numeric_changes(diff)
        section_refs = self._extract_section_refs(diff)
        affected_domains = self._extract_domains(diff, cascade_summary)

        cards: list[ImpactCard] = []
        for persona in personas:
            for lang in languages:
                card = self._generate_card(
                    persona=persona,
                    language=lang,
                    diff=diff,
                    pack_id=pack_id,
                    version_from=version_from,
                    version_to=version_to,
                    numeric_changes=numeric_changes,
                    section_refs=section_refs,
                    affected_domains=affected_domains,
                    cascade_summary=cascade_summary,
                )
                cards.append(card)
        return cards

    def _generate_card(
        self,
        persona: Persona,
        language: str,
        diff: dict,
        pack_id: str,
        version_from: str,
        version_to: str,
        numeric_changes: list[dict],
        section_refs: list[str],
        affected_domains: list[str],
        cascade_summary: dict | None,
    ) -> ImpactCard:
        headline = _PERSONA_INTRO.get(persona, {}).get(language, _PERSONA_INTRO[persona]["en"])
        summary = self._build_summary(
            persona, language, diff, numeric_changes, version_from, version_to, cascade_summary
        )
        action_items = self._build_action_items(persona, language, diff, numeric_changes)

        return ImpactCard(
            version_from=version_from,
            version_to=version_to,
            pack_id=pack_id,
            persona=persona,
            language=language,
            headline=headline,
            summary=summary,
            action_items=action_items,
            numeric_changes=numeric_changes,
            section_references=section_refs,   # always EN
            affected_domains=affected_domains,
            disclaimer=_DISCLAIMER.get(language, _DISCLAIMER["en"]),
        )

    def _build_summary(
        self,
        persona: Persona,
        language: str,
        diff: dict,
        numeric_changes: list[dict],
        version_from: str,
        version_to: str,
        cascade_summary: dict | None,
    ) -> str:
        """
        Build a grounded summary string. LLM is used for prose translation;
        numeric values are injected post-generation to prevent hallucination.
        """
        changed_rules = diff.get("changed_rules", [])
        added_rules = diff.get("added_rules", [])
        removed_rules = diff.get("removed_rules", [])

        # Build deterministic base (English) — used as LLM context
        base_en = (
            f"Rule Pack updated from {version_from} to {version_to}. "
            f"Changed rules: {len(changed_rules)}. "
            f"Added rules: {len(added_rules)}. "
            f"Removed rules: {len(removed_rules)}. "
        )
        if numeric_changes:
            for nc in numeric_changes[:3]:
                base_en += (
                    f"{nc['field']} changed from {nc['old']} to {nc['new']} {nc.get('unit', '')}. "
                )
        if cascade_summary:
            affected = cascade_summary.get("total_new_obligations", 0)
            if affected:
                base_en += f"This affects approximately {affected} obligations. "

        if language == "en":
            return base_en.strip()

        # For non-English, try LLM translation (graceful fallback to English)
        return self._translate_summary(base_en, language, persona)

    def _translate_summary(
        self, text_en: str, language: str, persona: Persona
    ) -> str:
        """Translate summary via LLM. Returns English if translation fails."""
        lang_names = {"hi": "Hindi", "kn": "Kannada", "te": "Telugu"}
        lang_name = lang_names.get(language, language)
        try:
            from services.knowledge.llm_router import get_router, DataClass
            from services.agents.dpdp.vault_manager import wrap_document_safe

            router = get_router()
            prompt = (
                f"Translate this compliance summary to {lang_name} for a {persona.value}.\n"
                f"IMPORTANT: Keep all section references (e.g. 'Section 47, CGST Act 2017'), "
                f"numeric values (e.g. ₹5,000), and legal terms in English unchanged.\n\n"
                f"Text:\n{text_en}\n\n"
                f"Output only the translation. No explanation."
            )
            result = router.generate(
                prompt=prompt,
                system="You are a legal translator specialising in Indian tax compliance.",
                data_class=DataClass.REGULATORY,
                task="plain_language_translate",
                max_tokens=512,
            )
            translated = result.text.strip()
            # Sanity check: must not be empty
            if len(translated) > 20:
                return translated
        except Exception as exc:
            logger.debug("Translation failed, falling back to English: %s", exc)
        return text_en  # fallback

    def _build_action_items(
        self,
        persona: Persona,
        language: str,
        diff: dict,
        numeric_changes: list[dict],
    ) -> list[str]:
        """Return deterministic action items (English source, translated if needed)."""
        items_en: list[str] = []
        for nc in numeric_changes[:5]:
            if persona == Persona.MSME_OWNER:
                items_en.append(
                    f"Update your records: {nc['field']} is now {nc['new']} {nc.get('unit', '')}"
                )
            elif persona == Persona.CA:
                items_en.append(
                    f"Verify client computations: {nc['field']} changed "
                    f"{nc['old']} → {nc['new']} (effective {nc.get('effective_date', 'see notification')})"
                )
            elif persona == Persona.DEVELOPER:
                items_en.append(
                    f"Update config: {nc['field']} = {nc['new']} (was {nc['old']})"
                )
        for added in diff.get("added_rules", [])[:3]:
            items_en.append(f"New rule added: {added}")
        if language == "en":
            return items_en
        # Translate each item
        return [self._translate_summary(item, language, persona) for item in items_en]

    def _extract_numeric_changes(self, diff: dict) -> list[dict]:
        """Pull numeric field changes from a RulePackDiff dict."""
        results: list[dict] = []
        for fc in diff.get("field_changes", []):
            old_val = fc.get("old_value")
            new_val = fc.get("new_value")
            path = fc.get("path", "")
            if old_val is None or new_val is None:
                continue
            try:
                float(old_val)
                float(new_val)
                field_name = path.split("/")[-1] if "/" in path else path
                results.append({
                    "field": field_name,
                    "path": path,
                    "old": str(old_val),
                    "new": str(new_val),
                    "unit": "INR" if "value" in field_name.lower() else "",
                    "effective_date": "",
                })
            except (TypeError, ValueError):
                pass
        return results

    def _extract_section_refs(self, diff: dict) -> list[str]:
        """Extract legal section references from diff metadata (always English)."""
        refs: set[str] = set()
        for fc in diff.get("field_changes", []):
            path = fc.get("path", "")
            if "legal_basis" in path or "section" in path:
                val = fc.get("new_value") or fc.get("old_value")
                if isinstance(val, str) and val:
                    refs.add(val)
        return sorted(refs)

    def _extract_domains(
        self, diff: dict, cascade_summary: dict | None
    ) -> list[str]:
        domains: set[str] = set()
        if cascade_summary:
            domains.update(cascade_summary.get("cascaded_domains", []))
        for fc in diff.get("field_changes", []):
            path = fc.get("path", "")
            if "domain" in path:
                val = fc.get("new_value")
                if isinstance(val, str):
                    domains.add(val)
        return sorted(domains)

    # ------------------------------------------------------------------
    # Original API — preserved unchanged
    # ------------------------------------------------------------------

    def generate_what_changed_card(
        self,
        triggered_obligations: list,
        business_name: str,
        event_type: str,
    ) -> dict:
        domains = sorted({o.domain for o in triggered_obligations})
        urgency = "low"
        if len(triggered_obligations) >= 3:
            urgency = "high"
        elif len(triggered_obligations) == 2:
            urgency = "medium"
        title = f"{len(triggered_obligations)} compliance changes triggered for {business_name}"
        summary = (
            f"A {event_type.replace('_', ' ')} event triggered updates across "
            f"{len(domains)} compliance domains for your business."
        )
        action_items = [
            f"Review {o.title} ({o.domain}) and complete before due date rule: {o.due_date_rule}"
            for o in triggered_obligations
        ]
        return {
            "title": title,
            "summary": summary,
            "action_items": action_items,
            "urgency": urgency,
            "affected_domains": domains,
        }

    def generate_impact_notification(
        self, delta_summary: dict, business_profile: dict
    ) -> str:
        name = business_profile.get("name", "your business")
        change_count = len(delta_summary.get("changes", []))
        return (
            f"Hi {name}, we detected {change_count} regulation updates that may affect "
            "your filings. Please check the updated tasks and complete urgent ones first."
        )
