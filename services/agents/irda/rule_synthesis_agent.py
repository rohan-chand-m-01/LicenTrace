"""
LicenTrace — Rule Synthesis Agent
==========================================
Given extracted notification clauses (from Phase 5) and an existing
Rule Pack, synthesizes a candidate draft Rule Pack using Gemma 4 structured
output, then validates it through the Phase 2 Validator + CitationVerifier
self-repair loop (up to 3 cycles).

Key invariants
--------------
* Output is ALWAYS registered as ``status="draft"`` — never auto-published.
* Every self-repair attempt is recorded in the ``AgentTrace``.
* On completion, a HITL escalation is created with the full draft and trace.
* No LLM arithmetic is trusted — the Phase 2 Evaluator computes all
  numeric test outcomes.
* API keys and raw prompts are never stored — only prompt hashes.
"""

from __future__ import annotations

import hashlib
import json
import logging
from datetime import date, datetime, timezone
from typing import Any

from services.agents.agent_trace import AgentTrace, StepStatus, TraceStep
from services.agents.irda.citation_verifier import CitationVerifier, VerificationStatus
from services.knowledge.rule_engine.validator import RulePackValidator
from services.knowledge.rulepack_schema import (
    Citation,
    Domain,
    InputVariable,
    InputType,
    Jurisdiction,
    LegalReference,
    Rule,
    RulePack,
    RuleStatus,
    SectionAlias,
    Threshold,
)

logger = logging.getLogger("irda.rule_synthesis")

MAX_REPAIR_CYCLES = 3

# ---------------------------------------------------------------------------
# Schema for LLM structured output
# ---------------------------------------------------------------------------

_DRAFT_RULE_SCHEMA = {
    "type": "object",
    "required": ["rule_id", "version", "title", "effective_from",
                 "thresholds", "citations"],
    "properties": {
        "rule_id": {"type": "string"},
        "version": {"type": "string"},
        "title": {"type": "string"},
        "effective_from": {"type": "string"},
        "summary_en": {"type": "string"},
        "summary_hi": {"type": "string"},
        "thresholds": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["name", "value", "unit", "legal_basis"],
                "properties": {
                    "name": {"type": "string"},
                    "value": {"type": "number"},
                    "unit": {"type": "string"},
                    "legal_basis": {"type": "string"},
                },
            },
        },
        "citations": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["source_title", "issuing_authority", "quote_span"],
                "properties": {
                    "source_title": {"type": "string"},
                    "issuing_authority": {"type": "string"},
                    "notification_number": {"type": "string"},
                    "quote_span": {"type": "string"},
                    "page": {"type": "integer"},
                    "url": {"type": "string"},
                },
            },
        },
        "section_aliases": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "old_act": {"type": "string"},
                    "old_section": {"type": "string"},
                    "new_act": {"type": "string"},
                    "new_section": {"type": "string"},
                    "effective_date": {"type": "string"},
                },
            },
        },
    },
}


# ---------------------------------------------------------------------------
# Rule Synthesis Agent
# ---------------------------------------------------------------------------

class RuleSynthesisAgent:
    """
    Synthesizes a draft Rule Pack from extracted notification clauses.

    Usage::

        agent = RuleSynthesisAgent()
        result = agent.synthesize(
            clauses=parsed_notification.operative_clauses,
            source_text=full_notification_text,
            existing_pack=registry.get_version("gst_itc", "1.2.0"),
            new_version="1.3.0",
            domain=Domain.GST,
            notification_number="GST-Notif-01/2026-CT",
        )
        # result.draft_pack is a RulePack with status=draft
        # result.hitl_payload can be passed to HITLEscalator
    """

    def __init__(self) -> None:
        self._validator = RulePackValidator()
        self._citation_verifier = CitationVerifier(similarity_threshold=0.88)

    def synthesize(
        self,
        clauses: list[str],
        source_text: str,
        existing_pack: RulePack | None,
        new_version: str,
        domain: Domain,
        notification_number: str = "",
        jurisdiction: Jurisdiction = Jurisdiction.IN,
        slug: str = "",
    ) -> "SynthesisResult":
        trace = AgentTrace(agent_name="rule_synthesis_agent")

        # Determine slug from existing pack or generate
        effective_slug = slug or (existing_pack.pack_id if existing_pack else f"{domain.value}_draft")

        # Step 1: Generate initial draft via LLM structured output
        step1 = trace.add_step("llm_draft_generation")
        step1.start()
        raw_draft, provider, model_id = self._generate_draft(
            clauses, existing_pack, new_version, domain, notification_number
        )
        step1.provider = provider
        step1.model_id = model_id
        step1.inputs_summary = f"{len(clauses)} clauses, notification={notification_number}"
        step1.outputs_summary = f"Draft rule_id={raw_draft.get('rule_id', '?')}"
        step1.finish(success=bool(raw_draft))

        # Step 2: Build candidate RulePack from draft
        candidate = self._build_rulepack(
            raw_draft, domain, jurisdiction, effective_slug, new_version,
            existing_pack=existing_pack
        )

        # Step 3: Self-repair loop
        repair_errors: list[str] = []
        for cycle in range(MAX_REPAIR_CYCLES):
            step_val = trace.add_step(f"validation_cycle_{cycle + 1}")
            step_val.start()

            # 3a. Phase 2 validator
            val_report = self._validator.validate(candidate)
            # 3b. Citation verifier
            cite_failures = self._verify_citations(candidate, source_text)

            all_diagnostics = [d.message for d in val_report.errors]
            all_diagnostics.extend(f"Citation REJECTED: {f}" for f in cite_failures)

            step_val.metadata["validation_errors"] = all_diagnostics
            step_val.metadata["citation_failures"] = cite_failures
            step_val.outputs_summary = (
                f"errors={len(val_report.errors)} "
                f"warnings={len(val_report.warnings)} "
                f"cite_failures={len(cite_failures)}"
            )

            if not all_diagnostics:
                step_val.finish(success=True)
                trace.repair_iterations = cycle
                break

            step_val.finish(success=False)
            repair_errors = all_diagnostics

            if cycle < MAX_REPAIR_CYCLES - 1:
                # Attempt repair
                step_repair = trace.add_step(f"llm_repair_cycle_{cycle + 1}")
                step_repair.start()
                raw_draft = self._repair_draft(raw_draft, all_diagnostics, cycle + 1)
                step_repair.provider = provider
                step_repair.model_id = model_id
                step_repair.inputs_summary = f"{len(all_diagnostics)} diagnostics fed back"
                step_repair.outputs_summary = "Revised draft produced"
                step_repair.finish(success=bool(raw_draft))
                candidate = self._build_rulepack(
                    raw_draft, domain, jurisdiction, effective_slug, new_version,
                    existing_pack=existing_pack
                )
                trace.repair_iterations = cycle + 1
        else:
            # All cycles exhausted — keep last candidate but flag
            logger.warning(
                "[RuleSynthesis] %d repair cycles exhausted — draft needs manual review",
                MAX_REPAIR_CYCLES,
            )

        trace.finish()

        # Build HITL payload
        hitl_payload = {
            "action_type": "rule_synthesis_review",
            "pack_slug": effective_slug,
            "new_version": new_version,
            "domain": domain.value,
            "notification_number": notification_number,
            "draft_content_id": candidate.content_id,
            "repair_iterations": trace.repair_iterations,
            "remaining_errors": repair_errors,
            "agent_trace": trace.to_dict(),
            "disclaimer": (
                "Not tax advice. This draft Rule Pack was synthesized by AI from "
                "extracted notification clauses. Verify with a Chartered Accountant "
                "before activation."
            ),
        }

        return SynthesisResult(
            draft_pack=candidate,
            trace=trace,
            hitl_payload=hitl_payload,
            repair_iterations=trace.repair_iterations,
            remaining_errors=repair_errors,
        )

    # ------------------------------------------------------------------
    # LLM draft generation
    # ------------------------------------------------------------------

    def _generate_draft(
        self,
        clauses: list[str],
        existing_pack: RulePack | None,
        new_version: str,
        domain: Domain,
        notification_number: str,
    ) -> tuple[dict, str, str]:
        """Generate a structured draft via the LLM router. Returns (raw_dict, provider, model)."""
        clause_text = "\n\n".join(clauses[:10])  # limit to 10 clauses
        existing_summary = ""
        if existing_pack and existing_pack.rules:
            r = existing_pack.rules[0]
            existing_summary = (
                f"Existing rule: {r.rule_id}@{r.version}, "
                f"thresholds: {[t.name + '=' + str(t.value) for t in r.thresholds]}"
            )

        prompt = (
            f"Extract a compliance rule from the following Indian regulatory notification clauses.\n"
            f"Notification: {notification_number}\n"
            f"Domain: {domain.value}\n"
            f"Target version: {new_version}\n\n"
            f"Existing rule context:\n{existing_summary}\n\n"
            f"Notification clauses:\n{clause_text}\n\n"
            f"Extract ALL thresholds, rates, and effective dates. "
            f"For every threshold you extract, provide a VERBATIM quote_span (exact words) "
            f"from the notification text. "
            f"Do NOT invent values — only use what is explicitly stated in the clauses."
        )
        system = (
            "You are a regulatory data extraction engine for Indian compliance law. "
            "Extract only what is explicitly stated. Never invent rates, dates, or section numbers. "
            "Always include verbatim quote_span for every threshold. "
            "Respond in JSON only."
        )

        try:
            from services.knowledge.llm_router import get_router, DataClass
            router = get_router()
            result = router.generate_structured(
                prompt=prompt,
                schema=_DRAFT_RULE_SCHEMA,
                system=system,
                data_class=DataClass.REGULATORY,
                task="rule_synthesis",
                max_retries=3,
            )
            return result, router._routing_mode.value, "gemma4-local"
        except Exception as exc:
            logger.warning("LLM structured output failed, using MockProvider: %s", exc)
            from services.knowledge.llm_provider import MockProvider
            mock = MockProvider()
            result = mock.generate_structured(prompt, _DRAFT_RULE_SCHEMA)
            return result, "mock", "mock-v1"

    def _repair_draft(
        self, prev_draft: dict, errors: list[str], cycle: int
    ) -> dict:
        """Feed validation errors back to the LLM for revision."""
        error_block = "\n".join(f"- {e}" for e in errors[:10])
        prompt = (
            f"The previous draft Rule Pack had these validation errors:\n{error_block}\n\n"
            f"Previous draft:\n{json.dumps(prev_draft, indent=2)}\n\n"
            f"Repair cycle {cycle}: Correct ONLY the fields mentioned in the errors above. "
            f"Keep all other fields unchanged. "
            f"For any missing citations, add verbatim quote_span from the original notification. "
            f"Respond with the corrected JSON only."
        )
        system = (
            "You are a regulatory rule validator. Correct only the flagged errors. "
            "Never change threshold values unless a citation explicitly supports it."
        )
        try:
            from services.knowledge.llm_router import get_router, DataClass
            router = get_router()
            return router.generate_structured(
                prompt=prompt,
                schema=_DRAFT_RULE_SCHEMA,
                system=system,
                data_class=DataClass.REGULATORY,
                task="rule_synthesis_repair",
                max_retries=2,
            )
        except Exception:
            return prev_draft  # no change if repair LLM also fails

    # ------------------------------------------------------------------
    # Build RulePack from raw LLM output
    # ------------------------------------------------------------------

    def _build_rulepack(
        self,
        raw: dict,
        domain: Domain,
        jurisdiction: Jurisdiction,
        slug: str,
        version: str,
        existing_pack: RulePack | None,
    ) -> RulePack:
        """Convert raw LLM dict into a typed RulePack with status=draft."""
        rule_id = raw.get("rule_id", f"{domain.value}.draft")
        title = raw.get("title", "Draft Rule")

        # Effective from
        try:
            eff_str = raw.get("effective_from", date.today().isoformat())
            eff_date = date.fromisoformat(eff_str[:10])
        except (ValueError, TypeError):
            eff_date = date.today()

        # Thresholds
        thresholds = []
        for t in raw.get("thresholds", []):
            try:
                from decimal import Decimal
                thresholds.append(Threshold(
                    name=str(t.get("name", "threshold")),
                    value=Decimal(str(t.get("value", 0))),
                    unit=str(t.get("unit", "INR")),
                    legal_basis=str(t.get("legal_basis", "")),
                ))
            except Exception:
                pass

        # Citations
        citations = []
        for c in raw.get("citations", []):
            try:
                citations.append(Citation(
                    source_title=str(c.get("source_title", "")),
                    issuing_authority=str(c.get("issuing_authority", "")),
                    notification_number=str(c.get("notification_number", "")),
                    quote_span=str(c.get("quote_span", "")),
                    page=str(c.get("page", "")),
                    url=str(c.get("url", "")),
                ))
            except Exception:
                pass

        # Section aliases (IT Act 1961 -> IT Act 2025 mappings)
        aliases = []
        for a in raw.get("section_aliases", []):
            try:
                eff = date.fromisoformat(str(a.get("effective_date", "2026-04-01"))[:10])
                aliases.append(SectionAlias(
                    old_act=str(a.get("old_act", "")),
                    old_section=str(a.get("old_section", "")),
                    new_act=str(a.get("new_act", "")),
                    new_section=str(a.get("new_section", "")),
                    effective_date=eff,
                ))
            except Exception:
                pass

        # Legal references
        legal_refs = []
        if existing_pack:
            legal_refs = [lr for r in existing_pack.rules for lr in r.legal_references]
        if not legal_refs and citations:
            # Build a minimal legal reference from the first citation
            legal_refs = [LegalReference(
                act=citations[0].source_title,
                notification_number=citations[0].notification_number,
                aliases=aliases,
            )]

        # Summary multilingual
        summary = {}
        if raw.get("summary_en"):
            summary["en"] = raw["summary_en"]
        if raw.get("summary_hi"):
            summary["hi"] = raw["summary_hi"]

        # Supersedes previous version
        supersedes = None
        if existing_pack and existing_pack.rules:
            old_rule = existing_pack.rules[0]
            supersedes = f"{old_rule.rule_id}@{old_rule.version}"

        rule = Rule(
            rule_id=rule_id,
            version=version,
            jurisdiction=jurisdiction,
            domain=domain,
            title=title,
            summary=summary,
            effective_from=eff_date,
            status=RuleStatus.DRAFT,  # ALWAYS draft — never auto-publish
            thresholds=thresholds,
            citations=citations,
            legal_references=legal_refs,
            supersedes=supersedes,
        )

        pack = RulePack(
            pack_id=slug,
            domain=domain,
            jurisdiction=jurisdiction,
            title=f"Draft: {title}",
            description="Auto-synthesized draft — pending HITL review",
            effective_date=eff_date,
            rules=[rule],
            citations=citations,
        )
        return pack

    # ------------------------------------------------------------------
    # Citation verification against source text
    # ------------------------------------------------------------------

    def _verify_citations(self, pack: RulePack, source_text: str) -> list[str]:
        """Return list of rejection reasons for any citation whose quote_span fails."""
        failures = []
        for rule in pack.rules:
            for i, cite in enumerate(rule.citations):
                if not cite.quote_span:
                    failures.append(
                        f"Citation {i} in rule '{rule.rule_id}' has no quote_span"
                    )
                    continue
                result = self._citation_verifier.verify_citation(
                    source_text=source_text,
                    page=cite.page,
                    quote_span=cite.quote_span,
                    claim_id=f"{rule.rule_id}_cite_{i}",
                )
                if result.status == VerificationStatus.REJECTED:
                    failures.append(
                        f"Citation {i} in rule '{rule.rule_id}': {result.rejection_reason}"
                    )
        return failures


# ---------------------------------------------------------------------------
# Synthesis result
# ---------------------------------------------------------------------------

from dataclasses import dataclass


@dataclass
class SynthesisResult:
    draft_pack: RulePack
    trace: AgentTrace
    hitl_payload: dict
    repair_iterations: int
    remaining_errors: list[str]

    @property
    def is_clean(self) -> bool:
        return not self.remaining_errors
