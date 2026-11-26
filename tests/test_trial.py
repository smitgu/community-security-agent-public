"""Public entry points and standalone trial behavior."""
from collections import Counter
from contextlib import contextmanager
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import shlex
import sys

import httpx
import pytest
from fastapi.testclient import TestClient

from conftest import eventually
from test_backend_start import _serve_trial, grant_free_browser, trial_browser
from test_start_trial import trial  # noqa: F401
from test_trial_files import ALPHA, local  # noqa: F401
from trial_http import trial_connections  # noqa: F401


ROOT = Path(__file__).resolve().parents[1]


def test_the_local_trial_page_is_linked_and_its_commands_are_the_starts_flags(trial):
    start, _ = trial
    guide = (ROOT / "docs/LOCAL_TRIAL.md").read_text(encoding="utf-8")
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert "(docs/LOCAL_TRIAL.md)" in readme

    calls = re.findall(r"(?:^[ \t]*|\x60)python start\.py ([^\n\x60]+)", guide, re.MULTILINE)
    parsed = [start.parse_args(shlex.split(call)) for call in calls]
    assert any(args.backend == "none" and not args.setup_only for args in parsed)
    assert any(args.backend == "acp" and args.harness == "opencode" for args in parsed)
    assert any(args.backend == "acp" and args.harness == "gemini-cli" for args in parsed)
    assert any(args.stop for args in parsed)


def test_the_banner_names_every_missing_protection(local):
    _, browser = local
    browser.cookies.clear()
    response = browser.get("/api/health")
    assert response.status_code == 200
    trial = response.json()["trial"]
    assert trial["banner"] == (
        "Local trial — not protected. Use sample data only. No agent is connected: agent replies are mock text, "
        "not analyses. Missing: pseudonymization of model calls, egress control, "
        "organization policy, platform approvals, audit records, sign-in."
    )
    assert trial["link_label"] == "What is missing"


def test_the_trial_session_names_the_same_installation_before_and_after_sign_in(A, local):
    from orrery.access import TrialSessions

    if not isinstance(A.S.sessions, TrialSessions):
        pytest.skip("requires the trial's browser sessions")
    _, browser = local
    signed = browser.get("/api/auth/session")
    assert signed.status_code == 200 and signed.json()["signedIn"] is True
    installation = signed.json()["installation"]
    assert isinstance(installation, str) and installation
    assert signed.headers["cache-control"] == "no-store"

    browser.cookies.clear()
    unsigned = browser.get("/api/auth/session")
    assert unsigned.status_code == 200 and unsigned.json()["signedIn"] is False
    assert unsigned.json()["installation"] == installation
    assert unsigned.headers["cache-control"] == "no-store"


def test_the_trial_installation_follows_the_data_through_a_switch_and_a_reset(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from agent_backend_switch.backend import BackendChoice, change
    from orrery.access import _trial_sessions
    from orrery.store import OrgStore

    monkeypatch.setenv("ORRERY_TRIAL_SAMPLE", "kairos-pay")
    none = BackendChoice("none")
    acp = BackendChoice("acp", "installation-test-harness")

    def open_trial(data, choice):
        identity = data / "identity"
        change(identity, choice)
        return _trial_sessions(SimpleNamespace(orgs=OrgStore(data, None)), identity).installation

    folder = tmp_path / "trial"
    first = open_trial(folder, none)
    assert first and open_trial(folder, none) == first
    assert open_trial(folder, acp) == first
    other = open_trial(tmp_path / "other-trial", none)
    assert other and other != first

    folder.rename(tmp_path / "retired-trial")
    reset = open_trial(folder, none)
    assert reset and reset not in {first, other}


def test_a_trial_uploads_and_analyzes_with_its_local_services(trial_connections, A, local, tmp_path, monkeypatch):
    assert_trial_upload_and_analysis(A, local, tmp_path, monkeypatch)


def assert_trial_upload_and_analysis(A, local, tmp_path, monkeypatch):
    from orrery.mcp_tools import McpApp
    from orrery.task_lifecycle import TaskLifecycle

    state, session = local
    # Use a workspace with a saved profile so this test owns just the analysis it starts.
    state.orgs.doc(ALPHA, "profile").write({"summary": "Operates a sample inventory."})
    monkeypatch.setattr(A.S, "actor", state.actor)
    monkeypatch.setattr(A.S, "provisioner", state.provisioner)
    monkeypatch.setattr(A.S, "task_lifecycle", TaskLifecycle())
    monkeypatch.setattr(A, "STATE_DIR", tmp_path)
    monkeypatch.setattr(A.MCP, "manager", McpApp().manager)
    organization = f"/api/orgs/{ALPHA}"
    with _serve_trial(A, monkeypatch) as base_url, httpx.Client(
        base_url=base_url, cookies=dict(session.cookies), trust_env=False,
        headers={"x-orrery-csrf": session.headers["x-orrery-csrf"]},
    ) as browser:
        upload = browser.post(organization + "/files", data={"paths": json.dumps(["inventory.txt"])},
                              files=[("files", ("inventory.txt", b"Sample inventory for a local trial."))])
        assert upload.status_code == 200, upload.text
        started = browser.post(organization + "/analyze", json={})
        assert started.status_code == 200 and started.json()["status"] == "started", started.text
        assert eventually(lambda: A.S.jobs.get(ALPHA) in {"done", "error"})
        assert A.S.jobs[ALPHA] == "done", A.S.job_errors.get(ALPHA)
        result = state.orgs.doc(ALPHA, "triage").read()
        assert result["llm"] == "mock"
        assert "The inventory is a starting point." in result["answer"]


@pytest.mark.parametrize(("cause", "expected", "code"), [
    ("missing", "The local agent (OpenCode) is not available: OpenCode was not found "
     "(looked for `orrery-test-missing-agent` on PATH). "
     "Install OpenCode 1.x and set up a model in it: docs/LOCAL_TRIAL.md.", "harness_unavailable"),
    ("failed", "The local agent (OpenCode) failed: The harness stopped before answering.", "harness_failed"),
    ("transport", "Orrery's Python environment has no ACP transport. "
     "Start Orrery again: the launcher installs it.", "harness_unavailable"),
], ids=["missing-harness", "stopped-harness", "missing-transport"])
def test_the_local_harness_explains_a_failed_analysis_and_chat(
    cause, expected, code, trial_connections, A, local, tmp_path, monkeypatch,
):
    import builtins

    from agent_backend_switch.backend import BackendChoice, write
    from orrery.mcp_tools import McpApp
    from orrery.task_lifecycle import TaskLifecycle

    pytest.importorskip("acp", reason="the test uses the ACP SDK at the harness boundary")
    profile = json.loads((ROOT / "vendor/agent_backend_switch/agent_backend_switch/profiles/opencode.json").read_text(encoding="utf-8"))
    profile["command"] = sys.executable
    profile["version"]["command"] = [sys.executable, "-P", "-c", "print('1.0.0')"]
    profile["args"] = ["-P", "-c", "import sys; sys.stderr.write('fixture process diagnostic\\n'); sys.exit(1)"]
    if cause == "missing":
        profile["version"]["command"] = ["orrery-test-missing-agent", "--version"]
    if cause == "transport":
        import_module = builtins.__import__

        def without_transport(name, globals=None, locals=None, fromlist=(), level=0):
            if name == "acp" and "connect_to_agent" in (fromlist or ()):
                raise ModuleNotFoundError("No module named 'acp'", name="acp")
            return import_module(name, globals, locals, fromlist, level)

        monkeypatch.setattr(builtins, "__import__", without_transport)
    profile_file = tmp_path / "test-harness.json"
    profile_file.write_text(json.dumps(profile), encoding="utf-8")
    write(tmp_path / "identity", BackendChoice("acp", str(profile_file)))
    state, _ = local
    state.orgs.doc(ALPHA, "profile").write({"summary": "Operates a sample inventory."})
    monkeypatch.setattr(A.S, "actor", state.actor)
    monkeypatch.setattr(A.S, "provisioner", state.provisioner)
    monkeypatch.setattr(A.S, "task_lifecycle", TaskLifecycle())
    monkeypatch.setattr(A, "STATE_DIR", tmp_path)
    monkeypatch.setattr(A.MCP, "manager", McpApp().manager)
    organization = f"/api/orgs/{ALPHA}"

    async def stay_offline():
        pass

    monkeypatch.setenv("ORRERY_FEED_REFRESH_MINUTES", "0")
    monkeypatch.setenv("ORRERY_MCP_URL", "http://127.0.0.1:9/mcp/")
    monkeypatch.setattr(A.S.monitor, "run", stay_offline)
    # Each harness fails before it can use MCP. Exercise the app lifespan and browser routes in process.
    with (TestClient(A.app, base_url="http://127.0.0.1", client=("127.0.0.1", 50000)) as browser,
          grant_free_browser(A, browser, ALPHA, monkeypatch)):
        upload = browser.post(organization + "/files", data={"paths": json.dumps(["inventory.txt"])},
                              files=[("files", ("inventory.txt", b"Sample inventory for a local trial."))])
        assert upload.status_code == 200, upload.text
        started = browser.post(organization + "/analyze", json={})
        assert started.status_code == 200 and started.json()["status"] == "started", started.text
        assert eventually(lambda: A.S.jobs.get(ALPHA) in {"error", "done"})
        analysis = browser.get(organization)
        assert analysis.status_code == 200, analysis.text
        assert analysis.json()["job"] == "error"
        assert analysis.json()["jobError"] == expected

        key = f"org:{ALPHA}"
        started = browser.post("/api/chat", json={"key": key, "message": "What should we look at first?"})
        assert started.status_code == 200 and started.json()["started"], started.text
        scope = {"key": key, "conversation": started.json()["conversation"]["id"]}
        turns = []

        def finished():
            response = browser.get("/api/chat", params=scope)
            assert response.status_code == 200, response.text
            turns[:] = response.json()["turns"]
            return not response.json()["running"] and bool(turns)

        assert eventually(finished)
        turn, = turns
        assert turn["status"] == "not-completed" and turn["code"] == code
        assert turn["error"] == expected


def test_every_named_agent_has_a_mock_the_app_accepts(A, local, tmp_path, monkeypatch):
    from orrery import agent_runner
    from orrery.mcp_tools import McpApp
    from orrery.task_lifecycle import TaskLifecycle
    from risk_triage.agent import Agent
    from risk_triage.agent_triage import Shared, context
    from risk_triage.llm import LocalAgentClient

    state, _ = local
    monkeypatch.setattr(A, "STATE_DIR", tmp_path)
    monkeypatch.setattr(A.S, "provisioner", state.provisioner)
    monkeypatch.setattr(A.S, "task_lifecycle", TaskLifecycle())
    monkeypatch.setattr(A.MCP, "manager", McpApp().manager)
    manifest = json.loads((ROOT / "app" / "agent" / "definitions" / "manifest.json").read_text(encoding="utf-8"))
    workspace = agent_runner.workspace(A.S, {"inventory.txt": "Sample inventory."})
    with _serve_trial(A, monkeypatch):
        backend = A.S.sys
        for name in manifest["agents"]:
            script = json.loads((ROOT / "app" / "agent" / "mock" / f"{name}.json").read_text(encoding="utf-8"))
            llm = LocalAgentClient(backend.ports.agent, person="trial-member", organization=ALPHA,
                                   name="mock", running=backend.running)
            work = context(workspace, Shared([], lambda _: []), tri={}, org={}, controls=[], tasks=[],
                           verifier={"id": "sample", "name": "Sample provider"})
            observations = []

            def observe(kind, event):
                if kind == "observation":
                    observations.append(event)

            task = Agent(llm, name, agent_runner.agent_tools(name), work, on_event=observe)
            result = task.run("Work with the sample inventory.")
            expected_calls = Counter(call["tool"] for call in script.get("calls", ()))
            assert result["final"] == script["answer"], name
            assert result["calls"] == expected_calls, name
            assert len(observations) == expected_calls.total(), name
            assert all(item["ok"] and item["summary"] for item in observations), name


def test_the_token_survives_a_review_round_in_the_same_context(A, local, tmp_path, monkeypatch):
    pytest.importorskip("acp", reason="the ACP trial uses the optional ACP SDK")
    from agent_backend_switch.backend import BackendChoice, write
    from orrery import agent_runner
    from orrery.mcp_tools import McpApp
    from orrery.task_lifecycle import TaskLifecycle
    from risk_triage.agent import Agent
    from risk_triage.agent_triage import Shared, context
    from risk_triage.llm import LocalAgentClient
    from risk_triage.task_handles import HANDLES

    profile = tmp_path / "review-harness.json"
    pythonpath = os.pathsep.join(filter(None, (str(ROOT / "vendor" / "agent_backend_switch"), os.environ.get("PYTHONPATH"))))
    profile.write_text(json.dumps({
        "profile": 1, "name": "review-harness", "label": "Review harness", "command": sys.executable,
        "args": ["-P", "-m", "agent_backend_switch.mock_agent", "--scripts", str(ROOT / "app" / "agent" / "mock")],
        "version": {"command": [sys.executable, "-P", "-c", "print('1.0.0')"], "range": ">=1,<2"},
        "env": {"PYTHONPATH": pythonpath},
        "launch_config": {"kind": "env-json", "variable": "ORRERY_TEST_HARNESS", "template": {}},
        "tools": {}, "mcp_prefix": "{app}_", "takes_limits": [], "sign_in_help": "Local test harness.",
        "removes": [], "tested_at_releases": False,
    }), encoding="utf-8")
    write(tmp_path / "identity", BackendChoice("acp", str(profile)))
    state, _ = local
    monkeypatch.setattr(A, "STATE_DIR", tmp_path)
    monkeypatch.setattr(A.S, "provisioner", state.provisioner)
    monkeypatch.setattr(A.S, "task_lifecycle", TaskLifecycle())
    monkeypatch.setattr(A.MCP, "manager", McpApp().manager)

    tokens, turns = [], []
    context_token = HANDLES.context

    def record_context(*args, **kwargs):
        value = context_token(*args, **kwargs)
        tokens.append(sha256(value.encode()).digest())
        return value

    monkeypatch.setattr(HANDLES, "context", record_context)
    with _serve_trial(A, monkeypatch):
        backend = A.S.sys
        llm = LocalAgentClient(backend.ports.agent, person="trial-reviewer", organization=ALPHA,
                               name="Review harness", running=backend.running)
        run_turn = llm.run

        def record_turn(*args, **kwargs):
            result = run_turn(*args, **kwargs)
            turns.append((result.task_id, result.context_id, result.run.session_id))
            return result

        monkeypatch.setattr(llm, "run", record_turn)
        workspace = agent_runner.workspace(A.S, {"inventory.txt": "Sample inventory."})
        task = Agent(llm, "orrery.triage", agent_runner.agent_tools("orrery.triage"),
                     context(workspace, Shared([], lambda _: [])))
        drafts = []

        def review(answer):
            drafts.append(answer)
            return ["Check the sample inventory once more."] if len(drafts) == 1 else []

        result = task.run("Summarize the sample inventory.", review=review)
    assert result["reviews"] == 1 and result["calls"]["list_files"] == 2
    assert len(tokens) == 2 and len(set(tokens)) == 1
    first, second = turns
    assert first[0] != second[0]
    assert first[1:] == second[1:] == (result["context_id"], result["session"])


def _write_test_harness(tmp_path, stop_reason="end_turn"):
    pytest.importorskip("acp", reason="the ACP trial uses the optional ACP SDK")
    from agent_backend_switch.backend import BackendChoice, write

    scripts = tmp_path / "analysis-scripts"
    scripts.mkdir()
    profile = tmp_path / "analysis-harness.json"
    pythonpath = os.pathsep.join(filter(None, (str(ROOT / "vendor" / "agent_backend_switch"), os.environ.get("PYTHONPATH"))))
    profile.write_text(json.dumps({
        "profile": 1, "name": "analysis-harness", "label": "Analysis harness", "command": sys.executable,
        "args": ["-P", "-m", "agent_backend_switch.mock_agent", "--scripts", str(scripts),
                 "--stop-reason", stop_reason],
        "version": {"command": [sys.executable, "-P", "-c", "print('1.0.0')"], "range": ">=1,<2"},
        "env": {"PYTHONPATH": pythonpath},
        "launch_config": {"kind": "env-json", "variable": "ORRERY_TEST_HARNESS", "template": {}},
        "tools": {}, "mcp_prefix": "{app}_", "takes_limits": [], "sign_in_help": "Local test harness.",
        "removes": [], "tested_at_releases": False,
    }), encoding="utf-8")
    write(tmp_path / "identity", BackendChoice("acp", str(profile)))
    return scripts


def test_no_scripted_reply_is_served_when_a_harness_is_connected(A, local, tmp_path, monkeypatch, subtests):
    from orrery import agent_runner
    from risk_triage.agent import Agent
    from risk_triage.agent_triage import Shared, context
    from risk_triage.llm import LocalAgentClient

    manifest = json.loads((ROOT / "app" / "agent" / "definitions" / "manifest.json").read_text(encoding="utf-8"))
    with _analysis_harness(A, local, tmp_path, monkeypatch) as (_, script, _):
        backend = A.S.sys
        workspace = agent_runner.workspace(A.S, {"inventory.txt": "Sample inventory."})
        for name in manifest["agents"]:
            with subtests.test(agent=name):
                canned = json.loads((ROOT / "app" / "agent" / "mock" / f"{name}.json").read_text(encoding="utf-8"))
                answer = f"Response for {name} from the test ACP harness."
                if isinstance(canned["answer"], dict):
                    answer = {"answer": answer}
                (script.parent / f"{name}.json").write_text(json.dumps({"answer": answer}), encoding="utf-8")
                llm = LocalAgentClient(backend.ports.agent, person="trial-member", organization=ALPHA,
                                       name="Analysis harness", running=backend.running)
                work = context(workspace, Shared([], lambda _: []))
                result = Agent(llm, name, agent_runner.agent_tools(name), work).run("Read the sample inventory.")
                assert result["session"]
                assert result["final"] == answer
                assert result["final"] != canned["answer"]


@contextmanager
def _analysis_harness(A, local, tmp_path, monkeypatch, stop_reason="end_turn"):
    from orrery.mcp_tools import McpApp
    from orrery.task_lifecycle import TaskLifecycle

    scripts = _write_test_harness(tmp_path, stop_reason)
    state, _ = local
    monkeypatch.setattr(A, "STATE_DIR", tmp_path)
    monkeypatch.setattr(A.S, "actor", state.actor)
    monkeypatch.setattr(A.S, "provisioner", state.provisioner)
    monkeypatch.setattr(A.S, "task_lifecycle", TaskLifecycle())
    monkeypatch.setattr(A.S, "jobs", {})
    monkeypatch.setattr(A.S, "job_started_at", {})
    monkeypatch.setattr(A.S, "job_errors", {})
    monkeypatch.setattr(A.S, "after_first_analysis", None)
    monkeypatch.setattr(A.MCP, "manager", McpApp().manager)

    events = []
    publish = A.S.emit

    def observe(event):
        if event.get("type") == "progress" and event.get("org") == ALPHA:
            events.append(event)
        publish(event)

    monkeypatch.setattr(A.S, "emit", observe)
    with _serve_trial(A, monkeypatch) as url, trial_browser(A, url, ALPHA, monkeypatch) as browser:
        upload = browser.post(f"/api/orgs/{ALPHA}/files", data={"paths": json.dumps(["inventory.txt"])},
                              files=[("files", ("inventory.txt", b"Sample inventory for a local trial."))])
        assert upload.status_code == 200, upload.text
        yield browser, scripts / "orrery.triage.json", events


def _analyze_with_harness(browser, events):
    organization = f"/api/orgs/{ALPHA}"
    events.clear()
    started = browser.post(organization + "/analyze", json={})
    assert started.status_code == 200 and started.json()["status"] == "started", started.text
    state = None

    def finished():
        nonlocal state
        if not any(event["step"] in {"complete", "error"} for event in events):
            return False
        state = browser.get(organization).raise_for_status().json()
        return state["job"] in {"done", "error"}

    assert eventually(finished)
    terminal = next(event for event in reversed(events) if event["step"] in {"complete", "error"})
    return state, terminal


@pytest.mark.parametrize("previous", [False, True], ids=["first-analysis", "previous-analysis"])
def test_an_answer_without_the_required_fields_is_not_stored_as_an_analysis(
    previous, trial_connections, A, local, tmp_path, monkeypatch,
):
    state, _ = local
    with _analysis_harness(A, local, tmp_path, monkeypatch) as (browser, script, events):
        if previous:
            script.write_bytes((ROOT / "app/agent/mock/orrery.triage.json").read_bytes())
            success, _ = _analyze_with_harness(browser, events)
            assert success["job"] == "done", success["jobError"]
            assert "The inventory is a starting point." in success["triage"]["answer"]
        old_org = state.orgs.doc(ALPHA, "org").read()
        old_analysis = state.orgs.doc(ALPHA, "triage").read()
        script.write_text(json.dumps({
            "answer": {"error": "Please return exactly one JSON object."},
            "calls": [{"tool": "list_files", "args": {}}],
        }), encoding="utf-8")

        result, terminal = _analyze_with_harness(browser, events)
        assert result["job"] == "error"
        assert result["jobError"]
        started = next(event["started_at"] for event in events if event["step"] == "start")
        assert started and result["jobStartedAt"] == terminal["started_at"] == started
        if previous:
            assert result["jobStartedAt"] != success["jobStartedAt"]
        assert result["jobStopPending"] is False
        assert (terminal["step"], terminal["code"], terminal["error"]) == (
            "error", "output_invalid", result["jobError"],
        )
        assert sum(event.get("kind") == "tool" and event.get("tool") == "list_files" for event in events) >= 2
        assert state.orgs.doc(ALPHA, "org").read() == old_org
        assert state.orgs.doc(ALPHA, "triage").read() == old_analysis
        assert bool(result["triage"]) == previous


def test_a_turn_cut_for_length_is_reported_as_cut(trial_connections, A, local, tmp_path, monkeypatch):
    with _analysis_harness(A, local, tmp_path, monkeypatch, "max_tokens") as (browser, script, events):
        script.write_text(json.dumps({"answer": '{"organization":', "calls": []}), encoding="utf-8")
        result, terminal = _analyze_with_harness(browser, events)
        assert result["job"] == "error"
        assert result["triage"] is None
        assert terminal["step"] == "error" and terminal["code"] == "output_cut"
        expected = ("The answer stopped at the model's context or output limit. "
                    "Give the model a larger context (docs/LOCAL_TRIAL.md) and analyze again.")
        assert result["jobError"] == terminal["error"] == expected
