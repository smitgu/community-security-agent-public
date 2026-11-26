"""Stop a conversation before the local agent starts."""
import threading

import pytest

from conftest import WAIT, make_org
from test_conversations import conversation_browser  # noqa: F401


def test_trial_chat_stop_before_the_reader_starts_never_calls_the_agent(A, monkeypatch, conversation_browser):
    if not A.S.trial:
        pytest.skip("requires a local trial session and agent")

    from orrery.routes import chat

    state = A.S
    organization = make_org(A, "Local Stop before the agent starts")
    person = conversation_browser(organization, "local-trial-user")
    calls, workers = [], []
    release = threading.Event()
    spawn = chat.spawn

    def observe_call(*args, **kwargs):
        calls.append(True)
        raise AssertionError("Stop should prevent the local agent call.")

    def hold_reader(fn):
        def run():
            assert release.wait(WAIT)
            fn()

        worker = spawn(run)
        workers.append(worker)
        return worker

    monkeypatch.setattr(state.sys.ports.agent, "run", observe_call)
    monkeypatch.setattr(chat, "spawn", hold_reader)
    key = f"org:{organization}"
    try:
        response = person.post("/api/chat", json={"key": key, "message": "Read the latest report."})
        assert response.status_code == 200, response.text
        scope = {"key": key, "conversation": response.json()["conversation"]["id"]}
        stopped = person.post("/api/chat/stop", json=scope)
        assert stopped.status_code == 200 and stopped.json() == {"stopped": True, "pending": False}
    finally:
        release.set()
        for worker in workers:
            worker.join(WAIT)
            assert not worker.is_alive()

    history = person.get("/api/chat", params=scope).json()
    assert history["running"] is False
    [turn] = history["turns"]
    assert (turn["question"], turn["status"]) == ("Read the latest report.", "stopped")
    assert not turn.get("stop_pending") and not turn.get("task_id")
    assert calls == []
