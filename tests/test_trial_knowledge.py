"""Provenance views report the bundled Knowledge port's trial limitation."""
import pytest

from test_backend_start import grant_free_browser


OID = "tw12-knowledge"
SUBJECT = "local-trial-user"


@pytest.fixture
def trial(A, tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from agent_backend_switch.backend import BackendChoice, write
    from agent_backend_switch.mock.knowledge import MockKnowledge
    from orrery.backend import TrialServices, open_ports
    from orrery.state import REPO

    state = A.S
    root = tmp_path / "orgs"
    root.mkdir()
    monkeypatch.setattr(state.orgs, "root", root)
    state.orgs.ensure(OID, "TW12 Knowledge")
    # A stubs the platform actor; restore the real method for the trial request.
    monkeypatch.setattr(state, "actor", type(state).actor.__get__(state))
    choice = BackendChoice("none")
    write(tmp_path / "identity", choice)
    sys = TrialServices(open_ports(state, choice, root=REPO, data_dir=tmp_path,
                                   mcp_url="http://127.0.0.1:8787/mcp/"))
    monkeypatch.setattr(state, "sys", sys)
    monkeypatch.setattr(state.orgs, "sys", sys)
    knowledge = sys.ports.knowledge
    assert isinstance(knowledge, MockKnowledge)
    reads = []
    node_by_path = knowledge.node_by_path

    def observe(who, graph, path):
        reads.append((who.subject, who.organization, graph, path))
        return node_by_path(who, graph, path)  # the real port raises NotAvailable

    def unexpected(*args, **kwargs):
        pytest.fail("the trial must not reach the platform provenance path")

    monkeypatch.setattr(knowledge, "node_by_path", observe)
    monkeypatch.setattr(TrialServices, "health", unexpected)
    # No lifespan here: the real bundle is open and the request goes through the real middleware.
    browser = TestClient(A.app, base_url="http://127.0.0.1", client=("127.0.0.1", 50000))
    who = {"sub": SUBJECT, "name": "Local trial user", "org": OID, "operator": False, "grant": None}
    try:
        with grant_free_browser(A, browser, OID, monkeypatch, who):
            yield browser, reads, unexpected
    finally:
        browser.close()
        sys.close()


def test_trial_component_provenance_reports_unavailable(trial, monkeypatch):
    from agent_backend_switch.mock.knowledge import REASON
    from orrery.routes import orgs

    browser, reads, unexpected = trial
    monkeypatch.setattr(orgs, "_publish_org_graph", unexpected)
    response = browser.get(f"/api/orgs/{OID}/graph/vault")

    assert response.status_code == 200, response.text
    assert response.json() == {"in_graph": False, "error": REASON}
    assert "not available in the local trial" in response.json()["error"]
    assert reads == [(SUBJECT, OID, f"orrery-org-{OID}", f"artifact://orrery/org/{OID}/component/vault")]


def test_trial_item_provenance_reports_unavailable_without_hiding_item(A, trial, monkeypatch):
    from agent_backend_switch.mock.knowledge import REASON
    from orrery.commons import GRAPH
    from orrery.provision import item_path
    from risk_triage.model import Item, Provenance

    browser, reads, _ = trial
    item = Item("TW12:report", "report", "Trial report", "Still readable",
                Provenance("upload", "Trial publisher", None, "2026-01-01", "hash", tlp="GREEN"))
    monkeypatch.setitem(A.S.intel.items, item.id, item)
    response = browser.get(f"/api/items/{item.id}")

    assert response.status_code == 200, response.text
    detail = response.json()
    assert (detail["id"], detail["title"], detail["summary"]) == (item.id, item.title, item.summary)
    assert detail["graph"] == {"error": REASON}
    assert "not available in the local trial" in detail["graph"]["error"]
    assert reads == [(SUBJECT, OID, GRAPH, item_path(item.id))]
