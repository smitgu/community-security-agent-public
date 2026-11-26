"""The agent can do what the screen can: the same handlers, and a member's approval for what reaches others (in its
review on the Share screen, on the exact target it is about) or runs in the organization's systems (under the answer)."""
from __future__ import annotations

import asyncio
import sys
import threading
from pathlib import Path

import pytest
from fastapi import HTTPException

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app" / "server"))

from orrery import agent_actions  # noqa: E402


class _S:
    def __init__(self):
        self.loop = asyncio.new_event_loop()
        threading.Thread(target=self.loop.run_forever, daemon=True).start()


def test_a_handlers_errors_reach_the_agent_as_results_and_async_handlers_run_on_the_server_loop():
    S = _S()

    def refuse(_oid):
        raise HTTPException(400, "analyze the organization first")

    async def ok(oid):
        return {"started": True, "oid": oid}

    assert agent_actions._call(S, refuse, "o") == {"error": "analyze the organization first"}
    assert agent_actions._call(S, ok, "o") == {"started": True, "oid": "o"}


def test_what_reaches_others_is_prepared_not_done():
    ap = agent_actions.Approvals()
    r = ap.prepare("publish_share", {"share": "s1"}, "Publish “x” as TLP:GREEN")
    assert r["prepared"] and "Share screen" in r["note"] and "not say it is done" in r["note"]
    assert ap.items[0]["status"] == "pending" and ap.items[0]["args"] == {"share": "s1"}
    step = ap.prepare("execute_control", {"incident": "i1", "control": "c1"}, "Execute “c1”")
    assert "under your answer" in step["note"] and "Share" not in step["note"]
    # every action that reaches others is one the Share screen reviews
    assert set(agent_actions.REVIEWED) == {"publish_share", "disclose_need", "claim_need", "publish_result"}


class _Chat:
    key = "org:o"

    def __init__(self, turns):
        self.turns, self.events = turns, []

    def history(self):
        return self.turns

    def _save(self, turns):
        self.turns = turns

    def emit(self, e):
        self.events.append(e)


BOB = {"sub": "sub-bob", "name": "Bob"}


def test_an_approval_runs_the_prepared_action_once_as_the_person_who_approved(monkeypatch):
    ran = []
    monkeypatch.setattr(agent_actions, "execute", lambda S, kind, ident, a, by, confirm, groups:
                        ran.append((a["action"], by, confirm)) or {"report": "R1"})
    chat = _Chat([{"id": "t1", "approvals": [{"id": "a1", "action": "publish_share", "args": {"share": "s1"},
                                              "summary": "x", "status": "pending"}]}])
    seen = {"target": "s1", "digest": "d1"}  # the Share review: this draft, as its preview showed it
    a = agent_actions.decide(None, chat, "org", "o", "t1", "a1", True, BOB, seen)
    assert a["status"] == "done" and a["result"] == {"report": "R1"} and ran == [("publish_share", BOB, seen)]
    assert a["decided_by"] == BOB
    assert chat.events and chat.events[0]["turn"]["id"] == "t1"
    with pytest.raises(HTTPException):  # a second approval does not run it again
        agent_actions.decide(None, chat, "org", "o", "t1", "a1", True, BOB, seen)


@pytest.mark.parametrize("action, args, review", [
    ("publish_share", {"share": "s1", "digest": "prepared"}, {"digest": "d1"}),
    ("disclose_need", {"chokepoint": "CP:across", "tlp": "GREEN"}, {"tlp": "AMBER", "digest": "need-1"}),
    ("claim_need", {"need": "n-1"}, {}),
    ("publish_result", {"need": "n-1", "draft": {}}, {"finding": {"summary": "s"}}),
])
def test_what_reaches_others_runs_only_from_its_share_review_of_the_same_target(monkeypatch, action, args, review):
    ran = []
    monkeypatch.setattr(agent_actions, "execute", lambda S, kind, ident, a, by, confirm, groups: ran.append(confirm) or {})
    chat = _Chat([{"id": "t1", "approvals": [{"id": "a1", "action": action, "args": args, "summary": "x",
                                              "status": "pending"}]}])
    target = args[agent_actions.REVIEWED[action][0]]
    refused = [None, {}, {"target": "something-else", **review}]  # no review, or a review of another draft or need
    if review:
        refused.append({"target": target})  # a review that sent back nothing it showed
    refused += [{"target": target, **{k: v for k, v in review.items() if k != left}} for left in review if len(review) > 1]
    for confirm in refused:
        with pytest.raises(HTTPException) as e:
            agent_actions.decide(None, chat, "org", "o", "t1", "a1", True, BOB, confirm)
        assert e.value.status_code == 409 and "Share screen" in e.value.detail
    assert not ran and chat.turns[0]["approvals"][0]["status"] == "pending"  # it still waits, nothing ran
    a = agent_actions.decide(None, chat, "org", "o", "t1", "a1", True, BOB, {"target": target, **review})
    assert a["status"] == "done" and ran == [{"target": target, **review}]


def test_a_request_to_publish_is_declined_without_a_review(monkeypatch):
    monkeypatch.setattr(agent_actions, "execute", lambda *a: pytest.fail("must not run"))
    chat = _Chat([{"id": "t1", "approvals": [{"id": "a1", "action": "publish_share", "args": {"share": "s1"},
                                              "summary": "x", "status": "pending"}]}])
    assert agent_actions.decide(None, chat, "org", "o", "t1", "a1", False, BOB)["status"] == "declined"


class _Handlers:
    """The screen's handlers, as the approvals call them: what each was given."""

    def __init__(self):
        self.calls = []

    def publish_share(self, oid, sid, payload, by):
        self.calls.append(("publish_share", oid, sid, payload))
        return {"report": "R1"}

    def disclose(self, oid, payload, by):
        self.calls.append(("disclose", oid, payload))
        return {"need": {"id": "n-1"}}

    def submit_finding(self, payload, by):
        self.calls.append(("submit_finding", payload))
        return {"finding": {"id": "FND:1"}}


def test_the_review_decides_what_is_shared_and_the_request_what_it_is_about(monkeypatch):
    h = _Handlers()
    monkeypatch.setattr(agent_actions, "_app", lambda: h)
    # a share: the preview the approver saw is what is published (not the one the agent prepared)
    a = {"action": "publish_share", "args": {"share": "s1", "digest": "prepared"}}
    agent_actions.execute(None, "org", "o", a, BOB, {"target": "s1", "digest": "seen"})
    assert h.calls[-1] == ("publish_share", "o", "s1", {"digest": "seen", "contribution": None})
    # and what the approver recorded it as there (the kind of contribution, and the obligation a required one names)
    kind = {"type": "required", "basis": "the supervisor's reporting order"}
    agent_actions.execute(None, "org", "o", a, BOB, {"target": "s1", "digest": "seen", "contribution": kind})
    assert h.calls[-1] == ("publish_share", "o", "s1", {"digest": "seen", "contribution": kind})
    # a need: the chokepoint is the request's; its TLP, band and anonymity are what the approver chose
    a = {"action": "disclose_need", "args": {"chokepoint": "CP:across", "tlp": "GREEN"}}
    agent_actions.execute(None, "org", "o", a, BOB, {"target": "CP:across", "tlp": "AMBER", "digest": "need-1",
                                                     "include_band": False, "anonymous": False})
    assert h.calls[-1] == ("disclose", "o", {"chokepoint_id": "CP:across", "tlp": "AMBER", "digest": "need-1",
                                             "include_band": False, "anonymous": False})
    # a result: the need and the provider are the request's, the text as reviewed, what it discloses the agent's draft
    draft = {"title": "Across route bound", "tlp": "GREEN", "share": [{"what": "limit", "answers": "q"}],
             "keep_private": [{"what": "config", "why": "internal"}], "summary": "the agent's words"}
    a = {"action": "publish_result", "args": {"need": "n-1", "draft": draft, "commitments": [{"path": "a", "sha256": "b"}]}}
    reviewed = {"need_id": "n-other", "verifier_id": "org-other", "result": "issue-found", "summary": "edited",
                "scope": "v3", "evidence": ["https://x.example/r", 7], "addresses": [], "methods": ["fork test"],
                "tlp": "AMBER", "bound": {"value": "≤ $250k", "method": "m", "inputs": "i"},
                "disclosure": {"share": [{"what": "something else"}]}}
    agent_actions.execute(None, "verifier", "org-o", a, BOB, {"target": "n-1", "finding": reviewed})
    _, payload = h.calls[-1]
    assert payload["need_id"] == "n-1" and payload["verifier_id"] == "org-o" and payload["title"] == "Across route bound"
    assert payload["summary"] == "edited" and payload["result"] == "issue-found" and payload["tlp"] == "AMBER"
    assert payload["evidence"] == ["https://x.example/r"] and payload["methods"] == ["fork test"]
    assert payload["bound"]["value"] == "≤ $250k"
    assert payload["disclosure"] == {"share": draft["share"], "keep_private": draft["keep_private"],
                                     "commitments": [{"path": "a", "sha256": "b"}]}


def test_a_declined_action_is_not_run(monkeypatch):
    monkeypatch.setattr(agent_actions, "execute", lambda *a: pytest.fail("must not run"))
    chat = _Chat([{"id": "t1", "approvals": [{"id": "a1", "action": "execute_control", "args": {}, "summary": "x",
                                              "status": "pending"}]}])
    a = agent_actions.decide(None, chat, "org", "o", "t1", "a1", False, BOB)
    assert a["status"] == "declined" and a["decided_by"] == BOB


def test_a_decision_is_never_recorded_without_a_signed_in_person(monkeypatch):
    monkeypatch.setattr(agent_actions, "execute", lambda *a: pytest.fail("must not run"))
    chat = _Chat([{"id": "t1", "approvals": [{"id": "a1", "action": "publish_share", "args": {}, "summary": "x",
                                              "status": "pending"}]}])
    for nobody in (None, "the team", {"name": "you"}):  # a name alone (what a screen could send) is no one
        with pytest.raises(TypeError):
            agent_actions.decide(None, chat, "org", "o", "t1", "a1", True, nobody)
    assert chat.turns[0]["approvals"][0]["status"] == "pending"


def test_what_the_agent_does_at_once_needs_the_person_who_asked():
    from types import SimpleNamespace

    called = []
    c = SimpleNamespace(S=None, oid="o", asker=None)
    assert "no signed-in person" in agent_actions._for_asker(c, lambda *a, **k: called.append(k), "o")["error"]
    c.asker = BOB
    agent_actions._for_asker(c, lambda *a, **k: called.append(k) or {"ok": True}, "o")
    assert called == [{"by": {**BOB, "via": "agent"}}]


def test_the_agent_reads_who_approved_by_name_not_by_subject():
    rec = {"executions": [{"approved_by": {"sub": "uuid-1", "name": "Bob"},
                           "signoff": {"confirmed_by": {"sub": "uuid-1", "name": "Bob", "via": "agent"}, "people": 2}}]}
    assert agent_actions._named(rec) == {"executions": [{"approved_by": "Bob", "signoff": {
        "confirmed_by": "Bob (through the agent)", "people": 2}}]}
