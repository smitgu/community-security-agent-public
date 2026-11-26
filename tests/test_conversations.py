"""A person's conversations survive New, reload and interruption without exposing them to another member."""
from __future__ import annotations

from contextlib import ExitStack, closing
import importlib.util
import sys
from pathlib import Path

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "app" / "core"), str(ROOT / "app" / "server")]


def conversations(tmp_path, subject="alice", kind="org"):
    from orrery.conversations import Conversations
    from orrery.store import JsonFile

    return Conversations(JsonFile(tmp_path / "conversations.json", {}), subject, kind)


@pytest.fixture
def conversation_browser(A, monkeypatch):
    from conftest import session_user
    from test_backend_start import grant_free_browser

    with ExitStack() as cleanup:
        state = A.S
        if state.trial:
            from orrery.backend import TrialServices, open_ports, require_choice

            choice = require_choice(A.STATE_DIR)
            backend = TrialServices(open_ports(state, choice, root=ROOT, data_dir=A.STATE_DIR,
                                              mcp_url="http://127.0.0.1:8787/mcp/"))
            cleanup.callback(backend.close)
            for owner in (state, state.orgs, state.provisioner):
                monkeypatch.setattr(owner, "sys", backend)
            actor = type(state).actor.__get__(state)
            monkeypatch.setattr(state, "actor", actor)
            monkeypatch.setattr(state.orgs, "actor", actor)

        def open_for(oid, subject):
            browser = cleanup.enter_context(closing(TestClient(
                A.app, base_url="http://127.0.0.1", client=("127.0.0.1", 50000))))
            who = session_user(A, subject, oid)
            return cleanup.enter_context(grant_free_browser(A, browser, oid, monkeypatch, who))

        yield open_for


def other_conversation_scope(A, conversation_browser, own, oid, subject):
    """Use another view of the workspace in the trial, or another signed-in member of it."""
    if A.S.trial:
        return own, f"verifier:org-{oid}"
    return conversation_browser(oid, subject), f"org:{oid}"


def test_new_keeps_the_previous_conversation_and_all_the_turns(tmp_path):
    c = conversations(tmp_path)
    first = c.current()
    turns = [{"id": str(i), "question": f"question {i}", "status": "done", "answer": f"answer {i}"} for i in range(65)]
    c.file(first["id"]).write({"turns": turns})
    second = c.create()
    assert first["id"] != second["id"]
    assert c.file(first["id"]).read()["turns"] == turns
    assert c.file(second["id"]).read()["turns"] == []
    assert c.current()["id"] == second["id"]
    assert conversations(tmp_path).get(first["id"])["title"] == "question 0"


def test_only_the_person_and_side_that_created_it_can_read_change_or_restore_it(tmp_path):
    alice = conversations(tmp_path)
    first = alice.create()
    for other in (conversations(tmp_path, "bob"), conversations(tmp_path, "alice", "verifier")):
        assert other.list() == []
        for action in (lambda: other.get(first["id"]), lambda: other.rename(first["id"], "stolen"),
                       lambda: other.delete(first["id"]), lambda: other.restore(first["id"], "wrong-receipt")):
            with pytest.raises(HTTPException) as err:
                action()
            assert err.value.status_code == 404
    alice.rename(first["id"], "Follow-up on the bridge")
    assert conversations(tmp_path).get(first["id"])["title"] == "Follow-up on the bridge"


def test_delete_receipt_allows_transport_retry_without_extending_retention(tmp_path, monkeypatch):
    import orrery.conversations as module

    clock = [100.0]
    monkeypatch.setattr(module.time, "time", lambda: clock[0])
    c = conversations(tmp_path)
    first = c.create("Keep this")
    c.file(first["id"]).write({"turns": [{"question": "private text", "status": "done"}]})
    deleted = c.delete(first["id"])
    assert deleted["undo_until"] == 160.0 and deleted["server_now"] == 100.0 and c.list() == []
    clock[0] = 120.0
    again = c.delete(first["id"])
    assert again["undo_until"] == 160.0 and again["server_now"] == 120.0
    assert c.deleted()[0]["id"] == first["id"]
    assert c.restore(first["id"], deleted["undo_token"])["id"] == first["id"]
    # A successful restore whose HTTP response was lost can be retried safely.
    assert c.restore(first["id"], deleted["undo_token"])["id"] == first["id"]
    assert c.file(first["id"]).read()["turns"][0]["question"] == "private text"
    c.delete(first["id"])
    with pytest.raises(HTTPException) as stale:
        c.restore(first["id"], deleted["undo_token"])
    assert stale.value.status_code == 409
    clock[0] = 181.0
    assert c.list() == []
    with pytest.raises(HTTPException) as err:
        c.restore(first["id"], deleted["undo_token"])
    assert err.value.status_code == 404
    assert "private text" not in (tmp_path / "conversations.json").read_text(encoding="utf-8")


def test_earlier_fifteen_second_receipts_keep_their_original_deadline(tmp_path, monkeypatch):
    import orrery.conversations as module

    clock = [100.0]
    monkeypatch.setattr(module.time, "time", lambda: clock[0])
    c = conversations(tmp_path)
    first = c.create()
    c.document.update(lambda d: c._items(d)[0].update(deleted={"at": 100.0, "undo_until": 115.0, "undo_token": "legacy-receipt"}))
    assert c.delete(first["id"])["undo_until"] == 115.0
    clock[0] = 115.0
    assert c.deleted() == []
    with pytest.raises(HTTPException):
        c.restore(first["id"], "legacy-receipt")


def test_receipt_step_preserves_text_and_deadlines_and_is_idempotent(tmp_path):
    import json

    path = tmp_path / "orgs" / "a" / "conversations.json"
    path.parent.mkdir(parents=True)
    old = {"id": "old", "title": "Earlier", "turns": [{"question": "Keep this"}],
           "deleted": {"at": 100.0, "undo_until": 115.0}}
    path.write_text(json.dumps({"people": {"person:a": {"org": [old]}}}), encoding="utf-8")
    spec = importlib.util.spec_from_file_location("undo_receipts_step", ROOT / "app/server/orrery/steps/orgs/0007_conversation_undo_receipts.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.upgrade(tmp_path)
    after = path.read_text(encoding="utf-8")
    module.upgrade(tmp_path)
    assert path.read_text(encoding="utf-8") == after
    migrated = json.loads(after)["people"]["person:a"]["org"][0]
    assert migrated["deleted"].pop("undo_token")
    assert migrated == old


def test_new_and_rename_while_an_answer_is_written_keep_both_and_the_name(tmp_path):
    c = conversations(tmp_path)
    first = c.create()
    file = c.file(first["id"])
    file.write({"turns": [{"id": "t", "question": "Bridge?", "status": "running"}]})
    c.rename(first["id"], "My bridge review")
    second = c.create()
    file.write({"turns": [{"id": "t", "question": "Bridge?", "status": "done", "answer": "Recorded"}]})
    assert c.get(first["id"])["title"] == "My bridge review"
    assert c.current()["id"] == second["id"]
    assert c.file(first["id"]).read()["turns"][0]["answer"] == "Recorded"


def test_approving_an_earlier_turn_does_not_lose_a_new_answer_written_meanwhile(tmp_path):
    c = conversations(tmp_path)
    first = c.create()
    file = c.file(first["id"])
    original = {"id": "t1", "question": "Review?", "status": "done", "approvals": [{"id": "a1", "status": "pending"}]}
    file.write({"turns": [original]})
    deciding = file.read()["turns"]
    file.write({"turns": [original, {"id": "t2", "question": "Next?", "status": "done", "answer": "Saved later"}]})
    deciding[0]["approvals"][0]["status"] = "done"
    file.write({"turns": deciding})
    stored = file.read()["turns"]
    assert len(stored) == 2 and stored[1]["answer"] == "Saved later"
    assert stored[0]["approvals"][0]["status"] == "done"


def test_the_data_step_keeps_organization_conversations_as_read_only_archives(tmp_path):
    import json

    org = tmp_path / "orgs" / "a"
    org.mkdir(parents=True)
    old = {"turns": [{"id": "before", "question": "Old", "answer": "Shared", "approvals": [{"id": "p"}]}]}
    for name in ("chat", "provider-chat"):
        (org / f"{name}.json").write_text(json.dumps(old), encoding="utf-8")
    step = ROOT / "app/server/orrery/steps/orgs/0006_personal_conversations.py"
    spec = importlib.util.spec_from_file_location("personal_conversations_step", step)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.upgrade(tmp_path)
    module.upgrade(tmp_path)
    for name in ("chat", "provider-chat"):
        archive = json.loads((org / f"{name}.json").read_text(encoding="utf-8"))
        assert archive["turns"] == old["turns"] and archive["read_only"] is True
        assert archive["title"] == "Organization conversation (before 0.3.1)"


def test_live_conversation_events_go_only_to_the_person_who_asked():
    from orrery import access

    event = {"type": "chat", "key": "org:a", "person": "alice", "conversation": "c1", "turn": {"answer": "private"}}
    assert access.visible(dict(event), {"org": "a", "sub": "alice"})
    assert not access.visible(dict(event), {"org": "a", "sub": "bob"})
    assert not access.visible(dict(event), {"org": "b", "sub": "alice"})


def test_api_conversations_are_private_and_legacy_is_read_only(A, request, conversation_browser):
    from conftest import make_org

    oid = make_org(A, f"conversations {request.node.name}")
    alice = conversation_browser(oid, "conversation-alice")
    other, other_key = other_conversation_scope(A, conversation_browser, alice, oid, "conversation-bob")
    key = f"org:{oid}"
    old = {"turns": [{"id": "old", "question": "An old team question", "status": "done", "answer": "Before"}]}
    A.S.orgs.doc(oid, "chat").write(old)
    first = alice.post("/api/chat/conversations", json={"key": key}).json()
    cid = first["conversation"]["id"]
    assert other.get("/api/chat", params={"key": other_key, "conversation": cid}).status_code == 404
    A.S.chat_running.add(f"{key}:{cid}")
    try:
        assert other.delete("/api/chat", params={"key": other_key, "conversation": cid}).status_code == 404
    finally:
        A.S.chat_running.discard(f"{key}:{cid}")
    assert alice.patch(f"/api/chat/conversations/{cid}", json={"key": key, "title": "Saved name"}).status_code == 200
    assert alice.get("/api/chat", params={"key": key, "conversation": cid}).json()["conversation"]["title"] == "Saved name"
    assert alice.post("/api/chat/conversations", json={"key": key}).status_code == 200
    listed = alice.get("/api/chat/conversations", params={"key": key}).json()["conversations"]
    assert len(listed) == 3 and any(x["id"] == cid for x in listed)
    archive = next(x for x in listed if x.get("read_only"))
    assert other.get("/api/chat", params={"key": key, "conversation": archive["id"]}).json()["turns"] == old["turns"]
    assert alice.post("/api/chat", json={"key": key, "conversation": archive["id"], "message": "change"}).status_code == 409
    assert alice.delete("/api/chat", params={"key": key, "conversation": archive["id"]}).status_code == 409
    removed = alice.delete("/api/chat", params={"key": key, "conversation": cid}).json()["deleted"]
    assert removed["server_now"] < removed["undo_until"]
    again = alice.delete("/api/chat", params={"key": key, "conversation": cid}).json()["deleted"]
    assert again["undo_token"] == removed["undo_token"] and again["undo_until"] == removed["undo_until"]
    receipts = alice.get("/api/chat/conversations", params={"key": key}).json()["deleted"]
    assert receipts[0]["id"] == cid and "turns" not in receipts[0]
    assert other.get("/api/chat/conversations", params={"key": other_key}).json()["deleted"] == []
    assert other.post(f"/api/chat/conversations/{cid}/restore",
                      json={"key": other_key, "undo_token": removed["undo_token"]}).status_code == 404
    restore = {"key": key, "undo_token": removed["undo_token"]}
    assert alice.post(f"/api/chat/conversations/{cid}/restore", json=restore).status_code == 200
    assert alice.post(f"/api/chat/conversations/{cid}/restore", json=restore).status_code == 200
    assert alice.get("/api/chat/conversations", params={"key": key}).json()["deleted"] == []


def test_api_restore_requires_the_exact_receipt_and_never_reverses_a_later_delete(A, request, conversation_browser):
    from conftest import make_org

    oid = make_org(A, f"receipts {request.node.name}")
    alice = conversation_browser(oid, "receipt-alice")
    other, other_key = other_conversation_scope(A, conversation_browser, alice, oid, "receipt-bob")
    key = f"org:{oid}"
    cid = alice.post("/api/chat/conversations", json={"key": key}).json()["conversation"]["id"]
    path = f"/api/chat/conversations/{cid}/restore"
    first = alice.delete("/api/chat", params={"key": key, "conversation": cid}).json()["deleted"]
    for token in (None, "", []):
        assert alice.post(path, json={"key": key, "undo_token": token}).status_code == 400
    assert alice.post(path, json={"key": key, "undo_token": "wrong"}).status_code == 409
    receipt = {"key": key, "undo_token": first["undo_token"]}
    assert other.post(path, json={**receipt, "key": other_key}).status_code == 404
    assert alice.post(path, json=receipt).status_code == 200
    # The first response could be lost and its retry delayed until another tab has deleted it again.
    second = alice.delete("/api/chat", params={"key": key, "conversation": cid}).json()["deleted"]
    assert second["undo_token"] != first["undo_token"]
    assert alice.post(path, json=receipt).status_code == 409
    assert alice.post(path, json={"key": key}).status_code == 400
    assert alice.post(path, json={"key": key, "undo_token": second["undo_token"]}).status_code == 200
    third = alice.delete("/api/chat", params={"key": key, "conversation": cid}).json()["deleted"]
    def expire(d):
        for person in d["people"].values():
            for rows in person.values():
                for c in rows:
                    if c["id"] == cid:
                        c["deleted"]["undo_until"] = 0
    A.S.orgs.doc(oid, "conversations", {}).update(expire)
    assert alice.post(path, json={"key": key, "undo_token": third["undo_token"]}).status_code == 404


def test_a_stub_answer_is_durable_in_the_selected_personal_conversation(A, request, monkeypatch, conversation_browser):
    from types import SimpleNamespace
    from conftest import eventually, make_org
    from orrery.routes import chat

    oid = make_org(A, f"answer {request.node.name}")
    c = conversation_browser(oid, "answer-alice")
    member = SimpleNamespace(model="stub:test", llm=SimpleNamespace(stop_pending=False, task_id=None), run=lambda *a, **kw: {
        "final": {"answer": "Check the retained receipt."}, "calls": {}})
    monkeypatch.setattr(chat, "_member", lambda *a: (member, [], "Alice", ""))
    key = f"org:{oid}"
    first = c.post("/api/chat/conversations", json={"key": key}).json()["conversation"]["id"]
    r = c.post("/api/chat", json={"key": key, "conversation": first, "message": "What next?"})
    assert r.status_code == 200, r.text
    assert eventually(lambda: f"{key}:{first}" not in A.S.chat_running)
    c.post("/api/chat/conversations", json={"key": key})
    loaded = c.get("/api/chat", params={"key": key, "conversation": first}).json()
    assert loaded["turns"][0]["answer"] == "Check the retained receipt."
    assert loaded["turns"][0]["llm"] == "stub:test" and loaded["running"] is False


def test_a_failed_model_call_keeps_its_message_in_the_conversation(
        A, request, monkeypatch, caplog, conversation_browser):
    """Chat and analysis show the model error message. The log also identifies its exception class."""
    import logging
    from types import SimpleNamespace

    from conftest import eventually, make_org
    from risk_triage.llm import LLMUnavailable

    from orrery import analysis
    from orrery.routes import chat

    words = "The model could not answer this message; what was done so far is kept. Try again, or choose another model."

    def run(*a, **kw):
        raise LLMUnavailable(words)

    oid = make_org(A, f"failed {request.node.name}")
    c = conversation_browser(oid, "failed-alice")
    monkeypatch.setattr(chat, "_member", lambda *a: (SimpleNamespace(model="stub:test", llm=SimpleNamespace(stop_pending=False, task_id=None), run=run), [],
                                                     "Alice", ""))
    key = f"org:{oid}"
    first = c.post("/api/chat/conversations", json={"key": key}).json()["conversation"]["id"]
    assert c.post("/api/chat", json={"key": key, "conversation": first, "message": "What next?"}).status_code == 200
    assert eventually(lambda: f"{key}:{first}" not in A.S.chat_running)
    turn = c.get("/api/chat", params={"key": key, "conversation": first}).json()["turns"][0]
    assert (turn["status"], turn["error"]) == ("error", words)
    assert analysis.failure_text(LLMUnavailable(words)) == words
    assert analysis.failure_text(KeyError("org")) == "KeyError: 'org'"
    with caplog.at_level(logging.WARNING, logger="orrery"):
        analysis.log_failure(f"analysis of {oid}", LLMUnavailable(words))
    assert f"analysis of {oid}: LLMUnavailable: The model could not answer" in caplog.text


def _named_chat_member(peer, oid, person="member", *, task_client=None):
    """The actual app Agent stack, using the scripted peer's public transport."""
    from types import SimpleNamespace

    from agent_backend_switch.tasks import TaskClient
    from orrery.agent_runner import Member
    from risk_triage.llm import AgentClient

    transport = task_client if task_client is not None else TaskClient(
        peer.base_url, lambda: peer.token(person), timeout=15, agents={"orrery.chat"})
    llm = AgentClient(transport, person="user:" + person, organization=oid)
    state = SimpleNamespace(llm_for=lambda actor, oid=None: llm)
    member = Member(state, SimpleNamespace(key="kept-grant", org=oid), "organization:" + oid,
                    SimpleNamespace(ws=SimpleNamespace(files={})), oid=oid)
    return transport, member


def _chat_task(peer, task_id, person="member"):
    import httpx

    with httpx.Client(trust_env=False, timeout=15) as http:
        response = http.get(peer.base_url + "/a2a/v1/orrery.chat/tasks/" + task_id,
                            headers={"Authorization": "Bearer " + peer.token(person), "A2A-Version": "1.0"})
    assert response.status_code == 200, response.text
    return response.json()


def test_an_incomplete_task_keeps_its_conversation_and_a_saved_answer_can_continue(
        A, request, monkeypatch, conversation_browser):
    """Typed incomplete work is never an answer. A saved continuation descriptor
    still asks its own message in the original language and returned context.
    """
    from agent_backend_switch.conformance.fake_platform import FakePlatform, Script
    from conftest import eventually, make_org
    from orrery.conversations import Conversations
    from orrery.routes import chat

    person = "local-trial-user" if A.S.trial else "cut-alice"
    oid = make_org(A, "typed cut " + request.node.name)
    c = conversation_browser(oid, person)
    subject = c.get("/api/auth/session").json()["subject"]
    key = "org:" + oid
    first = c.post("/api/chat/conversations", json={"key": key}).json()["conversation"]["id"]
    turns = lambda: c.get("/api/chat", params={"key": key, "conversation": first}).json()["turns"]
    with FakePlatform({"orrery.chat": Script(outcome_code="output_invalid")}) as peer:
        transport, first_member = _named_chat_member(peer, oid, person)
        members = []

        def member_for_turn(*args):
            # State.llm_for borrows one scoped SDK client but creates a wrapper
            # per workflow. A previous typed failure must not reuse its stopped wrapper.
            member = first_member if not members else _named_chat_member(
                peer, oid, person, task_client=transport)[1]
            members.append(member)
            return member, "orrery.chat", "Alice", {}

        monkeypatch.setattr(chat, "_member", member_for_turn)
        try:
            assert c.post("/api/chat", json={"key": key, "conversation": first,
                                             "message": "次に何をすべき?"}).status_code == 200
            assert eventually(lambda: f"{key}:{first}" not in A.S.chat_running)
            unfinished = turns()[0]
            assert (unfinished["status"], unfinished["code"]) == ("not-completed", "output_invalid")
            assert not unfinished.get("answer") and not unfinished.get("cut")
            assert c.post("/api/chat", json={"key": key, "conversation": first,
                                             "continue": True}).status_code == 409

            peer.agents["orrery.chat"] = Script(answer_json={"answer": "まず鍵を替えます。\n- 次に"})
            assert c.post("/api/chat", json={"key": key, "conversation": first,
                                             "message": "次に何をすべき?"}).status_code == 200
            assert eventually(lambda: f"{key}:{first}" not in A.S.chat_running)
            complete = turns()[-1]
            assert (complete["status"], complete["answer"]) == ("done", "まず鍵を替えます。\n- 次に")
            assert complete["context_id"] == unfinished["context_id"]

            # This is an app-history input fixture, independent of Task output.
            # Both displayed answers below are actual complete answer_json values.
            cut = {"reason": "max_tokens", "notice": "This answer stopped at its length limit.",
                   "continue": {"message": "Continue"}}
            file = Conversations(A.S.orgs.doc(oid, "conversations", {}), subject, "org").file(first)
            saved = file.read()
            saved["turns"][-1]["cut"] = cut
            file.write(saved)
            peer.agents["orrery.chat"] = Script(answer_json={"answer": "署名者を確認します。"})
            going_on = c.post("/api/chat", json={"key": key, "conversation": first, "continue": True})
            assert going_on.status_code == 200, going_on.text
            assert eventually(lambda: f"{key}:{first}" not in A.S.chat_running)
            continued = turns()[-1]
            assert continued["status"] == "done" and continued["answer"] == "署名者を確認します。"
            message = _chat_task(peer, continued["task_id"], person)["history"][0]
            ask = next(part["text"] for part in message["parts"] if "text" in part)
            data = next(part["data"] for part in message["parts"] if "data" in part)
            assert "Alice asks: Continue\n" in ask and "in Japanese." in ask
            assert data["conversation"][-1]["answer"] == "まず鍵を替えます。\n- 次に"
            assert [(t["question"], t["answer"], t.get("cut")) for t in turns()[1:]] == [
                ("次に何をすべき?", "まず鍵を替えます。\n- 次に", cut), ("Continue", "署名者を確認します。", None)]
            assert len({call["context_id"] for call in peer.calls}) == 1
            assert len({call["task_id"] for call in peer.calls}) == 3
            assert len(members) == 3
            assert len({id(member.llm) for member in members}) == 3
            assert all(member.llm.task_client is transport for member in members)
            again = c.post("/api/chat", json={"key": key, "conversation": first, "continue": True})
            assert again.status_code == 409 and "nothing to continue" in again.text
        finally:
            transport.close()


def test_complete_task_json_is_used_instead_of_reconstructing_text_fragments(A, tmp_path):
    """The structured final answer is used even when text progress contains incomplete JSON."""
    import json

    replies = json.loads((Path(__file__).parent / "fixtures" / "continued_replies.json").read_text(encoding="utf-8"))
    assert_structured_answer_wins(tmp_path, [
        replies["restarted"]["text"], replies["continued"]["text"],
        '{"answer": "Check the input.", "citations": []}{"answer": "Check the input.", "cit',
    ], "Check the input.\nThen read the receipt.")


def assert_structured_answer_wins(tmp_path, fragments, final):
    from agent_backend_switch.conformance.fake_platform import FakePlatform, Script
    from orrery.chat import Chat
    from orrery.store import JsonFile

    with FakePlatform({"orrery.chat": Script()}) as peer:
        transport, member = _named_chat_member(peer, "json-chat")
        try:
            for index, text in enumerate(fragments):
                peer.agents["orrery.chat"] = Script(answer_json={"answer": final, "citations": []},
                    progress=({"seq": 1, "kind": "text", "text": text},))
                chat = Chat(JsonFile(tmp_path / f"structured-{index}.json", {"turns": []}), lambda event: None,
                            "org:json-chat")
                result = chat.ask(member, "orrery.chat", "The team", "What next?")
                assert result["status"] == "done" and result["answer"] == final
                assert chat.history()[0]["answer"] == final and not result.get("cut")
            assert len(peer.calls) == len(fragments)
        finally:
            transport.close()


def test_an_agent_that_cannot_answer_is_said_with_one_full_stop(A, monkeypatch):
    """The readiness message is shown with one full stop for members and owners."""
    from risk_triage.llm import LLMUnavailable

    from orrery.chat import agent_error

    member = "The model Qwen3.8 27B Q8_0 is not ready yet; your administrator sets it up."
    owner = "ollama:qwen3.8:27b-q8_0 is not installed on the Ollama at http://127.0.0.1:11434: run ollama pull qwen3.8"
    for problem, said in ((member, member), (owner, f"{owner}.")):
        monkeypatch.setattr(A.S.sys, "agent_readiness", lambda who, force=False, route=None, p=problem: {
            "ready": False, "problem": p})
        assert agent_error(LLMUnavailable("the call failed"), actor=object()) == f"The agent cannot answer: {said}"


@pytest.mark.parametrize("kind", ["org", "verifier"])
@pytest.mark.parametrize("pending,task_id,context_id,session", [
    pytest.param(None, None, None, None, id="unknown-without-task"),
    pytest.param(False, None, None, "opaque-old-session", id="false-without-task"),
    pytest.param(True, None, None, "opaque-old-session", id="pending-without-task"),
    pytest.param(None, "recorded-task", "recorded-context", "existing-session", id="unknown-with-recorded-ids"),
    pytest.param(False, "recorded-task", "recorded-context", None, id="false-with-recorded-ids"),
])
def test_saved_history_keeps_nullable_metadata_without_reconciling_an_unknown_task(
        A, tmp_path, monkeypatch, kind, pending, task_id, context_id, session):
    """Persistence-only records: these strings are saved metadata, not created Tasks or acknowledgements."""
    from orrery.chat import Chat
    from orrery.routes import chat as routes

    owned = conversations(tmp_path, subject="history-reader", kind=kind)
    info = owned.current()
    saved = {"id": "historical", "question": "A saved question", "status": "not-completed",
             "error": "The earlier answer was not completed", "stop_pending": pending,
             "task_id": task_id, "context_id": context_id, "session": session}
    history = [
        {"id": "earlier", "question": "An earlier question", "status": "done", "answer": "An earlier answer",
         "session": "earlier-opaque-session", "context_id": None, "task_id": None, "stop_pending": None},
        saved,
        {"id": "later", "question": "A later question", "status": "done", "answer": "A later answer",
         "session": None, "context_id": None, "task_id": None, "stop_pending": False},
    ]
    file = owned.file(info["id"])
    file.write({"turns": history})
    before = (tmp_path / "conversations.json").read_bytes()
    reader = Chat(file, lambda event: None, f"{kind}:recorded")
    task_io = []

    def no_task_io(*args, **kwargs):
        task_io.append(True)
        raise AssertionError("Saved unknown metadata must not construct a client or reconcile a Task")
    monkeypatch.setattr(routes.S, "actor", no_task_io)
    monkeypatch.setattr(routes.S, "llm_for", no_task_io)

    assert reader.history() == history
    assert reader.pending_stop() == (saved if pending is True else None)
    assert routes._reconcile_stop(reader, f"{kind}:recorded", info, "recorded", cancel=True) is None
    assert task_io == []
    assert (tmp_path / "conversations.json").read_bytes() == before


@pytest.mark.parametrize("url", ["https://platform.example.test/approved-task", None])
def test_saved_chat_and_analysis_report_their_decision_link_and_stop_state(A, tmp_path, url):
    from agent_backend_switch.outcomes import CancelAnswer, NotCompleted, Pause
    from orrery.analysis import not_completed_fields
    from orrery.chat import Chat
    from orrery.first_line import failed
    from orrery.store import JsonFile

    chat_file = JsonFile(tmp_path / "chat.json", {"turns": []})
    events = []
    chat = Chat(chat_file, events.append, "org:test-org")
    turn = chat.begin("Review the file")
    err = NotCompleted("intervention_required", pause=Pause("approval", "review", "Review the file", url=url),
                       task_id="recorded-task", context_id="recorded-context")
    chat.failed(turn, err)
    saved = chat.history()[0]
    assert saved == events[-1]["turn"]
    assert saved["status"] == "not-completed" and saved["code"] == "intervention_required"
    assert saved["resolveInPlatform"] is bool(url) and saved["resolveAt"] == url
    assert not_completed_fields(err)["resolveInPlatform"] is True
    incident = failed({}, err)
    assert incident["resolveInPlatform"] is True and incident["resolveAt"] == url
    assert incident["retry"] is None

    chat.stop_result(turn, CancelAnswer("recorded-task", "canceled", "The task stopped."))
    stopped = chat.history()[0]
    assert stopped == events[-1]["turn"]
    assert stopped["status"] == "stopped" and stopped["stop_pending"] is False
    assert stopped["resolveInPlatform"] is False and stopped["resolveAt"] is None
