"""Synchronous named-agent and model ports backed by stable ACP v1."""
from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
import json
import logging
from pathlib import Path
import re
from threading import RLock
import time
from uuid import uuid4

from ... import namespace as ns
from ...capabilities import read_acp
from ...components import component_dirs, load_components
from ...handles import HandleRefused
from ...outcomes import CancelAnswer, CutAnswer, NotCompleted, PartialAnswer, RunInfo, TaskResult
from ...ports import NotAvailable, Refused
from ...ports.models import ModelChoice, ModelList
from . import _OPTIONAL_MODELS_UNAVAILABLE, _failure
from .events import Events
from .launch import environment
from .permissions import permission_answer
from .prompt import JSON_REPAIR, build_prompt


@dataclass
class _Task:
    id: str
    agent: str
    context_id: str
    key: object
    definition: dict
    events: object
    notices: list
    progress: list = field(default_factory=list)
    entry: object | None = None
    future: object | None = None
    runner: object | None = None
    cancelled: bool = False
    done: bool = False


class _Client:
    def __init__(self, task, profile, app_name):
        self.task, self.profile, self.app_name = task, profile, app_name
        self.connection = None

    def on_connect(self, connection):
        self.connection = connection

    async def session_update(self, session_id, update, **kwargs):
        task = self.task
        if getattr(update, "session_update", None) == "config_option_update" and task.entry is not None:
            task.entry.config_options = update.config_options
            task.entry.models.remember(task.entry)
        if task.done or task.entry is None or task.entry.current is not task:
            return
        if task.events.update(update):
            await self.connection.cancel(session_id)

    async def request_permission(self, session_id, tool_call, options, **kwargs):
        from acp.schema import AllowedOutcome, DeniedOutcome, RequestPermissionResponse
        task = self.task
        if task.cancelled or task.done:
            return RequestPermissionResponse(outcome=DeniedOutcome(outcome="cancelled"))
        selected, notice = permission_answer(self.profile, task.definition, self.app_name, tool_call, options)
        task.events.notice(notice)
        outcome = AllowedOutcome(option_id=selected) if selected is not None else DeniedOutcome(outcome="cancelled")
        return RequestPermissionResponse(outcome=outcome)

    async def read_text_file(self, **kwargs):
        from acp import RequestError
        raise RequestError.method_not_found("fs/read_text_file")

    async def write_text_file(self, **kwargs):
        from acp import RequestError
        raise RequestError.method_not_found("fs/write_text_file")

    async def create_terminal(self, **kwargs):
        from acp import RequestError
        raise RequestError.method_not_found("terminal/create")

    async def terminal_output(self, **kwargs):
        from acp import RequestError
        raise RequestError.method_not_found("terminal/output")

    async def release_terminal(self, **kwargs):
        from acp import RequestError
        raise RequestError.method_not_found("terminal/release")

    async def wait_for_terminal_exit(self, **kwargs):
        from acp import RequestError
        raise RequestError.method_not_found("terminal/wait_for_exit")

    async def kill_terminal(self, **kwargs):
        from acp import RequestError
        raise RequestError.method_not_found("terminal/kill")


class AcpAgent:
    def __init__(self, profile, processes, handles, app, definitions):
        self.profile, self.processes, self.handles, self.app, self.definitions = profile, processes, handles, app, definitions
        self.processes.handles = handles
        self.models = AcpModels(profile, app.data_dir, processes=processes)
        self.record = None
        self._tasks = {}
        self._lock = RLock()

    def run(self, agent, *, text, data=None, context_id=None, handle=None, handling=None,
            pseudonymization=None, model=None, on_progress=None, on_task=None):
        local = self.definitions.get(agent)
        if local is None:
            raise NotCompleted("agent_unknown", detail=f"no local definition for {agent}")
        context_id = context_id or str(uuid4())
        key_context = context_id if local.definition.get("history") == "context" else str(uuid4())
        key = self.handles.key_for(handle, agent, key_context)
        notices = []
        def publish(event):
            if event.kind == "notice" and event.text:
                notices.append(event.text)
            with self._lock:
                observers = tuple(task.progress)
            for observer in observers:
                observer(event)
        events = Events(self.profile, local.definition, self.app.name, publish)
        task = _Task(str(uuid4()), agent, context_id, key, local.definition, events, notices,
                     progress=[on_progress] if on_progress is not None else [])
        with self._lock:
            self._tasks[task.id] = task
            task.future = self.processes.submit(self._run(task, handle, text, data, handling, model, on_task))
        try:
            return task.future.result()
        finally:
            task.done = True

    async def _run(self, task, handle, text, data, handling, model, on_task=None):
        task.runner = asyncio.current_task()
        self.processes.runners.add(task.runner)
        try:
            if on_task is not None:
                on_task(task.id, task.context_id)
            if task.cancelled:
                raise NotCompleted("stopped", task_id=task.id, context_id=task.context_id)
            return await self._turn(task, handle, text, data, handling, model)
        except asyncio.CancelledError as exc:
            raise NotCompleted("stopped", task_id=task.id, context_id=task.context_id) from exc
        finally:
            task.done = True
            self.processes.runners.discard(task.runner)

    async def _turn(self, task, handle, text, data, handling, model):
        pool, entry = self.processes, None
        if pool.semaphore.locked():
            task.events.notice(f"Waiting: another task is using {self.profile.label}.")
        async with pool.semaphore:
            try:
                if task.cancelled:
                    raise NotCompleted("stopped")
                await pool.version()
                if task.cancelled or pool._closing:
                    raise NotCompleted("stopped")
                prior = pool.sessions.get(task.key)
                if prior is not None and prior.process.returncode is not None:
                    await pool.remove(prior, lost=True)
                token = self.handles.context(task.key, tools=frozenset(task.definition.get("tools", {}).get("app", [])))
                client = _Client(task, self.profile, self.app.name)
                with self.handles.attach(token, handle):
                    entry = await pool.start(task.key, env=environment(
                        self.profile, task.definition, self.app.name, self.app.data_dir), client=client, token=token)
                    task.entry, entry.current = entry, task
                    entry.models = self.models
                    if entry.initialized is None:
                        from acp.schema import ClientCapabilities, FileSystemCapabilities, HttpHeader, HttpMcpServer
                        entry.initialized = await entry.connection.initialize(1, client_capabilities=ClientCapabilities(
                            fs=FileSystemCapabilities(read_text_file=False, write_text_file=False), terminal=False))
                        if entry.initialized.protocol_version != 1:
                            raise _failure(self.profile, "harness_unavailable", "This harness does not support ACP protocol 1.")
                        if not entry.initialized.agent_capabilities.mcp_capabilities.http:
                            raise _failure(self.profile, "harness_unavailable",
                                "This harness cannot use the app's tools over HTTP.",
                                detail="this harness cannot take the app's tools over HTTP")
                        self.record = read_acp(entry.initialized, self.profile)
                        session = await entry.connection.new_session(str(entry.cwd), mcp_servers=[
                            HttpMcpServer(type="http", name=self.app.name, url=self.app.mcp_url,
                                headers=[HttpHeader(name="Authorization", value=f"Bearer {token}")])],
                            **{ns.meta_key("named-agent"): task.agent})
                        entry.session_id, entry.config_options = session.session_id, session.config_options or []
                        entry.client = client
                        self.models.remember(entry)
                    else:
                        entry.client.task = task
                    if task.key in pool.lost:
                        task.events.notice("The previous turns were lost: the harness stopped.")
                        pool.lost.discard(task.key)
                    await self.models.select_for(entry, model)
                    deadline = time.monotonic() + 5
                    while not task.cancelled and not self._tools_listed(token, handle) and time.monotonic() < deadline:
                        await asyncio.sleep(0.02)
                    if task.cancelled:
                        raise NotCompleted("stopped")
                    task.events.notice("Sent as written: the local trial has no pseudonymization.")
                    _manifest, _definitions, skills = load_components(self.app.root, **component_dirs(self.app))
                    prompt = build_prompt(task.definition, skills, text=text, data=data,
                                          profile=self.profile, app_name=self.app.name)
                    result = await self._answer(task, prompt, handling, handle)
                    if not self._tools_listed(token, handle):
                        raise _failure(self.profile, "harness_failed", "The harness never loaded the app's tools.",
                                       detail="the harness never loaded the app's tools")
                    return result
            except asyncio.CancelledError:
                if entry is not None:
                    await pool.remove(entry, lost=entry.session_id is not None)
                raise
            except NotCompleted as exc:
                exc.task_id, exc.context_id = task.id, task.context_id
                if entry is not None and entry.session_id is None:
                    await pool.remove(entry)
                raise
            except Exception as exc:
                from acp import RequestError
                if task.cancelled:
                    error = NotCompleted("stopped")
                elif isinstance(exc, RequestError) and exc.code == -32000:
                    error = _failure(self.profile, "harness_unavailable", self.profile.sign_in_help)
                else:
                    detail = str(exc)
                    notice = "The harness could not complete the request."
                    if entry is not None and (isinstance(exc, ConnectionError) or entry.process.returncode is not None):
                        await pool.remove(entry, lost=entry.session_id is not None)
                        detail = entry.stderr[-500:] or "the harness stopped."
                        notice = "The harness stopped before answering."
                    error = _failure(self.profile, "harness_failed", notice, detail=detail)
                error.task_id, error.context_id = task.id, task.context_id
                if entry is not None and entry.session_id is None:
                    await pool.remove(entry)
                raise error from exc
            finally:
                if entry is not None:
                    entry.current, entry.touched = None, pool.clock()
                    if task.definition.get("history") != "context" and pool.sessions.get(task.key) is entry:
                        await pool.remove(entry)

    def _tools_listed(self, token, handle):
        try:
            return self.handles.listed_for_turn(token, handle)
        except HandleRefused as exc:
            raise _failure(self.profile, "harness_failed", "The app's tool context ended during this task.",
                           detail=exc.reason) from exc

    async def _answer(self, task, prompt, handling, handle):
        from acp.schema import TextContentBlock
        is_json = task.definition.get("output", {}).get("media_type") == "application/json"
        for attempt in range(2):
            task.events.begin_prompt()
            try:
                response = await task.entry.connection.prompt(
                    task.entry.session_id, [TextContentBlock(type="text", text=prompt)])
            except Exception:
                if not task.cancelled:
                    self._tools_listed(task.entry.token, handle)
                raise
            if task.events.exceeded or response.stop_reason == "max_turn_requests":
                raise NotCompleted("iteration_limit", detail=str(task.definition["limits"]["max_iterations"]))
            if task.cancelled or response.stop_reason == "cancelled":
                raise NotCompleted("stopped")
            self._tools_listed(task.entry.token, handle)
            if response.stop_reason == "refusal":
                raise _failure(self.profile, "harness_failed", "The model declined to answer.",
                               detail="the model declined to answer")
            if response.stop_reason == "max_tokens":
                notice = "The harness's answer stopped at its length limit."
                task.events.notice(notice)
                answer = task.events.answer
                partial = PartialAnswer(answer, CutAnswer("max_tokens", notice, "Continue")) if answer.strip() else None
                raise NotCompleted("output_cut", stop_reason="max_tokens", detail=notice, partial=partial)
            answer, value = task.events.answer, None
            if is_json:
                source = answer.strip()
                fence = re.fullmatch(r"```(?:json)?\s*(.*?)\s*```", source, re.I | re.S)
                try:
                    value = json.loads(fence[1] if fence else source)
                    if not isinstance(value, dict):
                        raise ValueError
                except ValueError:
                    if attempt == 0:
                        prompt = JSON_REPAIR
                        continue
                    raise NotCompleted("output_invalid") from None
            return TaskResult("completed", task.id, task.context_id, answer_text="" if is_json else answer,
                answer_json=value, handling=handling, run=RunInfo(run_id=task.id, session_id=task.entry.session_id,
                    model=self.models.label(task.entry), named_agent=task.agent, pseudonymization=None,
                    notices=tuple(task.notices)))
        raise NotCompleted("output_invalid")

    def follow(self, task_id, *, on_progress=None):
        with self._lock:
            task = self._tasks[task_id]
            attached = on_progress is not None and not task.done
            observer = (lambda event: on_progress(event)) if attached else None
            if attached:
                task.progress.append(observer)
        try:
            return task.future.result()
        finally:
            if attached:
                with self._lock:
                    task.progress.remove(observer)

    async def _cancel(self, task):
        if task.done:
            return
        entry, runner = task.entry, task.runner
        if entry is None or entry.session_id is None:
            if runner is not None and not runner.done():
                runner.cancel()
                await asyncio.gather(runner, return_exceptions=True)
        else:
            try:
                await entry.connection.cancel(entry.session_id)
            except Exception:
                if runner is not None and not runner.done():
                    runner.cancel()
                    await asyncio.gather(runner, return_exceptions=True)

    def cancel(self, task_id):
        task = self._tasks[task_id]
        if task.done:
            return CancelAnswer(task_id, "completed", "the harness had already answered")
        task.cancelled = True
        if not self.processes._closed and not self.processes._closing:
            self.processes.submit(self._cancel(task)).result(10)
        return CancelAnswer(task_id, "canceled", "stopped")

    def cancel_all(self):
        with self._lock:
            tasks = tuple(task for task in self._tasks.values() if not task.done)
        return [self.cancel(task.id) for task in tasks]

    def reject(self, task_id, feedback=""):
        logging.getLogger(__name__).info("the harness never pauses")

    def close(self):
        self.cancel_all()
        self.processes.close()


class AcpModels:
    def __init__(self, profile, data_dir, *, processes=None):
        self.profile, self.processes = profile, processes
        self.path = Path(data_dir) / "trial/models.json"
        self._lock = RLock()
        self._known = {}

    def _saved(self):
        try:
            value = json.loads(self.path.read_text(encoding="utf-8"))
            return value.get("model") if isinstance(value, dict) else None
        except FileNotFoundError:
            return None

    def _options(self, entry):
        return next((option for option in entry.config_options
                     if option.category == "model" and option.type == "select"), None) if entry else None

    def remember(self, entry):
        option = self._options(entry)
        if option is not None:
            self._known[(entry.key.person, entry.key.organization)] = option.model_copy(deep=True)

    async def _snapshot(self):
        return tuple(self.processes.sessions.values())

    def _entries(self):
        return self.processes.submit(self._snapshot()).result(5) if self.processes and not self.processes._closed else ()

    @staticmethod
    def _choices(option):
        choices = []
        if option:
            for item in option.options:
                choices.extend(item.options if hasattr(item, "options") else [item])
        return choices

    def label(self, entry=None):
        option = self._options(entry)
        return option.current_value if option else f"the model set in {self.profile.label}"

    @property
    def status_label(self):
        options = tuple(self._known.values())
        option = options[-1] if options else None
        if option is None:
            return self.label()
        saved = self._saved()
        return saved if saved in {choice.value for choice in self._choices(option)} else option.current_value

    def readiness(self, who, model=None):
        return {"ready": True, "model": model or self.models(who).chosen, "problem": None,
                "pseudonymization": {"organization_preset": None}}

    def models(self, who):
        entry = next((entry for entry in self._entries()
                      if entry.key.person == who.subject and entry.key.organization == who.organization), None)
        option = self._options(entry) or self._known.get((who.subject, who.organization))
        choices = self._choices(option)
        if not choices:
            label = self.label()
            return ModelList(label, (ModelChoice(label, label, True, None, False),), False)
        saved = self._saved()
        chosen = saved if saved in {item.value for item in choices} else option.current_value
        return ModelList(chosen, tuple(ModelChoice(item.value, item.name, True, None, False) for item in choices), False)

    async def select_for(self, entry, model=None):
        option = self._options(entry)
        if model is not None and option is None:
            if model != self.label(entry):
                raise NotCompleted("model_not_allowed", detail="This harness does not offer that model.")
            return
        model = self._saved() if model is None else model
        if model is not None and option:
            if model not in {choice.value for choice in self._choices(option)}:
                raise NotCompleted("model_not_allowed", detail="This harness does not offer that model.")
            response = await entry.connection.set_config_option(option.id, entry.session_id, model)
            entry.config_options = response.config_options
            self.remember(entry)

    def choose_model(self, who, model):
        with self._lock:
            if model not in {choice.id for choice in self.models(who).choices}:
                raise Refused(400, "model_not_allowed", "This harness does not offer that model.")
            if self.processes:
                for entry in self._entries():
                    if entry.key.person == who.subject and entry.key.organization == who.organization:
                        self.processes.submit(self.select_for(entry, model)).result(10)
            self.path.parent.mkdir(parents=True, exist_ok=True)
            temporary = self.path.with_suffix(".tmp")
            temporary.write_text(json.dumps({"model": model}), encoding="utf-8")
            temporary.replace(self.path)

    def optional_model(self, who, name):
        raise NotAvailable("models", _OPTIONAL_MODELS_UNAVAILABLE)

    def add_optional_model(self, who, name):
        raise NotAvailable("models", _OPTIONAL_MODELS_UNAVAILABLE)
