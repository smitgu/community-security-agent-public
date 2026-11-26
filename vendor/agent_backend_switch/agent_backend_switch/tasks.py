"""Synchronous A2A task calls, with one owned event loop per client."""
from __future__ import annotations

import asyncio
import concurrent.futures
import contextlib
import contextvars
import threading
from collections.abc import Callable, Collection
from dataclasses import dataclass, fields
from uuid import uuid4

import httpx
from a2a.client import A2ACardResolver, Client, ClientCallContext, ClientConfig, ClientFactory
from a2a.client.errors import A2AClientError, AgentCardResolutionError
from a2a.server.tasks.task_manager import append_artifact_to_task
from a2a.types import (AgentCard, CancelTaskRequest, GetExtendedAgentCardRequest, GetTaskRequest, ListTasksRequest, Message, Part, Role,
                       SendMessageRequest, SubscribeToTaskRequest, Task, TaskState)
from a2a.utils.errors import A2AError, InvalidParamsError, MethodNotFoundError, TaskNotCancelableError, TaskNotFoundError, UnsupportedOperationError
from google.protobuf.json_format import MessageToDict, ParseDict
from google.protobuf.struct_pb2 import Value

from . import namespace as ns
from .capabilities import from_cards
from .outcomes import PLATFORM_OUTCOME_CODES, CancelAnswer, CutAnswer, Handling, NotCompleted, PartialAnswer, Pause, Progress, RunInfo, TaskResult

_TERMINAL = frozenset({"completed", "failed", "canceled", "rejected"})
_RESPONSES = frozenset({"progress", "outcome", "pause", "run"})
_CALL_STATE = contextvars.ContextVar("task_call", default=None)
_TASK_NOTIFICATION = contextvars.ContextVar("task_notification", default=None)


def _state(task):
    return TaskState.Name(task.status.state).removeprefix("TASK_STATE_").lower()


def _extension(metadata, name):
    return next((value for key, value in metadata.items() if ns.name_of(key) == name), None)


def _run_info(metadata):
    run = _extension(metadata, "run")
    if not isinstance(run, dict) or not isinstance(run.get("run_id"), str) or not run["run_id"]:
        return None
    return _record(RunInfo, {**run, "notices": tuple(run.get("notices", ()))})


def _partial_answer(task, code):
    if code != "output_cut":
        return None
    artifact = next((value for value in task.artifacts if value.name == "partial-answer"), None)
    if artifact is None or not artifact.parts or any(
            not part.HasField("text") or part.media_type != "text/plain" for part in artifact.parts):
        return None
    metadata = MessageToDict(artifact.metadata)
    cut = metadata.get("cut_answer")
    if metadata.get("partial") is not True or not isinstance(cut, dict):
        return None
    reason, notice, action = cut.get("reason"), cut.get("notice"), cut.get("continue")
    message = action.get("message") if isinstance(action, dict) else None
    if not isinstance(reason, str) or reason not in {"length", "max_tokens", "max_output_tokens", "model_context_window_exceeded"}:
        return None
    if not all(isinstance(value, str) and value.strip() for value in (notice, message)):
        return None
    text = "\n".join(part.text for part in artifact.parts)
    return PartialAnswer(text, CutAnswer(reason, notice, message)) if text.strip() else None


def _outcome_data(value):
    if isinstance(value, list):
        return next((found for item in value if (found := _outcome_data(item))), None)
    if not isinstance(value, dict):
        return None
    code = value.get("code")
    if isinstance(code, str) and code in PLATFORM_OUTCOME_CODES:
        return value
    for key in ("metadata", "error", "data", "details"):
        if found := _outcome_data(value.get(key)):
            return found
    return None


def _platform_outcome(exc):
    seen = set()
    while exc is not None and id(exc) not in seen:
        seen.add(id(exc))
        if found := _outcome_data(getattr(exc, "data", None)):
            return found
        if isinstance(exc, httpx.HTTPStatusError):
            try:
                if found := _outcome_data(exc.response.json()):
                    return found
            except ValueError:
                pass
        exc = exc.__cause__ or exc.__context__
    return None


def _authentication_required(exc):
    def unauthenticated(value):
        if isinstance(value, list):
            return any(unauthenticated(item) for item in value)
        if not isinstance(value, dict):
            return False
        return (value.get('status') == 'UNAUTHENTICATED' or value.get('reason') == 'UNAUTHENTICATED'
                or any(unauthenticated(value.get(key)) for key in ('error', 'data', 'details')))
    seen = set()
    while exc is not None and id(exc) not in seen:
        seen.add(id(exc))
        if getattr(exc, 'status_code', None) == 401 or unauthenticated(getattr(exc, 'data', None)):
            return True
        if isinstance(exc, httpx.HTTPStatusError) and exc.response.status_code == 401:
            return True
        exc = exc.__cause__ or exc.__context__
    return False


def _refusal(exc, task_id=None, context_id=None):
    outcome = _platform_outcome(exc) or {}
    code = outcome.get("code") or ("auth_required" if _authentication_required(exc) else "interrupted")
    return NotCompleted(code, detail=outcome.get("detail") or str(exc),
                        stop_reason=outcome.get("stop_reason"), task_id=task_id, context_id=context_id,
                        outcome=outcome)


def _unsupported(exc):
    if _platform_outcome(exc) is not None:
        return False
    if isinstance(exc, (UnsupportedOperationError, MethodNotFoundError)):
        return True
    if isinstance(exc, A2AClientError):
        exc = exc.__cause__
    return isinstance(exc, httpx.HTTPStatusError) and exc.response.status_code == 501


def _numbers(value):
    if isinstance(value, float) and value.is_integer():
        return int(value)
    if isinstance(value, dict):
        return {key: _numbers(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return type(value)(_numbers(item) for item in value)
    return value


def _record(cls, value):
    allowed = {field.name for field in fields(cls)}
    return cls(**{key: _numbers(item) for key, item in value.items() if key in allowed})


def _connection_lost(exc):
    seen = set()
    while exc is not None and id(exc) not in seen:
        seen.add(id(exc))
        if isinstance(exc, httpx.TransportError):
            return True
        exc = exc.__cause__ or exc.__context__
    return False


@dataclass
class _Agent:
    name: str
    card: AgentCard
    sdk: Client
    http: httpx.AsyncClient
    root: str | None
    extensions: frozenset[str]


class TaskClient:
    """Call the SDK on a daemon thread; progress callbacks run on that same thread."""
    def __init__(self, base_url: str, token: Callable[[], str], *, binding: str = "HTTP+JSON", timeout: float = 1800.0,
                 agents: Collection[str] | None = None):
        self.base_url = base_url.rstrip("/")
        self.token, self.binding, self.timeout = token, binding, timeout
        self._agent_scope = frozenset(agents) if agents is not None else None
        self._agents, self._versions, self._tasks, self._last, self._pauses, self._activated = {}, {}, {}, {}, {}, {}
        self._started = set()
        self._http = None
        self._closed = False
        self._loop = asyncio.new_event_loop()
        self._ready = threading.Event()
        self._thread = threading.Thread(target=self._serve_loop, daemon=True, name="a2a-task-client")
        self._thread.start()
        self._ready.wait()

    def _serve_loop(self):
        asyncio.set_event_loop(self._loop)
        self._ready.set()
        try:
            self._loop.run_forever()
        finally:
            pending = asyncio.all_tasks(self._loop)
            for task in pending:
                task.cancel()
            self._loop.run_until_complete(asyncio.gather(*pending, return_exceptions=True))
            self._loop.run_until_complete(self._loop.shutdown_asyncgens())
            self._loop.close()

    def _call(self, coroutine, *, task_id=None, context_id=None, on_task=None):
        if self._closed or threading.current_thread() is self._thread:
            coroutine.close()
            raise RuntimeError("the task client is closed or called from its own callback")
        previous = self._last.get(task_id)
        state = {"task_id": task_id, "context_id": context_id or (previous.context_id if previous else None)}
        future = asyncio.run_coroutine_threadsafe(self._bounded(coroutine, state, on_task=on_task), self._loop)
        try:
            return future.result(timeout=self.timeout + 1)
        except concurrent.futures.TimeoutError as exc:
            future.cancel()
            raise NotCompleted("timed_out", detail="The task call timed out.", **state) from exc

    async def _bounded(self, coroutine, state, *, on_task=None):
        token = _CALL_STATE.set(state)
        notification_token = _TASK_NOTIFICATION.set({"callback": on_task, "sent": False})
        try:
            async with asyncio.timeout(self.timeout):
                return await coroutine
        except TimeoutError as exc:
            raise NotCompleted("timed_out", detail="The task call timed out.", **state) from exc
        except NotCompleted as exc:
            if exc.task_id is None:
                exc.task_id = state["task_id"]
            if exc.context_id is None:
                exc.context_id = state["context_id"]
            raise
        except (A2AError, httpx.HTTPError) as exc:
            raise _refusal(exc, **state) from exc
        finally:
            _TASK_NOTIFICATION.reset(notification_token)
            _CALL_STATE.reset(token)

    def _headers(self, extensions=()):
        headers = {"A2A-Version": "1.0"}
        token = (self.token() or "").strip()
        if token:
            headers["Authorization"] = f"Bearer {token}"
        if extensions:
            headers["A2A-Extensions"] = ", ".join(sorted(extensions))
        return headers

    def _context(self, extensions=()):
        return ClientCallContext(service_parameters=self._headers(extensions), timeout=self.timeout)

    async def _http_client(self):
        if self._http is None:
            self._http = httpx.AsyncClient(timeout=self.timeout, trust_env=False)
        return self._http

    async def _agent(self, name):
        http = await self._http_client()
        try:
            card = await A2ACardResolver(http, self.base_url).get_agent_card(
                f"/a2a/agents/{name}/agent-card.json", http_kwargs={"headers": self._headers()})
        except AgentCardResolutionError as exc:
            if _platform_outcome(exc) is not None or _authentication_required(exc):
                raise _refusal(exc) from exc
            code = "agent_unknown" if exc.status_code == 404 else "executor_unavailable"
            raise NotCompleted(code, detail=str(exc)) from exc
        key = (name, card.version)
        if key in self._versions:
            self._agents[name] = self._versions[key]
            return self._versions[key]
        if not any(interface.tenant == name for interface in card.supported_interfaces):
            raise NotCompleted("agent_unknown", detail=f"This platform cannot name the agent {name}.")
        protocols = [self.binding] + [value for value in ("HTTP+JSON", "JSONRPC") if value != self.binding]
        connection = httpx.AsyncClient(timeout=self.timeout, trust_env=False)
        try:
            sdk = ClientFactory(ClientConfig(streaming=True, polling=not card.capabilities.streaming, httpx_client=connection,
                supported_protocol_bindings=protocols, use_client_preference=True)).create(card)
        except BaseException:
            await connection.aclose()
            raise
        root = ns.choose_root(item.uri for item in card.capabilities.extensions)
        extensions = frozenset(extension for item in card.capabilities.extensions
                               if ns.root_of(item.uri) == root and (extension := ns.name_of(item.uri)) is not None)
        entry = _Agent(name, card, sdk, connection, root, extensions)
        self._versions[key] = self._agents[name] = entry
        return entry

    def _remember(self, task, agent):
        state = _CALL_STATE.get()
        if state is not None:
            state["task_id"] = task.id or state["task_id"]
            state["context_id"] = task.context_id or state["context_id"]
        self._tasks.setdefault(task.id, agent)
        self._last[task.id] = task
        notification = _TASK_NOTIFICATION.get()
        if task.id and notification and notification["callback"] is not None and not notification["sent"]:
            notification["sent"] = True
            notification["callback"](task.id, task.context_id or None)

    def _request(self, agent, *, text, metadata, task_id=None, context_id=None, data=None):
        parts = [Part(text=text)]
        if data is not None:
            parts.append(Part(data=ParseDict(data, Value()), media_type="application/json"))
        return SendMessageRequest(tenant=agent.name, message=Message(message_id=str(uuid4()), role=Role.ROLE_USER,
            task_id=task_id or "", context_id=context_id or "", parts=parts, metadata=metadata))

    def run(self, agent, *, text, data=None, context_id=None, handle=None, handling=None,
            pseudonymization=None, model=None, on_progress=None, on_task=None) -> TaskResult:
        return self._call(self._run(agent, text=text, data=data, context_id=context_id, handle=handle,
            handling=handling, pseudonymization=pseudonymization, model=model, on_progress=on_progress),
            context_id=context_id, on_task=on_task)

    def _run_with_record(self, agent, checker, *, on_task=None, **arguments):
        """Check the selected sending entry in the factory before constructing its payload."""
        return self._call(self._run(agent, before_send=checker, **arguments),
                          context_id=arguments.get('context_id'), on_task=on_task)

    async def _readiness(self, entry, *, handling, handle):
        needs_handling = handling is not None and tuple(handling.allowed_model_routes) == ("in-environment",)
        needs_handle = handle is not None or any(
            declaration.required and ns.name_of(declaration.uri) == "task-handle"
            for declaration in entry.card.capabilities.extensions)
        if not needs_handling and not needs_handle:
            return
        available = entry.card.capabilities.extended_agent_card
        if available:
            try:
                await entry.sdk.get_extended_agent_card(GetExtendedAgentCardRequest(tenant=entry.name),
                                                        context=self._context())
            except (A2AError, httpx.HTTPError) as exc:
                if (_platform_outcome(exc) is not None
                        or not _unsupported(exc) and getattr(exc, "status_code", None) != 404):
                    raise
                available = False
        if available:
            return
        if needs_handling:
            raise NotCompleted("handling_model_route", detail=(
                "this platform offers no extended Agent Card, so its handling cannot be confirmed"))
        raise NotCompleted("extension_required", detail=(
            "this platform offers no extended Agent Card, so task-handle/v1 cannot be confirmed"))

    async def _run(self, name, *, text, data, context_id, handle, handling, pseudonymization, model, on_progress, before_send=None):
        entry = await self._agent(name)
        if before_send is not None:
            before_send(from_cards(entry.card), handling=handling, pseudonymization=pseudonymization)
        await self._readiness(entry, handling=handling, handle=handle)
        supplied = {}
        if handle is not None:
            supplied["task-handle"] = {"handle": handle}
        if handling is not None:
            supplied["handling"] = {"tlp": handling.tlp, "allowed_model_routes": list(handling.allowed_model_routes)}
        if pseudonymization is not None:
            supplied["pseudonymization"] = {"minimum": pseudonymization.minimum, "terms": list(pseudonymization.terms)}
        if model is not None:
            supplied["model"] = {"route": model}
        activated = (set(supplied) | _RESPONSES) & entry.extensions
        for declaration in entry.card.capabilities.extensions:
            extension = ns.name_of(declaration.uri)
            if extension and declaration.required and extension not in activated:
                raise NotCompleted("extension_required", detail=f"The platform requires {declaration.uri}.")
        metadata = {ns.uri(name, entry.root): value for name, value in supplied.items()
                    if name in entry.extensions and entry.root is not None}
        extensions = set(metadata) | {ns.uri(name, entry.root) for name in _RESPONSES
                                     if name in entry.extensions and entry.root is not None}
        request = self._request(entry, text=text, metadata=metadata, context_id=context_id, data=data)
        reconnected = False
        try:
            async with contextlib.aclosing(entry.sdk.send_message(request, context=self._context(extensions))) as stream:
                result, task = await self._consume(stream, entry, on_progress=on_progress, extensions=extensions, started=True)
            if result is not None:
                return result
            if task is not None:
                if not entry.card.capabilities.streaming:
                    return await self._poll(task.id, entry)
                reconnected = True
                return await self._follow(task.id, on_progress=on_progress)
            raise NotCompleted("interrupted", detail="The task stream ended before its answer.",
                               task_id=task.id if task else None, context_id=task.context_id if task else None)
        except NotCompleted as exc:
            if not reconnected and exc.task_id and not exc.outcome and _connection_lost(exc):
                return await self._follow(exc.task_id, on_progress=on_progress)
            raise
        except (A2AError, httpx.HTTPError) as exc:
            raise _refusal(exc, request.message.task_id or None, request.message.context_id or None) from exc

    async def _consume(self, stream, entry, *, on_progress=None, extensions=(), ignore_pause=None, started=False):
        task = None
        iterator = aiter(stream)
        while True:
            try:
                event = await anext(iterator)
            except StopAsyncIteration:
                break
            except (A2AError, httpx.HTTPError) as exc:
                raise _refusal(exc, task.id if task else None, task.context_id if task else None) from exc
            if event.HasField("message"):
                return self._message_result(event.message), None
            if event.HasField("task"):
                task = event.task
            elif event.HasField("status_update"):
                update = event.status_update
                if task is None:
                    task = Task(id=update.task_id, context_id=update.context_id)
                task.status.CopyFrom(update.status)
                self._remember(task, entry)
                progress = _extension(MessageToDict(update.metadata), "progress")
                if progress is not None and on_progress is not None:
                    on_progress(_record(Progress, progress))
            elif event.HasField("artifact_update"):
                update = event.artifact_update
                if task is None:
                    task = Task(id=update.task_id, context_id=update.context_id)
                append_artifact_to_task(task, update)
            if task is None:
                continue
            self._remember(task, entry)
            if started:
                self._started.add(task.id)
            self._activated[task.id] = frozenset(extensions)
            state = _state(task)
            if state == "input_required" and ignore_pause is not None:
                pause = _extension(MessageToDict(task.status.message.metadata), "pause") or {}
                if pause.get("id") == ignore_pause:
                    continue
            if state in _TERMINAL or state in {"input_required", "auth_required"}:
                return await self._result(task, entry), task
        return None, task

    @staticmethod
    def _message_result(message):
        text, data = TaskClient._parts(message.parts)
        return TaskResult("completed", message.task_id or None, message.context_id or None,
                          answer_text=text, answer_json=data)

    @staticmethod
    def _parts(parts):
        text, data = [], None
        for part in parts:
            if part.HasField("text"):
                text.append(part.text)
            if part.HasField("data"):
                data = MessageToDict(part.data)
        return "\n".join(text), data

    async def _result(self, task, entry):
        state = _state(task)
        metadata = MessageToDict(task.status.message.metadata)
        if state == "auth_required":
            detail, _ = self._parts(task.status.message.parts)
            await self._cancel(task.id, entry)
            raise NotCompleted("auth_required", detail=detail, task_id=task.id, context_id=task.context_id)
        if state != "completed":
            outcome = _extension(metadata, "outcome") or {}
            raw_pause = _extension(metadata, "pause")
            pause = None
            if raw_pause is not None:
                raw_pause["app_may"] = tuple(raw_pause.get("app_may", ()))
                pause = _record(Pause, raw_pause)
                self._pauses[task.id] = pause.id
            detail, _ = self._parts(task.status.message.parts)
            code = outcome.get("code") or ("needs_approval" if pause and pause.kind == "approval" else "needs_input")
            raise NotCompleted(code, stop_reason=outcome.get("stop_reason"), detail=outcome.get("detail", detail),
                               pause=pause, task_id=task.id, context_id=task.context_id, outcome=outcome,
                               partial=_partial_answer(task, code), run=_run_info(metadata) if state in _TERMINAL else None)
        answer = next((artifact for artifact in task.artifacts if artifact.name == "answer"), None)
        text, data = self._parts(answer.parts if answer is not None else ())
        run = _extension(metadata, "run") or {}
        run["notices"] = tuple(run.get("notices", ()))
        label = _extension(MessageToDict(answer.metadata), "handling") if answer is not None else None
        handling = Handling(label["tlp"], tuple(label["allowed_model_routes"])) if label else None
        return TaskResult(state, task.id, task.context_id, text, data, _record(RunInfo, run),
                          tuple(MessageToDict(value) for value in task.artifacts), handling)

    def _extensions(self, task_id, entry):
        if task_id in self._activated:
            return self._activated[task_id]
        required = {ns.name_of(declaration.uri) for declaration in entry.card.capabilities.extensions
                    if declaration.required}
        return frozenset(ns.uri(name, entry.root) for name in (_RESPONSES | required) & entry.extensions)

    async def _get(self, task_id, entry):
        task = await entry.sdk.get_task(GetTaskRequest(id=task_id, tenant=entry.name),
                                       context=self._context(self._extensions(task_id, entry)))
        self._remember(task, entry)
        return task

    async def _discover(self):
        http = await self._http_client()
        response = await http.get(self.base_url + "/a2a/agents", headers=self._headers())
        response.raise_for_status()
        try:
            listing = response.json()
        except ValueError as exc:
            raise _refusal(exc) from exc
        if not isinstance(listing, list):
            raise NotCompleted("interrupted", detail="The platform returned an invalid agent list.")
        for value in listing:
            name = value if isinstance(value, str) else value.get("id") if isinstance(value, dict) else None
            if name and (self._agent_scope is None or name in self._agent_scope):
                await self._agent(name)

    async def _for_task(self, task_id):
        if task_id in self._tasks:
            return self._tasks[task_id]
        await self._discover()
        for entry in self._agents.values():
            if self._agent_scope is not None and entry.name not in self._agent_scope:
                continue
            try:
                await self._get(task_id, entry)
                return entry
            except TaskNotFoundError as exc:
                if _platform_outcome(exc) is not None:
                    raise
                continue
        raise NotCompleted("interrupted", detail="The platform did not find this task.", task_id=task_id)

    def follow(self, task_id, *, on_progress=None) -> TaskResult:
        return self._call(self._follow(task_id, on_progress=on_progress), task_id=task_id)

    async def _follow(self, task_id, *, on_progress=None):
        entry = await self._for_task(task_id)
        task = await self._get(task_id, entry)
        if _state(task) in _TERMINAL or _state(task) == "auth_required":
            return await self._result(task, entry)
        pause = _extension(MessageToDict(task.status.message.metadata), "pause") or {}
        known_pause = self._pauses.get(task_id) or pause.get("id")
        if _state(task) == "input_required":
            if self._pauses.get(task_id) and pause.get("id") != self._pauses[task_id]:
                return await self._result(task, entry)
            request = self._request(entry, text="continue", task_id=task.id, context_id=task.context_id,
                                    metadata=self._pause_metadata(entry, "continue"))
            try:
                async with contextlib.aclosing(entry.sdk.send_message(request,
                        context=self._context(self._extensions(task_id, entry)))) as stream:
                    result, _ = await self._consume(stream, entry, ignore_pause=known_pause,
                                                    on_progress=on_progress, extensions=self._extensions(task_id, entry))
            except (InvalidParamsError, NotCompleted) as exc:
                cause = exc.__cause__ if isinstance(exc, NotCompleted) else exc
                if (isinstance(cause, InvalidParamsError) and _platform_outcome(cause) is None
                        and not _authentication_required(cause)):
                    # The approval can finish after the first read and before continue.
                    try:
                        retained = await self._get(task_id, entry)
                    except (A2AError, httpx.HTTPError):
                        pass
                    else:
                        if (retained.id == task.id and retained.context_id == task.context_id
                                and _state(retained) in _TERMINAL):
                            return await self._result(retained, entry)
                raise
            if result is not None:
                return result
        try:
            async with contextlib.aclosing(entry.sdk.subscribe(SubscribeToTaskRequest(id=task_id, tenant=entry.name),
                    context=self._context(self._extensions(task_id, entry)))) as stream:
                result, _ = await self._consume(stream, entry, ignore_pause=known_pause,
                                                on_progress=on_progress, extensions=self._extensions(task_id, entry))
            if result is not None:
                return result
        except NotCompleted as exc:
            cause = exc.__cause__ or exc
            if isinstance(cause, InvalidParamsError) and _platform_outcome(cause) is None:
                task = await self._get(task_id, entry)
                if _state(task) in _TERMINAL:
                    return await self._result(task, entry)
            if exc.code != "interrupted" or not _unsupported(cause):
                raise
        except (A2AError, httpx.HTTPError) as exc:
            if not _unsupported(exc):
                raise _refusal(exc, task_id, task.context_id) from exc
        except NotImplementedError:
            pass
        return await self._poll(task_id, entry, ignore_pause=known_pause)

    async def _poll(self, task_id, entry, *, ignore_pause=None):
        delay = 2
        while True:
            task = await self._get(task_id, entry)
            state = _state(task)
            if state in _TERMINAL or state == "auth_required":
                return await self._result(task, entry)
            if state == "input_required":
                pause = _extension(MessageToDict(task.status.message.metadata), "pause") or {}
                if pause.get("id") != ignore_pause:
                    return await self._result(task, entry)
            await asyncio.sleep(delay)
            delay = min(delay * 2, 10)

    def cancel(self, task_id) -> CancelAnswer:
        return self._call(self._cancel(task_id), task_id=task_id)

    async def _cancel(self, task_id, entry=None):
        entry = entry or await self._for_task(task_id)
        current = await self._get(task_id, entry)
        if _state(current) in _TERMINAL:
            return CancelAnswer(task_id, _state(current), "already ended")
        try:
            task = await entry.sdk.cancel_task(CancelTaskRequest(id=task_id, tenant=entry.name),
                                               context=self._context(self._extensions(task_id, entry)))
        except TaskNotCancelableError:
            # The answer is conclusive; a best-effort state refresh cannot change it.
            with contextlib.suppress(A2AError, httpx.HTTPError, NotCompleted, asyncio.CancelledError):
                current = await self._get(task_id, entry)
            return CancelAnswer(task_id, _state(current), "already ended")
        except A2AError as exc:
            if _unsupported(exc):
                return CancelAnswer(task_id, _state(current), "this platform cannot cancel; the task runs to the end")
            raise
        self._remember(task, entry)
        return CancelAnswer(task_id, _state(task), "canceled")

    def cancel_all(self) -> list[CancelAnswer]:
        return self._call(self._cancel_all())

    async def _cancel_all(self):
        await self._discover()
        unfinished = {}
        for entry in list(self._agents.values()):
            if self._agent_scope is not None and entry.name not in self._agent_scope:
                continue
            try:
                page = await entry.sdk.list_tasks(ListTasksRequest(tenant=entry.name), context=self._context())
                while True:
                    for task in page.tasks:
                        self._remember(task, entry)
                        if _state(task) not in _TERMINAL:
                            unfinished[task.id] = self._tasks[task.id]
                    if not page.next_page_token:
                        break
                    page = await entry.sdk.list_tasks(ListTasksRequest(tenant=entry.name, page_token=page.next_page_token),
                                                     context=self._context())
            except A2AError as exc:
                if not _unsupported(exc):
                    raise
                unfinished.update((task_id, self._tasks[task_id]) for task_id in self._started
                                  if self._tasks[task_id].name == entry.name
                                  and _state(self._last[task_id]) not in _TERMINAL)
        answers = []
        for task_id, entry in unfinished.items():
            try:
                answers.append(await self._cancel(task_id, entry))
            except (NotCompleted, A2AError, httpx.HTTPError) as exc:
                refused = exc if isinstance(exc, NotCompleted) else _refusal(exc, task_id)
                current = self._last.get(task_id)
                answers.append(CancelAnswer(task_id, _state(current) if current else "unknown",
                                            f"{refused.code}: {refused.detail or refused.code}"))
        return answers

    def _pause_metadata(self, entry, action):
        return {ns.uri("pause", entry.root): {"action": action}} if entry.root else {}

    def reject(self, task_id, feedback="") -> None:
        return self._call(self._reject(task_id, feedback), task_id=task_id)

    async def _reject(self, task_id, feedback):
        entry = await self._for_task(task_id)
        task = await self._get(task_id, entry)
        request = self._request(entry, text=feedback, task_id=task.id, context_id=task.context_id,
                                metadata=self._pause_metadata(entry, "reject"))
        async with contextlib.aclosing(entry.sdk.send_message(request,
                context=self._context(self._extensions(task_id, entry)))) as stream:
            async for event in stream:
                if event.HasField("task"):
                    self._remember(event.task, entry)
                elif event.HasField("status_update"):
                    task.status.CopyFrom(event.status_update.status)
                    self._remember(task, entry)

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        async def close_clients():
            try:
                for entry in self._versions.values():
                    try:
                        await entry.sdk.close()
                    finally:
                        await entry.http.aclose()
            finally:
                if self._http is not None:
                    await self._http.aclose()
        try:
            asyncio.run_coroutine_threadsafe(close_clients(), self._loop).result(timeout=10)
        finally:
            self._loop.call_soon_threadsafe(self._loop.stop)
            self._thread.join(10)
            if self._thread.is_alive():
                raise RuntimeError("task client thread did not stop")

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, traceback):
        self.close()
