"""Orrery's agents for the members of the community.

* ``catalog()``: every Orrery tool, served to the selected backend over MCP (``mcp_tools.py``). A task
  gets the ones it needs.
* ``Member``: one member's agent, working as the person acting for the organization (or as one of Orrery's
  services, for a head-to-head scenario), with the context its tools work on: its own files, the shared records
  the backend lets it read (feeds, advisories, uploaded documents, verifiers' results, needs), the globe's catalog of
  known entities, and what else its tools need (its analysis, controls, incidents).
"""
from __future__ import annotations

import copy
import functools
import re
import time
from collections.abc import Callable
from types import SimpleNamespace

from agent_backend_switch.components import load_components
from agent_backend_switch.outcomes import CancelAnswer
from risk_triage.agent import Agent, Tool
from risk_triage.agent_triage import DEFAULT_QUESTION, AgentTriage, run_agent_triage
from risk_triage.llm import UNREACHED, LLMUnavailable
from risk_triage.tools import Shared, Workspace

from .paths import DEFINITIONS, REPO, SKILLS
from .viewer import anonymize


@functools.cache
def catalog() -> dict[str, Tool]:
    from risk_triage import tools

    from . import agent_actions, chat, respond, verifier

    out: dict[str, Tool] = {}
    for t in [*tools.TOOLS, *chat.TOOLS, *respond.TOOLS, *agent_actions.TOOLS, *verifier.TOOLS]:
        if t.name in out:
            raise RuntimeError(f"two Orrery tools are named {t.name}")
        out[t.name] = t
    return out


def workspace(S, files: dict[str, str], resolver=None) -> Workspace:
    r = resolver or S.resolver()
    return Workspace(files, r.address, r.host, r.text, r.category, r.name)


def shared(S, member: str) -> Shared:
    """The shared records the principal ``member`` may read, read from the backend as it: the records shared with it,
    semantic search over them (the backend's document search) and their relations (its provenance graph). OSV advisories for
    the organization's packages are fetched from OSV for this member only; they are not published to the commons
    (``IntelStore.shared``), and its view adds those about its own packages (``State.view``)."""
    view = S.view(member)
    items = list(view.items.values())

    def needs_for(target: str) -> list[dict]:
        return [{"need": i.stats.get("need"), "title": i.title, "question": i.summary, "status": i.stats.get("status"),
                 "institutions": i.stats.get("institutions"), "supervisors": i.stats.get("supervisors"),
                 "evidence_needed": i.stats.get("evidence_needed")}
                for i in items if i.kind == "need" and target in i.targets]

    def verifiers_for(target: str) -> list[dict]:
        from .trusted import in_effect

        now = time.time()
        return [{"name": i.title, "covers": [m.get("name") for m in i.stats.get("modules", []) if m.get("target") == target],
                 "methods": i.stats.get("methods"),
                 # whether its results about this target count as verified now (the community's trusted verifier list)
                 "trusted_for_target": any(target in e.get("targets", []) and in_effect(e, now)
                                           for e in i.stats.get("trusted") or [])}
                for i in items if i.kind == "verifier" and target in i.targets]

    def advisories_for(packages):
        found = S.intel.osv_for(packages)
        if any(i.id not in view.items for i in found):
            S.request_sync()  # the member's view is read again, with the newly fetched advisories
        return found

    sh = Shared(items, advisories_for, needs_for, verifiers_for, search=view.search, related=view.related)
    sh.view = view
    return sh


def common_data(member: str) -> dict:
    """The collections and graph of this member's shared records."""
    from .provision import COLLECTION, GRAPH, member_collection

    return {"collections": [COLLECTION, member_collection(member)], "graph": GRAPH}


@functools.cache
def agent_tools(agent: str) -> tuple[Tool, ...]:
    """The named definition's local app-tool dispatch set."""
    _, definitions, _ = load_components(REPO, definitions=DEFINITIONS, skills=SKILLS)
    return tuple(catalog()[name] for name in definitions[agent]["tools"]["app"])


def org_member(S, oid: str) -> tuple:
    """(actor, principal) of organization ``oid``: the person acting for it now (or, for work no person started, its
    service identity), and ``organization:<alias>``."""
    from .backend import org_principal

    return S.actor(oid), org_principal(oid)


class Member:
    """One member's agent: whom it acts as (``actor``), the principal whose shared records it reads (``member``), and
    what its tools work on. ``oid``: the organization it works for, whose confidential terms each request carries."""

    def __init__(self, S, actor, member: str, context: SimpleNamespace, oid: str | None = None) -> None:
        self.actor, self.member, self.context, self.oid = actor, member, context, oid
        self.llm = S.llm_for(actor, oid=oid)
        if self.llm is None:
            raise LLMUnavailable(UNREACHED)

    @property
    def model(self) -> str:
        return self.llm.name

    def outgoing(self, result):
        """A tool's output as the agent sees it: shaped for the organization it works for (``viewer.anonymize``: who
        asked for a need, only to the asker)."""
        return anonymize(result, self.oid)

    def run(self, agent: str, task: str, *, data: dict | None = None, purpose: str = "agent",
            context_id: str | None = None,
            review: Callable | None = None, on_event: Callable[[str, dict], None] | None = None) -> dict:
        """Run the named agent with this member's data and output shaping."""
        task_data = copy.deepcopy(data or {})
        task_data.update(common_data(self.member))
        worker = Agent(self.llm, agent, tools=agent_tools(agent), context=self.context, data=task_data,
                       on_event=on_event, purpose=purpose, outgoing=self.outgoing)
        return worker.run(task, context_id=context_id, review=review)


def run(S, org_id: str, name: str, files: dict[str, str], *, question: str = "",
        on_event: Callable[[str, dict], None] | None = None, resolver=None, context_note: str = "",
        on_llm: Callable | None = None) -> AgentTriage:
    """The organization's full triage, as the person acting for it (or its service identity). ``on_llm(llm)``
    receives the model client first, so that the caller can stop the run (``llm.stop()``)."""
    actor, member = org_member(S, org_id)
    llm = S.llm_for(actor, oid=org_id)
    if llm is None:
        raise LLMUnavailable(UNREACHED)
    if on_llm:
        on_llm(llm)
    q = question or DEFAULT_QUESTION
    if context_note:
        q += "\n\n" + context_note
    return run_agent_triage(llm, org_id, name, workspace(S, files, resolver), shared(S, member), question=q,
                            on_event=on_event, data=common_data(member), validate_answer=S.trial)


def run_targeted(S, org_id: str, org_json: dict, name: str, files: dict[str, str], item_ids: list[str], *,
                 notes: str = "", matches: list[dict] | None = None, on_event: Callable[[str, dict], None] | None = None):
    """The triage of a few new records for one organization (``run_targeted_triage``). The records it is asked
    about are given to it although the backend may not have published them yet: the caller asks only for records
    this organization may read (its own advisories, records its TLP lets it read)."""
    from risk_triage.agent_triage import run_targeted_triage
    from risk_triage.model import org_from_dict

    actor, member = org_member(S, org_id)
    llm = S.llm_for(actor, oid=org_id)
    if llm is None:
        raise LLMUnavailable(UNREACHED)
    sh = shared(S, member)
    have = {i.id for i in sh.items}
    for iid in item_ids:
        it = S.intel.items.get(iid)
        if it is not None and iid not in have:
            sh.items.append(it)
    return run_targeted_triage(llm, org_from_dict({"org_id": org_json.get("org_id") or "", "name": name, "version": "",
                                                   **org_json}),
                               workspace(S, files), sh, item_ids, notes=notes, matches=matches, on_event=on_event,
                               data=common_data(member))


def stop_answer(answer: CancelAnswer | None, what: str) -> dict:
    """The typed cancellation result, or a request still awaiting a task ID from the backend."""
    if answer is None:
        return {"stopped": False, "pending": True,
                "reason": "Stop was requested; waiting for the task to be identified."}
    if answer.state == "canceled":
        return {"stopped": True, "pending": False, "state": answer.state, "task_id": answer.task_id}
    if answer.state in {"completed", "failed", "rejected"}:
        return {"stopped": False, "pending": False, "state": answer.state, "task_id": answer.task_id,
                "reason": f"{what} had ended already"}
    return {"stopped": False, "pending": True, "failed": True, "state": answer.state, "task_id": answer.task_id,
            "reason": f"{what.capitalize()} did not stop: {answer.said.rstrip('.')}. Press Stop again."}


def event_text(kind: str, d: dict) -> dict:
    """A compact, display-ready form of an agent event."""
    if kind == "tool":
        args = d.get("args") or {}
        arg = next((str(args[k]) for k in ("pattern", "path", "id", "query", "target", "question", "package", "url")
                    if args.get(k)), "")
        if not arg and args.get("addresses"):
            arg = f"{len(args['addresses'])} addresses"
        if not arg and args.get("names"):
            arg = ", ".join(map(str, args["names"]))[:120]
        return {"tool": d.get("tool"), "input": re.sub(r"\s+", " ", arg)[:160], "step": d.get("step")}
    if kind == "observation":
        out = {"tool": d.get("tool"), "ok": d.get("ok"), "summary": d.get("summary"), "step": d.get("step")}
        if d.get("optional_model") == "document-search" and d.get("notice"):
            out.update(optional_model="document-search", notice=d["notice"])
        return out
    if kind == "review":
        return {"problems": d.get("problems") or [], "step": d.get("step")}
    if kind in ("delta", "thinking"):  # what the model is writing or reasoning right now (shown live, then folded)
        return {"text": d.get("text") or "", "step": d.get("step")}
    if kind == "tool_start":  # one of the backend's own tools has started; its result follows as tool and observation
        return {"tool": d.get("tool"), "step": d.get("step")}
    if kind == "plan":  # a step of the backend's own planning or reflection
        return {"label": d.get("label"), "text": d.get("text") or "", "step": d.get("step")}
    if kind == "wait":
        return {"thought": d.get("thought"), "step": d.get("step"), "url": d.get("url"),
                "summary": d.get("summary")}
    return {"thought": d.get("thought"), "step": d.get("step")}

