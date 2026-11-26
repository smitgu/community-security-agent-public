"""A scripted A2A peer for exercising clients over a real local connection."""
from __future__ import annotations

import asyncio
import contextlib
import json
import socket
import threading
import time
from dataclasses import asdict, dataclass
from uuid import uuid4

import uvicorn
from a2a.server.agent_execution import AgentExecutor
from a2a.server.context import ServerCallContext
from a2a.server.request_handlers import DefaultRequestHandlerV2
from a2a.server.routes import create_jsonrpc_routes, create_rest_routes
from a2a.server.tasks import InMemoryTaskStore
from a2a.types import (AgentCapabilities, AgentCard, AgentExtension, AgentInterface, Artifact, Message, Part,
                       Role, SendMessageRequest, Task, TaskArtifactUpdateEvent, TaskState, TaskStatus,
                       TaskStatusUpdateEvent)
from a2a.utils.errors import InvalidParamsError, UnsupportedOperationError
from google.protobuf.json_format import MessageToDict, ParseDict
from google.protobuf.struct_pb2 import Value
from starlette.applications import Starlette
from starlette.authentication import SimpleUser
from starlette.responses import JSONResponse
from starlette.routing import Mount, Route

from .. import namespace as ns
from ..outcomes import Pause, PLATFORM_OUTCOME_CODES


@dataclass(frozen=True)
class Script:
    answer_text: str | None = "The answer."
    answer_json: dict | None = None
    progress: tuple[dict, ...] = ()
    pause: Pause | None = None
    outcome_code: str | None = None
    refusal: str | None = None
    cut_stream: bool = False
    required_extension: str | None = None
    handling_model_route: bool = False


class _Authentication:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            headers = dict(scope["headers"])
            value = headers.get(b"authorization", b"").decode()
            authenticated = value.startswith("Bearer fake:") and bool(value.removeprefix("Bearer fake:"))
            if scope["path"].startswith(("/a2a/v1", "/a2a/jsonrpc")) and not authenticated:
                await JSONResponse({"error": "bearer token required"}, status_code=401)(scope, receive, send)
                return
            if authenticated:
                scope["user"] = SimpleUser(value.removeprefix("Bearer fake:"))
        await self.app(scope, receive, send)


class _Executor(AgentExecutor):
    def __init__(self, platform):
        self.platform = platform

    def script_for(self, context):
        agent = context.tenant or self.platform._task_agents.get(context.task_id) or next(iter(self.platform.agents), "")
        if agent not in self.platform.agents:
            raise InvalidParamsError(f"agent_unknown: {agent}", data={"code": "agent_unknown"})
        self.platform._task_agents[context.task_id] = agent
        self.platform._contexts[context.task_id] = context.call_context
        return self.platform.agents[agent]

    def metadata(self, name, value, context):
        requested = context.requested_extensions | set(MessageToDict(context.message.metadata) if context.message else {})
        exact = [key for key in requested if ns.name_of(key) == name]
        roots = {ns.root_of(key) for key in requested if ns.name_of(key) is not None}
        keys = exact or [ns.uri(name, root) for root in ns.roots() if root in roots] or [ns.uri(name)]
        return {key: value for key in keys}

    async def status(self, context, queue, state, *, extensions=None, text=""):
        metadata = {}
        for name, value in (extensions or {}).items():
            metadata.update(self.metadata(name, value, context))
        message = Message(message_id=str(uuid4()), role=Role.ROLE_AGENT, task_id=context.task_id,
                          context_id=context.context_id, parts=[Part(text=text)] if text else [], metadata=metadata)
        await queue.enqueue_event(TaskStatusUpdateEvent(task_id=context.task_id, context_id=context.context_id,
            status=TaskStatus(state=state, message=message)))

    async def execute(self, context, event_queue):
        script = self.script_for(context)
        metadata = MessageToDict(context.message.metadata)
        handling = next((value for key, value in metadata.items() if ns.name_of(key) == "handling"), None)
        if handling is not None:
            self.platform._handling.setdefault(context.task_id, handling)
        self.platform.calls.append({"task_id": context.task_id, "context_id": context.context_id,
            "tenant": context.tenant, "person": context.call_context.user.user_name,
            "metadata": metadata, "extensions": frozenset(context.requested_extensions)})
        if "message_answers" in self.platform.gaps:
            await event_queue.enqueue_event(Message(message_id=str(uuid4()), role=Role.ROLE_AGENT,
                context_id=context.context_id, parts=self.answer_parts(script)))
            return
        if context.current_task is None:
            await event_queue.enqueue_event(Task(id=context.task_id, context_id=context.context_id,
                status=TaskStatus(state=TaskState.TASK_STATE_SUBMITTED), history=[context.message],
                metadata={"named_agent": {"id": self.platform._task_agents[context.task_id],
                                          "version": "1.0.0", "digest": "sha256:fake"}}))
        action = next((value.get("action") for key, value in metadata.items()
                       if ns.name_of(key) == "pause" and isinstance(value, dict)), None)
        if action == "reject":
            await self.status(context, event_queue, TaskState.TASK_STATE_CANCELED,
                              extensions={"outcome": {"code": "abandoned", "detail": "The app rejected the task."}})
            return
        if "auth_required" in self.platform.gaps:
            await self.status(context, event_queue, TaskState.TASK_STATE_AUTH_REQUIRED,
                              text="Sign in to this platform again.")
            return
        if script.pause is not None and context.task_id not in self.platform._decisions:
            pause = {key: value for key, value in asdict(script.pause).items() if value is not None}
            pause["app_may"] = list(script.pause.app_may)
            await self.status(context, event_queue, TaskState.TASK_STATE_INPUT_REQUIRED,
                              extensions={"pause": pause},
                              text=script.pause.summary)
            return
        if self.platform._decisions.get(context.task_id) is False:
            await self.status(context, event_queue, TaskState.TASK_STATE_FAILED,
                              extensions={"outcome": {"code": "abandoned", "detail": "The person declined."}})
            return
        await self.status(context, event_queue, TaskState.TASK_STATE_WORKING)
        for progress in script.progress:
            await event_queue.enqueue_event(TaskStatusUpdateEvent(task_id=context.task_id, context_id=context.context_id,
                status=TaskStatus(state=TaskState.TASK_STATE_WORKING),
                metadata=self.metadata("progress", progress, context)))
        if script.cut_stream:
            await asyncio.sleep(0.05)
        code = "handling_model_route" if script.handling_model_route else script.outcome_code
        if code:
            state = TaskState.TASK_STATE_REJECTED if script.handling_model_route else TaskState.TASK_STATE_FAILED
            await self.status(context, event_queue, state, extensions={"outcome": {"code": code, "detail": code}})
            return
        handling = self.platform._handling.get(context.task_id)
        artifact = Artifact(artifact_id=str(uuid4()), name="answer", parts=self.answer_parts(script),
                            metadata=self.metadata("handling", handling, context) if handling is not None else {})
        await event_queue.enqueue_event(TaskArtifactUpdateEvent(task_id=context.task_id,
            context_id=context.context_id, artifact=artifact))
        run = {"run_id": f"fake-run-{context.task_id}", "session_id": context.context_id, "model": "fake:model",
               "token_usage": {}, "pseudonymization": {"preset": "standard", "decided_by": "platform"},
               "named_agent": {"id": self.platform._task_agents[context.task_id], "version": "1.0.0",
                               "digest": "sha256:fake"}, "notices": []}
        await self.status(context, event_queue, TaskState.TASK_STATE_COMPLETED, extensions={"run": run})

    @staticmethod
    def answer_parts(script):
        if script.answer_json is not None:
            return [Part(data=ParseDict(script.answer_json, Value()), media_type="application/json")]
        return [Part(text=script.answer_text or "", media_type="text/plain")]

    async def cancel(self, context, event_queue):
        await self.status(context, event_queue, TaskState.TASK_STATE_CANCELED,
                          extensions={"outcome": {"code": "stopped", "stop_reason": "stopped", "detail": "The task was canceled."}})


class _Handler(DefaultRequestHandlerV2):
    def __init__(self, platform, executor, store, card):
        self.platform = platform
        self.cut = set()
        super().__init__(executor, store, card, extended_agent_card=card, extended_card_modifier=self.extended)

    def check(self, params, context):
        if "tenant" in self.platform.gaps and params.tenant:
            raise UnsupportedOperationError("Named tenants are not supported")
        agent = context.tenant or self.platform._task_agents.get(params.message.task_id) or next(iter(self.platform.agents), "")
        script = self.platform.agents.get(agent)
        if script is not None and script.refusal:
            raise InvalidParamsError("The platform refused the task.", data={"code": script.refusal})
        if script is not None and script.required_extension:
            active = {ns.name_of(key) for key in context.requested_extensions}
            if script.required_extension not in active:
                raise InvalidParamsError(f"extension_required: {ns.uri(script.required_extension)}",
                                         data={"code": "extension_required"})
        for key in MessageToDict(params.message.metadata):
            if ns.name_of(key) is None:
                raise InvalidParamsError(f"extension_unknown: {key}", data={"code": "extension_unknown"})

    async def on_message_send(self, params, context):
        self.check(params, context)
        return await super().on_message_send(params, context)

    async def on_message_send_stream(self, params, context):
        self.check(params, context)
        agent = context.tenant or next(iter(self.platform.agents), "")
        script = self.platform.agents.get(agent)
        count = 0
        async with contextlib.aclosing(super().on_message_send_stream(params, context)) as stream:
            async for event in stream:
                yield event
                count += 1
                if script is not None and script.cut_stream and count == 2 and params.message.task_id not in self.cut:
                    self.cut.add(params.message.task_id)
                    return

    async def on_subscribe_to_task(self, params, context):
        if "subscribe" in self.platform.gaps:
            raise UnsupportedOperationError("SubscribeToTask is not supported")
        async with contextlib.aclosing(super().on_subscribe_to_task(params, context)) as stream:
            async for event in stream:
                yield event

    async def on_list_tasks(self, params, context):
        if "list_tasks" in self.platform.gaps:
            raise UnsupportedOperationError("ListTasks is not supported")
        return await super().on_list_tasks(params, context)

    async def on_cancel_task(self, params, context):
        if "cancel" in self.platform.gaps:
            raise UnsupportedOperationError("CancelTask is not supported")
        return await super().on_cancel_task(params, context)

    async def extended(self, card, context):
        result = self.platform._card(context.tenant)
        readiness = {"ready": True, "problem": None, "model": "fake:model", "granted": True,
                     "pseudonymization": {"preset": "standard", "organization_preset": "standard",
                                          "decided_by": "platform", "ner_ready": True},
                     "definition": {"version": "1.0.0", "digest": "sha256:fake",
                                    "source": {"app": "fake", "app_version": "1.0.0"}}}
        for root in self.platform.roots:
            result.capabilities.extensions.append(AgentExtension(uri=ns.uri("readiness", root), params=readiness))
        return result


class FakePlatform:
    """An SDK server whose socket, event loop and thread belong to this context."""
    def __init__(self, agents: dict[str, Script], *, gaps: frozenset[str] = frozenset(), roots=None):
        self.agents = dict(agents)
        self.roots = tuple(ns.roots() if roots is None else roots)
        self.outcome_codes = PLATFORM_OUTCOME_CODES
        self.gaps = frozenset(gaps)
        self.calls = []
        self._task_agents, self._contexts, self._decisions, self._handling = {}, {}, {}, {}
        self._error = None
        self._loop = None
        self._socket = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._socket.bind(("127.0.0.1", 0))
        self._socket.listen(128)
        self._socket.setblocking(False)
        self.base_url = f"http://127.0.0.1:{self._socket.getsockname()[1]}"
        store = InMemoryTaskStore(owner_resolver=lambda context: json.dumps([context.user.user_name, context.tenant]))
        self._handler = _Handler(self, _Executor(self), store, self._card())
        routes = [Route("/.well-known/agent-card.json", self._public_card),
                  Route("/a2a/agents/{agent}/agent-card.json", self._public_card),
                  Route("/a2a/agents", self._agents)]
        if "jsonrpc_only" not in self.gaps:
            routes.append(Mount("/a2a/v1", routes=create_rest_routes(self._handler)))
        routes.extend(create_jsonrpc_routes(self._handler, rpc_url="/a2a/jsonrpc"))
        app = _Authentication(Starlette(routes=routes))
        self._server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=0, lifespan="off",
            log_level="error", access_log=False, timeout_graceful_shutdown=1))
        self._thread = threading.Thread(target=self._run, daemon=True, name="fake-a2a-platform")
        try:
            self._thread.start()
            deadline = time.monotonic() + 20
            while not self._server.started:
                if not self._thread.is_alive():
                    raise RuntimeError("fake platform failed to start") from self._error
                if time.monotonic() >= deadline:
                    raise TimeoutError("fake platform did not start")
                time.sleep(0.01)
        except BaseException:
            self.close()
            raise

    def agent(self, script: Script) -> str:
        name = f"suite.agent{len(self.agents) + 1}"
        self.agents[name] = script
        return name

    @staticmethod
    def token(person="person"):
        return f"fake:{person}"

    def _card(self, agent=""):
        script = self.agents.get(agent, Script())
        interfaces = [AgentInterface(url=self.base_url + "/a2a/jsonrpc", protocol_binding="JSONRPC",
                                     protocol_version="1.0", tenant="" if "tenant" in self.gaps else agent)]
        if "jsonrpc_only" not in self.gaps:
            interfaces.insert(0, AgentInterface(url=self.base_url + "/a2a/v1", protocol_binding="HTTP+JSON",
                protocol_version="1.0", tenant="" if "tenant" in self.gaps else agent))
        extensions = [AgentExtension(uri=ns.uri(name, root), required=name == script.required_extension)
                      for root in self.roots for name in sorted(ns.NAMES - {"readiness"})]
        return AgentCard(name=agent or "Scripted platform", description="Scripted A2A conformance peer", version="1.0.0",
            supported_interfaces=interfaces, capabilities=AgentCapabilities(streaming="streaming" not in self.gaps,
                extended_agent_card="extended_card" not in self.gaps, extensions=extensions),
            default_input_modes=["text/plain", "application/json"], default_output_modes=["text/plain", "application/json"])

    async def _public_card(self, request):
        agent = request.path_params.get("agent", "")
        if agent and agent not in self.agents:
            return JSONResponse({"error": "agent_unknown"}, status_code=404)
        return JSONResponse(MessageToDict(self._card(agent)))

    async def _agents(self, request):
        return JSONResponse([{"id": agent, "title": agent,
                              "card_url": f"{self.base_url}/a2a/agents/{agent}/agent-card.json"}
                             for agent in sorted(self.agents)])

    def _run(self):
        async def serve():
            self._loop = asyncio.get_running_loop()
            await self._server.serve(sockets=[self._socket])
        try:
            asyncio.run(serve())
        except BaseException as exc:
            self._error = exc

    def decide(self, task_id, approve):
        async def resume():
            context = self._contexts[task_id]
            task = await self._handler.task_store.get(task_id, context)
            if task is None:
                raise KeyError(task_id)
            self._decisions[task_id] = bool(approve)
            message = Message(message_id=str(uuid4()), role=Role.ROLE_USER, task_id=task.id,
                context_id=task.context_id, parts=[Part(text="continue")], metadata={ns.uri("pause"): {"action": "continue"}})
            await self._handler.on_message_send(SendMessageRequest(tenant=context.tenant, message=message), context)
        asyncio.run_coroutine_threadsafe(resume(), self._loop).result(timeout=10)

    def close(self):
        self._server.should_exit = True
        if self._thread.ident is not None and threading.current_thread() is not self._thread:
            self._thread.join(5)
            if self._thread.is_alive():
                self._server.force_exit = True
                self._thread.join(5)
            if self._thread.is_alive():
                raise RuntimeError("fake platform thread did not stop")
        self._socket.close()
        if self._error is not None:
            raise RuntimeError("fake platform server failed") from self._error

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, traceback):
        self.close()
