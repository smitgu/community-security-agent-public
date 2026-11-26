"""The running trial drafts an incident's share through the selected agent."""
from contextlib import contextmanager
import json
from pathlib import Path
import sys

import pytest

from conftest import WAIT, eventually
from test_backend_start import _serve_trial, trial_browser


TESTS = Path(__file__).resolve().parent
SCRIPTS = TESTS.parent / "app" / "agent" / "mock"
TEAM, OPERATOR = "trial-pay", "trial-provider"


@contextmanager
def _sharing_trial(A, tmp_path, monkeypatch, choice):
    from agent_backend_switch.backend import write
    from orrery import first_line, identity
    from orrery.mcp_tools import McpApp
    from orrery.routes import incidents
    from orrery.store import CommunityStore
    from orrery.task_lifecycle import TaskLifecycle

    state = A.S
    if not state.trial:
        pytest.skip("This test uses the local trial")
    write(tmp_path / "identity", choice)
    monkeypatch.setenv("ORRERY_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(A, "STATE_DIR", tmp_path)
    monkeypatch.setattr(A.MCP, "manager", McpApp().manager)
    monkeypatch.setattr(state, "task_lifecycle", TaskLifecycle())
    monkeypatch.setattr(state, "community", CommunityStore(tmp_path, {}))
    monkeypatch.setattr(state, "work_stopped", type(state).work_stopped.__get__(state))
    actor = type(state).actor.__get__(state)
    monkeypatch.setattr(state, "actor", actor)
    monkeypatch.setattr(state.orgs, "actor", actor)
    orgs = tmp_path / "orgs"
    orgs.mkdir()
    monkeypatch.setattr(state.orgs, "root", orgs)
    state.orgs.ensure(TEAM, "Trial payments")
    state.orgs.doc(TEAM, "org").write({"org_id": TEAM, "name": "Trial payments", "components": []})
    state.orgs.doc(TEAM, "controls").write({"controls": []})
    threads = []

    def spawn(fn, *args):
        thread = identity.spawn(fn, *args)
        threads.append(thread)
        return thread

    monkeypatch.setattr(incidents, "spawn", spawn)
    monkeypatch.setattr(first_line, "spawn", spawn)
    with _serve_trial(A, monkeypatch) as url:
        try:
            yield url
        finally:
            for thread in threads:
                thread.join(WAIT)
                assert not thread.is_alive()


def _settled_draft(browser, organization):
    drafts = []

    def settled():
        response = browser.get(f"/api/orgs/{organization}/shares")
        assert response.status_code == 200, response.text
        drafts[:] = response.json()["items"]
        return drafts and drafts[0]["status"] != "drafting"

    assert eventually(settled), drafts
    draft, = drafts
    return draft


def _assert_example_draft(draft):
    expected = json.loads((SCRIPTS / "orrery.sharing.json").read_text(encoding="utf-8"))["answer"]
    assert draft["status"] == "nothing", draft
    assert draft["draft"]["worth_sharing"] is False and draft["draft"]["why_now"] == expected["why_now"]
    assert not draft.get("waiting")


def test_a_trial_share_draft_is_drafted_by_the_mock_agent(A, tmp_path, monkeypatch):
    from agent_backend_switch.backend import BackendChoice

    with _sharing_trial(A, tmp_path, monkeypatch, BackendChoice("none")) as url:
        with trial_browser(A, url, TEAM, monkeypatch) as browser:
            reported = browser.post(f"/api/orgs/{TEAM}/incidents", json={"title": "A settlement was delayed"})
            assert reported.status_code == 200 and reported.json()["started"], reported.text
            draft = _settled_draft(browser, TEAM)
            _assert_example_draft(draft)
            incident, = browser.get(f"/api/orgs/{TEAM}/incidents").json()["items"]
            assert incident["status"] == "ready"
            assert draft["trigger"]["incident"] == incident["id"]


def test_a_trial_share_draft_never_waits_for_agent_cards(A, tmp_path, monkeypatch):
    pytest.importorskip("acp", reason="the ACP trial uses the optional ACP SDK")
    from agent_backend_switch.backend import BackendChoice

    trace = tmp_path / "prompts.jsonl"
    profile = tmp_path / "sharing-peer.json"
    profile.write_text(json.dumps({
        "profile": 1, "name": "sharing-peer", "label": "Sharing peer", "command": sys.executable,
        "args": ["-P", str(TESTS / "model_check_peer.py"), str(SCRIPTS), str(trace)],
        "version": {"command": [sys.executable, "-P", "-c", "print('1.0.0')"], "range": ">=1,<2"},
        "env": {}, "launch_config": {"kind": "env-json", "variable": "ORRERY_TEST_HARNESS", "template": {}},
        "tools": {}, "mcp_prefix": "{app}_", "takes_limits": [], "sign_in_help": "Local test agent.",
        "removes": [], "tested_at_releases": False,
    }), encoding="utf-8")
    checks = []
    setup = A.S._named_agents.setup

    def observe(*args, **kwargs):
        checks.append(True)
        return setup(*args, **kwargs)

    monkeypatch.setattr(A.S._named_agents, "setup", observe)
    with _sharing_trial(A, tmp_path, monkeypatch, BackendChoice("acp", str(profile))) as url:
        A.S.orgs.ensure(OPERATOR, "Trial operator")
        A.S.orgs.doc(OPERATOR, "profile").write({"operates": [{"target": "across"}]})
        with (trial_browser(A, url, TEAM, monkeypatch) as member,
              trial_browser(A, url, OPERATOR, monkeypatch) as operator):
            drill = member.post(f"/api/orgs/{TEAM}/drill", json={"scenario": "bridge-drain"})
            assert drill.status_code == 200 and drill.json()["started"], drill.text
            unattended = _settled_draft(operator, OPERATOR)
            assert unattended["status"] == "waiting" and unattended.get("draft") is None
            assert unattended["waiting"] == A.S.work_stopped(OPERATOR)
            assert unattended["trigger"]["kind"] == "alert"

            draft = _settled_draft(member, TEAM)
            _assert_example_draft(draft)
            incident, = member.get(f"/api/orgs/{TEAM}/incidents").json()["items"]
            assert incident["status"] == "ready" and draft["trigger"]["incident"] == incident["id"]
            assert checks == []
    assert [json.loads(line)["agent"] for line in trace.read_text(encoding="utf-8").splitlines()] == [
        "orrery.response-plan", "orrery.sharing"]
