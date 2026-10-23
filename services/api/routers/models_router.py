"""
LicenTrace — /v1/models API Router
==========================================
Provides visibility into LLM provider status, fallback configuration,
circuit breaker state, and token budget.

Endpoints
---------
GET  /v1/models                    full status snapshot
GET  /v1/models/fallback           fallback config (masked API key)
PUT  /v1/models/fallback           update fallback_enabled, data_policy, routing_mode
POST /v1/models/fallback/test      connection probe
"""

from __future__ import annotations

import re

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, field_validator

router = APIRouter(prefix="/v1/models", tags=["models"])


# ---------------------------------------------------------------------------
# Request / response models
# ---------------------------------------------------------------------------

class FallbackConfigUpdate(BaseModel):
    fallback_enabled: bool | None = None
    data_policy: str | None = None       # "public_only" | "redacted_documents"
    routing_mode: str | None = None      # "auto" | "local" | "fallback"

    @field_validator("data_policy")
    @classmethod
    def _valid_policy(cls, v: str | None) -> str | None:
        if v is not None and v not in ("public_only", "redacted_documents"):
            raise ValueError("data_policy must be 'public_only' or 'redacted_documents'")
        return v

    @field_validator("routing_mode")
    @classmethod
    def _valid_mode(cls, v: str | None) -> str | None:
        if v is not None and v not in ("auto", "local", "fallback"):
            raise ValueError("routing_mode must be 'auto', 'local', or 'fallback'")
        return v


def _mask_key(key: str) -> str:
    """Show only the last 4 chars of an API key; mask the rest."""
    if not key or len(key) < 4:
        return "****" if key else "(not set)"
    return f"{'*' * (len(key) - 4)}{key[-4:]}"


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------

@router.get("")
async def get_models_status() -> dict:
    """
    Full status snapshot: primary provider, fallback, circuit breaker,
    capabilities, and cache stats.  Safe to expose in the admin panel.
    API keys are never included.
    """
    from services.knowledge.llm_router import get_router
    return get_router().status()


@router.get("/fallback")
async def get_fallback_config() -> dict:
    """
    Current fallback configuration with masked API keys.
    """
    from services.api.config import settings
    from services.knowledge.llm_router import get_router

    rt = get_router()
    status = rt.status()

    # Collect which backends have keys configured (masked)
    backends: dict = {}
    if settings.groq_api_key:
        backends["groq"] = {
            "model": settings.groq_model,
            "api_key_last4": _mask_key(settings.groq_api_key),
        }
    if settings.gemini_api_key:
        backends["gemini"] = {
            "model": settings.gemini_model,
            "api_key_last4": _mask_key(settings.gemini_api_key),
        }
    if settings.openrouter_api_key:
        backends["openrouter"] = {
            "model": settings.openrouter_model,
            "api_key_last4": _mask_key(settings.openrouter_api_key),
        }

    return {
        "fallback_enabled": status["fallback_enabled"],
        "data_policy": status["data_policy"],
        "routing_mode": status["routing_mode"],
        "backends": backends,
        "fallback_provider": status["fallback"],
    }


@router.put("/fallback")
async def update_fallback_config(body: FallbackConfigUpdate) -> dict:
    """
    Update fallback_enabled, data_policy, or routing_mode at runtime.
    Changes take effect immediately — no restart required.
    """
    from services.knowledge.llm_router import get_router

    rt = get_router()
    if body.fallback_enabled is not None:
        rt.set_fallback_enabled(body.fallback_enabled)
    if body.data_policy is not None:
        rt.set_data_policy(body.data_policy)
    if body.routing_mode is not None:
        rt.set_routing_mode(body.routing_mode)

    return {"ok": True, "updated": body.model_dump(exclude_none=True)}


@router.post("/fallback/test")
async def test_fallback_connection() -> dict:
    """
    Run a lightweight connection probe against the configured fallback provider.
    Returns latency and health status.  Never reveals the API key.
    """
    from services.knowledge.llm_router import get_router

    rt = get_router()
    status = rt._fallback.health_check()  # noqa: SLF001
    return {
        "ok": status.healthy,
        "provider": status.provider.value,
        "model": status.model,
        "latency_ms": status.latency_ms,
        "error": status.error if status.error else None,
        "capabilities": status.capabilities,
    }


@router.post("/circuit-breaker/reset")
async def reset_circuit_breaker() -> dict:
    """Manually reset the circuit breaker to CLOSED state."""
    from services.knowledge.llm_router import get_router
    get_router().reset_circuit_breaker()
    return {"ok": True, "message": "Circuit breaker reset to CLOSED"}


@router.post("/cache/clear")
async def clear_response_cache() -> dict:
    """Clear the in-memory response cache."""
    from services.knowledge.llm_router import get_router
    get_router().clear_cache()
    return {"ok": True, "message": "Response cache cleared"}
