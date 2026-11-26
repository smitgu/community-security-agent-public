"""Run Orrery workflows through the shared Task client."""
from __future__ import annotations

import logging
import math
import threading
import time
from dataclasses import dataclass, field, replace
from weakref import WeakSet

from agent_backend_switch.outcomes import CancelAnswer, NotCompleted, Progress, RunInfo, TaskResult
from agent_backend_switch.tasks import TaskClient

from . import wording

log = logging.getLogger(__name__)
_TERMINAL = frozenset({"canceled", "completed", "failed", "rejected"})


@dataclass(frozen=True)
class _Cancellation:
    """One same-client/Task operation; joining never changes its deadline."""

    client: TaskClient
    task_id: str | None
    deadline: float | None
    done: threading.Event = field(default_factory=threading.Event)
    batch: _CancellationBatch | None = None
    after_batch: _CancellationBatch | None = None


@dataclass
class _CancellationBatch:
    """One actual cancel_all call and its already-running prerequisites."""

    client: TaskClient
    deadline: float | None
    prerequisites: tuple[_Cancellation, ...]
    done: threading.Event = field(default_factory=threading.Event)
    answers: list[CancelAnswer] = field(default_factory=list)
    reports: list[CancelAnswer] = field(default_factory=list)
    finished: bool = False
    succeeded: bool = False


class LLMUnavailable(RuntimeError):
    """An ordinary app precondition prevented work from starting."""


UNREACHED = "The agent backend did not answer. The request did not start. Try again in a moment."
# What a local trial's result says of its sending; the bundled ACP backend already says it (a notice and RunInfo.notices).
TRIAL_RUN_LINE = "Sent as written: the local trial has no pseudonymization."


@dataclass
class CallRecord:
    purpose: str
    model: str
    seconds: float
    prompt_chars: int
    ok: bool
    tokens: dict = field(default_factory=dict)
    error: str | None = None
    # seconds until the first answer text arrived; before it the model is reading and thinking
    # (Sonnet on Vertex thinks without streaming the thinking)
    first_text: float | None = None
    run_id: str | None = None  # The backend run named in its audit trail and session history.


class LocalAgentClient:
    """One verified workflow using the selected local agent port."""

    def __init__(self, agent, *, person: str, organization: str, name: str, running, pseudonymization=None):
        self._agent, self._running = agent, running
        self._pseudonymization = pseudonymization
        self.person, self.organization, self.name = person, organization, name
        self.task_id = self.context_id = self.session_id = None
        self._lock = threading.Lock()
        self._active = self._stop_requested = False
        self._result = None

    def _identified(self, task_id, context_id):
        with self._lock:
            self.task_id, self.context_id = task_id, context_id

    @property
    def stop_pending(self) -> bool:
        # Never save a Gateway-recoverable Stop for an in-process mock call.
        # The live turn remains busy until the synchronous call returns.
        return False

    def stop(self) -> CancelAnswer | None:
        with self._lock:
            if self._result is not None:
                return CancelAnswer(self._result.task_id, self._result.state, "The agent had already answered.")
            self._stop_requested = True
            if self.task_id:
                return CancelAnswer(self.task_id, "working", "The running call must finish before Stop is confirmed.")
            return None

    def run(self, agent, text, *, data=None, context_id=None, handle=None, on_progress=None, purpose=None) -> TaskResult:
        with self._running():
            with self._lock:
                if self._active:
                    raise NotCompleted("session_busy")
                if self._stop_requested or AgentClient.held():
                    raise NotCompleted("stopped")
                self._active, self._result = True, None
                self.task_id, self.context_id = None, context_id
            sequence, notice_sent = 0, False

            def progress(event):
                nonlocal sequence, notice_sent
                sequence = max(sequence, event.seq)
                notice_sent |= event.kind == "notice" and event.text == TRIAL_RUN_LINE
                on_progress(event)

            try:
                result = self._agent.run(agent, text=text, data=data, context_id=context_id, handle=handle,
                                         pseudonymization=self._pseudonymization,
                                         on_progress=progress if on_progress is not None else None,
                                         on_task=self._identified)
                if self._pseudonymization is None:
                    if TRIAL_RUN_LINE not in result.run.notices:
                        result = replace(result, run=replace(result.run, notices=(*result.run.notices, TRIAL_RUN_LINE)))
                    if on_progress is not None and not notice_sent:
                        on_progress(Progress(seq=sequence + 1, kind="notice", text=TRIAL_RUN_LINE))
            except BaseException:
                with self._lock:
                    self._active = False
                raise
            with self._lock:
                self._active = False
                self.task_id, self.context_id = result.task_id, result.context_id
                self.session_id = result.run.session_id
                if self._stop_requested:
                    raise NotCompleted("stopped", task_id=self.task_id, context_id=self.context_id)
                self._result = result
                return result


class AgentClient:
    """One workflow's named Tasks, using an identity-scoped borrowed SDK client."""

    held = staticmethod(lambda: None)
    _clients = WeakSet()
    _instances = WeakSet()
    _registry_lock = threading.RLock()
    _individual_cancellations = {}
    _global_cancellations = {}

    def __init__(self, task_client: TaskClient, *, person: str, organization: str | None, run_task=None,
                 platform_name: str | None = None):
        if not isinstance(person, str) or not person.startswith(("user:", "service:")):
            raise ValueError("a task client needs the verified canonical person or service principal")
        self.task_client, self.person, self.organization = task_client, person, organization
        self._run_task = run_task
        self.platform_name = platform_name
        self.model = None
        self.pseudonymization = None
        self.readiness = None
        self.before = lambda: None
        self.ended = lambda started, outcome: None
        self.calls: list[CallRecord] = []
        self.task_id = self.context_id = self.session_id = None
        self._lock = threading.RLock()
        self._stopped = threading.Event()
        self._active = False
        self._active_task = None
        self._stop_task = None
        self._attempted = self._task_ended = False
        self._callback_thread = None
        self._canceling = False
        self._cancel_operation = None
        self._sdk_callback_thread = None
        self._cancel_answer = None
        self._last_result = None
        with self._registry_lock:
            self._clients.add(task_client)
            self._instances.add(self)

    @staticmethod
    def _value(value):
        return value() if callable(value) else value

    @staticmethod
    def _model_name(model):
        if isinstance(model, dict):
            return str(model.get("name") or model.get("model") or model.get("route") or "")
        return str(model or "")

    @staticmethod
    def _producer_run(outcome) -> RunInfo | None:
        run = getattr(outcome, "run", None)
        return run if isinstance(outcome, NotCompleted) and isinstance(run, RunInfo) else None

    @property
    def name(self) -> str:
        try:
            ready = self._value(self.readiness)
        except Exception:
            ready = None
        name = self._model_name(ready.get("model")) if isinstance(ready, dict) else ""
        used = self._last_result.run.model if self._last_result is not None else None
        return name or self._model_name(used) or self.model or self.platform_name or "Agent"

    @staticmethod
    def _cancel_budget(client):
        timeout = client.timeout
        if type(timeout) in (int, float):
            try:
                budget = timeout + 1
                if timeout >= 0 and math.isfinite(budget) and 0 < budget <= threading.TIMEOUT_MAX:
                    return budget
            except OverflowError:
                pass
        return None

    @staticmethod
    def _wait_cancel(operation):
        if operation.done.is_set():
            return True
        if operation.deadline is None:
            return False
        remaining = operation.deadline - time.monotonic()
        if not 0 < remaining <= threading.TIMEOUT_MAX:
            return operation.done.is_set()
        try:
            return operation.done.wait(remaining)
        except OverflowError:
            return operation.done.is_set()

    def _accept_cancel(self, client, task_id, answer):
        # The caller holds this wrapper's lock; no state is inferred from intent.
        current = self._active_task or self._stop_task
        if (self.task_client is not client or current != task_id or not isinstance(answer, CancelAnswer)
                or answer.task_id != task_id):
            return
        previous = self._cancel_answer
        if previous is None or previous.task_id != task_id or previous.state not in _TERMINAL:
            self._cancel_answer = answer
        self._task_ended = self._task_ended or self._cancel_answer.state in _TERMINAL

    def _begin_cancel(self, task_id, *, after_batch=None):
        # Registry then wrapper lock are held by the caller.
        cls, client = type(self), self.task_client
        operation = cls._individual_cancellations.get((client, task_id))
        if operation is not None and not operation.done.is_set():
            self._cancel_operation, self._canceling = operation, True
            return operation, False
        batch = cls._global_cancellations.get(client)
        if batch is not None and not batch.finished:
            operation = _Cancellation(client, task_id, batch.deadline, batch.done, batch=batch)
            self._cancel_operation, self._canceling = operation, True
            return operation, False
        budget = self._cancel_budget(client)
        deadline = time.monotonic() + budget if budget is not None else None
        operation = _Cancellation(client, task_id, deadline, after_batch=after_batch)
        cls._individual_cancellations[(client, task_id)] = operation
        self._cancel_operation, self._canceling = operation, True
        return operation, True

    def _on_task(self, task_id, context_id):
        launch = None
        with self._registry_lock, self._lock:
            self.task_id = self._active_task = self._stop_task = task_id
            self.context_id = context_id
            self._callback_thread = threading.get_ident()
            self._sdk_callback_thread = self._callback_thread
            operation = self._cancel_operation
            batch = operation.batch if operation is not None and operation.client is self.task_client else None
            if batch is not None and operation.task_id in (None, task_id):
                self._cancel_operation = _Cancellation(self.task_client, task_id, operation.deadline,
                                                      operation.done, batch=batch)
                answer = next((item for item in batch.answers if item.task_id == task_id), None)
                if answer is not None:
                    self._accept_cancel(self.task_client, task_id, answer)
                elif batch.finished and batch.succeeded and not self._task_ended:
                    # Discovery preceded this Task: this is its first actual cancel, not a renewed batch.
                    operation, owner = self._begin_cancel(task_id, after_batch=batch)
                    if owner:
                        launch = operation
            elif self._stopped.is_set() and not self._canceling:
                operation, owner = self._begin_cancel(task_id)
                if owner:
                    launch = operation
        if launch is not None:
            self._launch_cancel(launch)

    @classmethod
    def _finish_cancel(cls, operation, answer):
        with cls._registry_lock:
            for instance in list(cls._instances):
                with instance._lock:
                    instance._accept_cancel(operation.client, operation.task_id, answer)
                    if instance._cancel_operation is operation:
                        instance._canceling = False
            key = (operation.client, operation.task_id)
            if cls._individual_cancellations.get(key) is operation:
                cls._individual_cancellations.pop(key)
        operation.done.set()

    def _launch_cancel(self, operation):
        try:
            threading.Thread(target=self._cancel, args=(operation,), daemon=True, name="orrery-task-stop").start()
        except BaseException:
            self._finish_cancel(operation, CancelAnswer(operation.task_id or "", "unknown",
                                "The agent backend could not confirm that the task stopped."))
            raise

    def _schedule_cancel(self, task_id):
        with self._registry_lock, self._lock:
            if self._canceling:
                return
            operation, owner = self._begin_cancel(task_id)
        if owner:
            self._launch_cancel(operation)

    def _cancel(self, operation):
        task_id = operation.task_id
        answer = CancelAnswer(task_id or "", "unknown", "The agent backend could not confirm that the task stopped.")
        try:
            if operation.deadline is None or time.monotonic() >= operation.deadline:
                return answer
            try:
                answer = operation.client.cancel(task_id)
            except NotCompleted as outcome:
                answer = CancelAnswer(task_id, "unknown", wording.sentence(outcome, platform_name=self.platform_name))
            except Exception as error:
                log.warning("Orrery could not cancel Task %s: %s", task_id, type(error).__name__)
            return answer
        finally:
            self._finish_cancel(operation, answer)

    def _wait_for_cancel(self, exception_task):
        if threading.get_ident() == self._sdk_callback_thread:
            return
        with self._lock:
            operation = self._cancel_operation
            current = self._active_task or self._stop_task
            if (current is None or operation is None or operation.client is not self.task_client
                    or operation.task_id != current or exception_task not in (None, current)):
                return
        self._wait_cancel(operation)
        with self._lock:
            following = self._cancel_operation
            handoff = (operation.batch is not None and following is not None and following is not operation
                and following.after_batch is operation.batch and following.client is operation.client
                and following.task_id == current)
        if handoff:
            # A newly identified Task's first cancellation owns its own original SDK budget.
            self._wait_cancel(following)

    @property
    def stop_pending(self) -> bool:
        """Stop was requested, but this workflow has no confirmed terminal result."""
        with self._lock:
            return self._stopped.is_set() and self._attempted and not self._task_ended

    def _stop_outcome(self) -> NotCompleted:
        with self._lock:
            if self._cancel_answer is not None and self._cancel_answer.state == "canceled":
                return NotCompleted("stopped", task_id=self.task_id, context_id=self.context_id)
            outcome = NotCompleted("interrupted", task_id=self.task_id, context_id=self.context_id,
                outcome={"stop_requested": True, "cancel_confirmed": self._task_ended})
        outcome.detail = wording.sentence(outcome, platform_name=self.platform_name)
        outcome.args = (outcome.detail,)
        return outcome

    def stop(self) -> CancelAnswer | None:
        """Request Stop; return only an actual platform acknowledgement when known."""
        with self._registry_lock, self._lock:
            task_id = self._active_task or self._stop_task
            if self._cancel_answer is not None and self._cancel_answer.state in _TERMINAL:
                self._stopped.set()
                return self._cancel_answer
            if self._last_result is not None:
                self._stopped.set()
                self._cancel_answer = CancelAnswer(self._last_result.task_id, self._last_result.state, "already ended")
                return self._cancel_answer
            if task_id is None or self._canceling:
                self._stopped.set()
                return None
            in_callback = threading.get_ident() == self._callback_thread
            operation, owner = self._begin_cancel(task_id)
            self._stopped.set()
        if not owner:
            return None
        if in_callback:
            self._launch_cancel(operation)
            return None
        return self._cancel(operation)

    @classmethod
    def going(cls) -> int:
        with cls._registry_lock:
            return sum(client._active for client in cls._instances)

    @classmethod
    def _finish_global(cls, batch, actual, reports, *, succeeded=False):
        launches = []
        with cls._registry_lock:
            if batch.finished:
                return
            batch.finished, batch.succeeded = True, succeeded
            batch.answers.extend(actual)
            batch.reports.extend(reports)
            if cls._global_cancellations.get(batch.client) is batch:
                cls._global_cancellations.pop(batch.client)
            for instance in list(cls._instances):
                with instance._lock:
                    task_id = instance._active_task or instance._stop_task
                    if instance.task_client is not batch.client:
                        continue
                    answer = next((item for item in actual if task_id is not None and item.task_id == task_id), None)
                    if answer is not None:
                        instance._accept_cancel(batch.client, task_id, answer)
                    operation = instance._cancel_operation
                    if operation is None or operation.batch is not batch:
                        continue
                    if answer is None and succeeded and task_id is not None and not instance._task_ended:
                        following, owner = instance._begin_cancel(task_id, after_batch=batch)
                        if owner:
                            launches.append((instance, following))
                    else:
                        instance._canceling = False
        launched = set()
        try:
            for instance, operation in launches:
                launched.add(id(operation))
                try:
                    instance._launch_cancel(operation)
                except Exception as error:
                    log.warning("Orrery could not start its Task cancellation: %s", type(error).__name__)
        finally:
            for _instance, operation in launches:
                if id(operation) not in launched:
                    cls._finish_cancel(operation, CancelAnswer(operation.task_id or "", "unknown",
                                       "The agent backend could not confirm that the task stopped."))
            batch.done.set()

    @classmethod
    def stop_all(cls) -> list[CancelAnswer]:
        """Cancel only the identity/context and agent scope of each registered client."""
        plans = []
        with cls._registry_lock:
            clients, instances = list(cls._clients), list(cls._instances)
            reserved = cursor = time.monotonic()
            for client in clients:
                batch = cls._global_cancellations.get(client)
                owner = batch is None or batch.finished
                if owner:
                    prerequisites = tuple(operation for (borrowed, _task), operation in
                        cls._individual_cancellations.items() if borrowed is client and not operation.done.is_set())
                    budget, deadline = cls._cancel_budget(client), None
                    if budget is not None and all(item.deadline is not None for item in prerequisites):
                        start = max([cursor, *(item.deadline for item in prerequisites)])
                        candidate = start + budget
                        if math.isfinite(candidate) and 0 < candidate - reserved <= threading.TIMEOUT_MAX:
                            deadline, cursor = candidate, candidate
                    batch = _CancellationBatch(client, deadline, prerequisites)
                    cls._global_cancellations[client] = batch
                elif batch.deadline is not None:
                    cursor = max(cursor, batch.deadline)
                plans.append((batch, owner))
                for instance in instances:
                    with instance._lock:
                        if instance.task_client is not client:
                            continue
                        if instance._task_ended:
                            continue
                        current = instance._cancel_operation
                        if current is not None and current.batch is None and not current.done.is_set():
                            continue
                        task_id = instance._active_task or instance._stop_task
                        instance._cancel_operation = _Cancellation(client, task_id, batch.deadline,
                                                                  batch.done, batch=batch)
                        instance._canceling = not batch.finished
            # Every same-client/Task reservation precedes visibility of global Stop intent.
            for instance in instances:
                with instance._lock:
                    instance._stopped.set()
        answers = []
        try:
            for batch, owner in plans:
                with cls._registry_lock:
                    in_callback = any(instance.task_client is batch.client
                        and instance._sdk_callback_thread == threading.get_ident() for instance in cls._instances)
                pending = CancelAnswer("", "unknown", "The agent backend could not confirm that its scoped tasks stopped.")
                if not owner:
                    answers.extend(batch.reports if not in_callback and cls._wait_cancel(batch) else [pending])
                    continue
                actual, reports, succeeded = [], [], False
                try:
                    if (in_callback or batch.deadline is None or
                            not all(cls._wait_cancel(item) for item in batch.prerequisites) or
                            time.monotonic() >= batch.deadline):
                        reports = [pending]
                    else:
                        actual = batch.client.cancel_all()
                        reports, succeeded = actual, True
                except NotCompleted as outcome:
                    reports = [CancelAnswer(outcome.task_id or "", "unknown", wording.sentence(outcome))]
                except RuntimeError:
                    log.info("A task client was already closed while stopping Orrery's work.")
                except OverflowError:
                    reports = [pending]
                finally:
                    cls._finish_global(batch, actual, reports, succeeded=succeeded)
                answers.extend(reports)
        finally:
            for batch, owner in plans:
                if owner and not batch.finished:
                    cls._finish_global(batch, [], [CancelAnswer("", "unknown",
                        "The agent backend could not confirm that its scoped tasks stopped.")])
        return answers

    @classmethod
    def close_all(cls) -> list[str]:
        """Close and deregister borrowed clients after their owning pool cancels work."""
        with cls._registry_lock:
            clients = list(cls._clients)
            cls._clients.clear()
        errors = []
        for client in clients:
            try:
                client.close()
            except Exception as error:
                errors.append(type(error).__name__ + ": " + str(error)[:200])
        return errors

    def _complete(self, operation, on_progress):
        waiting = None

        def notify(kind, pause):
            if on_progress is not None:
                text = wording.waiting(pause, platform_name=self.platform_name) if kind == "wait" else None
                on_progress(Progress(kind=kind, text=text,
                    output={"summary": pause.summary, "url": pause.url, "id": pause.id}))

        try:
            while True:
                try:
                    return operation()
                except NotCompleted as outcome:
                    if waiting is not None:
                        notify("wait-over", waiting)
                        waiting = None
                    if outcome.pause is None or not outcome.task_id:
                        raise
                    with self._lock:
                        self.task_id = self._active_task = self._stop_task = outcome.task_id
                        self.context_id = outcome.context_id
                    waiting = outcome.pause
                    notify("wait", waiting)
                    if self._stopped.is_set():
                        raise self._stop_outcome()
                    task_id = outcome.task_id
                    operation = lambda: self.task_client.follow(task_id, on_progress=on_progress)
        finally:
            if waiting is not None:
                try:
                    notify("wait-over", waiting)
                except Exception:
                    log.warning("Orrery could not report that the Task's wait ended.")

    def run(self, agent, text, *, data=None, context_id=None, handle=None, on_progress=None,
            purpose: str | None = None) -> TaskResult:
        """Run one named Task, following its decisions without changing its configuration."""
        with self._lock:
            if self._active:
                raise NotCompleted("session_busy")
            held = type(self).held()
            if self._stopped.is_set() or held:
                raise NotCompleted("stopped", detail=held or None)
            self._active, self._active_task = True, None
            self._cancel_answer, self._last_result = None, None
            self._stop_task = None
            self._attempted = self._task_ended = False
            self.task_id, self.context_id, self.session_id = None, context_id, None
        started, first_text = time.time(), []
        result = outcome = run_info = None
        invoked = False

        def progress(value):
            self._callback_thread = threading.get_ident()
            if value.kind == "text" and value.text and not first_text:
                first_text.append(round(time.time() - started, 2))
            if on_progress is not None:
                on_progress(value)

        try:
            self.before()
            if self._stopped.is_set():
                raise NotCompleted("stopped")
            invoked = True
            self._attempted = True
            run_task = self._run_task or self.task_client.run
            result = self._complete(lambda: run_task(agent, text=text, data=data, context_id=context_id,
                handle=handle, pseudonymization=self._value(self.pseudonymization), model=self.model,
                on_progress=progress, on_task=self._on_task), progress)
            run_info = result.run
            with self._lock:
                self.task_id, self.context_id = result.task_id, result.context_id
                self.session_id, self._last_result = result.run.session_id, result
                self._task_ended = result.state in _TERMINAL
            if self._stopped.is_set():
                raise self._stop_outcome()
            return result
        except BaseException as error:
            outcome = error
            terminal_run = self._producer_run(error)
            if terminal_run is not None:
                run_info = terminal_run
                with self._lock:
                    self.task_id = error.task_id or self.task_id
                    self.context_id = error.context_id or self.context_id
                    self.session_id = terminal_run.session_id
                    self._task_ended = True
            requested = self._stopped.is_set()
            if self._active_task is not None and not self._task_ended and not requested:
                self.stop()
            confirmed_canceled = False
            if requested and isinstance(error, NotCompleted):
                self._wait_for_cancel(error.task_id)
                with self._lock:
                    answer = self._cancel_answer
                    task_id = self._active_task or self._stop_task
                    confirmed_canceled = (task_id is not None and isinstance(answer, CancelAnswer)
                        and answer.task_id == task_id and error.task_id in (None, task_id)
                        and answer.state == "canceled")
                    if confirmed_canceled:
                        outcome = NotCompleted("stopped", task_id=task_id, context_id=self.context_id,
                                               run=terminal_run)
            if confirmed_canceled:
                raise outcome from error
            if self.stop_pending:
                outcome = self._stop_outcome()
                raise outcome from error
            if requested and invoked and isinstance(error, NotCompleted):
                error.outcome.update(stop_requested=True, cancel_confirmed=self._task_ended)
            raise
        finally:
            try:
                if invoked:
                    try:
                        self.ended(started, outcome)
                    except BaseException as error:
                        outcome = error
                        raise
                    finally:
                        self.calls.append(CallRecord(purpose or agent,
                            (self._model_name(run_info.model) if run_info is not None else "")
                            or (self.name if outcome is None else ""),
                            round(time.time() - started, 2), len(text), outcome is None,
                            tokens=dict(run_info.token_usage) if run_info is not None else {},
                            error=(wording.sentence(outcome, platform_name=self.platform_name)
                                   if isinstance(outcome, NotCompleted) else str(outcome)[:400] if outcome else None),
                            first_text=first_text[0] if first_text else None,
                            run_id=run_info.run_id if run_info is not None else None))
            finally:
                with self._lock:
                    self._active, self._active_task = False, None
                    self._callback_thread = None
                    self._sdk_callback_thread = None
