"""
LicenTrace — Compliance Copilot Router
=================================================
Equips the assistant with deterministic tools grounded in active Rule Packs.

Tools (deterministic — no LLM arithmetic)
------------------------------------------
search_rulepacks        — find active packs by domain/slug
run_compliance_check    — evaluate a rule from an active pack
get_verified_citation   — retrieve a citation with verification status
compare_rule_versions   — diff two Rule Pack versions
list_missing_evidence   — check what evidence is missing for a query

Grounding rules
---------------
* Copilot answers ONLY from active/selected Rule Packs and local documents.
* Every answer MUST cite ``rule_id@version`` and notification number.
* Out-of-scope questions are declined explicitly.
* API keys are never included in responses.
* All numeric values come from the deterministic engine or Rule Pack —
  never from LLM free-form output.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

try:
    from database import get_db, Business
    from models import ChatMessage, ChatResponse
except ImportError:
    from services.api.database import Business, get_db  # type: ignore[no-redef]
    from services.api.models.schemas import ChatMessage, ChatResponse  # type: ignore[no-redef]

from services.agents.drca.comparator import DRCAComparator

logger = logging.getLogger("assistant")
router = APIRouter(prefix="/assistant", tags=["assistant"])

# ---------------------------------------------------------------------------
# Deterministic tool definitions
# ---------------------------------------------------------------------------

_TOOLS = [
    {
        "name": "search_rulepacks",
        "description": "Find active Rule Packs by domain (gst, payroll_pf, etc.) or slug.",
        "parameters": {
            "type": "object",
            "required": ["domain"],
            "properties": {
                "domain": {"type": "string"},
                "slug": {"type": "string"},
            },
        },
    },
    {
        "name": "run_compliance_check",
        "description": (
            "Evaluate a specific compliance rule from an active Rule Pack. "
            "Returns deterministic outcome — DO NOT recompute arithmetically."
        ),
        "parameters": {
            "type": "object",
            "required": ["rule_id", "inputs"],
            "properties": {
                "rule_id": {"type": "string"},
                "inputs": {"type": "object"},
                "as_of_date": {"type": "string"},
            },
        },
    },
    {
        "name": "get_verified_citation",
        "description": "Retrieve a verified citation for a rule or threshold. Returns quote_span and source.",
        "parameters": {
            "type": "object",
            "required": ["rule_id"],
            "properties": {
                "rule_id": {"type": "string"},
                "field": {"type": "string"},
            },
        },
    },
    {
        "name": "compare_rule_versions",
        "description": "Show field-level diff between two Rule Pack versions.",
        "parameters": {
            "type": "object",
            "required": ["slug", "version_a", "version_b"],
            "properties": {
                "slug": {"type": "string"},
                "version_a": {"type": "string"},
                "version_b": {"type": "string"},
            },
        },
    },
    {
        "name": "list_missing_evidence",
        "description": "List evidence / document fields missing for a compliance query.",
        "parameters": {
            "type": "object",
            "required": ["rule_id", "provided_inputs"],
            "properties": {
                "rule_id": {"type": "string"},
                "provided_inputs": {"type": "object"},
            },
        },
    },
]

# ---------------------------------------------------------------------------
# Out-of-scope detector
# ---------------------------------------------------------------------------

_OUT_OF_SCOPE_TOPICS = [
    "stock market", "crypto", "bitcoin", "share price",
    "personal finance", "insurance policy",
    "criminal law", "divorce", "will",
    "medical advice", "health diagnosis",
]


def _is_out_of_scope(query: str) -> bool:
    q = query.lower()
    return any(t in q for t in _OUT_OF_SCOPE_TOPICS)


# ---------------------------------------------------------------------------
# Tool execution (all deterministic)
# ---------------------------------------------------------------------------

def _exec_tool(tool_name: str, args: dict) -> dict:
    """Execute a deterministic tool call. No LLM involved."""
    if tool_name == "search_rulepacks":
        return _tool_search_rulepacks(args)
    if tool_name == "run_compliance_check":
        return _tool_run_compliance_check(args)
    if tool_name == "get_verified_citation":
        return _tool_get_verified_citation(args)
    if tool_name == "compare_rule_versions":
        return _tool_compare_rule_versions(args)
    if tool_name == "list_missing_evidence":
        return _tool_list_missing_evidence(args)
    return {"error": f"Unknown tool: {tool_name}"}


def _tool_search_rulepacks(args: dict) -> dict:
    try:
        from services.knowledge.registry import registry
        domain_filter = args.get("domain", "")
        slug_filter = args.get("slug", "")
        slugs = registry.list_slugs()
        results = []
        for s in slugs:
            if slug_filter and slug_filter not in s:
                continue
            versions = registry.list_versions(s)
            if versions:
                latest = versions[-1]
                if domain_filter and latest.get("domain") != domain_filter:
                    continue
                results.append({
                    "slug": s,
                    "latest_version": latest.get("version", ""),
                    "domain": latest.get("domain", ""),
                    "title": latest.get("title", ""),
                })
        return {"packs": results, "count": len(results)}
    except Exception as exc:
        return {"packs": [], "note": f"Registry not available: {exc}"}


def _tool_run_compliance_check(args: dict) -> dict:
    try:
        from datetime import date
        from decimal import Decimal
        from services.knowledge.registry import registry
        from services.knowledge.rule_engine.evaluator import evaluate_rule, resolve_active_rule

        rule_id = args["rule_id"]
        inputs_raw = args.get("inputs", {})
        as_of_str = args.get("as_of_date", date.today().isoformat())
        as_of = date.fromisoformat(as_of_str)

        # Coerce inputs
        inputs: dict = {}
        for k, v in inputs_raw.items():
            if isinstance(v, (int, float)):
                inputs[k] = Decimal(str(v))
            else:
                inputs[k] = v

        # Load packs from registry
        slugs = registry.list_slugs()
        packs = []
        for s in slugs:
            try:
                packs.append(registry.get_active(s))
            except Exception:
                pass

        if not packs:
            return {
                "outcome": "unknown",
                "note": "No active Rule Packs found in registry",
                "rule_id": rule_id,
            }

        rule, pack_cid = resolve_active_rule(rule_id, packs, as_of)
        if not rule:
            return {
                "outcome": "rule_not_found",
                "rule_id": rule_id,
                "note": f"Rule '{rule_id}' not found in any active pack as of {as_of}",
            }

        result = evaluate_rule(rule, inputs, as_of)
        citations = [
            {"act": r.act, "section": r.section, "notification": r.notification_number}
            for r in rule.legal_references
        ]
        return {
            "outcome": result.outcome.value,
            "value": str(result.value) if result.value is not None else None,
            "rule_id": rule_id,
            "rule_version": rule.version,
            "pack_content_id": pack_cid[:8],
            "matched_condition": result.matched_condition,
            "missing_evidence": result.missing_evidence,
            "citations": citations,
            "disclaimer": "Not tax advice. Verify with a Chartered Accountant.",
        }
    except Exception as exc:
        return {"error": str(exc), "rule_id": args.get("rule_id")}


def _tool_get_verified_citation(args: dict) -> dict:
    try:
        from services.knowledge.registry import registry
        rule_id = args["rule_id"]
        field_filter = args.get("field", "")

        slugs = registry.list_slugs()
        for s in slugs:
            try:
                pack = registry.get_active(s)
            except Exception:
                continue
            for rule in pack.rules:
                if rule.rule_id != rule_id:
                    continue
                citations = []
                for c in rule.citations:
                    if field_filter and field_filter not in c.source_title:
                        continue
                    citations.append({
                        "source_title": c.source_title,
                        "issuing_authority": c.issuing_authority,
                        "notification_number": c.notification_number,
                        "quote_span": c.quote_span,
                        "page": c.page,
                        "url": c.url,
                    })
                return {
                    "rule_id": rule_id,
                    "rule_version": rule.version,
                    "citations": citations,
                }
        return {"rule_id": rule_id, "citations": [], "note": "Rule not found in active packs"}
    except Exception as exc:
        return {"error": str(exc)}


def _tool_compare_rule_versions(args: dict) -> dict:
    try:
        from services.knowledge.registry import registry
        slug = args["slug"]
        va = args["version_a"]
        vb = args["version_b"]
        return registry.diff(slug, va, vb)
    except Exception as exc:
        return {"error": str(exc)}


def _tool_list_missing_evidence(args: dict) -> dict:
    try:
        from datetime import date
        from decimal import Decimal
        from services.knowledge.registry import registry
        from services.knowledge.rule_engine.evaluator import evaluate_rule, resolve_active_rule

        rule_id = args["rule_id"]
        provided_raw = args.get("provided_inputs", {})
        provided = {k: Decimal(str(v)) if isinstance(v, (int, float)) else v
                    for k, v in provided_raw.items()}

        slugs = registry.list_slugs()
        packs = []
        for s in slugs:
            try:
                packs.append(registry.get_active(s))
            except Exception:
                pass

        rule, _ = resolve_active_rule(rule_id, packs, date.today())
        if not rule:
            return {"rule_id": rule_id, "missing": [], "note": "Rule not found"}

        result = evaluate_rule(rule, provided, date.today())
        all_required = [v.name for v in rule.inputs if v.required]
        missing = [n for n in all_required if n not in provided]
        return {
            "rule_id": rule_id,
            "rule_version": rule.version,
            "missing_required": missing,
            "evaluator_missing": result.missing_evidence,
            "all_required_inputs": all_required,
        }
    except Exception as exc:
        return {"error": str(exc)}


# ---------------------------------------------------------------------------
# System prompt builder
# ---------------------------------------------------------------------------

def _build_system_prompt(active_rule_ids: list[str]) -> str:
    rules_str = ", ".join(active_rule_ids[:10]) if active_rule_ids else "(none loaded)"
    return (
        "You are a compliance copilot for Indian SMBs. "
        "You answer ONLY questions about GST, TDS, PF, ESI, PT, FSSAI, and related Indian compliance. "
        "You MUST cite rule_id@version and notification numbers for every factual claim. "
        f"Active Rule Pack rules available: {rules_str}. "
        "For numeric values, use ONLY the run_compliance_check or get_verified_citation tools — "
        "never compute arithmetic yourself. "
        "If asked about topics outside Indian compliance, respond: "
        "'I can only assist with Indian compliance topics (GST, TDS, PF/ESI/PT, FSSAI, labour law). "
        "Please consult a qualified professional for other questions.' "
        "Always end answers with: 'Not tax advice. Verify with a Chartered Accountant.'"
    )


# ---------------------------------------------------------------------------
# Endpoint
# ---------------------------------------------------------------------------

@router.post("/chat", response_model=ChatResponse)
async def rag_chat(payload: ChatMessage, db: AsyncSession = Depends(get_db)):
    # Out-of-scope guard
    if _is_out_of_scope(payload.message):
        return ChatResponse(
            response=(
                "I can only assist with Indian compliance topics "
                "(GST, TDS, PF/ESI/PT, FSSAI, labour law). "
                "Please consult a qualified professional for other questions."
            ),
            confidence_score=1.0,
            sources=["copilot_scope_guard"],
            rail_agreement=True,
            hitl_escalated=False,
        )

    # Load business context
    business = await db.scalar(select(Business).where(Business.id == payload.business_id))
    raw = {k: v for k, v in (business.__dict__ if business else {}).items()
           if not k.startswith("_")}
    business_profile: dict = {}
    for k, v in raw.items():
        if hasattr(v, "hex"):
            business_profile[k] = str(v)
        elif hasattr(v, "isoformat"):
            business_profile[k] = v.isoformat()
        elif isinstance(v, (int, float, bool, str, type(None))):
            business_profile[k] = v
        else:
            business_profile[k] = str(v)

    # Collect active rule IDs for system prompt
    active_rule_ids: list[str] = []
    try:
        from services.knowledge.registry import registry
        for s in registry.list_slugs():
            try:
                pack = registry.get_active(s)
                active_rule_ids.extend(f"{r.rule_id}@{r.version}" for r in pack.rules)
            except Exception:
                pass
    except Exception:
        pass

    system_prompt = _build_system_prompt(active_rule_ids)

    # Try tool-using path via LLMRouter
    tool_results: list[dict] = []
    tool_calls_made: list[str] = []
    try:
        from services.knowledge.llm_router import get_router, DataClass

        router_inst = get_router()

        # First pass: ask LLM which tool to call
        tool_schema = {
            "type": "object",
            "required": ["tool_name", "args"],
            "properties": {
                "tool_name": {"type": "string"},
                "args": {"type": "object"},
            },
        }
        tool_prompt = (
            f"User question: {payload.message}\n\n"
            f"Available tools: {', '.join(t['name'] for t in _TOOLS)}\n\n"
            "Which single tool should be called to answer this question? "
            "If no tool applies, use tool_name='none' with args={}."
        )
        tool_decision = await asyncio.to_thread(
            router_inst.generate_structured,
            tool_prompt,
            tool_schema,
            system=system_prompt,
            data_class=DataClass.REGULATORY,
            task="copilot_tool_selection",
            max_retries=2,
        )
        selected_tool = tool_decision.get("tool_name", "none")
        tool_args = tool_decision.get("args", {})

        if selected_tool and selected_tool != "none":
            tool_result = _exec_tool(selected_tool, tool_args)
            tool_results.append({"tool": selected_tool, "result": tool_result})
            tool_calls_made.append(selected_tool)

        # Second pass: generate final answer grounded in tool result
        import json
        grounded_prompt = (
            f"User question: {payload.message}\n\n"
            f"Tool results:\n{json.dumps(tool_results, indent=2, default=str)}\n\n"
            "Answer the question using ONLY the tool results above. "
            "Cite rule_id@version and notification numbers. "
            "End with the disclaimer."
        )
        final_result = await asyncio.to_thread(
            router_inst.generate,
            grounded_prompt,
            system=system_prompt,
            data_class=DataClass.REGULATORY,
            task="copilot_final_answer",
        )
        response_text = final_result.text
        confidence = 0.92
        sources = [f"tool:{t}" for t in tool_calls_made] + ["rule_pack"]
        rail_agreement = True
        hitl_escalated = False

    except Exception as exc:
        logger.warning("Copilot tool-using path failed, falling back to DRCA: %s", exc)
        # Fallback: original DRCA path
        drca_comparator = DRCAComparator()
        drca_result = await drca_comparator.run_full_drca(
            query=payload.message,
            business_profile=business_profile,
            portal_data={},
            db_session=db,
        )
        response_text = drca_result.get("final_response", "")
        confidence = drca_result.get("confidence_score", 0.0)
        sources = ["drca_rail_a"]
        if drca_result.get("hitl_required"):
            sources.append("hitl_queue")
        rail_agreement = drca_result.get("rail_agreement", False)
        hitl_escalated = drca_result.get("hitl_required", False)

    return ChatResponse(
        response=response_text,
        confidence_score=float(confidence),
        sources=sources,
        rail_agreement=bool(rail_agreement),
        hitl_escalated=bool(hitl_escalated),
    )
