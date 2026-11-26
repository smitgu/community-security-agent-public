"""Orrery publishes fixed components and runs tools only through a live task handle."""
import json
from pathlib import Path

from test_mcp_tools import client, connected_subject_header, rpc, subject_header  # noqa: F401

ROOT = Path(__file__).resolve().parents[1]
DEFINITIONS = ROOT / "app" / "agent" / "definitions"
SKILLS = ROOT / "app" / "agent" / "skills"
AGENTS = {
    "triage", "triage-targeted", "disclosure-check", "audit", "chat", "chat-provider", "profile",
    "response-controls", "response-plan", "sharing", "supervision", "verification",
    "race-plain", "race-triage", "race-response", "judge", "attribute", "read-report", "model-check",
}


def test_agents_manifest_is_valid_and_complete():
    path = ROOT / "app/agent/definitions/manifest.json"
    assert path.is_file(), "Orrery must publish its named-agent manifest"
    from agent_backend_switch.components import check_definition, load_components
    from orrery.agent_runner import catalog
    from risk_triage import __version__

    manifest, agents, skills = load_components(ROOT, definitions=DEFINITIONS, skills=SKILLS)
    assert manifest["app"] == "orrery" and manifest["app_version"] == __version__
    assert set(agents) == {"orrery." + name for name in AGENTS}
    assert set(manifest["skills"]) == set(skills) and len(skills) == 15
    for name, definition in agents.items():
        assert definition["id"] == name and definition["version"] == "1.0.0"
        assert check_definition(definition, app="orrery", app_tools=catalog()) == [], name
        assert set(definition["instructions"]["skills"]) <= skills.keys(), name
        if definition["tools"]["app"]:
            assert definition["needs"] == {"task_handle": True}, name


def test_components_are_served_over_mcp(client):
    listed = rpc(client, "resources/list", {})["resources"]
    uris = {item["uri"] for item in listed}
    assert "components://manifest" in uris, "The real MCP server must expose the component manifest"
    from agent_backend_switch.components import load_components
    from risk_triage import __version__, limits

    expected, agents, skills = load_components(ROOT, definitions=DEFINITIONS, skills=SKILLS)
    expected.update(app_version=__version__, mcp={"timeout_seconds": limits.LLM_TIMEOUT})
    manifest = json.loads(rpc(client, "resources/read", {"uri": "components://manifest"})["contents"][0]["text"])
    assert manifest == expected
    assert set(manifest["agents"]) == {"orrery." + name for name in AGENTS}
    for name in manifest["agents"]:
        content = rpc(client, "resources/read", {"uri": "components://agents/" + name})["contents"][0]
        assert content["mimeType"] == "application/json" and json.loads(content["text"]) == agents[name]
    for name in manifest["skills"]:
        content = rpc(client, "resources/read", {"uri": "components://skills/" + name})["contents"][0]
        assert content["mimeType"] == "text/markdown" and content["text"] == skills[name]


def test_a_tool_call_reaches_only_the_run_of_its_handle(client, connected_subject_header):
    from orrery import mcp_tools
    assert hasattr(mcp_tools, "HANDLES"), "MCP calls must use the live task handle registry"
    from agent_backend_switch import namespace
    from orrery.agent_runner import catalog
    from risk_triage.agent import Run
    from risk_triage.tools import Shared, Workspace, context

    def run(text):
        workspace = Workspace({"note.txt": text}, lambda _: None, lambda _: None,
                              lambda _: [], lambda _: None, lambda value: value)
        return Run([catalog()["read_file"]], context(workspace, Shared([], lambda _: [])), lambda *_: None)

    def call(handle, person, name="read_file"):
        metadata = {} if handle is None else {namespace.meta_key("task-handle"): {
            "handle": handle, "task_id": "component-task", "context_id": "component-context"}}
        return rpc(client, "tools/call", {"name": name, "arguments": {"path": "note.txt"}, "_meta": metadata},
                   headers={connected_subject_header: person} if person is not None else {})

    first, second = run("first record"), run("second record")
    with mcp_tools.HANDLES.open("component-first", first, person="user:acct-k", organization="sample"):
        with mcp_tools.HANDLES.open("component-second", second, person="user:acct-j", organization="sample"):
            assert "someone else" in json.dumps(call("component-first", "user:acct-j"))
            assert "someone else" in json.dumps(call("component-first", None))
            assert first.steps == second.steps == 0
            assert "first record" in call("component-first", "user:acct-k")["content"][0]["text"]
            assert "second record" in call("component-second", "user:acct-j")["content"][0]["text"]
            refused = call("component-first", "user:acct-j")
            assert "first record" not in json.dumps(refused) and "someone else" in json.dumps(refused)
            assert "not one of this task" in json.dumps(call("component-first", "user:acct-k", "inventory"))
            assert first.steps == second.steps == 1
        assert "ended" in json.dumps(call("component-second", "user:acct-j"))
    assert "ended" in json.dumps(call("component-first", "user:acct-k"))
    assert "only inside" in json.dumps(call(None, "user:acct-k"))
    assert first.steps == second.steps == 1


def test_provider_chat_lists_no_organization_actions():
    path = ROOT / "app/agent/definitions/orrery.chat-provider.json"
    assert path.is_file(), "Provider chat must have its own fixed named-agent definition"
    from orrery.agent_actions import ORG_ACTIONS, PROVIDER_ACTIONS

    definition = json.loads(path.read_text(encoding="utf-8"))
    names = set(definition["tools"]["app"])
    assert names == {"advisory", "advisories", "threat_intel", "relations", "check_addresses", "resolve",
                     "shared_records", "inventory", "list_files", "read_file", "search_code", "workspace",
                     "open_needs", "need", *(tool.name for tool in PROVIDER_ACTIONS)}
    assert len(names) == 22 and {"inventory", "list_files", "read_file", "search_code"} <= names
    assert not names.intersection(tool.name for tool in ORG_ACTIONS)
    assert definition["instructions"]["skills"] == ["orrery-guide", "orrery-chat-provider"]


def test_the_self_registration_is_gone():
    files = list((ROOT / "app/server").rglob("*.py"))
    old = {path.relative_to(ROOT).as_posix(): value for path in files
           for value in ("upsert_server", "def registration(", "SESSION_META", "def upsert_asset(")
           if value in path.read_text(encoding="utf-8")}
    assert not old, old
