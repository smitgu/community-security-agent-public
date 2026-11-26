"""The agent prepares a person's decisions and removals; it never applies them during its answer."""
from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from test_conversations import conversation_browser  # noqa: F401

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "app" / "core"), str(ROOT / "app" / "server")]


@pytest.mark.parametrize("action,args", [
    ("report_incident", {"title": "An outflow", "detail": "Please check the receipt"}),
    ("resolve_incident", {"incident": "i1"}),
    ("dismiss_share", {"share": "s1"}),
    ("record_review", {"finding": "A1", "status": "ruled_out", "reason": "mitigated", "note": "We checked"}),
    ("remove_file", {"path": "docs/runbook.md"}),
    ("reopen_incident", {"incident": "i1"}),
    ("restore_share", {"share": "s1"}),
    ("unclaim_need", {"need": "n1"}),
])
def test_agent_decisions_are_only_proposals(monkeypatch, action, args):
    from orrery import agent_actions as a

    called = []
    monkeypatch.setattr(a, "_for_asker", lambda *args, **kw: called.append((args, kw)) or {})
    monkeypatch.setattr(a, "_app", lambda: SimpleNamespace(**{name: object() for name in (
        "incident_resolve", "dismiss_share", "review")}))
    c = SimpleNamespace(S=None, oid="o", vid="org-o", asker={"sub": "alice", "name": "Alice"}, approvals=a.Approvals())
    result = getattr(a, action)(c, **args)
    assert called == []
    assert result.get("prepared") and len(c.approvals.items) == 1
    p = c.approvals.items[0]
    assert p["status"] == "pending" and p["action"] == action and p["summary"]
    assert p["args"] == args


def test_proposing_removal_shows_what_is_removed_and_what_stays():
    from orrery import agent_actions as a

    c = SimpleNamespace(oid="o", approvals=a.Approvals())
    a.remove_file(c, "docs/runbook.md")
    p = c.approvals.items[0]
    assert "docs/runbook.md" in p["summary"] and "source removed" in p["summary"]
    assert "copies" in p["summary"]


def test_review_undo_restores_the_previous_decision_but_never_overwrites_a_newer_one(
        A, request, monkeypatch, conversation_browser):
    from conftest import make_org
    from orrery import history
    from orrery.routes import triage

    oid = make_org(A, f"review undo {request.node.name}", "review-alice")
    finding = {"id": "A1", "item_id": "record:undo", "component_id": "component:undo", "title": "Route"}
    A.S.orgs.doc(oid, "triage").write({"assessments": [finding]})
    monkeypatch.setattr(triage, "_reassess", lambda oid: {})
    c = conversation_browser(oid, "review-alice")

    def record(status):
        response = c.post(f"/api/orgs/{oid}/review", json={"assessment_id": "A1", "status": status})
        assert response.status_code == 200, response.text
        return response.json()

    record("confirmed")
    changed = record("ruled_out")
    undone = c.post(f"/api/orgs/{oid}/review/undo", json={"assessment_id": "A1", "review": changed["undo_review"]})
    assert undone.status_code == 200, undone.text
    assert history.review_view(history.reviews(oid)[history.key(finding)])["status"] == "confirmed"
    stale = record("insufficient")
    record("ruled_out")  # another decision was recorded before the person clicked Undo
    refused = c.post(f"/api/orgs/{oid}/review/undo", json={"assessment_id": "A1", "review": stale["undo_review"]})
    assert refused.status_code == 409 and "newer decision" in refused.json()["detail"]
    assert history.review_view(history.reviews(oid)[history.key(finding)])["status"] == "ruled_out"
