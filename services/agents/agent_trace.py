"""
LicenTrace — Agent Execution Trace
============================================
Every agent step appends a ``TraceStep`` to an ``AgentTrace``.
Traces are stored in CAAL action_payload and surfaced in the
AgentStatusPanel and Regulatory Change Center UIs.

Design: pure dataclass, no external dependencies.
"""

from __future__ import annotations

import hashlib
import json
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any


class StepStatus(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    SUCCESS = "success"
    FAILED = "failed"
    SKIPPED = "skipped"


@dataclass
class TraceStep:
    step_name: str
    status: StepStatus = StepStatus.PENDING
    started_at: str = ""
    finished_at: str = ""
    duration_ms: float = 0.0
    inputs_summary: str = ""       # short human-readable summary (no PII)
    outputs_summary: str = ""
    tool_calls: list[str] = field(default_factory=list)
    prompt_hash: str = ""          # SHA-256 of prompt sent to LLM (never raw prompt)
    provider: str = ""
    model_id: str = ""
    error: str = ""
    metadata: dict[str, Any] = field(default_factory=dict)

    def start(self) -> "TraceStep":
        self.started_at = datetime.now(timezone.utc).isoformat()
        self.status = StepStatus.RUNNING
        self._t0 = time.perf_counter()
        return self

    def finish(self, success: bool = True, error: str = "") -> "TraceStep":
        self.finished_at = datetime.now(timezone.utc).isoformat()
        self.duration_ms = round((time.perf_counter() - getattr(self, "_t0", time.perf_counter())) * 1000, 1)
        self.status = StepStatus.SUCCESS if success else StepStatus.FAILED
        if error:
            self.error = error
        return self

    def set_prompt(self, prompt: str) -> "TraceStep":
        """Record the SHA-256 of the prompt without storing the raw text."""
        self.prompt_hash = hashlib.sha256(prompt.encode()).hexdigest()
        return self

    def to_dict(self) -> dict:
        d = {
            "step_name": self.step_name,
            "status": self.status.value,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "duration_ms": self.duration_ms,
            "inputs_summary": self.inputs_summary,
            "outputs_summary": self.outputs_summary,
            "tool_calls": self.tool_calls,
            "prompt_hash": self.prompt_hash,
            "provider": self.provider,
            "model_id": self.model_id,
            "error": self.error,
        }
        if self.metadata:
            d["metadata"] = self.metadata
        return d


@dataclass
class AgentTrace:
    agent_name: str
    run_id: str = ""
    started_at: str = ""
    finished_at: str = ""
    steps: list[TraceStep] = field(default_factory=list)
    total_duration_ms: float = 0.0
    total_prompt_tokens: int = 0
    total_output_tokens: int = 0
    repair_iterations: int = 0

    def __post_init__(self) -> None:
        if not self.run_id:
            import uuid
            self.run_id = str(uuid.uuid4())[:8]
        if not self.started_at:
            self.started_at = datetime.now(timezone.utc).isoformat()
        self._t0 = time.perf_counter()

    def add_step(self, step_name: str, **kwargs: Any) -> TraceStep:
        step = TraceStep(step_name=step_name, **kwargs)
        self.steps.append(step)
        return step

    def finish(self) -> "AgentTrace":
        self.finished_at = datetime.now(timezone.utc).isoformat()
        self.total_duration_ms = round(
            (time.perf_counter() - getattr(self, "_t0", time.perf_counter())) * 1000, 1
        )
        return self

    def to_dict(self) -> dict:
        return {
            "agent_name": self.agent_name,
            "run_id": self.run_id,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "total_duration_ms": self.total_duration_ms,
            "total_prompt_tokens": self.total_prompt_tokens,
            "total_output_tokens": self.total_output_tokens,
            "repair_iterations": self.repair_iterations,
            "steps": [s.to_dict() for s in self.steps],
        }
