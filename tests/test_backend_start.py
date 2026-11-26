"""TW11: a saved backend choice governs startup and the real named chat path."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
from runpy import run_path
import socket
import subprocess
import sys
from threading import Thread
from types import SimpleNamespace

import httpx
import pytest
import uvicorn

from conftest import WAIT, eventually, make_org
from ports_support import ports

ROOT = Path(__file__).resolve().parents[1]
RUN = ROOT / "app/server/run.py"
SOURCES = [str(ROOT / "app" / "core"), str(ROOT / "vendor" / "agent_backend_switch")]


def test_run_refuses_to_start_without_a_backend_choice(tmp_path, monkeypatch, caplog):
    # Use the candidate's sources even when this selector is run without A.
    monkeypatch.setattr(sys, "path", [*SOURCES, str(RUN.parent), *sys.path])
    from agent_backend_switch.backend import BackendNotChosen
    from orrery import steps

    data = tmp_path / "unclaimed"
    attempted = []
    monkeypatch.setenv("ORRERY_DATA_DIR", str(data))
    monkeypatch.delenv("ORRERY_MCP_URL", raising=False)
    monkeypatch.setattr(sys, "argv", [str(RUN), "--host", "127.0.0.1"])
    monkeypatch.setattr(steps, "bring_up_to_date", lambda *a, **kw: attempted.append("migration"))
    monkeypatch.setattr(uvicorn, "run", lambda *a, **kw: attempted.append("listener"))

    try:
        run_path(str(RUN), run_name="__main__")
    except SystemExit as stopped:
        assert stopped.code == 1
    else:
        pytest.fail(f"run.py did not refuse the missing backend choice; reached {attempted}")

    assert str(BackendNotChosen()) in caplog.text
    assert not attempted, "a missing choice must refuse before migration or listening"
    assert not data.exists()


def test_asgi_import_refuses_before_creating_data_without_a_backend_choice(tmp_path, monkeypatch):
    from orrery.backend import NOT_CHOSEN

    data = tmp_path / "unclaimed"
    monkeypatch.setenv("ORRERY_DATA_DIR", str(data))
    paths = [*SOURCES, str(RUN.parent), os.environ.get("PYTHONPATH", "")]
    monkeypatch.setenv("PYTHONPATH", os.pathsep.join(path for path in paths if path))
    imported = subprocess.run([sys.executable, "-B", "-c", "import orrery.app"],
                              cwd=ROOT, capture_output=True, text=True, timeout=30)
    assert imported.returncode != 0
    assert NOT_CHOSEN in imported.stderr
    assert not data.exists()


def test_trial_refuses_a_non_loopback_address(tmp_path, monkeypatch, caplog):
    from agent_backend_switch.backend import BackendChoice, write
    from orrery import steps

    data = tmp_path / "trial"
    write(data / "identity", BackendChoice("none"))
    monkeypatch.setenv("ORRERY_DATA_DIR", str(data))
    monkeypatch.setenv("ORRERY_MCP_URL", "http://127.0.0.1:8787/mcp/")
    monkeypatch.setattr(sys, "argv", [str(RUN), "--host", "0.0.0.0"])
    monkeypatch.setattr(steps, "bring_up_to_date", lambda *a, **kw: pytest.fail("trial migration started"))
    monkeypatch.setattr(uvicorn, "run", lambda *a, **kw: pytest.fail("trial listener started"))
    with pytest.raises(SystemExit) as stopped:
        run_path(str(RUN), run_name="__main__")
    assert stopped.value.code == 1
    assert "listens on this computer only (127.0.0.1 or ::1)" in caplog.text


@contextmanager
def _serve_trial(A, monkeypatch, *, public_sources=False):
    """Use the real lifespan and mounted MCP on one test-owned loopback socket."""
    async def stay_offline():
        pass

    with monkeypatch.context() as startup, socket.socket() as listener:
        if not public_sources:
            startup.setenv("ORRERY_FEED_REFRESH_MINUTES", "0")
            startup.setattr(A.S.monitor, "run", stay_offline)
        for port in ports():
            try:
                listener.bind(("127.0.0.1", port))
            except OSError:
                continue
            break
        else:
            pytest.fail("no loopback port available in ORRERY_TEST_PORTS")
        listener.listen()
        listener.setblocking(False)
        base_url = f"http://127.0.0.1:{port}"
        monkeypatch.setenv("ORRERY_MCP_URL", base_url + "/mcp/")
        monkeypatch.setenv("no_proxy", "127.0.0.1,localhost")
        server = uvicorn.Server(uvicorn.Config(A.app, lifespan="on", loop="asyncio", access_log=False,
                                                timeout_graceful_shutdown=5))
        worker = Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
        worker.start()
        try:
            assert eventually(lambda: server.started or not worker.is_alive()) and server.started, (
                "the real Orrery app did not start with the saved backend none choice; see lifespan log")
            yield base_url
        finally:
            server.should_exit = True
            worker.join(WAIT)
            assert not worker.is_alive(), "the Orrery loopback listener did not shut down"


@contextmanager
def grant_free_browser(A, browser, oid, monkeypatch, who=None):
    """Give an httpx.Client or TestClient a grant-free session for a test workspace.

    In the trial it opens the one-time local link, selects the workspace and applies CSRF; with an
    integration's simulated sessions it keeps creating that session. The URL comes from browser.base_url.
    """
    from orrery import access

    sessions = A.S.sessions
    cookie = A.S.cookies.name(access.COOKIE)
    if isinstance(sessions, access.TrialSessions):
        monkeypatch.setitem(sessions.organizations, oid, {"alias": oid, "name": oid})
        link = sessions.binding.issue_link(str(browser.base_url))
        assert browser.get(link, follow_redirects=False).status_code == 302
        sid = browser.cookies.get(cookie)
        assert sid
        sessions.select(sid, oid)
        browser.headers["x-orrery-csrf"] = sessions.binding.csrf(sid)
        yield browser
    else:
        sid, session = sessions.create(who or {"sub": "local-trial-user", "name": "Local trial user",
                                               "operator": False, "org": oid, "grant": None})
        browser.cookies.set(cookie, sid)
        browser.headers["x-orrery-csrf"] = session["csrf"]
        try:
            yield browser
        finally:
            sessions.drop(sid)


@contextmanager
def trial_browser(A, url, oid, monkeypatch):
    """Open a browser session for a test workspace through the running server."""
    with httpx.Client(base_url=url, trust_env=False) as browser:
        with grant_free_browser(A, browser, oid, monkeypatch):
            yield browser


def test_saved_backend_none_serves_a_real_orrery_chat_turn(A, tmp_path, monkeypatch):
    from orrery.mcp_tools import McpApp
    from orrery.task_lifecycle import TaskLifecycle

    state = A.S  # the existing app fixture keeps the Gateway and models out of reach
    monkeypatch.setenv("ORRERY_DATA_DIR", str(A.STATE_DIR))
    choice = A.STATE_DIR / "identity/backend.json"
    previous = choice.read_bytes() if choice.exists() else None
    choice.write_text(json.dumps({"backend": "none"}), encoding="utf-8")
    try:
        # A is shared across the pytest session. Give this lifespan its own single-use MCP manager
        # without replacing the mounted app or its dispatch, and don't leave the task lifecycle drained.
        monkeypatch.setattr(A.MCP, "manager", McpApp().manager)
        monkeypatch.setattr(state, "task_lifecycle", TaskLifecycle())
        monkeypatch.setattr(state.monitor, "hooks", list(state.monitor.hooks))

        async def no_background_polling():
            pass

        def no_feed_download(*args, **kwargs):
            raise OSError("public feed downloads are disabled in this test")

        monkeypatch.setattr(state.monitor, "run", no_background_polling)
        monkeypatch.setattr(A.retries, "run", no_background_polling)
        monkeypatch.setenv("ORRERY_FEED_REFRESH_MINUTES", "0")
        monkeypatch.setattr(state.intel.cache, "get", no_feed_download)
        publication = []
        monkeypatch.setattr(state, "request_sync", lambda: publication.append(state.publishing))
        # The scripted tool reads the team's local analysis, not the Gateway's shared catalogue.
        monkeypatch.setattr(state, "view", lambda member: SimpleNamespace(
            items={}, search=lambda *a, **kw: [], related=lambda *a, **kw: []))
        orgs = tmp_path / "orgs"
        orgs.mkdir()
        monkeypatch.setattr(state.orgs, "root", orgs)
        oid = make_org(A, "TW11 local chat")
        state.orgs.doc(oid, "triage").write({"assessments": [
            {"id": "A1", "title": "Check the first record", "priority": "P2"},
            {"id": "A2", "title": "Check the second record", "priority": "P2"},
        ]})
        expected = json.loads((ROOT / "app/agent/mock/orrery.chat.json").read_text(encoding="utf-8"))["answer"]["answer"]

        with _serve_trial(A, monkeypatch) as base_url, trial_browser(A, base_url, oid, monkeypatch) as browser:
            assert publication == [True]
            key = f"org:{oid}"
            started = browser.post("/api/chat", json={"key": key, "message": "What should we look at first?"})
            assert started.status_code == 200, started.text
            assert started.json()["started"] is True
            scope = {"key": key, "conversation": started.json()["conversation"]["id"]}
            history = {}

            def finished():
                response = browser.get("/api/chat", params=scope)
                assert response.status_code == 200, response.text
                history.update(response.json())
                return not history["running"] and bool(history["turns"])

            assert eventually(finished), f"the backend none turn did not finish: {history}"
            turn, = history["turns"]
            assert turn["status"] == "done", f"saved backend none did not answer: {turn}"
            assert turn["answer"] == expected
            assert turn["task_id"] and turn["context_id"]
            assert turn["calls"] == {"analysis": 1}
            observation, = [step for step in turn["steps"]
                            if step["kind"] == "observation" and step.get("tool") == "analysis"]
            assert observation["ok"] is True and observation["summary"] == "2 findings", observation
    finally:
        if previous is None:
            choice.unlink(missing_ok=True)
        else:
            choice.write_bytes(previous)
