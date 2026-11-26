"""Who decided what, and when. Every review, execution, publication, disclosure and claim is recorded under the
signed-in person as the session holds them, never under a name the screen sends;
what the agent does at once is recorded under the person who asked it. Each finding's state, priority, act-by and
review, and each approval, are kept append-only in the organization's history, shown on the finding, and the state
shown now is derived from it."""
from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app" / "core"))
sys.path.insert(0, str(ROOT / "app" / "server"))

from conftest import make_org  # noqa: E402
from test_trial_files import ALPHA, local  # noqa: E402,F401

FINDINGS = [
    {"id": "A1", "item_id": "GHSA-hist-0001", "component_id": "gateway", "title": "Gateway advisory",
     "applicability": "assumed", "priority": "P2", "evidence": [], "because": [], "unconfirmed": [], "actions": []},
    {"id": "A2", "item_id": "agent:keeper", "component_id": "vault", "title": "Keeper can drain",
     "applicability": "confirmed", "priority": "P1", "evidence": [], "because": [], "unconfirmed": [], "actions": []},
]


def test_what_each_analysis_gave_a_finding_is_kept_and_a_finding_it_drops_is_said_gone(A):
    from orrery import history

    oid = make_org(A, "Iverly", "acct-iv")
    by = {"agent": "orrery-triage", "model": "scripted"}
    first = {"assessments": [dict(f) for f in FINDINGS]}
    assert history.assessed(oid, first, by, "analysis") == 2
    assert history.assessed(oid, first, by, "analysis") == 0  # nothing changed, nothing added
    second = {"assessments": [{**FINDINGS[0], "priority": "P1"}]}
    assert history.assessed(oid, second, by, "analysis") == 2  # A1 changed; A2 no longer reported
    keeper = history.entries(oid, "finding", "agent:keeper|vault")
    assert [e["event"] for e in keeper] == ["assessed", "gone"] and keeper[0]["by"] == by
    assert [e["priority"] for e in history.entries(oid, "finding", "GHSA-hist-0001|gateway")] == ["P2", "P1"]
    assert history.assessed(oid, second, by, "targeted") == 0
    with pytest.raises(ValueError):
        history.assessed(oid, second, by, "a person")


def test_a_full_analysis_keeps_the_teams_review_and_records_what_the_agent_gave_each_finding(A, local, monkeypatch):
    from risk_triage.model import OrgContext

    from orrery import access, agent_runner, analysis, history

    S = A.S
    _, browser = local  # the public local trial session, or the private test profile's, signed in
    oid = ALPHA
    by = access.person(S.sessions.get(browser.cookies.get(S.cookies.name(access.COOKIE))))  # what the session supplies
    S.orgs.doc(oid, "triage").write({"assessments": [dict(FINDINGS[0])], "chokepoints": []})
    r = browser.post(f"/api/orgs/{oid}/review", json={"assessment_id": "A1", "status": "confirmed"})
    assert r.status_code == 200, r.text
    (reviewed,) = r.json()["assessments"]
    assert reviewed["review"]["status"] == "confirmed" and reviewed["review"]["by"] == by

    class Result:
        assessments, chokepoints = [1], []

        def to_json(self):  # the agent's new analysis: the same finding, numbered A4 now, and its own state
            return {"assessments": [{**FINDINGS[0], "id": "A4", "applicability": "insufficient", "priority": "P3"}],
                    "chokepoints": []}

    def run(*a, on_llm=None, **k):
        on_llm(SimpleNamespace(name="mock-model", stop_pending=False))
        return SimpleNamespace(org=OrgContext("o", "Juniper", "1", [], [], [], [], {}), result=Result(), answer="",
                               requests=[])

    monkeypatch.setattr(agent_runner, "run", run)
    monkeypatch.setattr(S.orgs, "read_files", lambda o: {"README.md": "x"})
    monkeypatch.setattr(S, "after_first_analysis", None)
    monkeypatch.setattr(analysis, "spawn", lambda fn, *a: None)
    analysis._run_analysis(oid, "")
    (a,) = S.orgs.doc(oid, "triage").read()["assessments"]
    assert a["id"] == "A4" and a["applicability"] == "confirmed" and a["review"]["by"] == by
    assert a["assessed"]["applicability"] == "insufficient" and a["priority"] == "P3"
    (e,) = [x for x in history.entries(oid, "finding", history.key(a)) if x["event"] == "assessed"]
    assert e["by"] == {"agent": "orrery-triage", "model": "mock-model"} and e["state"] == "insufficient"
    assert [x["event"] for x in browser.get(f"/api/orgs/{oid}/history?subject=finding&id=A4").json()["entries"]] == [
        "assessed", "review"]
