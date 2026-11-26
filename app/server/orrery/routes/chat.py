"""Conversations with a member's agent: one on the organization's own defense (the Use screen), one on its provider
side (the Share screen). An answer is written in a background thread; what the agent prepares waits for a member: what
reaches others is approved in its review on the Share screen, a step of a plan under the answer."""
from __future__ import annotations

import asyncio
import threading
import time

from fastapi import APIRouter, HTTPException, Request
from agent_backend_switch.outcomes import CancelAnswer, NotCompleted

from .. import access
from ..first_line import _known_refs
from ..identity import spawn
from ..member_agent import _member, _provider
from ..state import S, TURN_WAIT, TurnWait
from ..trial_results import hides_reply, uses_harness

router = APIRouter()
_approvals: dict[tuple[str, str, str], threading.Lock] = {}
_approval_guard = threading.Lock()


def _scope(key: str, request: Request):
    from ..chat import parse_key
    from ..conversations import Conversations

    access.check_key(S, request, key)
    kind, ident = parse_key(key)
    oid = ident if kind == "org" else (_provider(ident) or {}).get("org")
    if not oid or not S.orgs.exists(oid):
        raise HTTPException(404, "unknown organization")
    person = access.signer(request)["sub"]
    return Conversations(S.orgs.doc(oid, "conversations", {}), person, kind), kind, ident, oid


LEGACY = "organization-before-0.3.1"


class _PendingStop:
    """A saved Task's Stop controller, with a current verified client and no reader or tool handle."""
    def __init__(self, client, turn, on_stop):
        self.client, self.on_stop = client, on_stop
        self.task_id, self.context_id = turn["task_id"], turn.get("context_id")
        self.reader_done, self._answer = threading.Event(), None
        self._lock = threading.Lock()
        self.reader_done.set()

    @property
    def stop_pending(self):
        with self._lock:
            return not (self._answer is not None and self._answer.state in {"canceled", "completed", "failed", "rejected"})

    def acknowledge(self, answer):
        known = S.task_lifecycle.acknowledgement(self.client.task_client.base_url,
            person=self.client.person, organization=self.client.organization, task_id=self.task_id)
        answer = known if known is not None else answer
        if not isinstance(answer, CancelAnswer) or answer.task_id != self.task_id:
            return None
        with self._lock:
            if self._answer is not None and self._answer.state in {"canceled", "completed", "failed", "rejected"}:
                answer = self._answer
            self._answer = answer
        self.on_stop(answer)
        return answer

    def stop(self):
        from risk_triage.wording import sentence

        try:
            answer = S.task_lifecycle.cancel_pending(self.client.task_client, person=self.client.person,
                organization=self.client.organization, task_id=self.task_id)
        except NotCompleted as outcome:
            answer = CancelAnswer(self.task_id, "unknown", sentence(outcome))
        except Exception as error:  # noqa: BLE001 - an unanswered Stop remains pending
            from ..analysis import log_failure

            log_failure("restored conversation Stop", error)
            answer = CancelAnswer(self.task_id, "unknown",
                                  f"Orrery could not confirm with {S.platform_label} that the task ended.")
        return self.acknowledge(answer)


def _controller_task(controller):
    client = controller.llm if isinstance(controller, TurnWait) else controller
    return getattr(client, "task_id", None)


def _reconcile_stop(c, key, info, oid, *, cancel=False):
    """Read only this verified scope's real acknowledgement, or retry its known saved Task."""
    turn = c.pending_stop()
    if turn is None or not isinstance(turn.get("task_id"), str) or not turn["task_id"]:
        return None
    run_key = _run_key(key, info)
    registry_key = "chat:" + run_key
    controller = S.running.get(registry_key)
    if (_controller_task(controller) == turn["task_id"] and isinstance(controller, TurnWait)
            and not controller.reader_done.is_set()):
        return None  # Its current reader still owns the Run and closes it normally.
    try:
        client = S.llm_for(S.actor(oid), oid=oid)
    except Exception:  # noqa: BLE001 - no current verified client means no conclusion about this Task
        return None
    if client is None:
        return None

    def record(answer):
        with c.file.lock:
            current = c.pending_stop()
            if (current is None or current.get("id") != turn.get("id")
                    or current.get("task_id") != saved.task_id):
                return
            c.stop_result(current, answer, saved)
            held = S.running.get(registry_key)
            if not saved.stop_pending:
                if held is None or (_controller_task(held) == saved.task_id
                        and held.reader_done.is_set()):
                    if S.running.get(registry_key) is held:
                        S.running.pop(registry_key, None)
                        S.chat_running.discard(run_key)

    saved = _PendingStop(client, turn, record)
    answer = S.task_lifecycle.acknowledgement(client.task_client.base_url,
        person=client.person, organization=client.organization, task_id=saved.task_id)
    if answer is not None:
        return saved.acknowledge(answer)
    with c.file.lock:
        current = c.pending_stop()
        if current is None or current.get("id") != turn.get("id") or current.get("task_id") != saved.task_id:
            return None
        held = S.running.get(registry_key)
        if held is None or (_controller_task(held) == saved.task_id and held.reader_done.is_set()):
            S.running[registry_key] = saved
            S.chat_running.add(run_key)
    return saved.stop() if cancel else None


def _chat(key: str, request: Request, conversation: str = "", *, writable=False, reconcile=True):
    from ..chat import Chat
    from ..conversations import LEGACY_TITLE

    owned, kind, ident, oid = _scope(key, request)
    if conversation == LEGACY:
        if writable:
            raise HTTPException(409, "this organization conversation is read-only; start your own with New")
        file = S.orgs.doc(oid, "chat" if kind == "org" else "provider-chat", {"turns": []})
        if not file.read().get("turns"):
            raise HTTPException(404, "no earlier organization conversation")
        info = {"id": LEGACY, "title": LEGACY_TITLE, "read_only": True}
    else:
        info = owned.get(conversation) if conversation else owned.current()
        file = owned.file(info["id"])
    person = access.signer(request)["sub"]
    emit = lambda ev: S.emit({**ev, "person": person, "conversation": info["id"]})
    c = Chat(file, emit, key, hide_mock=uses_harness(S))
    if reconcile and not info.get("read_only"):
        _reconcile_stop(c, key, info, oid)
    return c, kind, ident, info


def _run_key(key: str, info: dict) -> str:
    return f"{key}:{info['id']}"


@router.get("/api/chat/conversations")
def conversations(key: str, request: Request):
    from ..conversations import LEGACY_TITLE

    owned, kind, _, oid = _scope(key, request)
    rows = owned.list()
    old = S.orgs.doc(oid, "chat" if kind == "org" else "provider-chat", {}).read()
    if old.get("turns"):
        rows.append({"id": LEGACY, "title": LEGACY_TITLE, "read_only": True})
    return {"key": key, "conversations": rows, "deleted": owned.deleted(), "server_now": time.time()}


@router.post("/api/chat/conversations")
def new_conversation(payload: dict, request: Request):
    key = str(payload.get("key") or "")
    owned, _, _, _ = _scope(key, request)
    info = owned.create(str(payload.get("title") or ""))
    return {"key": key, "conversation": info, "turns": [], "running": False}


@router.patch("/api/chat/conversations/{cid}")
def rename_conversation(cid: str, payload: dict, request: Request):
    owned, _, _, _ = _scope(str(payload.get("key") or ""), request)
    return {"conversation": owned.rename(cid, str(payload.get("title") or ""))}


@router.post("/api/chat/conversations/{cid}/restore")
def restore_conversation(cid: str, payload: dict, request: Request):
    owned, _, _, _ = _scope(str(payload.get("key") or ""), request)
    token = payload.get("undo_token")
    if not isinstance(token, str) or not token:
        raise HTTPException(400, "Undo requires its deletion receipt")
    return {"conversation": owned.restore(cid, token)}


@router.post("/api/chat/approve")
async def chat_approve(payload: dict, request: Request):
    """A member's decision on an action its agent prepared: run it with the same handler as the screen, or decline;
    recorded under the signed-in person. ``confirm``: for a step of a plan, the sign-off they confirmed; for what
    reaches others, its Share review (the target it showed and what the member saw and chose there)."""
    from .. import agent_actions

    key = str(payload.get("key") or "")
    access.check_key(S, request, key)
    c, kind, ident, _ = await asyncio.to_thread(_chat, key, request,
        str(payload.get("conversation") or ""), writable=True)
    oid = ident if kind == "org" else (_provider(ident) or {}).get("org")
    def decide():
        # An approval can wait for a service; it must not hold the document lock of everyone's conversations.
        lock_key = (key, str(payload.get("conversation") or ""), str(payload.get("approval") or ""))
        with _approval_guard:
            lock = _approvals.setdefault(lock_key, threading.Lock())
        if not lock.acquire(blocking=False):
            raise HTTPException(409, "this action is being decided in another request")
        try:
            return agent_actions.decide(S, c, kind, ident, str(payload.get("turn") or ""),
                                        str(payload.get("approval") or ""), payload.get("decision") == "approve",
                                        access.signer(request), payload.get("confirm"), oid, access.groups_of(request))
        finally:
            lock.release()
    return await asyncio.to_thread(decide)


@router.get("/api/chat")
def chat_history(key: str, request: Request, conversation: str = ""):
    c, _, _, info = _chat(key, request, conversation)
    running = _run_key(key, info) in S.chat_running or not info.get("read_only") and c.pending_stop() is not None
    turns = c.history()
    if info.get("read_only"):
        turns = [{**t, "status": "error", "error": "This earlier organization turn was interrupted; New starts your own conversation"}
                 if t.get("status") == "running" else t for t in turns]
    interrupted = [t for t in turns if t.get("status") == "running" and not c.hides_reply(t)]
    if not running and not info.get("read_only") and interrupted:
        # an answer no one is writing any more (the server restarted meanwhile): it does not block the chat
        for t in interrupted:
            t.update(status="error", error="interrupted before the answer was written; ask again")
        c._save(turns)
    return {"key": key, "conversation": info, "turns": [c.display_turn(t) for t in turns], "running": running}


@router.delete("/api/chat")
def chat_clear(key: str, request: Request, conversation: str = ""):
    owned, _, _, _ = _scope(key, request)
    if conversation == LEGACY:
        raise HTTPException(409, "this organization conversation is read-only; start your own with New")
    info = owned.get(conversation, deleted=True) if conversation else owned.current()
    try:
        stored = owned.file(info["id"]).read()
    except HTTPException as error:
        if error.status_code != 404:
            raise
        stored = {}
    def pending(doc):
        return any(turn.get("stop_pending") is True and not hides_reply(S, turn) for turn in doc.get("turns", []))

    if pending(stored):
        _chat(key, request, info["id"], writable=True)
        stored = owned.file(info["id"]).read()
    if _run_key(key, info) in S.chat_running or pending(stored):
        raise HTTPException(409, "stop the answer before deleting this conversation")
    return {"key": key, "deleted": owned.delete(info["id"])}


@router.post("/api/chat")
async def chat_ask(payload: dict, request: Request):
    """A question in the conversation, answered in the background. ``continue``: the question is what continues the
    conversation's last answer, which stopped at its length limit, as reported by the backend (409 when there is
    none)."""
    key, message = str(payload.get("key") or ""), str(payload.get("message") or "").strip()[:2000]
    going_on = payload.get("continue") is True
    access.check_key(S, request, key)
    if not message and not going_on:
        raise HTTPException(400, "empty message")
    c, kind, ident, info = await asyncio.to_thread(_chat, key, request,
        str(payload.get("conversation") or ""), writable=True)
    if going_on:
        try:
            message = c.continuation()
        except ValueError as e:
            raise HTTPException(409, str(e)) from None
    run_key = _run_key(key, info)
    asker = access.signer(request)  # what the agent does at once for this question is recorded under this person
    oid = ident if kind == "org" else (_provider(ident) or {}).get("org")
    with c.file.lock:
        if run_key in S.chat_running or c.pending_stop() is not None:
            raise HTTPException(409, "the agent is still answering the previous question")
        S.chat_running.add(run_key)
    # the question is shown and kept, and Stop ends it, from now on: before its agent is built, which may wait for the
    # shared records' publication (said in the turn)
    since = time.time()
    try:
        turn = c.begin(message)
    except BaseException:
        S.chat_running.discard(run_key)
        raise
    wait = S.running[f"chat:{run_key}"] = TurnWait(lambda text: c.waiting(turn, text), lambda: c.waited(turn),
        on_stop=lambda answer: c.stop_result(turn, answer, wait.llm))

    def run():
        from .. import agent_actions

        TURN_WAIT.set(wait)
        try:
            approvals = agent_actions.Approvals(oid, asker)
            member, agent, who, data = _member(kind, ident, approvals, asker)
            wait.started(member.llm)  # what Stop ends from now on
            from .. import respond

            files, refs = (S.orgs.read_files(oid), _known_refs(oid, {})) if oid else ({}, {i: "record" for i in S.intel.items})
            check = lambda xs: respond.check_basis({"situation_basis": xs}, files, refs)["situation_basis"]
            c.ask(member, agent, who, message, data=data, check=check, approvals=approvals.items,
                  turn=turn, since=since)
        except Exception as e:  # noqa: BLE001 - shown in the conversation, in words (its error to the log)
            from ..analysis import log_failure

            log_failure(f"conversation {key}", e)
            c.failed(turn, e, since=since)
        finally:
            wait.finished()
            if not wait.stop_pending and turn.get("stop_pending") and wait.llm is not None and wait.llm.task_id:
                wait.stop()  # A terminal acknowledgement won the race with the reader's saved error.
            if S.running.get(f"chat:{run_key}") is wait and not wait.stop_pending:
                S.running.pop(f"chat:{run_key}", None)
                S.chat_running.discard(run_key)

    spawn(run)  # as the person who asked
    return {"started": True, "conversation": info}


@router.post("/api/chat/stop")
async def chat_stop(payload: dict, request: Request):
    """Ask the backend to cancel the task and save the answer so far.

    If cancellation fails, the person can press Stop again to retry it.
    """
    from ..agent_runner import stop_answer

    key = str(payload.get("key") or "")
    access.check_key(S, request, key)
    c, _, _, info = _chat(key, request, str(payload.get("conversation") or ""), writable=True, reconcile=False)
    run_key = _run_key(key, info)
    llm = S.running.get(f"chat:{run_key}")
    pending = c.pending_stop()
    if pending is not None and not (isinstance(llm, TurnWait) and not llm.reader_done.is_set()
                                   and _controller_task(llm) == pending.get("task_id")):
        _, _, _, oid = _scope(key, request)
        answer = await asyncio.to_thread(_reconcile_stop, c, key, info, oid, cancel=True)
        if answer is not None:
            return stop_answer(answer, "the answer")
        return {"stopped": False, "pending": True, "failed": True,
                "task_id": pending.get("task_id"), "reason": pending.get("error")
                or "Stop has not been confirmed for this task."}
    if llm is None:
        if pending is not None:
            return {"stopped": False, "pending": True, "failed": True,
                    "task_id": pending.get("task_id"), "reason": pending.get("error")
                    or "Stop has not been confirmed for this task."}
        return {"stopped": False, "reason": "no answer is being written"}
    answer = await asyncio.to_thread(llm.stop)
    terminal = isinstance(answer, CancelAnswer) and answer.state in {"canceled", "completed", "failed", "rejected"}
    if ((terminal or isinstance(answer, dict) and answer.get("stopped") is True)
            and isinstance(llm, TurnWait) and llm.reader_done.is_set()
            and S.running.get(f"chat:{run_key}") is llm):
        S.running.pop(f"chat:{run_key}", None)
        S.chat_running.discard(run_key)
    if isinstance(llm, TurnWait) and isinstance(answer, dict):
        return answer  # the app's publication wait ended before any Task started
    return stop_answer(answer, "the answer")
