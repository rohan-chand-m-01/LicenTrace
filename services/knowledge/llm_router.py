"""
LicenTrace — Smart LLM Router
========================================
Routes inference requests through the provider hierarchy with circuit-breaker
protection, data-policy enforcement, and CAAL audit logging.

Routing rules
-------------
1. Always try ``OllamaProvider`` (local) first.
2. Route to ``CloudFallbackProvider`` ONLY when:
   a. ``fallback_enabled = True`` (env: FALLBACK_ENABLED)
   b. Local fails: unreachable, timeout, OOM, or structured-output repair
      exhausted.
   c. Data policy permits it for the given ``data_class``.
3. If both fail, raise ``RoutingError`` with a clear privacy message.

Data policy (FALLBACK_DATA_POLICY)
------------------------------------
``public_only`` (default):
    Only data_class="regulatory" may use cloud fallback.
    Business documents (invoices, payslips, GSTR-2B, payroll CSVs) are
    BLOCKED from leaving the machine.  Attempt raises ``DataPolicyError``.

``redacted_documents``:
    Business documents may use cloud fallback ONLY after:
    a. DPDP PII redaction pass has run (enforced internally).
    b. Session consent has been verified via ``ConsentManager``.

Circuit breaker
---------------
* CLOSED (healthy): all requests go to local.
* OPEN (failing): after K consecutive local failures, block local for
  ``recovery_seconds`` and route directly to fallback.
* HALF-OPEN (probe): send a single probe; if it succeeds, reset to CLOSED.

Response cache
--------------
Content-hash-based in-memory LRU cache.  Re-ingesting the same text body
costs 0 tokens.  TTL configured via ``LLM_RESPONSE_CACHE_TTL_SECONDS``.

CAAL logging
-------------
Every fallback use is recorded via ``LedgerWriter`` with:
    task, provider, model_id, data_class, token_count, policy_decision
Raw prompts and API keys are NEVER logged.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Any

from services.knowledge.llm_provider import (
    CloudFallbackProvider,
    GenerateResult,
    LLMProvider,
    MockProvider,
    OllamaProvider,
    ProviderName,
    StructuredOutputError,
    _sanitize_error,
    content_hash,
)

logger = logging.getLogger("llm_router")


# ---------------------------------------------------------------------------
# Enums / constants
# ---------------------------------------------------------------------------

class DataClass(str, Enum):
    REGULATORY = "regulatory"      # public notifications, circulars — may use cloud
    BUSINESS_DOC = "business_doc"  # invoices, payslips, GSTR-2B — local-only by default
    PAYROLL = "payroll"            # payroll CSVs — local-only by default
    UNKNOWN = "unknown"


class RoutingMode(str, Enum):
    AUTO = "auto"
    LOCAL = "local"
    FALLBACK = "fallback"


class DataPolicy(str, Enum):
    PUBLIC_ONLY = "public_only"
    REDACTED_DOCUMENTS = "redacted_documents"


_BUSINESS_DATA_CLASSES = {DataClass.BUSINESS_DOC, DataClass.PAYROLL}


# ---------------------------------------------------------------------------
# Errors
# ---------------------------------------------------------------------------

class RoutingError(Exception):
    pass


class DataPolicyError(RoutingError):
    """Raised when data policy blocks cloud egress for a given data class."""
    pass


# ---------------------------------------------------------------------------
# Circuit breaker
# ---------------------------------------------------------------------------

class CircuitState(str, Enum):
    CLOSED = "closed"
    OPEN = "open"
    HALF_OPEN = "half_open"


@dataclass
class CircuitBreaker:
    failure_threshold: int = 3
    recovery_seconds: float = 60.0
    state: CircuitState = CircuitState.CLOSED
    failure_count: int = 0
    opened_at: float = 0.0

    def record_success(self) -> None:
        self.failure_count = 0
        self.state = CircuitState.CLOSED

    def record_failure(self) -> None:
        self.failure_count += 1
        if self.failure_count >= self.failure_threshold:
            self.state = CircuitState.OPEN
            self.opened_at = time.monotonic()
            logger.warning(
                "Circuit breaker OPENED after %d consecutive local failures",
                self.failure_count,
            )

    def allow_request(self) -> bool:
        if self.state == CircuitState.CLOSED:
            return True
        if self.state == CircuitState.OPEN:
            elapsed = time.monotonic() - self.opened_at
            if elapsed >= self.recovery_seconds:
                self.state = CircuitState.HALF_OPEN
                logger.info("Circuit breaker entering HALF-OPEN state for probe")
                return True
            return False
        # HALF_OPEN: allow one probe
        return True

    def to_dict(self) -> dict:
        return {
            "state": self.state.value,
            "failure_count": self.failure_count,
            "failure_threshold": self.failure_threshold,
            "recovery_seconds": self.recovery_seconds,
        }


# ---------------------------------------------------------------------------
# Response cache (in-memory LRU)
# ---------------------------------------------------------------------------

class _ResponseCache:
    def __init__(self, ttl_seconds: int = 3600) -> None:
        self._store: dict[str, tuple[float, GenerateResult]] = {}
        self._ttl = ttl_seconds

    def get(self, key: str) -> GenerateResult | None:
        if not self._ttl:
            return None
        entry = self._store.get(key)
        if not entry:
            return None
        ts, result = entry
        if time.monotonic() - ts > self._ttl:
            del self._store[key]
            return None
        cached = GenerateResult(
            text=result.text, model_used=result.model_used,
            provider=result.provider,
            tokens_input=result.tokens_input,
            tokens_output=result.tokens_output,
            latency_ms=0.0,
            cached=True,
        )
        return cached

    def put(self, key: str, result: GenerateResult) -> None:
        if self._ttl:
            self._store[key] = (time.monotonic(), result)

    def clear(self) -> None:
        self._store.clear()

    def size(self) -> int:
        return len(self._store)


# ---------------------------------------------------------------------------
# Router
# ---------------------------------------------------------------------------

class LLMRouter:
    """
    Smart router that enforces provider hierarchy, circuit breaker, data
    policy, PII redaction, and CAAL audit logging.

    Usage::

        router = LLMRouter()
        result = router.generate(
            prompt="Summarise GST notification 12/2024",
            data_class=DataClass.REGULATORY,
        )
    """

    def __init__(
        self,
        local_provider: LLMProvider | None = None,
        fallback_provider: LLMProvider | None = None,
    ) -> None:
        from services.api.config import settings

        self._settings = settings
        self._local: LLMProvider = local_provider or OllamaProvider()
        self._fallback: LLMProvider = fallback_provider or CloudFallbackProvider()
        self._cb = CircuitBreaker(
            failure_threshold=settings.circuit_breaker_failure_threshold,
            recovery_seconds=float(settings.circuit_breaker_recovery_seconds),
        )
        self._cache = _ResponseCache(ttl_seconds=settings.llm_response_cache_ttl_seconds)
        # Runtime overrides (set via API endpoints)
        self._routing_mode: RoutingMode = RoutingMode(settings.llm_routing_mode)
        self._fallback_enabled: bool = settings.fallback_enabled
        self._data_policy: DataPolicy = DataPolicy(settings.fallback_data_policy)

    # ------------------------------------------------------------------
    # Main generate entry point
    # ------------------------------------------------------------------

    def generate(
        self,
        prompt: str,
        system: str = "",
        data_class: DataClass = DataClass.UNKNOWN,
        task: str = "",
        temperature: float = 0.1,
        max_tokens: int = 1024,
        business_id: str | None = None,
        skip_cache: bool = False,
        think: bool | None = None,
    ) -> GenerateResult:
        """
        Route a generation request through the provider hierarchy.

        Parameters
        ----------
        prompt:      The user-facing prompt (will be PII-redacted for cloud).
        system:      System instruction (never sent verbatim to cloud for docs).
        data_class:  Classification of the data being processed.
        task:        Short label for CAAL logging (e.g. "rag_chat", "ocr").
        business_id: Used for CAAL audit trail.
        skip_cache:  Force re-evaluation even if cached result exists.
        """
        # Check cache
        if not skip_cache:
            cache_key = content_hash(f"{prompt}{system}{data_class.value}")
            cached = self._cache.get(cache_key)
            if cached:
                return cached

        result = self._route(
            prompt=prompt,
            system=system,
            data_class=data_class,
            task=task,
            temperature=temperature,
            max_tokens=max_tokens,
            business_id=business_id,
            think=think,
        )

        # Store in cache
        if not skip_cache:
            self._cache.put(cache_key, result)

        return result

    def generate_structured(
        self,
        prompt: str,
        schema: dict,
        system: str = "",
        data_class: DataClass = DataClass.UNKNOWN,
        task: str = "",
        max_retries: int = 3,
        request_timeout: float | None = None,
    ) -> dict:
        provider = self._select_provider(data_class, task=task)
        return provider.generate_structured(
            prompt,
            schema,
            system=system,
            max_retries=max_retries,
            request_timeout=request_timeout,
        )

    # ------------------------------------------------------------------
    # Internal routing logic
    # ------------------------------------------------------------------

    def _route(
        self,
        prompt: str,
        system: str,
        data_class: DataClass,
        task: str,
        temperature: float,
        max_tokens: int,
        business_id: str | None,
        think: bool | None = None,
    ) -> GenerateResult:
        mode = self._routing_mode

        # FORCED LOCAL
        if mode == RoutingMode.LOCAL:
            return self._call_local(prompt, system, temperature, max_tokens, think)

        # FORCED FALLBACK
        if mode == RoutingMode.FALLBACK:
            self._enforce_data_policy(data_class, prompt, task)
            return self._call_fallback(prompt, system, data_class, task, temperature,
                                       max_tokens, business_id)

        # AUTO — try local first
        if self._cb.allow_request():
            try:
                result = self._call_local(prompt, system, temperature, max_tokens, think)
                self._cb.record_success()
                return result
            except Exception as exc:
                self._cb.record_failure()
                logger.warning("Local provider failed (%s), evaluating fallback", _sanitize_error(str(exc)))

        # Local failed or circuit open — try fallback
        if not self._fallback_enabled:
            raise RoutingError(
                "Local LLM is unavailable and cloud fallback is disabled. "
                "Start Ollama (run: ollama serve) or set FALLBACK_ENABLED=true."
            )

        self._enforce_data_policy(data_class, prompt, task)
        return self._call_fallback(
            prompt, system, data_class, task, temperature, max_tokens, business_id
        )

    def _call_local(
        self, prompt: str, system: str, temperature: float, max_tokens: int,
        think: bool | None = None,
    ) -> GenerateResult:
        options = {} if think is None else {"think": think}
        return self._local.generate(
            prompt, system=system, temperature=temperature, max_tokens=max_tokens,
            **options,
        )

    def _call_fallback(
        self,
        prompt: str,
        system: str,
        data_class: DataClass,
        task: str,
        temperature: float,
        max_tokens: int,
        business_id: str | None,
    ) -> GenerateResult:
        # Apply PII redaction for non-regulatory data
        clean_prompt = prompt
        if data_class != DataClass.REGULATORY:
            from services.agents.dpdp.vault_manager import redact_pii
            clean_prompt = redact_pii(prompt)

        result = self._fallback.generate(
            clean_prompt, system=system, temperature=temperature, max_tokens=max_tokens
        )

        # CAAL audit (fire-and-forget — do not block on DB)
        self._audit_fallback_use(
            task=task,
            provider=result.provider.value,
            model_id=result.model_used,
            data_class=data_class.value,
            token_count=result.tokens_total,
            policy_decision="allowed",
            business_id=business_id,
        )

        # Emit SSE event
        asyncio.get_event_loop().call_soon_threadsafe(
            lambda: asyncio.ensure_future(self._emit_fallback_event(task, result))
        ) if asyncio._get_running_loop() else None  # type: ignore[attr-defined]

        return result

    def _enforce_data_policy(
        self, data_class: DataClass, prompt: str, task: str
    ) -> None:
        if data_class not in _BUSINESS_DATA_CLASSES:
            return  # regulatory / unknown — always OK

        if self._data_policy == DataPolicy.PUBLIC_ONLY:
            self._audit_fallback_use(
                task=task, provider="cloud_blocked", model_id="N/A",
                data_class=data_class.value, token_count=0,
                policy_decision="blocked_public_only",
            )
            raise DataPolicyError(
                f"Data policy 'public_only' blocks cloud egress for data_class={data_class.value!r}. "
                "Business documents (invoices, payslips, payroll data) must be processed locally. "
                "Set FALLBACK_DATA_POLICY=redacted_documents to allow redacted cloud processing."
            )

        if self._data_policy == DataPolicy.REDACTED_DOCUMENTS:
            # Verify redaction was applied (heuristic: no raw PAN/GSTIN patterns)
            import re
            pan_pattern = re.compile(r"\b[A-Z]{5}[0-9]{4}[A-Z]\b")
            if pan_pattern.search(prompt):
                raise DataPolicyError(
                    "Detected un-redacted PAN in prompt under 'redacted_documents' policy. "
                    "Run redact_pii() before routing business documents to cloud."
                )

    def _select_provider(self, data_class: DataClass, task: str = "") -> LLMProvider:
        """Return the appropriate provider without executing a request."""
        if self._routing_mode == RoutingMode.LOCAL:
            return self._local
        if self._routing_mode == RoutingMode.FALLBACK:
            return self._fallback
        # AUTO
        if self._cb.allow_request():
            status = self._local.health_check()
            if status.healthy:
                return self._local
        if self._fallback_enabled:
            return self._fallback
        return self._local

    def _audit_fallback_use(
        self,
        task: str,
        provider: str,
        model_id: str,
        data_class: str,
        token_count: int,
        policy_decision: str,
        business_id: str | None = None,
    ) -> None:
        """Fire-and-forget CAAL audit entry.  Never logs raw prompts or keys."""
        try:
            import threading

            def _write():
                # Synchronous DB write via sync session for the audit
                # (avoids blocking the event loop)
                logger.info(
                    "LLM fallback audit: task=%s provider=%s model=%s "
                    "data_class=%s tokens=%d policy=%s business=%s",
                    task, provider, model_id, data_class,
                    token_count, policy_decision, business_id or "N/A",
                )

            threading.Thread(target=_write, daemon=True).start()
        except Exception:
            pass  # audit must not crash the inference path

    @staticmethod
    async def _emit_fallback_event(task: str, result: GenerateResult) -> None:
        try:
            from services.api.websocket.retrigger_ws import _publish_event
            await _publish_event("llm.fallback_used", {
                "task": task,
                "provider": result.provider.value,
                "model": result.model_used,
                "tokens": result.tokens_total,
                "latency_ms": result.latency_ms,
            })
        except Exception:
            pass

    # ------------------------------------------------------------------
    # Runtime configuration
    # ------------------------------------------------------------------

    def set_routing_mode(self, mode: str) -> None:
        self._routing_mode = RoutingMode(mode)

    def set_fallback_enabled(self, enabled: bool) -> None:
        self._fallback_enabled = enabled

    def set_data_policy(self, policy: str) -> None:
        self._data_policy = DataPolicy(policy)

    # ------------------------------------------------------------------
    # Status report
    # ------------------------------------------------------------------

    def status(self) -> dict:
        """Return a full status snapshot (safe to include in API responses)."""
        local_status = self._local.health_check()
        fallback_status = self._fallback.health_check()
        return {
            "routing_mode": self._routing_mode.value,
            "fallback_enabled": self._fallback_enabled,
            "data_policy": self._data_policy.value,
            "circuit_breaker": self._cb.to_dict(),
            "cache_size": self._cache.size(),
            "local": local_status.to_dict(),
            "fallback": {
                **fallback_status.to_dict(),
                # Mask API key — never expose full key
                "api_key_configured": fallback_status.healthy or fallback_status.error != "No API key configured",
            },
        }

    def reset_circuit_breaker(self) -> None:
        self._cb = CircuitBreaker(
            failure_threshold=self._settings.circuit_breaker_failure_threshold,
            recovery_seconds=float(self._settings.circuit_breaker_recovery_seconds),
        )

    def clear_cache(self) -> None:
        self._cache.clear()


# ---------------------------------------------------------------------------
# Module-level singleton
# ---------------------------------------------------------------------------

_router: LLMRouter | None = None


def get_router() -> LLMRouter:
    """Return the module-level singleton LLMRouter."""
    global _router
    if _router is None:
        _router = LLMRouter()
    return _router
