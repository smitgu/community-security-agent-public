"""Named Member tasks and the state shown while their answers are being written.

The transport cases use the bundled reference peer and real SDK over loopback.
Their small State factory supplies a real AgentClient; the production State's
identity and readiness factory has separate Gateway contract coverage.
"""
from __future__ import annotations

import copy
from contextlib import ExitStack
from types import SimpleNamespace
from urllib.parse import quote

import httpx
import pytest

from test_need_visibility import _trial_browsers


def _client(peer, organization):
    from agent_backend_switch.tasks import TaskClient
    from risk_triage import llm

    assert hasattr(llm, "AgentClient"), "Member tasks require the named TaskClient adapter"
    task_client = TaskClient(peer.base_url, lambda: peer.token("member"), timeout=15,
                             agents={"orrery.profile", "orrery.chat", "orrery.chat-provider"})
    return task_client, llm.AgentClient(task_client, person="user:member", organization=organization)


def _submitted_data(peer, agent, task_id):
    """Read the peer's actual stored user message through its public tenant route."""
    path = f"/a2a/v1/{quote(agent, safe='')}/tasks/{quote(task_id, safe='')}"
    with httpx.Client(trust_env=False, timeout=15) as http:
        response = http.get(peer.base_url + path,
                            headers={"Authorization": "Bearer " + peer.token("member"), "A2A-Version": "1.0"})
    assert response.status_code == 200, response.text
    values = [part["data"] for message in response.json().get("history", [])
              for part in message.get("parts", []) if "data" in part]
    assert values, "The named Task must retain its submitted JSON data"
    return values[0]


def test_a_member_task_sends_its_named_agent_and_its_own_fresh_record_data(A):
    from agent_backend_switch.conformance.fake_platform import FakePlatform, Script
    from orrery.agent_runner import Member
    from orrery.provision import COLLECTION, GRAPH, member_collection

    supplied = {"organization": {"name": "Task member", "file_count": 0},
                "collections": ["another collection"], "graph": "another graph"}
    original = copy.deepcopy(supplied)
    with FakePlatform({"orrery.profile": Script(answer_json={"summary": "Ready."})}) as peer:
        transport, client = _client(peer, "task-member")
        try:
            state = SimpleNamespace(llm_for=lambda actor, oid=None: client)
            member = Member(state, object(), "organization:task-member", SimpleNamespace(), oid="task-member")
            result = member.run("orrery.profile", "Describe this organization.", data=supplied, purpose="profile")
            assert result["final"] == {"summary": "Ready."}
            assert supplied == original
            assert [call["tenant"] for call in peer.calls] == ["orrery.profile"]
            sent = _submitted_data(peer, "orrery.profile", result["task_id"])
            assert sent["collections"] == [COLLECTION, member_collection("organization:task-member")]
            assert sent["graph"] == GRAPH and sent["organization"] == original["organization"]
            supplied["organization"]["name"] = "Changed after the answer"
            assert _submitted_data(peer, "orrery.profile", result["task_id"])["organization"]["name"] == "Task member"
        finally:
            transport.close()


@pytest.mark.parametrize("kind,agent", [("org", "orrery.chat"), ("verifier", "orrery.chat-provider")])
def test_chat_keeps_the_named_variant_with_an_empty_workspace(A, monkeypatch, tmp_path, kind, agent):
    from agent_backend_switch.conformance.fake_platform import FakePlatform, Script
    from conftest import make_org
    from orrery import access, member_agent
    from orrery.chat import Chat
    from orrery.identity import CURRENT
    from orrery.store import JsonFile

    state = A.S
    oid = make_org(A, "Empty named chat " + kind)
    state.orgs.doc(oid, "profile").write({"summary": "The current saved profile."})
    principal = "organization:" + oid
    monkeypatch.setattr(state, "publishing", False)
    scripts = {name: Script(answer_json={"answer": name, "citations": [], "missing": [], "suggested": []})
               for name in ("orrery.chat", "orrery.chat-provider")}
    with ExitStack() as cleanup, FakePlatform(scripts) as peer:
        if state.trial:
            browser, = _trial_browsers(A, oid, None, tmp_path, monkeypatch, cleanup)
            session = state.sessions.get(browser.cookies.get(state.cookies.name(access.COOKIE)))
            assert session is not None and session["org"] == oid
            actor = state.sys.person(session)
            current = CURRENT.set(actor)
            cleanup.callback(CURRENT.reset, current)
            asker = access.person(session)
        else:
            asker = None
        transport, client = _client(peer, oid)
        monkeypatch.setattr(state, "llm_for", lambda actor, oid=None: client)
        try:
            member, selected, who, data = member_agent._member(kind, oid if kind == "org" else "org-" + oid, asker=asker)
            if state.trial:
                assert member.actor.principal == actor.principal
            assert member.context.ws.files == {} and selected == agent
            assert data["organization"]["name"] == "Empty named chat " + kind
            assert data["organization"]["file_count"] == 0
            assert "The current saved profile." in data["organization"]["profile"]
            original = copy.deepcopy(data)
            chat = Chat(JsonFile(tmp_path / "conversation.json", {"turns": []}), lambda event: None, principal)
            first = chat.ask(member, selected, who, "What is recorded?", data=data)
            second = chat.ask(member, selected, who, "And what is missing?", data=data)
            assert first["status"] == second["status"] == "done"
            assert first["answer"] == second["answer"] == agent and data == original
            assert [call["tenant"] for call in peer.calls] == [agent, agent]
            assert peer.calls[0]["task_id"] != peer.calls[1]["task_id"]
            assert peer.calls[0]["context_id"] == peer.calls[1]["context_id"] == first["context_id"]
            sent = _submitted_data(peer, agent, second["task_id"])
            assert sent["conversation"] == [{"question": "What is recorded?", "answer": agent}]
            assert sent["date"] and sent["organization"] == original["organization"]
            assert "You can act for the team" not in str(sent)
        finally:
            transport.close()


def test_a_waiting_chat_keeps_its_decision_link_and_marks_that_wait_over(tmp_path):
    from orrery.chat import Chat
    from orrery.store import JsonFile

    seen = []
    chat = Chat(JsonFile(tmp_path / "waiting.json", {"turns": []}), seen.append, "org:task-member")
    turn = chat.begin("Please review it.")
    decision = "http://127.0.0.1:19001/decisions/one"
    chat._step(turn, "wait", {"thought": "Waiting for your decision in the agent backend: Review it. Decide there; "
                                       "Orrery carries on once you have.",
                              "url": decision, "summary": "Review it."})
    saved = chat.history()[0]
    assert saved["status"] == "running"
    assert saved["steps"][-1]["url"] == decision and saved["steps"][-1]["summary"] == "Review it."
    chat._step(turn, "wait-over", {})
    saved = chat.history()[0]
    assert len(saved["steps"]) == 1 and saved["steps"][0]["over"] is True
    assert seen[-1]["type"] == "chat" and seen[-1]["turn"]["steps"][0]["over"] is True


def test_stop_names_the_pending_task_without_reporting_it_stopped():
    from orrery.agent_runner import stop_answer

    answer = stop_answer(None, "the answer")
    assert answer["stopped"] is False and answer["pending"] is True
    assert answer["reason"] == "Stop was requested; waiting for the task to be identified."


@pytest.mark.parametrize("state,stopped", [("canceled", True), ("completed", False)])
def test_stop_reports_the_typed_task_state(state, stopped):
    from agent_backend_switch.outcomes import CancelAnswer
    from orrery.agent_runner import stop_answer

    answer = stop_answer(CancelAnswer("one", state, "The cancellation result."), "the answer")
    assert answer["stopped"] is stopped
    assert not answer.get("failed")
