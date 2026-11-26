"""Chat reads local shared records during publication and keeps failures in the conversation."""
from __future__ import annotations

import sys
import threading
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

from test_conversations import conversation_browser  # noqa: F401

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "app" / "core"), str(ROOT / "app" / "server")]


def _ask(A, request, monkeypatch, conversation_browser, member, *, oid=None, subject=None):
    from conftest import make_org

    from orrery.routes import chat

    oid = oid or make_org(A, f"pub {request.node.name}")
    c = conversation_browser(oid, subject or f"pub-{request.node.name}")
    monkeypatch.setattr(chat, "_member", member)
    key = f"org:{oid}"
    response = c.post("/api/chat/conversations", json={"key": key})
    assert response.status_code == 200, response.text
    first = response.json()["conversation"]["id"]
    turns = lambda: c.get("/api/chat", params={"key": key, "conversation": first}).json()
    return c, key, first, turns


def test_trial_chat_reads_the_shared_record_before_and_after_local_publication(
        A, request, monkeypatch, conversation_browser):
    """A question in the trial reads the current share even while a new revision is being published."""
    if not A.S.trial:
        pytest.skip("requires a local trial session and Records")

    from dataclasses import replace

    from conftest import WAIT, eventually
    from orrery.commons import Record
    from risk_triage.model import Item, Provenance

    state = A.S
    item = Item("TEST:chat-publication", "report", "Bridge report", "The earlier report is available.",
                Provenance("upload", "Test publisher", None, "2026-01-01", "hash", tlp="GREEN"))
    record = Record("trial-chat-publication", item.title, item.kind, "Test publisher", "GREEN", [item])
    revised = replace(item, summary="The updated report is available.")
    unrelated = replace(record, key="trial-chat-unrelated", items=[replace(item, id="TEST:unrelated-publication")])

    def member(kind, ident, approvals, asker):
        summary = state.view(f"organization:{ident}").items[item.id].summary
        llm = SimpleNamespace(stop_pending=False, task_id=None)
        agent = SimpleNamespace(model="stub:test", llm=llm,
                                run=lambda *a, **kw: {"final": {"answer": summary}, "calls": {}})
        return agent, [], "Local trial user", ""

    c, key, first, turns = _ask(A, request, monkeypatch, conversation_browser, member)
    recipient = f"organization:{key.removeprefix('org:')}"
    port = state.sys.ports.records
    monkeypatch.setenv("ORRERY_COMMONS_SUBJECT", "trial-chat-publication-fixture")
    monkeypatch.setattr(state.provisioner, "last", None)
    assert not state.provisioner.sync([record], [recipient]).errors

    write_entered, release_write = threading.Event(), threading.Event()
    put = port.put

    def hold_revision(owner, key, data, **kwargs):
        if key == f"{unrelated.key}--data":
            write_entered.set()
            assert release_write.wait(WAIT)
        return put(owner, key, data, **kwargs)

    def ask(message, expected):
        response = c.post("/api/chat", json={"key": key, "conversation": first, "message": message})
        assert response.status_code == 200, response.text
        assert eventually(lambda: f"{key}:{first}" not in state.chat_running)
        turn = turns()["turns"][-1]
        assert (turn["status"], turn["answer"]) == ("done", expected)
        assert all(step.get("kind") != "wait" for step in turn.get("steps", []))

    monkeypatch.setattr(port, "put", hold_revision)
    monkeypatch.setattr(state, "member_records", lambda: [unrelated, replace(record, items=[revised])])
    monkeypatch.setattr(state, "community_members", lambda: [recipient])
    monkeypatch.setattr(state, "publishing", True)
    state.request_sync()
    try:
        assert write_entered.wait(WAIT)
        ask("What is in the report now?", item.summary)
        assert not state._sync_done.is_set()
    finally:
        release_write.set()
        assert state._sync_done.wait(WAIT)
    assert not state.provisioner.last.errors
    ask("What changed in the report?", revised.summary)


@pytest.mark.parametrize("case", ["connection", "starting", "not-published"])
def test_a_question_that_fails_before_its_agent_starts_says_why_in_words(
        A, request, monkeypatch, caplog, conversation_browser, case):
    """Orrery keeps the question and shows its own explanation when the agent cannot start."""
    from orrery.backend import BackendError
    from orrery.state import NotPublished

    errors = {
        "connection": (httpx.ConnectError(
            "[WinError 10061] No connection could be made because the target machine actively refused it"),
            ("WinError", "10061", "ConnectError")),
        "starting": (BackendError(503, "The record service is starting; ask again shortly.", "GET /records"),
                     ("/records", "503", "record service is starting")),
        "not-published": (NotPublished("The record service did not complete publication at http://127.0.0.1:9."),
                          ("127.0.0.1", "did not complete publication")),
    }
    raised, hidden = errors[case]
    assert_question_failure_words(A, request, monkeypatch, caplog, conversation_browser, case, raised, hidden)


def assert_question_failure_words(A, request, monkeypatch, caplog, conversation_browser, case, raised, hidden):
    from conftest import eventually
    from orrery.analysis import NOT_PUBLISHED
    from risk_triage import wording
    from risk_triage.llm import UNREACHED

    def member(*args):
        raise raised

    c, key, first, turns = _ask(A, request, monkeypatch, conversation_browser, member)
    with caplog.at_level("WARNING"):
        assert c.post("/api/chat", json={"key": key, "conversation": first, "message": "Are we exposed?"}).status_code == 200
        assert eventually(lambda: f"{key}:{first}" not in A.S.chat_running)
    turn = turns()["turns"][0]
    assert (turn["question"], turn["status"]) == ("Are we exposed?", "error")
    assert not any(x in turn["error"] for x in hidden), turn["error"]
    expected = {"starting": wording.request_failure(503), "not-published": NOT_PUBLISHED}.get(case, UNREACHED)
    assert turn["error"] == wording.with_platform_name(expected, A.S.platform_name) and "again" in expected
    assert any(x in caplog.text for x in hidden)  # for whoever runs Orrery


def test_an_unavailable_agent_says_when_to_try_again(A, monkeypatch):
    """Chat, analysis, and targeted triage tell the user when to retry an unavailable agent."""
    from orrery import agent_runner
    from risk_triage.llm import UNREACHED, LLMUnavailable

    monkeypatch.setattr(A.S, "llm_for", lambda actor, oid=None: None)
    monkeypatch.setattr(agent_runner, "org_member", lambda S, oid: ("ana", f"organization:{oid}"))
    for build in (lambda: agent_runner.Member(A.S, "ana", "organization:down-co", SimpleNamespace()),
                  lambda: agent_runner.run(A.S, "down-co", "Down Co", {}),
                  lambda: agent_runner.run_targeted(A.S, "down-co", {}, "Down Co", {}, [])):
        with pytest.raises(LLMUnavailable) as e:
            build()
        assert str(e.value) == UNREACHED


def test_the_exact_local_publication_stop_keeps_its_known_words(A):
    from agent_backend_switch.outcomes import NotCompleted
    from orrery.analysis import failure_text
    from orrery.state import STOPPED_WAITING

    assert failure_text(NotCompleted("stopped", detail=STOPPED_WAITING)) == STOPPED_WAITING


@pytest.mark.parametrize("identity", [
    {"task_id": "formatter-task"},
    {"context_id": "formatter-context"},
    {"task_id": "formatter-task", "context_id": "formatter-context"},
])
def test_publication_wait_detail_is_not_local_when_a_task_or_context_is_named(A, identity):
    from agent_backend_switch.outcomes import NotCompleted
    from orrery.analysis import failure_text
    from orrery.state import STOPPED_WAITING
    from risk_triage import wording

    error = NotCompleted("stopped", detail=STOPPED_WAITING, **identity)
    assert failure_text(error) == wording.SENTENCES["stopped"]


@pytest.mark.parametrize("detail", ["an unrelated provider explanation", "near-match"])
def test_unrecognized_local_stop_detail_uses_the_typed_sentence(A, detail):
    from agent_backend_switch.outcomes import NotCompleted
    from orrery.analysis import failure_text
    from orrery.state import STOPPED_WAITING
    from risk_triage import wording

    if detail == "near-match":
        detail = STOPPED_WAITING + "; additional untrusted text"
    assert failure_text(NotCompleted("stopped", detail=detail)) == wording.SENTENCES["stopped"]


def test_the_local_publication_words_do_not_override_another_outcome_code(A):
    from agent_backend_switch.outcomes import NotCompleted
    from orrery.analysis import failure_text
    from orrery.state import STOPPED_WAITING
    from risk_triage import wording

    assert failure_text(NotCompleted("interrupted", detail=STOPPED_WAITING)) == wording.SENTENCES["interrupted"]


@pytest.mark.parametrize("code, identity, detail_kind, expected_code", [
    ("stopped", {}, "local", None),
    ("stopped", {"task_id": "formatter-task"}, "local", "stopped"),
    ("stopped", {"context_id": "formatter-context"}, "local", "stopped"),
    ("stopped", {"task_id": "formatter-task", "context_id": "formatter-context"}, "local", "stopped"),
    ("stopped", {}, "unrelated", "stopped"),
    ("stopped", {}, "near-match", "stopped"),
    ("interrupted", {}, "local", "interrupted"),
], ids=["local", "task", "context", "task-and-context", "unrelated-detail", "near-match", "other-code"])
def test_chat_uses_the_scoped_publication_stop_words(A, code, identity, detail_kind, expected_code):
    """Formatting inputs alone do not assert a Task cancellation or SDK acknowledgement."""
    from agent_backend_switch.outcomes import NotCompleted
    from orrery.chat import agent_error
    from orrery.state import STOPPED_WAITING
    from risk_triage import wording

    detail = {"local": STOPPED_WAITING, "unrelated": "another provider explanation",
              "near-match": STOPPED_WAITING + "; another provider detail"}[detail_kind]
    expected = STOPPED_WAITING if expected_code is None else wording.SENTENCES[expected_code]
    assert agent_error(NotCompleted(code, detail=detail, **identity)) == expected
