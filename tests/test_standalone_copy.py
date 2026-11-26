"""Start Orrery and open a local session from a copy without an integration."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import secrets
import shutil
import subprocess
import sys
import time

import httpx
import pytest

from conftest import WAIT
from ports_support import free_port

ROOT = Path(__file__).resolve().parents[1]
REFUSAL = "This copy has no platform integration: use --backend none, or --backend acp with your own agent."
LOAD_START = """
import importlib.util
import sys

spec = importlib.util.spec_from_file_location("orrery_standalone_start", "app/launcher/start.py")
start = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = start
spec.loader.exec_module(start)
"""
SETUP = LOAD_START + """
start.can_make_venv = lambda: True
start.Launcher.packages = lambda self, state: None
start._trial.node_tools = lambda _: ((24, 2, 0), "npm", "11.2.0")
raise SystemExit(start.main(["--backend", "none", "--setup-only"]))
"""
START_ON_TEST_PORT = LOAD_START + """
start.ORRERY_URL = start.WEB_URL = sys.argv[1]
raise SystemExit(start.main(sys.argv[2:]))
"""
SERVER = (
    "import functools, os, runpy, uvicorn; "
    "runpy.run_path('app/launcher/scripts/trial_launcher.py')['TrialLaunched'](os.environ['ORRERY_DATA_DIR']); "
    "uvicorn.run = functools.partial(uvicorn.run, access_log=False); "
    "runpy.run_path('app/server/run.py', run_name='__main__')"
)


def _copy(root: Path) -> None:
    root.mkdir()
    for name in ("start.py", "pyproject.toml"):
        shutil.copyfile(ROOT / name, root / name)
    (root / "app" / "launcher").mkdir(parents=True)
    shutil.copyfile(ROOT / "app/launcher/start.py", root / "app/launcher/start.py")
    ignore = shutil.ignore_patterns("__pycache__", "*.egg-info", "setup_identity.py")
    for name in ("app/core", "app/agent", "app/data", "app/launcher/scripts", "app/server", "vendor",
                 "samples/organizations", "samples/scenarios"):
        shutil.copytree(ROOT / name, root / name, ignore=ignore)


@pytest.fixture
def standalone(tmp_path, monkeypatch):
    source, data = tmp_path / "source", tmp_path / "installation"
    _copy(source)
    monkeypatch.setenv("ORRERY_DATA_DIR", str(data))
    monkeypatch.setenv("ORRERY_FEED_REFRESH_MINUTES", "0")
    monkeypatch.delenv("ORRERY_HOST", raising=False)
    roots = (source / "app/core", source / "vendor/agent_backend_switch", source / "app/server")
    env = {**os.environ, "PYTHONPATH": os.pathsep.join((*map(str, roots), os.environ.get("PYTHONPATH", "")))}
    launcher = {"cwd": source, "env": env, "capture_output": True, "encoding": "utf-8", "timeout": WAIT,
                "creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)}
    return data, launcher


def _setup(data, launcher):
    # The test already has the Python dependencies and starts only the server.
    selected = subprocess.run([sys.executable, "-B", "-c", SETUP], **launcher)
    assert selected.returncode == 0, selected.stdout + selected.stderr
    assert "Orrery: local trial, no platform, no agent connected: agent replies are mock text" in selected.stdout
    assert json.loads((data / "identity/backend.json").read_text(encoding="utf-8"))["backend"] == "none"


@contextmanager
def _running_trial(launcher, tmp_path):
    port = free_port()
    origin = f"http://127.0.0.1:{port}"
    env = {**launcher["env"], "ORRERY_PUBLIC_URL": origin, "ORRERY_MCP_URL": origin + "/mcp/"}
    log_path = tmp_path / "server.log"
    with log_path.open("wb") as log, subprocess.Popen(
        [sys.executable, "-B", "-c", SERVER, "--host", "127.0.0.1", "--port", str(port)],
        cwd=launcher["cwd"], env=env, stdout=log, stderr=subprocess.STDOUT,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    ) as server, httpx.Client(base_url=origin, trust_env=False, timeout=5) as browser:
        try:
            deadline = time.monotonic() + WAIT
            while time.monotonic() < deadline and server.poll() is None:
                try:
                    health = browser.get("/api/health").raise_for_status().json()
                except httpx.HTTPError:
                    time.sleep(0.1)
                    continue
                if health.get("trial"):
                    assert health["backend"] == {"ok": True, "state": "trial", "version": None, "compatible": None}
                    assert {field for field, value in health.items() if value == health["backend"]} == {"backend"}
                    break
                time.sleep(0.1)
            else:
                pytest.fail(log_path.read_text(encoding="utf-8", errors="replace"))

            yield browser, origin
        finally:
            if server.poll() is None:
                server.terminate()
                server.wait(timeout=20)


def test_a_copy_without_integrations_runs_the_trial_and_says_it_has_no_platform_integration(standalone, tmp_path):
    data, launcher = standalone
    refused = subprocess.run([sys.executable, "-B", "start.py", "--backend", "platform", "--check"], **launcher)
    assert refused.returncode == 1
    assert REFUSAL in refused.stderr
    assert not data.exists()
    _setup(data, launcher)
    with _running_trial(launcher, tmp_path) as (browser, origin):
        assert browser.get("/api/meta").status_code == 401
        assert browser.get("/api/backend").status_code == 401
        cli_key = (data / "identity/cli-key").read_text(encoding="utf-8").strip()
        issued = browser.post("/api/trial/link", json={"web_url": origin},
                              headers={"Authorization": f"Bearer {cli_key}"})
        assert issued.status_code == 200
        assert browser.get(issued.json()["url"]).status_code == 302
        assert browser.get("/api/auth/session").json()["signedIn"] is True
        meta = browser.get("/api/meta").raise_for_status().json()
        assert meta["backend"]["state"] == "trial"
        assert {field for field, value in meta.items() if value == meta["backend"]} == {"backend"}
        status = browser.get("/api/backend").raise_for_status().json()
        assert status["health"] == {"ok": True, "state": "trial", "trial": True}
        assert status["agent"] is None
        assert browser.get("/api/local-updates").status_code == 404


def test_start_on_a_running_trial_prints_a_new_link(standalone, tmp_path):
    data, launcher = standalone
    _setup(data, launcher)
    with _running_trial(launcher, tmp_path) as (browser, origin):
        record = (data / "start/launcher.json").read_bytes()
        command = [sys.executable, "-B", "-c", START_ON_TEST_PORT, origin, "--no-browser"]

        def repeat_start():
            repeat = subprocess.run(command, **launcher)
            assert repeat.returncode == 0, repeat.stderr
            lines = repeat.stdout.splitlines()
            assert lines[0] == "Orrery is already running from this data folder."
            assert lines[1] == "Open this link to begin (it works once, in one browser):"
            assert lines[3].endswith(" start.py --stop.") and "app/launcher" not in lines[3]
            return lines[2]

        first = repeat_start()
        opened = browser.get(first)
        assert (opened.status_code, opened.headers["location"]) == (302, "/")
        second = repeat_start()
        assert first != second
        assert (data / "start/launcher.json").read_bytes() == record

        foreign = tmp_path / "foreign"
        for name in ("start", "identity"):
            (foreign / name).mkdir(parents=True)
        (foreign / "start/launcher.json").write_bytes(record)
        (foreign / "identity/backend.json").write_bytes((data / "identity/backend.json").read_bytes())
        (foreign / "identity/cli-key").write_text(secrets.token_urlsafe(), encoding="utf-8")
        other_launcher = {**launcher, "env": {**launcher["env"], "ORRERY_DATA_DIR": str(foreign)}}
        refused = subprocess.run(command, **other_launcher)
        assert refused.returncode == 1
        assert f"Port {origin.rsplit(':', 1)[1]} is in use. Stop what is using it, then try again." in refused.stdout

        with httpx.Client(base_url=origin, trust_env=False, timeout=5) as other_browser:
            reused = other_browser.get(first)
            assert (reused.status_code, reused.headers["location"]) == (302, "/?trial_link=used")
            assert not other_browser.get("/api/auth/session").json()["signedIn"]
            assert other_browser.get(second).headers["location"] == "/"
            assert other_browser.get("/api/auth/session").json()["signedIn"]
        assert browser.get(first).headers["location"] == "/"
        assert browser.get("/api/auth/session").json()["signedIn"]
        log = (data / "logs/start.log").read_text(encoding="utf-8")
        assert first not in log and second not in log
