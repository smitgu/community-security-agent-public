"""Stopping a local analysis keeps the previous result and clears its queued follow-up."""
import threading

import pytest

from conftest import WAIT, make_org
from test_conversations import conversation_browser  # noqa: F401


def test_trial_analysis_stop_keeps_the_previous_result_and_discards_the_follow_up(
        A, monkeypatch, conversation_browser):
    if not A.S.trial:
        pytest.skip("requires a local trial session and agent")

    from agent_backend_switch.mock import agent
    from orrery import analysis

    state = A.S
    organization = make_org(A, "Local analysis Stop")
    person = conversation_browser(organization, "local-trial-user")
    path = f"/api/orgs/{organization}"
    uploaded = person.post(path + "/files", files=[("files", ("inventory.txt", b"Local inventory."))])
    assert uploaded.status_code == 200 and uploaded.json()["added"] == ["inventory.txt"], uploaded.text
    previous_org = {"org_id": organization, "name": "Completed analysis", "version": "previous",
                    "components": [], "dependencies": []}
    previous_triage = {"at": "2026-11-01T00:00:00Z", "assessments": [], "chokepoints": [],
                       "answer": "The completed analysis remains available."}
    org = state.orgs.doc(organization, "org")
    triage = state.orgs.doc(organization, "triage")
    org.write(previous_org)
    triage.write(previous_triage)

    workers, calls = [], []
    identified, release = threading.Event(), threading.Event()
    port = state.sys.ports.agent
    run = port.run
    spawn = analysis.spawn

    def record_worker(fn, *args):
        worker = spawn(fn, *args)
        workers.append(worker)
        return worker

    def hold_answer(name, *, on_task, **kwargs):
        calls.append(name)

        def wait(task_id, context_id):
            on_task(task_id, context_id)
            identified.set()
            assert release.wait(WAIT)

        return run(name, on_task=wait, **kwargs)

    # A completed mock reply with no tool calls isolates Stop from tool availability.
    monkeypatch.setattr(agent, "load_script", lambda folder, name: {"answer": {}})
    monkeypatch.setattr(port, "run", hold_answer)
    monkeypatch.setattr(analysis, "spawn", record_worker)
    try:
        started = person.post(path + "/analyze", json={})
        assert started.status_code == 200 and started.json()["status"] == "started", started.text
        assert identified.wait(WAIT)
        queued = person.post(path + "/analyze", json={})
        assert queued.status_code == 200 and queued.json()["status"] == "queued", queued.text
        stopped = person.post(path + "/analyze/stop", json={})
        assert stopped.status_code == 200, stopped.text
        assert stopped.json()["state"] == "working" and stopped.json()["pending"] is True
        assert org.read() == previous_org and triage.read() == previous_triage
    finally:
        release.set()
        for worker in workers:
            worker.join(WAIT)
            assert not worker.is_alive()

    status = person.get(path).json()
    assert status["job"] == "error" and status["jobStopPending"] is False
    assert status["jobTaskId"] is None and len(workers) == 1 and calls == ["orrery.triage"]
    assert org.read() == previous_org and triage.read() == previous_triage
