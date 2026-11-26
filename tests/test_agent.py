"""Named Tasks over the real SDK, with scripted outside responses and app checks."""
from __future__ import annotations

import asyncio
import json
import socket
import threading
import time
from pathlib import Path
from uuid import uuid4

import pytest
import uvicorn
from a2a.server.agent_execution import AgentExecutor
from a2a.server.request_handlers import DefaultRequestHandlerV2
from a2a.server.routes import create_rest_routes
from a2a.server.tasks import InMemoryTaskStore
from a2a.types import (AgentCapabilities, AgentCard, AgentExtension, AgentInterface, Artifact, Part, Message,
                       Role, Task, TaskArtifactUpdateEvent, TaskState, TaskStatus, TaskStatusUpdateEvent)
from google.protobuf.json_format import MessageToDict, ParseDict
from google.protobuf.struct_pb2 import Value
from starlette.applications import Starlette
from starlette.authentication import SimpleUser
from starlette.responses import JSONResponse
from starlette.routing import Mount, Route

from agent_backend_switch import namespace as ns
from agent_backend_switch.handles import HandleRefused
from agent_backend_switch.outcomes import NotCompleted
from agent_backend_switch.tasks import TaskClient

from risk_triage.agent import Agent, Tool, apply_revision
from risk_triage.agent_triage import review_final, run_agent_triage
from risk_triage.llm import AgentClient
from risk_triage.model import Item, Provenance, sha256_text
from risk_triage.task_handles import HANDLES
from risk_triage.tools import TOOLS, Shared, Workspace, advisories, advisory, context, glob_match, search_code


_LIVE = []
AGENT = "orrery.chat"


class _Executor(AgentExecutor):
    def __init__(self, peer):
        self.peer = peer

    async def status(self, context, queue, state, metadata=None):
        await queue.enqueue_event(TaskStatusUpdateEvent(task_id=context.task_id, context_id=context.context_id,
            status=TaskStatus(state=state, message=Message(message_id=str(uuid4()), role=Role.ROLE_AGENT,
                task_id=context.task_id, context_id=context.context_id, metadata=metadata or {}))))

    async def execute(self, context, queue):
        observed = MessageToDict(context.message)
        self.peer.requests.append({"task_id": context.task_id, "context_id": context.context_id,
                                   "agent": context.tenant, "message": observed})
        self.peer.messages.append("\n".join(p.text for p in context.message.parts if p.HasField("text")))
        turn = self.peer.turns.pop(0) if self.peer.script is None else {}
        source = self.peer.admit(context, observed)
        if context.current_task is None:
            await queue.enqueue_event(Task(id=context.task_id, context_id=context.context_id,
                status=TaskStatus(state=TaskState.TASK_STATE_SUBMITTED), history=[context.message], metadata=source))
        await self.status(context, queue, TaskState.TASK_STATE_WORKING)
        if turn.get("outcome"):
            await self.status(context, queue, TaskState.TASK_STATE_FAILED,
                {ns.uri("outcome"): {"code": turn["outcome"]}})
            return
        metadata = observed.get("metadata", {})
        handle = next((value["handle"] for key, value in metadata.items() if ns.name_of(key) == "task-handle"), None)
        self.peer.handles.append(handle)
        def invoke(name, args, caller=None):
            try:
                result = HANDLES.call({ns.meta_key("task-handle"): {"handle": handle}}, caller or self.peer.person, name, args,
                    invoke=lambda run, name, args: run.call(name, args))
            except HandleRefused as refused:
                result = json.dumps({"error": str(refused)})
            self.peer.results.append(result)
            return result

        for call in turn.get("calls", []):
            invoke(call[0], call[1], call[2] if len(call) > 2 else None)
        if self.peer.script is None:
            reply = turn["reply"]
        else:
            reply = self.peer.script_answer(context, observed, lambda name, **args: json.loads(invoke(name, args)))
        if isinstance(reply, NotCompleted):
            await self.status(context, queue, TaskState.TASK_STATE_FAILED,
                {ns.uri("outcome"): {"code": reply.code, "detail": reply.detail,
                                    **({"stop_reason": reply.stop_reason} if reply.stop_reason else {})}})
            return
        part = Part(text=reply) if isinstance(reply, str) else Part(data=ParseDict(reply, Value()), media_type="application/json")
        await queue.enqueue_event(TaskArtifactUpdateEvent(task_id=context.task_id, context_id=context.context_id,
            artifact=Artifact(artifact_id=str(uuid4()), name="answer", parts=[part])))
        await self.status(context, queue, TaskState.TASK_STATE_COMPLETED,
            {ns.uri("run"): {"run_id": "run-" + context.task_id, "session_id": context.context_id,
                              "model": "scripted", "token_usage": {}, **source}})

    async def cancel(self, context, queue):
        await self.status(context, queue, TaskState.TASK_STATE_CANCELED,
            {ns.uri("outcome"): {"code": "stopped", "stop_reason": "stopped"}})


class _Auth:
    def __init__(self, app, peer):
        self.app, self.peer = app, peer

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            auth = dict(scope["headers"]).get(b"authorization", b"").decode().removeprefix("Bearer ")
            person = self.peer.authenticate(auth)
            if scope["path"].startswith("/a2a/v1") and person is None:
                await JSONResponse({"error": "sign in"}, status_code=401)(scope, receive, send)
                return
            if person is not None:
                scope["user"] = SimpleUser(person)
        await self.app(scope, receive, send)


class ScriptedAgent(AgentClient):
    """Real TaskClient/SDK transport; the outside peer scripts answers and app calls."""

    def __init__(self, turns, *, script=None, person="user:test", organization=None, token=None):
        self.turns, self.messages, self.requests, self.results, self.handles = list(turns), [], [], [], []
        self.script = script
        self._socket = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._socket.bind(("127.0.0.1", 0))
        self._socket.listen(128)
        self._socket.setblocking(False)
        self.base_url = f"http://127.0.0.1:{self._socket.getsockname()[1]}"
        store = InMemoryTaskStore(owner_resolver=lambda context: json.dumps([context.user.user_name, context.tenant]))
        handler = DefaultRequestHandlerV2(_Executor(self), store, self.card(),
            extended_agent_card=self.card(), extended_card_modifier=self.extended_card)
        routes = [Route("/.well-known/agent-card.json", self.public_card),
                  Route("/a2a/agents/{agent}/agent-card.json", self.public_card), Route("/a2a/agents", self.agents),
                  Route("/healthz", self.health), Mount("/a2a/v1", routes=create_rest_routes(handler))]
        self._server = uvicorn.Server(uvicorn.Config(_Auth(Starlette(routes=routes), self), lifespan="off", access_log=False,
            log_level="error", timeout_graceful_shutdown=1))
        self._thread = threading.Thread(target=lambda: asyncio.run(self._server.serve(sockets=[self._socket])), daemon=True)
        self._thread.start()
        deadline = time.monotonic() + 20
        while not self._server.started:
            if not self._thread.is_alive() or time.monotonic() >= deadline:
                self._server.should_exit = True
                self._socket.close()
                raise RuntimeError("the scripted Task peer did not start")
            time.sleep(0.01)
        super().__init__(TaskClient(self.base_url, token or (lambda: "fake:test"), agents=self.agent_names()),
                         person=person, organization=organization)
        self.readiness = {"model": "scripted"}
        _LIVE.append(self)

    @staticmethod
    def agent_names():
        return (AGENT, "orrery.triage", "orrery.triage-targeted")

    def card(self, agent="", *, extended=False):
        return AgentCard(name=agent or "Scripted Tasks", description="Owned SDK peer", version="1.0.0",
            supported_interfaces=[AgentInterface(url=self.base_url + "/a2a/v1", protocol_binding="HTTP+JSON",
                                                 protocol_version="1.0", tenant=agent)],
            capabilities=AgentCapabilities(streaming=True, extended_agent_card=True, extensions=[
                AgentExtension(uri=ns.uri(name)) for name in sorted(ns.NAMES)]),
            default_input_modes=["text/plain", "application/json"], default_output_modes=["text/plain", "application/json"])

    @staticmethod
    def authenticate(token):
        return "test" if token == "fake:test" else None

    def admit(self, context, observed):
        return {}

    def script_answer(self, context, observed, call):
        text = "\n".join(part.get("text", "") for part in observed["parts"] if "text" in part)
        return self.script(context.tenant, text, call)

    async def extended_card(self, card, context):
        return self.card(context.tenant, extended=True)

    async def health(self, request):
        return JSONResponse({"state": "ready", "implementation": "outside-workflow-peer"})

    async def public_card(self, request):
        return JSONResponse(MessageToDict(self.card(request.path_params.get("agent", ""))))

    async def agents(self, request):
        return JSONResponse([{"id": name} for name in self.agent_names()])

    @property
    def sessions(self):
        return len({request["context_id"] for request in self.requests})

    def close(self):
        self.task_client.close()
        self._server.should_exit = True
        self._thread.join(5)
        if self._thread.is_alive():
            self._server.force_exit = True
            self._thread.join(5)
        assert not self._thread.is_alive(), "the scripted peer did not close"
        self._socket.close()
        if self in _LIVE:
            _LIVE.remove(self)

    def __enter__(self):
        return self

    def __exit__(self, *error):
        self.close()


@pytest.fixture(autouse=True)
def close_scripted_peers():
    yield
    for peer in list(_LIVE):
        peer.close()


def prov(publisher="test"):
    return Provenance("test", publisher, None, "2026-10-03T00:00:00Z", sha256_text(publisher))


FILES = {
    "svc/app.ts": "import express from 'express'\napp.get('/out', (req, res) => res.redirect(String(req.query.next)))\n",
    "svc/package.json": '{"dependencies": {"express": "4.17.1"}}\n',
    "svc/package-lock.json": json.dumps({"lockfileVersion": 3, "packages": {"": {}, "node_modules/express": {"version": "4.17.1"}}}),
    "docs/a.md": "The payout service holds $30,000 for payouts.\nThe payout service uses the Lumen bridge.\n",
}
ADV = Item(id="GHSA-test-redirect", kind="advisory", title="express open redirect", summary="res.redirect with user input",
           provenance=prov("osv"), severity="medium",
           packages=[{"ecosystem": "npm", "name": "express", "ranges": [{"type": "SEMVER", "events": [{"introduced": "0"}, {"fixed": "4.19.2"}]}]}])
OLD = Item(id="GHSA-test-old", kind="advisory", title="fixed long ago", summary="", provenance=prov("osv"),
           packages=[{"ecosystem": "npm", "name": "express", "ranges": [{"type": "SEMVER", "events": [{"introduced": "0"}, {"fixed": "3.0.0"}]}]}])
BOUND = Item(id="finding:lumen", kind="finding", title="Lumen route limit", summary="", provenance=prov("Sample Lab"),
             targets=["ext:lumen-bridge"], stats={"result": "partial", "bound": {"value": "≤ $1M per day", "method": "fork test"},
                                                  "verified": True})


def workspace(files=FILES):
    lumen = lambda t: ["ext:lumen-bridge"] if "lumen" in t.lower() else []
    return Workspace(files, lambda a: None, lambda h: None, lumen, lambda c: "bridge" if c == "ext:lumen-bridge" else None,
                     lambda c: "Lumen Bridge" if c == "ext:lumen-bridge" else c)


def shared(items=(ADV, OLD)):
    return Shared(list(items), lambda pk: [ADV, OLD])


def echo(c, x: str) -> dict:
    c.append(x)
    return {"echo": x}


# ---------------------------------------------------------------- agent calls over Task transport
def test_the_named_task_calls_only_its_open_runs_tools_then_answers():
    hits: list[str] = []
    llm = ScriptedAgent([{"calls": [("echo", {"x": "a"}), ("echo", {"x": "b"})], "reply": {"answer": "ok"}}])
    out = Agent(llm, AGENT, [Tool("echo", "echo", echo)], hits).run("task")
    assert hits == ["a", "b"] and out["final"] == {"answer": "ok"} and out["calls"] == {"echo": 2}
    req = llm.requests[0]
    assert req["agent"] == AGENT and req["context_id"] == out["context_id"]
    assert not {"system_prompt", "enabled_tools_override", "max_iterations", "planning"} & set(req["message"])
    assert json.loads(llm.results[1]) == {"echo": "b"}


def test_every_task_tells_the_agent_to_answer_in_plain_words_and_name_records_by_their_titles():
    """An answer on the trial said "(orrery_advisories: empty)", "shared_records returned empty" and named a record by
    its storage key: every task's guide, and the triage and chat skills, ask for what was looked at and what was found
    in plain words, never a tool's name or its raw result, and a record by its title with the id people open it by."""
    llm = ScriptedAgent([{"reply": {"answer": "ok"}}])
    Agent(llm, AGENT, [Tool("echo", "echo", echo)], []).run("task")
    root = Path(__file__).resolve().parents[1] / "app" / "agent"
    skills = root / "skills"
    system = (skills / "orrery-guide" / "SKILL.md").read_text(encoding="utf-8")
    assert "never a tool's name" in system and "shared record by its title" in system
    assert '"advisories: empty"' in system and "storage key" in system
    for skill in ("orrery-triage", "orrery-chat"):
        text = (skills / skill / "SKILL.md").read_text(encoding="utf-8")
        assert "never a tool's name" in text and "title" in text
    definition = json.loads((root / "definitions/orrery.chat.json").read_text(encoding="utf-8"))
    assert definition["instructions"]["skills"] == ["orrery-guide", "orrery-chat"]
    assert "never a tool's name" not in llm.messages[0]


def test_a_call_reaches_only_the_live_handle_and_its_bound_person():
    seen: list = []
    llm = ScriptedAgent([{"calls": [("echo", {"x": "a"})], "reply": {"answer": "ok"}}])
    Agent(llm, AGENT, [Tool("echo", "echo", echo)], seen).run("task")
    for handle in (llm.handles[0], "elsewhere"):
        with pytest.raises(HandleRefused, match="ended"):
            HANDLES.call({ns.meta_key("task-handle"): {"handle": handle}}, "user:test", "echo", {"x": "late"},
                invoke=lambda run, name, args: run.call(name, args))
    other = ScriptedAgent([{"calls": [("echo", {"x": "mine"}),
        ("echo", {"x": "theirs"}, "user:another-member"), ("missing", {})], "reply": {}}])
    Agent(other, AGENT, [Tool("echo", "echo", echo)], seen).run("task")
    assert seen == ["a", "mine"]
    assert "someone else" in other.results[1] and "not one of this task's tools" in other.results[2]


def test_a_call_without_a_handle_does_not_create_or_attach_a_task():
    seen = []
    with pytest.raises(HandleRefused, match="only inside the task"):
        HANDLES.call({}, "user:test", "analysis", {}, invoke=lambda *args: seen.append(args))
    assert seen == []


def test_review_problems_go_back_in_the_same_session():
    llm = ScriptedAgent([{"reply": {"answer": "v1"}}, {"reply": {"answer": "v2"}}])
    out = Agent(llm, AGENT).run("task", review=lambda f: [] if f["answer"] == "v2" else ["quote not found"])
    assert out["final"]["answer"] == "v2" and out["reviews"] == 1
    assert "quote not found" in llm.messages[1] and llm.sessions == 1


def test_invalid_task_output_is_not_reasked_by_the_app():
    llm = ScriptedAgent([{"outcome": "output_invalid"}])
    with pytest.raises(NotCompleted) as refused:
        Agent(llm, AGENT).run("task")
    assert refused.value.code == "output_invalid" and len(llm.requests) == 1


def test_a_task_without_an_answer_fails():
    llm = ScriptedAgent([{"outcome": "executor_unavailable"}])
    with pytest.raises(NotCompleted) as refused:
        Agent(llm, AGENT).run("task")
    assert refused.value.code == "executor_unavailable" and len(llm.requests) == 1


def test_reviewed_draft_is_revised_in_part_and_checked_again():
    llm = ScriptedAgent([
        {"reply": {"answer": "x", "findings": [{"title": "ok"}, {"title": "bad"}]}},
        {"reply": {"revise": {"findings": {"1": {"title": "fixed"}}}}},
    ])
    seen = []

    def review(final):
        seen.append([f["title"] for f in final["findings"]])
        return ["findings[1] 'bad': the quote is not in the file"] if any(f["title"] == "bad" for f in final["findings"]) else []

    out = Agent(llm, AGENT).run("task", review=review)
    assert out["final"]["findings"] == [{"title": "ok"}, {"title": "fixed"}]
    assert seen == [["ok", "bad"], ["ok", "fixed"]]  # the revised draft was checked again
    assert "quote is not in the file" in llm.messages[1]
    assert "revise" in (Path(__file__).resolve().parents[1] / "app/agent/skills/orrery-guide/SKILL.md").read_text(encoding="utf-8")


def test_revision_replaces_only_what_changed():
    draft = {"answer": "old", "findings": [{"t": "a"}, {"t": "b"}, {"t": "c"}],
             "organization": {"name": "X", "components": [{"id": "p"}, {"id": "q"}]}}
    out = apply_revision(draft, {"findings": {"1": {"t": "B"}, "2": None, "+": [{"t": "d"}]},
                                 "organization": {"components": {"0": {"id": "P"}}}, "answer": "new"})
    assert out["findings"] == [{"t": "a"}, {"t": "B"}, {"t": "d"}]
    assert out["organization"] == {"name": "X", "components": [{"id": "P"}, {"id": "q"}]}
    assert out["answer"] == "new" and draft["findings"][1] == {"t": "b"}  # the draft itself is untouched


def test_tool_schemas_come_from_the_signatures():
    by = {t.name: t.schema() for t in TOOLS}
    assert by["read_file"]["required"] == ["path"]
    assert by["read_file"]["properties"]["start"] == {"type": "integer", "description": "first line", "default": 1}
    assert by["check_addresses"]["properties"]["addresses"]["type"] == "array"
    assert by["search_code"]["properties"]["path_glob"]["type"] == "string"  # optional: str | None
    assert by["inventory"] == {"type": "object", "properties": {}, "required": []}


# ---------------------------------------------------------------- tools
def test_glob_spans_directories_and_plain_names_match_prefixes():
    assert glob_match("portal/src/auth.ts", "portal/src/**/*")
    assert glob_match("portal/src/auth.ts", "portal")
    assert glob_match("portal/src/auth.ts", "**/*.ts")
    assert not glob_match("portal/src/auth.ts", "*.ts")
    assert not glob_match("a/b.py", "portal/**")


def test_search_and_advisory_tools():
    c = context(workspace(), shared())
    r = search_code(c, pattern=r"res\.redirect", path_glob="svc/**/*")
    assert r["total"] == 1 and r["hits"][0]["ref"] == "svc/app.ts:2"
    assert "svc/app.ts" in c.seen["lines"] and c.seen["searches"] == [r"res\.redirect"]
    assert "error" in search_code(c, pattern="x", path_glob="nowhere/**")
    adv = advisories(c)["advisories"]
    assert [a["id"] for a in adv] == ["GHSA-test-redirect"]  # the version check drops the advisory fixed in 3.0.0
    assert adv[0]["in_affected_range"] and adv[0]["source"] == "lockfile"
    advisory(c, id="GHSA-test-redirect")
    assert c.seen["records"] == {"GHSA-test-redirect"}


# ---------------------------------------------------------------- checks on the answer
FINAL = {
    "answer": "Fix the redirect.",
    "organization": {"name": "Test", "components": [{
        "id": "svc", "name": "Payout service", "kind": "service", "paths": ["svc"], "exposure": "internet",
        "value_usd": 30000, "value_quote": {"ref": "docs/a.md:1", "text": "holds $30,000 for payouts"},
        "depends_on": [{"target": "Lumen", "relation": "bridges-via", "quote": {"ref": "docs/a.md:2", "text": "The payout service uses the Lumen bridge."}}]}]},
    "findings": [
        {"title": "Open redirect", "component": "svc", "records": ["GHSA-test-redirect"], "state": "confirmed", "priority": "P1",
         "because": ["user input reaches res.redirect"], "evidence": [{"ref": "svc/app.ts:2", "text": "res.redirect(String(req.query.next))"}],
         "importance": 0.6, "need": 0.8},
        {"title": "Imagined flaw", "component": "svc", "records": [], "state": "confirmed", "priority": "P2",
         "because": ["a guess"], "evidence": [{"ref": "svc/app.ts:9", "text": "eval(req.body)"}]},
    ],
    "chokepoints": [{"target": "Lumen", "title": "Lumen bridge", "question": "How much can be lost through Lumen?",
                     "missing": ["route limits"], "loss_bound": {"status": "verified", "record": "finding:nope"}, "impact": 0.7}],
    "requests": [{"target": "ext:lumen-bridge", "question": "What bounds Lumen?", "public_question": "What bounds this bridge?",
                  "evidence_needed": ["route limits"], "why": "loss bound"}],
}
READS = [("read_file", {"path": "svc/app.ts"}), ("read_file", {"path": "docs/a.md"}),
         ("search_code", {"pattern": "redirect"}), ("advisory", {"id": "GHSA-test-redirect"})]


def test_review_flags_unread_files_missing_quotes_and_unknown_bounds():
    seen = {"lines": {"docs/a.md": {1, 2}}, "searches": [], "records": set()}
    problems = review_final(FINAL, workspace(), {i.id: i for i in (ADV, BOUND)}, seen)
    text = "\n".join(problems)
    assert "svc/app.ts, which you have not read" in text
    assert "publishes no bound" in text
    assert "without reading its conditions" in text


def test_answer_is_checked_against_files_and_records():
    llm = ScriptedAgent([{"calls": READS, "reply": FINAL}] + [{"reply": FINAL}] * 2)
    res = run_agent_triage(llm, "o", "Test", workspace(), shared((ADV, OLD, BOUND)))
    by = {a.title: a for a in res.result.assessments}
    assert by["Open redirect"].applicability == "confirmed"
    assert by["Open redirect"].evidence[0].origin == "quoted"
    # a "confirmed" whose quote is not in the file is shown as assumed, with the reason
    assert by["Imagined flaw"].applicability == "assumed"
    assert "could be found" in by["Imagined flaw"].unconfirmed[0]
    dep = res.org.dependencies[0]
    assert dep.target == "ext:lumen-bridge" and dep.support == "supported"
    assert res.org.components[0].value_basis["status"] == "stated"
    cp = res.result.chokepoints[0]
    assert cp.loss_bound["status"] == "missing" and "no shared record publishes" in cp.loss_bound["note"]
    assert "$30k" in cp.question and cp.verified_by[0]["id"] == "finding:lumen"
    assert res.requests[0]["public_question"] == "What bounds this bridge?"
    assert res.answer == "Fix the redirect."


def test_a_verified_bound_comes_from_the_record_not_the_agent():
    final = json.loads(json.dumps(FINAL))
    final["findings"] = final["findings"][:1]
    final["chokepoints"][0]["loss_bound"] = {"status": "verified", "record": "finding:lumen"}
    llm = ScriptedAgent([{"calls": READS, "reply": final}])
    cp = run_agent_triage(llm, "o", "Test", workspace(), shared((ADV, OLD, BOUND))).result.chokepoints[0]
    assert cp.loss_bound["status"] == "verified" and cp.loss_bound["value"] == "≤ $1M per day" and cp.loss_bound["by"] == "Sample Lab"
    assert "Verified bound: ≤ $1M per day (Sample Lab)" in cp.question


def test_a_bound_from_a_verifier_not_on_the_trusted_list_is_no_verified_bound():
    """A result whose verifier was not on the community's trusted verifier list for its target is published as
    unverified: the agent is sent back when it calls its bound verified, and the chokepoint says there is none."""
    import dataclasses

    unverified = dataclasses.replace(BOUND, stats={**BOUND.stats, "verified": False,
                                                   "verification": {"status": "unverified", "why": "not on the list"}})
    final = json.loads(json.dumps(FINAL))
    final["findings"] = final["findings"][:1]
    final["chokepoints"][0]["loss_bound"] = {"status": "verified", "record": "finding:lumen"}
    seen = {"lines": {"docs/a.md": {1, 2}, "svc/app.ts": {2}}, "searches": ["redirect"], "records": {"GHSA-test-redirect"}}
    problems = " | ".join(review_final(final, workspace(), {i.id: i for i in (ADV, unverified)}, seen))
    assert "is a result not on the community's trusted verifier list" in problems and "as not counted" in problems
    llm = ScriptedAgent([{"calls": READS, "reply": final}] + [{"reply": final}] * 2)
    cp = run_agent_triage(llm, "o", "Test", workspace(), shared((ADV, OLD, unverified))).result.chokepoints[0]
    assert cp.loss_bound["status"] == "missing" and "Sample Lab published one, not counted" in cp.loss_bound["note"]
    assert "Verified bound" not in cp.question and cp.verified_by[0]["verified"] is False


def test_an_item_sent_again_in_a_revision_is_one_finding_and_one_chokepoint():
    final = json.loads(json.dumps(FINAL))
    final["findings"] = final["findings"][:1]
    again = dict(final["findings"][0], title="Open redirect (revised)")
    final["findings"].append(again)  # e.g. a revision that sent the item again under "+"
    final["chokepoints"].append(dict(final["chokepoints"][0], title="Lumen bridge (revised)"))
    llm = ScriptedAgent([{"calls": READS, "reply": final}] + [{"reply": final}] * 2)
    res = run_agent_triage(llm, "o", "Test", workspace(), shared((ADV, OLD, BOUND))).result
    assert [a.title for a in res.assessments] == ["Open redirect (revised)"]
    assert [c.title for c in res.chokepoints] == ["Lumen bridge (revised)"]
