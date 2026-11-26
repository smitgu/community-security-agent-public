"""An outside SDK peer for offline workflow tests, with its own loaded definitions.

The peer loads its own app definitions and exposes them through agent cards and Task calls.
"""
from __future__ import annotations

from contextlib import contextmanager
import copy
from dataclasses import dataclass
import json
from pathlib import Path
import threading
from uuid import uuid4

import httpx
from a2a.utils.errors import InvalidParamsError

from agent_backend_switch import namespace as ns
from agent_backend_switch.capabilities import digest
from agent_backend_switch.outcomes import NotCompleted
from agent_backend_switch.tasks import TaskClient
from risk_triage.llm import AgentClient
from test_agent import ScriptedAgent

ROOT = Path(__file__).resolve().parents[1]
AGENT_DEFINITIONS = ROOT / "app" / "agent" / "definitions"
AGENT_SKILLS = ROOT / "app" / "agent" / "skills"


def components_of_the_app():
    """The app's manifest, agent definitions and skills as its files hold them (app/agent/definitions and
    app/agent/skills): the same (manifest, agents, skills) the component loader answers."""
    manifest = json.loads((AGENT_DEFINITIONS / "manifest.json").read_text(encoding="utf-8"))
    agents = {name: json.loads((AGENT_DEFINITIONS / (name + ".json")).read_text(encoding="utf-8"))
              for name in manifest["agents"]}
    skills = {name: (AGENT_SKILLS / name / "SKILL.md").read_text(encoding="utf-8") for name in manifest["skills"]}
    return manifest, agents, skills


class WorkflowAnswers:
    """Mutable outside-model scripts; observations are actual received Task parts."""

    def __init__(self, *answers):
        self.answers = list(answers) or [{}]
        self.messages, self.requests = [], []

    @property
    def sessions(self):
        return len({request["context_id"] for request in self.requests})

    def answer(self, context, observed):
        self.requests.append({"task_id": context.task_id, "context_id": context.context_id,
                              "agent": context.tenant, "message": copy.deepcopy(observed)})
        self.messages.append("\n".join(part["text"] for part in observed["parts"] if "text" in part))
        answer = self.answers.pop(0) if len(self.answers) > 1 else self.answers[0]
        if isinstance(answer, NotCompleted):
            return answer
        if isinstance(answer, Exception):
            raise TypeError("Workflow scripts must name a typed Task outcome") from answer
        return copy.deepcopy(answer)


@dataclass(frozen=True)
class _Authority:
    principal: str
    organization: str | None


class WorkflowPeer(ScriptedAgent):
    def __init__(self, current_answers):
        self.manifest, self.definitions, _ = components_of_the_app()
        self.definitions = copy.deepcopy(self.definitions)
        self.digests = {name: digest(definition) for name, definition in self.definitions.items()}
        self.current_answers = current_answers
        self._authorities, self._actors, self._raws = {}, {}, {}
        self._context_owners = {}
        self._pool_lock = threading.RLock()
        self._network = httpx.Client(trust_env=False)
        self.available = True
        actor = self.actor(None)
        try:
            super().__init__([], script=self.script_answer, person="user:workflow-fixture-member", token=actor.token)
        except BaseException:
            self._network.close()
            raise

    def agent_names(self):
        return tuple(self.definitions)

    def actor(self, organization):
        """A fixture-issued authority; the opaque app cache key grants nothing."""
        from orrery.identity import Static

        with self._pool_lock:
            if organization not in self._actors:
                token = "workflow:" + uuid4().hex
                self._authorities[token] = _Authority("user:workflow-fixture-member", organization)
                self._actors[organization] = Static(lambda: token, "workflow-cache-" + uuid4().hex, organization)
            return self._actors[organization]

    def authenticate(self, token):
        return token if token in self._authorities else None

    def source(self, agent):
        definition = self.definitions[agent]
        return {"id": agent, "version": definition["version"], "digest": self.digests[agent],
                "source": {"kind": "outside-workflow-peer", "app": self.manifest["app"],
                           "app_version": self.manifest["app_version"], "path": "app/agent/definitions/" + agent + ".json"}}

    def card(self, agent="", *, extended=False):
        card = super().card(agent, extended=extended)
        if agent in self.definitions:
            card.version = self.definitions[agent]["version"]
            if extended:
                readiness = next(extension for extension in card.capabilities.extensions
                                 if ns.name_of(extension.uri) == "readiness")
                readiness.params.update({
                    "ready": True, "granted": True, "problem": None, "definition": self.source(agent)})
        return card

    async def public_card(self, request):
        from starlette.responses import JSONResponse

        agent = request.path_params.get("agent", "")
        if agent and agent not in self.definitions:
            return JSONResponse({"code": "agent_unknown"}, status_code=404)
        return await super().public_card(request)

    async def health(self, request):
        from starlette.responses import JSONResponse

        return JSONResponse({"state": "ready" if self.available else "unavailable",
                             "implementation": "outside-workflow-peer"}, status_code=200 if self.available else 503)

    def admit(self, context, observed):
        authority = self._authorities.get(context.call_context.user.user_name)
        if authority is None:
            raise InvalidParamsError("The peer did not authenticate this actor.", data={"code": "auth_required"})
        definition = self.definitions.get(context.tenant)
        if definition is None:
            raise InvalidParamsError("This peer has no such agent.", data={"code": "agent_unknown"})
        if digest(definition) != self.digests[context.tenant]:
            raise RuntimeError("The admitted definition changed after its Card was read")
        owner = (authority.principal, authority.organization, context.tenant)
        with self._pool_lock:
            previous = self._context_owners.get(context.context_id)
            if previous is not None and previous != owner:
                raise InvalidParamsError("This context belongs to another actor, organization or agent.",
                                         data={"code": "session_context"})
            self._context_owners.setdefault(context.context_id, owner)
        metadata = observed.get("metadata", {})
        handle = next((value.get("handle") for key, value in metadata.items()
                       if ns.name_of(key) == "task-handle"), None)
        if definition.get("needs", {}).get("task_handle") and not handle:
            raise InvalidParamsError("This agent needs a task handle.", data={"code": "extension_required"})
        return {"named_agent": self.source(context.tenant),
                "workflow_actor": {"principal": authority.principal, "organization": authority.organization}}

    def script_answer(self, context, observed, call):
        return self.current_answers().answer(context, observed)

    def client(self, who, *, oid=None, route=None):
        from orrery.identity import Actor

        actor = who if isinstance(who, Actor) else self.actor(oid)
        token = actor.token()
        authority = self._authorities.get(token)
        if authority is None or authority.organization != actor.org:
            raise ValueError("The workflow actor has no matching authority at this peer")
        with self._pool_lock:
            raw = self._raws.get(token)
            if raw is None:
                raw = TaskClient(self.base_url, actor.token, agents=self.agent_names())
                self._raws[token] = raw
        client = AgentClient(raw, person=authority.principal, organization=authority.organization)
        client.readiness = {"model": "scripted"}
        client.model = ":".join(route) if route else None
        return client

    @contextmanager
    def bound(self, state):
        """Keep ordinary HTTP record/identity stands; read peer health and Cards for real."""
        previous = state.sys
        backend = copy.copy(previous)

        def ordinary(request):
            if request.url.path == "/healthz":
                return self._network.send(request)
            return previous.http.send(request)

        backend.url = self.base_url
        backend.http = httpx.Client(transport=httpx.MockTransport(ordinary))
        backend.__dict__.pop("health", None)
        backend.last_health = {"ok": False, "checked": 0}
        saved_actor, saved_store_actor, saved_factory = state.actor, state.orgs.actor, state.llm_for
        state.sys, state.actor, state.orgs.actor, state.llm_for = backend, self.actor, self.actor, self.client
        try:
            yield self
        finally:
            state.sys, state.actor, state.orgs.actor, state.llm_for = previous, saved_actor, saved_store_actor, saved_factory
            backend.http.close()

    def close(self):
        try:
            for raw in set(self._raws.values()):
                try:
                    raw.cancel_all()
                finally:
                    raw.close()
            self._raws.clear()
        finally:
            try:
                super().close()
            finally:
                self._network.close()
