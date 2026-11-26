"""Structured task answers, pauses and unfinished outcomes."""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

PLATFORM_OUTCOME_CODES = frozenset({
    "abandoned", "agent_keeps_no_history", "agent_not_granted",
    "agent_tools_missing", "agent_unknown", "approval_pending",
    "approval_unavailable", "auth_required", "background_timed_out",
    "child_timed_out", "context_of_another_agent", "delegation_ended",
    "disconnected", "executor_unavailable", "expired",
    "extension_required", "extension_unknown", "guard_controversial",
    "guard_error", "guard_output_missing", "guard_unsafe",
    "handling_caller_route", "handling_model_route", "interrupted",
    "lease_lost", "limit_reached", "membership_ended", "model_not_allowed",
    "needs_approval", "needs_input", "origin_not_permitted",
    "output_cut", "output_invalid", "policy_denied", "policy_error",
    "pseudonymization_layer_unavailable", "pseudonymization_settings_unavailable", "run_limit",
    "session_busy", "session_context", "settings_context_missing",
    "settings_unavailable", "signed_out", "stopped",
    "stopped_by_administrator", "stopped_by_agent", "timed_out",
})

LOCAL_OUTCOME_CODES = frozenset({"harness_unavailable", "harness_failed", "iteration_limit"})
OUTCOME_CODES = PLATFORM_OUTCOME_CODES | LOCAL_OUTCOME_CODES

PASSING = frozenset({"run_limit", "session_busy", "interrupted", "executor_unavailable", "timed_out", "lease_lost"})


@dataclass(frozen=True)
class Handling:
    tlp: str
    allowed_model_routes: tuple[str, ...]


@dataclass(frozen=True)
class Pseudonymization:
    minimum: str
    terms: tuple[dict, ...] = ()

    @classmethod
    def default_for(cls, readiness) -> Pseudonymization | None:
        pseudonymization = readiness.get("pseudonymization") if isinstance(readiness, Mapping) else None
        preset = pseudonymization.get("organization_preset") if isinstance(pseudonymization, Mapping) else None
        return None if preset in ("off", "audit") else cls("standard")


@dataclass(frozen=True)
class Progress:
    seq: int = 0
    kind: str = "notice"
    text: str | None = None
    tool: str | None = None
    ok: bool | None = None
    input: Any = None
    output: Any = None
    truncated: bool = False
    used: int | None = None
    limit: int | None = None


@dataclass(frozen=True)
class Pause:
    kind: str
    id: str
    summary: str
    expires_at: str | None = None
    url: str | None = None
    app_may: tuple[str, ...] = ()


@dataclass(frozen=True)
class RunInfo:
    run_id: str | None = None
    session_id: str | None = None
    model: Any = None
    token_usage: dict = field(default_factory=dict)
    pseudonymization: dict | None = None
    named_agent: dict | str | None = None
    notices: tuple[str, ...] = ()


@dataclass(frozen=True)
class CutAnswer:
    reason: str
    notice: str
    continue_message: str


@dataclass(frozen=True)
class PartialAnswer:
    text: str
    cut: CutAnswer


@dataclass(frozen=True)
class TaskResult:
    state: str
    task_id: str | None = None
    context_id: str | None = None
    answer_text: str = ""
    answer_json: Any = None
    run: RunInfo = field(default_factory=RunInfo)
    artifacts: tuple[Any, ...] = ()
    handling: Handling | None = None


@dataclass(frozen=True)
class CancelAnswer:
    task_id: str
    state: str
    said: str


class NotCompleted(Exception):
    def __init__(self, code: str, *, stop_reason: str | None = None, detail: str = "", pause: Pause | None = None,
                 task_id: str | None = None, context_id: str | None = None,
                 outcome: Mapping[str, Any] | None = None, partial: PartialAnswer | None = None,
                 run: RunInfo | None = None):
        super().__init__(detail or code)
        self.code = code
        self.stop_reason = stop_reason
        self.detail = detail
        self.pause = pause
        self.task_id = task_id
        self.context_id = context_id
        self.outcome = dict(outcome or {})
        self.partial = partial
        self.run = run

    @property
    def passing(self) -> bool:
        return self.code in PASSING
