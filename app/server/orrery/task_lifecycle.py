"""Stop earlier Orrery Tasks under the verified identity.

Only Task IDs and actual acknowledgements live here, in this process. Tokens,
refresh grants, clients and model/tool handles are never retained by this manager.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import threading

from agent_backend_switch.outcomes import CancelAnswer, NotCompleted
from risk_triage.llm import LLMUnavailable

TERMINAL = frozenset({"canceled", "completed", "failed", "rejected"})
DRAINING = "Orrery is stopping, so a new task cannot start."


@dataclass
class _Recovery:
    lock: threading.Lock = field(default_factory=threading.Lock)
    complete: bool = False
    startup: bool = False
    stopped: set[str] = field(default_factory=set)


class TaskLifecycle:
    def __init__(self):
        self._lock = threading.RLock()
        self.start()

    def start(self) -> None:
        """Begin one app process's lifecycle, with no remembered person grants."""
        with self._lock:
            self._draining = False
            self._recoveries = {}
            self._answers = {}
            self._notices = {}
            self.startup_stopped = 0

    @property
    def draining(self) -> bool:
        with self._lock:
            return self._draining

    def begin_shutdown(self) -> None:
        with self._lock:
            self._draining = True

    @staticmethod
    def _identity(person, organization):
        if not isinstance(person, str) or not person.startswith(("user:", "service:")) or not person.partition(":")[2]:
            raise ValueError("Task recovery needs the verified canonical person or service")
        if organization is not None and (not isinstance(organization, str) or not organization.strip()):
            raise ValueError("Task recovery needs the verified organization, or None for personal work")
        return person, organization

    @classmethod
    def _scope(cls, base_url, person, organization):
        if not isinstance(base_url, str) or not base_url.strip():
            raise ValueError("Task recovery needs its configured Gateway")
        return base_url.rstrip("/"), *cls._identity(person, organization)

    def _remember(self, scope, answer):
        if not isinstance(answer, CancelAnswer) or not isinstance(answer.task_id, str) or not answer.task_id:
            raise LLMUnavailable("Orrery could not confirm the earlier task's result.")
        if answer.state in TERMINAL:
            with self._lock:
                self._answers[(*scope, answer.task_id)] = answer
        return answer

    def recover(self, raw, *, person: str, organization: str | None, startup: bool = False) -> int:
        """Cancel the verified identity's earlier Tasks before its first new work.

        The public client is restricted to Orrery's imported named agents. A
        failed or unconfirmed cleanup remains retryable and permits no new Task.
        """
        scope = self._scope(raw.base_url, person, organization)
        with self._lock:
            if self._draining:
                raise LLMUnavailable(DRAINING)
            recovery = self._recoveries.setdefault(scope, _Recovery())
        with recovery.lock:
            if recovery.complete:
                return 0
            recovery.startup = recovery.startup or startup
            try:
                answers = raw.cancel_all()
            except NotCompleted as error:
                raise LLMUnavailable(
                    "Orrery could not confirm that its earlier tasks stopped. Sign in again to retry.") from error
            pending = []
            for answer in answers:
                self._remember(scope, answer)
                if answer.state not in TERMINAL:
                    pending.append(answer)
                elif answer.state == "canceled" and answer.task_id not in recovery.stopped:
                    recovery.stopped.add(answer.task_id)
                    if recovery.startup:
                        with self._lock:
                            self.startup_stopped += 1
            if pending:
                raise LLMUnavailable("Orrery could not confirm that its earlier tasks stopped. Sign in again to retry.")
            with self._lock:
                if self._draining:
                    raise LLMUnavailable(DRAINING)
                recovery.complete = True
                if recovery.stopped and not recovery.startup:
                    self._notices.setdefault((person, organization), set()).update(
                        (*scope, task_id) for task_id in recovery.stopped)
            return len(recovery.stopped)

    def take_notice(self, person: str, organization: str | None) -> int:
        identity = self._identity(person, organization)
        with self._lock:
            return len(self._notices.pop(identity, ()))

    def acknowledgement(self, base_url: str, *, person: str, organization: str | None,
                        task_id: str) -> CancelAnswer | None:
        scope = self._scope(base_url, person, organization)
        with self._lock:
            return self._answers.get((*scope, task_id))

    def cancel_pending(self, raw, *, person: str, organization: str | None, task_id: str) -> CancelAnswer:
        """Reconcile one saved pending Stop, including an already-terminal Task.

        The caller first obtains this raw client through the current verified
        factory. An unknown/not-found/refused answer never proves a Task ended.
        """
        scope = self._scope(raw.base_url, person, organization)
        with self._lock:
            answer = self._answers.get((*scope, task_id))
        return answer if answer is not None else self._remember(scope, raw.cancel(task_id))
