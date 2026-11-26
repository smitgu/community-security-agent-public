"""The two triage entry points reach their fixed names through the actual SDK."""
import copy
import json
from contextlib import contextmanager

import pytest


@contextmanager
def peer_clients(agents):
    """Real SDK transports to the outside reference peer, with owned cleanup."""
    from agent_backend_switch.conformance.fake_platform import FakePlatform
    from agent_backend_switch.tasks import TaskClient
    from risk_triage.llm import AgentClient

    with FakePlatform(agents) as peer:
        clients = {}

        def client(person="member", organization=None, model=None):
            key = (person, organization)
            if key not in clients:
                clients[key] = TaskClient(peer.base_url, lambda: peer.token(person), agents=agents)
            wrapper = AgentClient(clients[key], person="user:" + person, organization=organization)
            wrapper.model = model
            return wrapper

        try:
            yield peer, client
        finally:
            for raw in clients.values():
                raw.close()


def task_input(peer, call):
    """Read the original message through the peer's public Task HTTP route."""
    import httpx
    from urllib.parse import quote

    route = "/a2a/v1/" + quote(call["tenant"], safe="") + "/tasks/" + quote(call["task_id"], safe="")
    response = httpx.get(peer.base_url + route,
                        headers={"Authorization": "Bearer " + peer.token(call["person"]), "A2A-Version": "1.0"},
                        trust_env=False, timeout=10)
    response.raise_for_status()
    parts = response.json()["history"][0]["parts"]
    return "\n".join(part["text"] for part in parts if "text" in part), [part["data"] for part in parts if "data" in part]


@pytest.mark.parametrize("targeted", [False, True])
def test_triage_entry_points_use_their_named_definition(targeted):
    from agent_backend_switch.conformance.fake_platform import FakePlatform, Script
    from agent_backend_switch.tasks import TaskClient
    from risk_triage.agent_triage import run_agent_triage, run_targeted_triage
    from risk_triage.llm import AgentClient
    from risk_triage.model import OrgContext
    from risk_triage.tools import Shared, Workspace

    name = "orrery.triage-targeted" if targeted else "orrery.triage"
    answer = {"answer": "Finished.", "components": [], "findings": [], "chokepoints": [], "requests": []}
    data = {"collections": ["shared-records", "member-records"], "graph": "shared-graph"}
    original = copy.deepcopy(data)
    workspace = Workspace({}, lambda _: None, lambda _: None, lambda _: [], lambda _: None, lambda value: value)
    shared = Shared([], lambda _: [])
    with FakePlatform({name: Script(answer_json=answer)}) as peer:
        raw = TaskClient(peer.base_url, lambda: peer.token("member"), agents={name})
        try:
            client = AgentClient(raw, person="user:member", organization="test-organization")
            if targeted:
                result = run_targeted_triage(client, OrgContext("test-organization", "Test", "v1", [], []),
                                             workspace, shared, [], data=data)
            else:
                result = run_agent_triage(client, "test-organization", "Test", workspace, shared, data=data)
            assert result.answer == "Finished."
            assert len(peer.calls) == 1
            assert peer.calls[0]["tenant"] == name
            assert peer.calls[0]["person"] == "member"
            sent = json.dumps(peer.calls[0]["metadata"])
            for field in ("system_prompt", "enabled_tools_override", "max_iterations", "max_tokens", "planning"):
                assert field not in sent
            assert data == original
        finally:
            raw.close()
