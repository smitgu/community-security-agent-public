"""Synchronous named-agent work, independent of its transport."""
from __future__ import annotations
from collections.abc import Callable
from typing import Protocol, runtime_checkable

from ..outcomes import CancelAnswer, Handling, Progress, Pseudonymization, TaskResult


@runtime_checkable
class Agent(Protocol):
    def run(self, agent: str, *, text: str, data: dict | None = None, context_id: str | None = None,
            handle: str | None = None, handling: Handling | None = None,
            pseudonymization: Pseudonymization | None = None, model: str | None = None,
            on_progress: Callable[[Progress], None] | None = None,
            on_task: Callable[[str, str | None], None] | None = None) -> TaskResult: ...
    def follow(self, task_id: str, *,
               on_progress: Callable[[Progress], None] | None = None) -> TaskResult: ...
    def cancel(self, task_id: str) -> CancelAnswer: ...
    def cancel_all(self) -> list[CancelAnswer]: ...
    def reject(self, task_id: str, feedback: str = "") -> None: ...
