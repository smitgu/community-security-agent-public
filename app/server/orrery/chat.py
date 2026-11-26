"""Free conversation with a member's Orrery agent.

One named chat agent per member side, with that member's tools and records. Each
question starts a Task in the conversation's returned context, with bounded prior
answers as data. Progress and pending decisions stream to the UI; completed answers
and typed incomplete outcomes are kept with the member's state.
"""
from __future__ import annotations

import copy
import re
import time
import uuid
from collections.abc import Callable

from agent_backend_switch.outcomes import CancelAnswer, NotCompleted
from risk_triage.agent import Tool
from risk_triage.sources import now_iso
from risk_triage.wording import sentence

from .store import JsonFile
from .trial_results import is_mock_reply

CHAT_SHAPE = """Final answer, one JSON object:
{"answer": "<markdown in the language of the question; lead with the answer; right after each statement a decision depends
   on, its source in parentheses>",
 "citations": [{"ref": "<source>", "fact": "<what it shows, in a few words>", "quote": "<for a file: the exact words>"}],
 "missing": ["<what is missing to answer fully, and who could provide it>"],
 "suggested": ["<up to three follow-up questions the analysis or the records can answer>"]}
A source is written exactly as: <path>:<line> or <path>:<from>-<to> (lines you read), a shared record id as the tools return
it, a finding id (A3), a chokepoint id (CP:<target>), an incident id, a transaction hash or "block <number>". The team
opens each one with a click, so cite sources, never tool calls or searches. "citations" lists each source once."""
HISTORY_TURNS = 6


def analysis(c) -> dict:
    tri, org = c.tri or {}, c.org or {}
    if not tri.get("assessments") and not tri.get("chokepoints"):
        return {"analysis": None, "note": "this organization has not been analyzed yet; answer from the files and "
                                           "records, and say that an analysis would give a fuller answer"}
    order = {"P1": 0, "P2": 1, "P3": 2, "watch": 3, "downgraded": 4}
    # by urgency when Orrery derived it ("Now", then by act-by), else by priority
    items = sorted(tri.get("assessments", []), key=lambda a: ((a.get("act_by") or {}).get("rank", 1e13),
                                                               order.get(a.get("priority"), 9)))
    return {
        "analyzed_at": tri.get("at"), "model": tri.get("llm"),
        "act_by_note": "each finding's act_by is derived by Orrery from cited signals (CISA KEV, FIRST EPSS, incidents, "
                       "the source's exploit references, the profile's remediation targets); quote it with its basis, "
                       "never state another deadline or time frame",
        "findings": [{"id": a["id"], "priority": a.get("priority"), "state": a.get("applicability"), "title": a.get("title"),
                      "act_by": {"label": (a.get("act_by") or {}).get("label") or "No deadline signal",
                                 "basis": [b.get("text") for b in (a.get("act_by") or {}).get("basis") or []][:4]},
                      "component": a.get("component_id"), "record": a.get("item_id"), "because": (a.get("because") or [])[:3],
                      "actions": [x.get("title") or x.get("action") for x in (a.get("actions") or [])][:3],
                      "decision": a.get("decision"), "whom_to_ask": a.get("whom_to_ask"),
                      "review": (a.get("review") or {}).get("status")} for a in items],
        "chokepoints": [{"id": x["id"], "title": x.get("title"), "target": x.get("target"), "question": x.get("question"),
                         "evidence_needed": x.get("evidence_needed"), "loss_bound": (x.get("loss_bound") or {}).get("status"),
                         # results about it, each counted (its verifier on the trusted list) or not, and whether it
                         # is its provider's own declaration about what it operates or maintains (first party)
                         "verified_by": [{"id": v.get("id"), "by": v.get("by"), "verified": bool(v.get("verified")),
                                          "first_party": v.get("first_party")} for v in x.get("verified_by") or []]}
                        for x in tri.get("chokepoints", [])],
        "requests_for_information": [{"target": r.get("target"), "question": r.get("question")} for r in tri.get("requests") or []],
        "components": [{"id": x["id"], "name": x.get("name"), "kind": x.get("kind"), "exposure": x.get("exposure"),
                        "depends_on": x.get("depends_on")} for x in org.get("components", [])],
        "team_decisions": [{"finding": a["id"], "status": a["review"].get("status"), "note": a["review"].get("note"),
                            "by": (a["review"].get("by") or {}).get("name"), "at": a["review"].get("at")}
                           for a in items if a.get("review")],
    }


def finding(c, id: str) -> dict:
    tri = c.tri or {}
    a = next((x for x in tri.get("assessments", []) if x["id"] == id or x.get("item_id") == id), None)
    if a:
        out = {k: a.get(k) for k in ("id", "title", "priority", "applicability", "basis", "because", "evidence",
                                     "unconfirmed", "actions", "decision", "whom_to_ask", "downgrade_reason", "item_id",
                                     "component_id", "act_by", "timing")}
        r = a.get("review")  # the team's decision, by the name of who made it (their subject stays here)
        out["review"] = {**r, "by": (r.get("by") or {}).get("name")} if r else None
        out["agent_gave"] = a.get("assessed")  # the state and priority the agent gave it, before the team's review
        return out
    cp = next((x for x in tri.get("chokepoints", []) if x["id"] == id), None)
    return cp or {"error": f"no finding or chokepoint {id}"}


# the organization's stored analysis (context: tri, org), the summary first, details on request
TOOLS = [
    Tool("analysis", "The organization's stored analysis: findings by urgency (act by, with its basis) with priority, state, "
         "reasons and actions; "
         "chokepoints; requests for information; components; decisions the team recorded.", analysis),
    Tool("finding", "Everything stored about one finding (by finding id or record id) or chokepoint, with its evidence.",
         finding, {"id": "finding, record or chokepoint id"}),
]



def agent_error(e: Exception, actor=None) -> str:
    """The typed Task outcome, or an ordinary app/precondition failure."""
    from .analysis import failure_text

    if isinstance(e, NotCompleted):
        return failure_text(e)
    if actor is not None:
        from .state import S

        known = S.sys.agent_readiness(actor, force=True)
        if known and known.get("ready") is False and known.get("problem"):
            return f"The agent cannot answer: {str(known['problem']).rstrip('.')}."
    return failure_text(e)


def _continues(turn: dict, message: str) -> bool:
    """Whether ``message`` is what the backend's line under ``turn``, an answer that stopped at its length limit, says
    continues it."""
    return message == ((turn.get("cut") or {}).get("continue") or {}).get("message")


def _asked(turns: list[dict], message: str) -> str:
    """The question ``message`` goes on with: itself, or, for what continues an answer, the question that answer went
    on with, so that the rest is written in the language that was asked in."""
    i = len(turns)
    while i and turns[i - 1].get("status") == "done" and _continues(turns[i - 1], message):
        i -= 1
        message = turns[i]["question"]
    return message


class Chat:
    def __init__(self, file: JsonFile, emit: Callable[[dict], None], key: str, *, hide_mock: bool = False):
        self.file, self.emit, self.key = file, emit, key
        self.hide_mock = hide_mock

    def history(self) -> list[dict]:
        return (self.file.read() or {}).get("turns", [])

    def hides_reply(self, turn: dict) -> bool:
        return self.hide_mock and is_mock_reply(turn)

    def display_turn(self, turn: dict) -> dict:
        if not self.hides_reply(turn):
            return turn
        return {**{k: turn[k] for k in ("id", "at", "question") if k in turn}, "steps": [],
                "status": "not-completed", "error": "The earlier reply was mock text."}

    def pending_stop(self) -> dict | None:
        return next((turn for turn in reversed(self.history())
                     if turn.get("stop_pending") is True and not self.hides_reply(turn)), None)

    def continuation(self) -> str:
        """What continues the conversation's last answer, which stopped at its length limit: the message the backend's line
        for it says (its ``continue``). ValueError when the last answer is no such answer."""
        last = (self.history() or [{}])[-1]
        message = None
        if last.get("status") == "done" and not self.hides_reply(last):
            message = ((last.get("cut") or {}).get("continue") or {}).get("message")
        if not isinstance(message, str) or not message.strip():
            raise ValueError("this conversation's last answer did not stop at its length limit, so there is nothing to "
                             "continue")
        return message

    def clear(self) -> None:
        self.file.write({"turns": []})

    def begin(self, message: str) -> dict:
        """The question as a running turn, saved and told to the open screens at once, before its agent is built (which
        may wait for the shared records' publication): shown, kept across a reload, and stopped by Stop."""
        turn = {"id": uuid.uuid4().hex[:10], "at": now_iso(), "question": message, "status": "running", "steps": []}
        self._save(self.history() + [turn])
        self.emit({"type": "chat", "key": self.key, "turn": turn})
        return turn

    def waiting(self, turn: dict, text: str) -> None:
        """What ``turn`` waits for before its agent can start, as a step of it, saved so that a reload shows it too, and
        told as the turn itself, which a screen puts in place of the one it holds (never a second copy of the step)."""
        from .agent_runner import event_text

        turn["steps"].append({"kind": "wait", **event_text("wait", {"thought": text})})
        self._told(turn)

    def waited(self, turn: dict) -> None:
        """``turn``'s wait before its agent could start is over (its step marked ``over``), saved and told as the turn
        itself: the screens stop saying that it waits, and say what the agent does from now on."""
        for step in reversed(turn["steps"]):
            if step.get("kind") == "wait":
                step["over"] = True
                self._told(turn)
                return

    def _told(self, turn: dict) -> None:
        """``turn`` saved in place of the copy kept, and told to the open screens."""
        self._save([t for t in self.history() if t.get("id") != turn["id"]] + [turn])
        self.emit({"type": "chat", "key": self.key, "turn": turn})

    def stop_result(self, turn: dict, answer: CancelAnswer | dict | None, llm=None) -> None:
        """Keep an uncertain Stop visible; clear it only for an actual end or no-start wait."""
        terminal = isinstance(answer, CancelAnswer) and answer.state in {"canceled", "completed", "failed", "rejected"}
        local = isinstance(answer, dict) and answer.get("stopped") is True
        pending = bool(llm is not None and llm.stop_pending)
        turn.update(stop_pending=pending)
        if llm is not None:
            turn.update(task_id=llm.task_id, context_id=llm.context_id)
        if pending:
            turn.update(error=sentence(NotCompleted("interrupted",
                outcome={"stop_requested": True, "cancel_confirmed": False}),
                platform_name=getattr(llm, "platform_name", None)))
            if turn.get("status") != "running":
                turn.update(status="not-completed", code="interrupted")
        elif terminal or local:
            canceled = local or answer.state == "canceled"
            turn.update(status="stopped" if canceled else "not-completed", stop_pending=False,
                        code="stopped" if canceled else "interrupted",
                        error=("Stopped before any task started." if local else sentence("stopped") if canceled
                               else "The task had ended before Stop was confirmed."),
                        resolveInPlatform=False, resolveAt=None)
            for step in turn.get("steps", []):
                if step.get("kind") == "wait":
                    step["over"] = True
        self._told(turn)

    def ask(self, member, agent: str, who: str, message: str, *, data: dict | None = None,
            check: Callable[[list], list] | None = None, approvals: list | None = None,
            turn: dict | None = None, since: float | None = None) -> dict:
        """``check`` verifies the cited sources (lines exist, quoted words are on them, ids can be looked up);
        ``approvals`` collects the actions the agent prepared for the team's click. ``turn``: the running turn
        ``begin`` saved for this question at ``since`` (``time.time()``), before its agent was built."""
        turn = turn or self.begin(message)
        turns = [t for t in self.history() if t.get("id") != turn["id"]]
        context_turns = [t for t in turns if not self.hides_reply(t)]
        turn["llm"] = member.model
        say = lambda kind, d: self._step(turn, kind, d)
        task_data = copy.deepcopy(data or {})
        task_data.update(date=time.strftime("%Y-%m-%d"),
                         conversation=[{"question": t["question"], "answer": t.get("answer") or ""}
                                       for t in context_turns[-HISTORY_TURNS:] if t.get("status") == "done"])
        context_id = next((t["context_id"] for t in reversed(context_turns) if t.get("context_id")), None)
        t0 = since or time.time()
        try:
            ask = (f"{who} asks: {message}\n\n{CHAT_SHAPE}\nWrite the answer, the missing items and the suggested "
                   f"questions in {language_of(_asked(context_turns, message))}.")
            out = member.run(agent, ask, data=task_data, context_id=context_id, purpose="chat", on_event=say)
            final = out["final"] if isinstance(out["final"], dict) else {"answer": str(out["final"])}
            cites = final.get("citations") or []
            turn.update(approvals=list(approvals or []))
            turn.update(status="done", stop_pending=False, answer=final.get("answer") or "", citations=check(cites) if check else cites,
                        missing=final.get("missing") or [], suggested=(final.get("suggested") or [])[:3],
                        seconds=round(time.time() - t0, 1), calls=out.get("calls"),
                        context_id=out.get("context_id"), task_id=out.get("task_id"), session=out.get("session"))
        except Exception as e:  # noqa: BLE001 - shown in the chat
            return self.failed(turn, e, actor=getattr(member, "actor", None), since=t0,
                               session=getattr(getattr(member, "llm", None), "session_id", None))
        self._save(turns + [turn])
        self.emit({"type": "chat", "key": self.key, "turn": turn})
        return turn

    def failed(self, turn: dict, e: Exception, actor=None, since: float | None = None,
               session: str | None = None) -> dict:
        """``turn`` ended without an answer, by ``e``: before its agent was built (the shared records not published,
        the backend not answering, Stop during the wait) or while it answered; saved and told to the open screens with
        why, in words (``agent_error``)."""
        turn.update(status="error", stop_pending=False, error=agent_error(e, actor)[:500],
                    seconds=round(time.time() - since, 1) if since else None)
        if isinstance(e, NotCompleted):
            turn.update(status="stopped" if e.code in {"stopped", "stopped_by_administrator", "stopped_by_agent"}
                        else "not-completed", code=e.code, context_id=e.context_id, task_id=e.task_id,
                        stop_pending=e.outcome.get("stop_requested") is True and e.outcome.get("cancel_confirmed") is False,
                        resolveInPlatform=bool(e.pause and e.pause.url), resolveAt=e.pause.url if e.pause else None)
        turn["session"] = session
        self._told(turn)
        return turn

    def _step(self, turn: dict, kind: str, d: dict) -> None:
        from .agent_runner import event_text

        if kind == "wait-over":
            for step in reversed(turn["steps"]):
                if step.get("kind") == "wait" and not step.get("over"):
                    step["over"] = True
                    self._told(turn)
                    return
            return
        step = {"kind": kind, **event_text(kind, d)}
        turn["steps"].append(step)
        if kind == "wait":
            self._told(turn)
            return
        self.emit({"type": "chat-step", "key": self.key, "turn": turn["id"], "step": step})

    def _save(self, turns: list[dict]) -> None:
        self.file.write({"turns": turns})


def language_of(text: str) -> str:
    """The language to answer in: the one the question is written in (by script)."""
    if re.search(r"[぀-ヿ]", text):
        return "Japanese"
    if re.search(r"[가-힯]", text):
        return "Korean"
    if re.search(r"[一-鿿]", text):
        return "Chinese"
    return "English"


def parse_key(key: str) -> tuple[str, str]:
    kind, _, ident = key.partition(":")
    if kind not in ("org", "verifier") or not ident:
        raise ValueError("chat key must be org:<id> or verifier:<id>")
    return kind, ident

