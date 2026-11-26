"""TW13 launcher tests: no installs, real services, or harness processes."""
import importlib.util
import io
import json
from pathlib import Path
import sys
import urllib.error

import pytest

ROOT = Path(__file__).resolve().parents[1]


def unexpected(what):
    def fail(*args, **kwargs):
        pytest.fail(f"unexpected {what}")
    return fail


@pytest.fixture
def trial(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("orrery_tw13_start", ROOT / "app/launcher/start.py")
    start = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, spec.name, start)
    spec.loader.exec_module(start)
    data = tmp_path / "trial"
    monkeypatch.setenv("ORRERY_DATA_DIR", str(data))
    monkeypatch.delenv("ORRERY_HOST", raising=False)
    monkeypatch.setenv("LAB_UPDATE_CATALOG_BASE_URL", "http://localhost:9999")
    if team := sys.modules.get("team_updates"):
        monkeypatch.setattr(team, "configure_process", unexpected("team configuration"))
    for name in ("inspect", "program", "run_update", "local"):
        monkeypatch.setattr(start, name, unexpected(name))
    if start._platform.find_integration(start.REPO):
        monkeypatch.setattr(start.report(), "bring_data_up_to_date", unexpected("launcher data migration"))
    monkeypatch.setattr(start._trial, "node_tools", lambda start: ((24, 2, 0), "npm", "11.2.0"))
    monkeypatch.setattr(start, "listening", lambda port: None)
    monkeypatch.setattr(start, "can_make_venv", lambda: True)
    monkeypatch.setattr(start, "Child", unexpected("real child process"))
    monkeypatch.setattr(start.Launcher, "packages", unexpected("package installation"))
    monkeypatch.setattr(start._windows_processes, "open_app_window", unexpected("browser launch"))
    monkeypatch.setattr(start._trial._LINK_OPENER, "open", unexpected("real HTTP call"))
    monkeypatch.setattr(start.signal, "signal", lambda *args: None)
    logs = []

    class Console(start.Console):
        def open_log(self, path):
            super().open_log(path)
            logs.append(self.log)

    monkeypatch.setattr(start, "Console", Console)
    yield start, data
    for log in logs:
        log.close()


def set_choice(data, backend):
    identity = data / "identity"
    identity.mkdir(parents=True)
    (identity / "backend.json").write_text(json.dumps({"backend": backend}), encoding="utf-8")


def test_trial_check_leaves_no_files_and_does_not_use_the_platform(trial, capsys, monkeypatch):
    start, data = trial
    monkeypatch.setattr(start, "updater", unexpected("connected launcher"))
    assert start.main(["--backend", "none", "--check"]) == 0
    out = capsys.readouterr().out
    assert out.splitlines()[:2] == ["Orrery: local trial, no platform, no agent connected: agent replies are mock text",
                                    "Not protected: do not enter real or confidential data."]
    assert "Nothing was changed." in out and "Server ready:" not in out
    assert not data.exists()


def test_a_copy_without_integrations_checks_the_mock_and_refuses_platform(trial, tmp_path, monkeypatch, capsys):
    start, data = trial
    monkeypatch.setattr(start, "REPO", tmp_path)

    assert start.main(["--check"]) == 0
    assert "Orrery: local trial, no platform, no agent connected: agent replies are mock text" in capsys.readouterr().out
    assert start.main(["--backend", "platform", "--check"]) != 0
    assert start._trial.NO_INTEGRATION in capsys.readouterr().err
    assert not data.exists()


def test_help_without_integrations_lists_only_the_standalone_options(trial, tmp_path, monkeypatch, capsys):
    start, _ = trial
    monkeypatch.setattr(start, "REPO", tmp_path)
    with pytest.raises(SystemExit) as exit_status:
        start.main(["--help"])
    assert exit_status.value.code == 0
    help_text = capsys.readouterr().out
    assert "--backend" in help_text and "--harness" in help_text
    assert "{none,acp}" in help_text
    assert "--gateway" not in help_text and "--update" not in help_text


@pytest.mark.parametrize(("args", "reason"), [
    (["--backend", "none", "--harness", "opencode"], "Only the acp backend"),
    (["--backend", "acp"], "needs a harness profile"),
])
def test_conflicting_flags_fail_before_side_effects(trial, capsys, args, reason):
    start, data = trial
    assert start.main(args) == 1
    assert reason in capsys.readouterr().err
    assert not data.exists()


def test_an_unknown_trial_option_is_refused_before_side_effects(trial, capsys):
    start, data = trial
    with pytest.raises(SystemExit) as exit_status:
        start.main(["--backend", "none", "--unknown-option"])
    assert exit_status.value.code == 2
    assert "unrecognized arguments: --unknown-option" in capsys.readouterr().err
    assert not data.exists()


@pytest.mark.parametrize("existing", ["platform", "legacy", "invalid"])
def test_none_refuses_saved_platform_and_unmarked_old_data(trial, capsys, existing):
    start, data = trial
    if existing == "platform":
        set_choice(data, "platform")
    else:
        identity = data / "identity"
        identity.mkdir(parents=True)
        name = "config.json" if existing == "legacy" else "backend.json"
        (identity / name).write_text("not a backend choice", encoding="utf-8")
    before = {p.name: p.read_bytes() for p in (data / "identity").iterdir()}
    assert start.main(["--backend", "none"]) == 1
    expected = "saved backend is invalid" if existing == "invalid" else "belongs to a platform installation"
    assert expected in capsys.readouterr().err
    assert list(data.iterdir()) == [data / "identity"]
    assert {p.name: p.read_bytes() for p in (data / "identity").iterdir()} == before


@pytest.mark.parametrize("marked", [False, True])
def test_platform_cannot_open_an_existing_trial(trial, capsys, marked):
    start, data = trial
    if marked:
        set_choice(data, "none")
    else:
        (data / "trial").mkdir(parents=True)
    assert start.main(["--backend", "platform"]) == 1
    if marked:
        expected = "holds a local trial" if start._platform.find_integration(start.REPO) else start._trial.NO_INTEGRATION
    else:
        expected = "holds trial data but has no saved backend"
    assert expected in capsys.readouterr().err
    assert list(data.iterdir()) == [data / ("identity" if marked else "trial")]


def test_trial_refuses_non_loopback_and_occupied_port_without_writing(trial, monkeypatch, capsys):
    start, data = trial
    with monkeypatch.context() as patch:
        patch.setenv("ORRERY_HOST", "0.0.0.0")
        assert start.main(["--backend", "none"]) == 1
    assert "listens on this computer only" in capsys.readouterr().err
    monkeypatch.setattr(start, "listening", lambda port: "127.0.0.1" if port == 5173 else None)
    assert start.main(["--backend", "none"]) == 1
    assert "Port 5173 is in use" in capsys.readouterr().out
    assert not data.exists()


def test_harness_path_is_saved_and_reused_without_executing_it(trial, tmp_path, monkeypatch, capsys):
    start, data = trial
    profile = tmp_path / "trial harness.json"
    profile.write_bytes((ROOT / "vendor/agent_backend_switch/agent_backend_switch/profiles/opencode.json").read_bytes())
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(start.Launcher, "packages", lambda self, st: None)
    assert start.main(["--backend", "acp", "--harness", profile.name, "--setup-only"]) == 0
    saved = data / "identity/backend.json"
    assert json.loads(saved.read_bytes()) == {"backend": "acp", "harness": str(profile), "ports": {}}
    capsys.readouterr()
    assert start.main(["--check"]) == 0
    assert "Orrery: local trial, no platform, ACP harness:" in capsys.readouterr().out
    assert start.main(["--backend", "none", "--setup-only"]) == 0
    assert json.loads(saved.read_bytes()) == {"backend": "none", "harness": None, "ports": {}}


@pytest.mark.parametrize("finish", ["stop", "interrupt", "missing route"])
def test_saved_none_prints_the_link_after_readiness_then_stops_owned_children(trial, monkeypatch, capsys, finish):
    start, data = trial
    set_choice(data, "none")
    (data / "identity/cli-key").write_text("test-cli-bearer", encoding="utf-8")
    saved = data / "identity/backend.json"
    before = saved.read_bytes(), saved.stat().st_mtime_ns
    for var in ("ORRERY_MCP_URL", "ORRERY_API"):
        monkeypatch.setenv(var, "https://example.test")
    events = []

    class Child:
        def __init__(self, name, cmd, *, cwd, env, **kw):
            self.name = name
            assert cmd[cmd.index("--host") + 1] == "127.0.0.1"
            assert env["ORRERY_DATA_DIR"] == str(data)
            assert env["ORRERY_MCP_URL"] == start.ORRERY_URL + "/mcp/"
            assert env["ORRERY_API"] == start.ORRERY_URL
            assert env["LAB_LOCAL_UPDATES"] == "0"
            if name == "web":
                assert cwd == start.WEB_DIR and "--strictPort" in cmd
            events.append(f"start {name}")

        def running(self):
            return True

        def stop(self):
            events.append(f"stop {self.name}")

    def ready(self, svc, timeout):
        if svc.name == "orrery":
            platform_health = '{"chain": {}, "backend": {"ok": true}}'
            trial_health = '{"chain": {}, "backend": {"ok": true, "state": "trial"}}'
            unready = '{"chain": {}, "backend": {"ok": false, "state": "trial"}}'
            no_chain = '{"backend": {"ok": true, "state": "trial"}}'
            assert not svc.identify(200, platform_health)
            assert not svc.identify(200, unready) and not svc.identify(200, no_chain)
            assert svc.identify(200, trial_health)
            assert start.is_orrery(200, platform_health) and not start.is_orrery(200, trial_health)
        events.append(f"ready {svc.name}")

    link = start.WEB_URL + "/api/trial/open?key=test-once"

    def issue(req, *, timeout):
        assert req.full_url == start.ORRERY_URL + "/api/trial/link"
        assert req.get_method() == "POST"
        assert req.get_header("Authorization") == "Bearer test-cli-bearer"
        assert req.get_header("Content-type") == "application/json"
        assert json.loads(req.data) == {"web_url": start.WEB_URL}
        assert timeout > 0
        events.append("issue link")
        if finish == "missing route":
            raise urllib.error.HTTPError(req.full_url, 404, "Not Found", {}, None)
        return io.BytesIO(json.dumps({"url": link}).encode())


    def stop_asked(self, watched):
        assert [child.name for child in watched] == ["orrery", "web"]
        if finish == "interrupt":
            raise KeyboardInterrupt
        return True

    def open_browser(url):
        assert url == link
        events.append("open browser")
        return True

    monkeypatch.setattr(start, "Child", Child)
    monkeypatch.setattr(start.Launcher, "packages", lambda self, st: events.append("packages"))
    monkeypatch.setattr(start.Launcher, "wait_ready", ready)
    monkeypatch.setattr(start._trial._LINK_OPENER, "open", issue)
    monkeypatch.setattr(start, "updater", unexpected("connected launcher"))
    monkeypatch.setattr(start._trial_launcher.TrialLaunched, "stop_asked", stop_asked)
    interrupt = finish == "interrupt"
    if interrupt:
        monkeypatch.setattr(start, "browser_possible", lambda: True)
        monkeypatch.setattr(start._windows_processes, "open_app_window", open_browser)
    assert start.main([] if interrupt else ["--no-browser"]) == (1 if finish == "missing route" else 0)
    expected_events = ["packages", "start orrery", "ready orrery", "start web", "ready web", "issue link"]
    assert events == expected_events + (["open browser"] if interrupt else []) + ["stop web", "stop orrery"]
    lines = capsys.readouterr().out.splitlines()
    assert lines[:5] == [
        "Orrery: local trial, no platform, no agent connected: agent replies are mock text",
        "Not protected: do not enter real or confidential data.",
        f"Data: {data}", f"Server ready: {start.ORRERY_URL}", f"Web ready: {start.WEB_URL}",
    ]
    if finish == "missing route":
        assert any("HTTP 404" in line for line in lines) and link not in lines
    else:
        assert lines[5:8] == ["Open this link to begin (it works once, in one browser):", link,
                              "Press Ctrl+C to stop Orrery."]
    log = (data / "logs/start.log").read_text(encoding="utf-8")
    assert "test-once" not in log and "test-cli-bearer" not in log
    assert (saved.read_bytes(), saved.stat().st_mtime_ns) == before


def test_link_errors_do_not_print_a_key_or_follow_redirects(trial, monkeypatch):
    start, data = trial
    (data / "identity").mkdir(parents=True)
    (data / "identity/cli-key").write_text("test-cli-bearer", encoding="utf-8")
    trial_api = start._trial
    assert trial_api._NoRedirect().redirect_request(None, None, 307, "", {}, "https://example.test") is None

    for url in (None, "http://example.test/api/trial/open?key=test-once",
                "\x1b" + start.WEB_URL + "/api/trial/open?key=test-once"):
        def reply(req, *, timeout):
            if url is None:
                raise urllib.error.HTTPError(req.full_url, 307, "test-cli-bearer", {}, None)
            return io.BytesIO(json.dumps({"url": url}).encode())

        reason = "HTTP 307" if url is None else "local web origin"
        monkeypatch.setattr(trial_api._LINK_OPENER, "open", reply)
        with pytest.raises(ValueError, match=reason) as error:
            trial_api._browser_link(data, start.ORRERY_URL, start.WEB_URL)
        assert "test-cli-bearer" not in str(error.value) and "test-once" not in str(error.value)


def test_trial_stop_uses_only_its_launcher_record(trial, monkeypatch):
    start, data = trial
    set_choice(data, "none")
    monkeypatch.setattr(start, "updater", unexpected("connected launcher"))
    team = start._trial_launcher
    team.atomic_json(data / "start/launcher.json", {"pid": 123})
    running = iter((True, False))

    def owns(folder, pid):
        assert (folder, pid) == (data / "start", 123)
        return next(running)

    monkeypatch.setattr(team, "runs_app", owns)
    assert start.main(["--stop"]) == 0
    assert team.read_json(data / "start/stop.json")["now"] is True
