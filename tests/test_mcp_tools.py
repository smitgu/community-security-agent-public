"""Orrery's MCP catalog includes tool schemas. Connected calls use a live task handle and
its subject. Trial calls use the attached local task and its tool scope."""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app" / "server"))

import pytest  # noqa: E402
from conftest import platform_tests  # noqa: E402
from starlette.applications import Starlette  # noqa: E402
from starlette.routing import Mount  # noqa: E402
from starlette.testclient import TestClient  # noqa: E402

from risk_triage.agent import Run  # noqa: E402
from risk_triage.tools import Shared, Workspace, context  # noqa: E402

HEADERS = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}


@pytest.fixture
def subject_header():
    support = platform_tests()
    return support.MCP_SUBJECT_HEADER if support is not None else None


@pytest.fixture
def connected_subject_header(subject_header):
    if subject_header is None:
        pytest.skip("requires a platform integration")
    return subject_header


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("ORRERY_DATA_DIR", str(tmp_path))
    from orrery import mcp_tools
    from orrery.identity import mcp_token

    mcp = mcp_tools.McpApp()
    app = Starlette(routes=[Mount("/mcp", app=mcp)], lifespan=lambda _: mcp.run())
    with TestClient(app) as c:
        c.headers.update({**HEADERS, "Authorization": f"Bearer {mcp_token()}"})
        yield c


def rpc(client, method, params, headers=None):
    r = client.post("/mcp/", json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params}, headers=headers or {})
    assert r.status_code == 200, r.text
    return r.json()["result"]


def test_only_the_gateway_may_call(client):
    r = client.post("/mcp/", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}},
                    headers={"Authorization": "Bearer guessed"})
    assert r.status_code == 401


def test_the_server_names_orrerys_release_to_its_clients(client):
    from risk_triage import __version__

    info = rpc(client, "initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                      "clientInfo": {"name": "test", "version": "1"}})["serverInfo"]
    assert (info["name"], info["version"]) == ("orrery", __version__)


def test_every_tool_is_listed_with_its_schema(client):
    from orrery.agent_runner import catalog

    tools = {t["name"]: t for t in rpc(client, "tools/list", {})["tools"]}
    assert set(tools) == set(catalog())
    assert tools["read_file"]["inputSchema"]["required"] == ["path"]
    assert tools["record_review"]["inputSchema"]["properties"]["status"]["type"] == "string"


@pytest.mark.parametrize("subject", ["user:acct-k", "service:sample/orrery"])
def test_a_call_runs_in_the_task_of_its_handle_as_its_subject(client, connected_subject_header, subject):
    from agent_backend_switch import namespace
    from orrery.mcp_tools import HANDLES
    from orrery.agent_runner import catalog

    ws = Workspace({"a/b.txt": "one\ntwo\n"}, lambda a: None, lambda h: None, lambda t: [], lambda c: None, lambda c: c)
    c = context(ws, Shared([], lambda pk: []))
    events = []
    call = lambda handle, caller: json.loads(rpc(client, "tools/call", {
        "name": "read_file", "arguments": {"path": "a/b.txt"},
        "_meta": {namespace.meta_key("task-handle"): {"handle": handle, "task_id": "t1", "context_id": "c1"}}},
        headers={connected_subject_header: caller})["content"][0]["text"])
    with HANDLES.open("h-1", Run([catalog()["read_file"]], c, lambda kind, d: events.append(kind)), person=subject):
        assert "someone else" in call("h-1", "user:someone-else")["error"]
        assert call("h-1", subject)["text"].endswith("2  two")
        assert "ended" in call("h-2", subject)["error"]
    assert "ended" in call("h-1", subject)["error"]
    assert c.seen["lines"]["a/b.txt"] == {1, 2} and events == ["tool", "observation"]


@pytest.fixture
def trial_client(tmp_path, monkeypatch):
    monkeypatch.setenv("ORRERY_DATA_DIR", str(tmp_path))
    from orrery.mcp_tools import McpApp

    mcp = McpApp(local=lambda: True)
    app = Starlette(routes=[Mount("/mcp", app=mcp)], lifespan=lambda _: mcp.run())
    with TestClient(app, base_url="http://127.0.0.1", client=("127.0.0.1", 50000)) as c:
        c.headers.update(HEADERS)
        yield c


def test_trial_rejects_missing_and_invalid_context_tokens(trial_client):
    from orrery.identity import mcp_token

    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}
    for headers in ({}, {"Authorization": "Bearer guessed"}, {"Authorization": f"Bearer {mcp_token()}"}):
        r = trial_client.post("/mcp/", json=body, headers=headers)
        assert r.status_code == 401, r.text


def test_trial_uses_only_the_attached_context_and_its_tool_scope(trial_client, subject_header):
    from agent_backend_switch import namespace
    from orrery.agent_runner import catalog
    from orrery.mcp_tools import HANDLES

    def run(text):
        ws = Workspace({"a/b.txt": text}, lambda a: None, lambda h: None, lambda t: [], lambda c: None, lambda c: c)
        return Run([catalog()["read_file"]], context(ws, Shared([], lambda pk: [])), lambda kind, data: None)

    other_run = run("another task's text\n")
    with (
        HANDLES.open("trial-h", run("trial text\n"), person="user:trial", organization="trial-org"),
        HANDLES.open("unrelated-task", other_run, person="user:someone-else", organization="trial-org"),
    ):
        key = HANDLES.key_for("trial-h", "trial-agent", "trial-context")
        token = HANDLES.context(key, tools=frozenset({"read_file"}))
        headers = {
            "Authorization": f"Bearer {token}",
            subject_header or "X-Connected-Subject": "user:someone-else",
        }
        params = {"arguments": {"path": "a/b.txt"},
                  "_meta": {namespace.meta_key("task-handle"): {
                      "handle": "unrelated-task", "task_id": "t-other", "context_id": "c-other"}}}

        def call(name):
            result = rpc(trial_client, "tools/call", {"name": name, **params}, headers)
            return json.loads(result["content"][0]["text"])

        try:
            with HANDLES.attach(token, "trial-h"):
                # An SDK cache refresh during tools/call is not client discovery.
                assert "named agent" in call("not_in_the_catalog")["error"]
                assert not HANDLES.listed(token)
                tools = rpc(trial_client, "tools/list", {}, headers)["tools"]
                assert [tool["name"] for tool in tools] == ["read_file"]
                assert tools[0]["inputSchema"]["required"] == ["path"]
                assert HANDLES.listed(token)
                assert call("read_file")["text"].endswith("trial text")
                assert "named agent" in call("record_review")["error"]
                assert other_run.steps == 0

            body = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "read_file", **params}}
            r = trial_client.post("/mcp/", json=body, headers=headers)
            assert r.status_code == 401, r.text
        finally:
            HANDLES.discard(token)
