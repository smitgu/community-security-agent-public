"""Ways back from a one-click decision, each recorded in the organization's history after the decision it undoes, which
stays there: a provider unclaims a need it claimed, a member reopens a resolved incident, and a member brings back a
sharing draft set aside with "Not now", as it was. What cannot be brought back is said, and nothing changes."""
from __future__ import annotations

from contextlib import ExitStack, contextmanager
import hashlib
import json
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "app" / "core"), str(ROOT / "vendor" / "agent_backend_switch"), str(ROOT / "app" / "server")]

from conftest import make_org  # noqa: E402
from test_need_visibility import _trial_browsers  # noqa: E402


def _alias(request, what: str) -> str:
    return f"{what} {hashlib.sha256(request.node.name.encode()).hexdigest()[:8]}"


@contextmanager
def _workspace_browsers(A, a, b, subjects, tmp_path, monkeypatch, route_browser):
    with ExitStack() as cleanup:
        if A.S.trial:
            first, other = _trial_browsers(A, a, b, tmp_path, monkeypatch, cleanup)
            subject = "local-trial-user"
        else:
            first, subject = route_browser(subjects[0], org=a)
            other, _ = route_browser(subjects[1], org=b)
        yield first, other, subject


# ------------------------------------------------------------------ a claim, and its unclaim
@pytest.fixture
def providers(A, request, tmp_path, monkeypatch, route_browser):
    """A need about ``vault-bridge`` and two providers that cover it, each an organization of the test's own, with a
    member acting for it (``acct-pa``, ``acct-pb``)."""
    a = make_org(A, _alias(request, "Provider A"), "acct-pa")
    b = make_org(A, _alias(request, "Provider B"), "acct-pb")
    nid = f"n-{a}"

    def add(d):
        d["needs"].append({"id": nid, "target": "vault-bridge", "title": "Bridge bound", "question": "How much?",
                           "question_type": "q", "evidence_needed": ["a bound"], "requesters": [], "status": "open"})
        for o in (a, b):
            d["verifiers"].append({"id": f"org-{o}", "name": o, "org": o, "modules": [{"target": "vault-bridge", "name": "Bridge"}]})

    A.S.community.update(add)
    with _workspace_browsers(
        A, a, b, ("acct-pa", "acct-pb"), tmp_path, monkeypatch, route_browser,
    ) as (ca, cb, subject):
        yield SimpleNamespace(a=a, b=b, nid=nid, ca=ca, cb=cb, subject=subject)


def _need(A, nid: str) -> dict:
    return next(n for n in A.S.community.read()["needs"] if n["id"] == nid)


def test_an_agent_prepares_only_eligible_unclaimed_work_and_the_person_still_decides(A, providers):
    from orrery import agent_actions, member_agent

    p = providers
    vid = f"org-{p.a}"
    v = member_agent._provider(vid)
    c = SimpleNamespace(S=A.S, vid=vid, tasks=member_agent._verifier_tasks(v), approvals=agent_actions.Approvals())
    assert "eligible" in agent_actions.claim_need(c, "unknown-or-private")["error"]
    # A need the model can see but this provider does not cover must not lead to a doomed personal review.
    c.tasks.append({"need": {"id": "outside"}, "covers": False})
    assert "eligible" in agent_actions.claim_need(c, "outside")["error"] and c.approvals.items == []
    prepared = agent_actions.claim_need(c, p.nid)
    assert prepared["prepared"] and _need(A, p.nid)["status"] == "open"
    assert p.ca.post(f"/api/community/needs/{p.nid}/claim", json={"verifier": vid}).status_code == 200
    count = len(c.approvals.items)
    assert agent_actions.claim_need(c, p.nid)["already_working"]
    assert len(c.approvals.items) == count
    A.S.community.update(lambda d: next(n for n in d["needs"] if n["id"] == p.nid).update(status="withdrawn"))
    assert "withdrawn" in agent_actions.claim_need(c, p.nid)["error"]
    assert len(c.approvals.items) == count


def test_a_provider_unclaims_a_need_it_claimed_and_the_need_is_open_again_once_no_one_works_on_it(A, providers):
    from orrery import history

    p = providers
    claim = lambda c, o: c.post(f"/api/community/needs/{p.nid}/claim", json={"verifier": f"org-{o}"})  # noqa: E731
    unclaim = lambda c, o: c.post(f"/api/community/needs/{p.nid}/unclaim", json={"verifier": f"org-{o}"})  # noqa: E731
    assert unclaim(p.ca, p.a).status_code == 409  # not claimed: nothing to take back
    assert claim(p.ca, p.a).status_code == 200 and claim(p.cb, p.b).status_code == 200
    # another provider's claim is its own
    assert unclaim(p.ca, p.b).status_code == 403
    r = unclaim(p.ca, p.a)
    assert r.status_code == 200, r.text
    n = _need(A, p.nid)
    assert (n["status"], n["claims"], n["claimed_by"]) == ("in-progress", [f"org-{p.b}"], f"org-{p.b}")  # B still works on it
    assert unclaim(p.cb, p.b).status_code == 200
    n = _need(A, p.nid)
    assert n["status"] == "open" and "claims" not in n and "claimed_by" not in n
    # the claim stays in the history, the unclaim after it, under the person who made each
    assert [(e["event"], e["by"]["sub"]) for e in history.entries(p.a, "need", p.nid)] == [
        ("claimed", p.subject), ("unclaimed", p.subject)]
    assert claim(p.ca, p.a).status_code == 200  # claimed again: in progress again
    assert _need(A, p.nid)["status"] == "in-progress"


def test_an_answered_need_keeps_who_worked_on_it(A, providers):
    p = providers
    assert p.ca.post(f"/api/community/needs/{p.nid}/claim", json={"verifier": f"org-{p.a}"}).status_code == 200
    A.S.community.update(lambda d: _answered(d, p.nid))
    r = p.ca.post(f"/api/community/needs/{p.nid}/unclaim", json={"verifier": f"org-{p.a}"})
    assert r.status_code == 409 and "answered" in r.json()["detail"]
    assert _need(A, p.nid)["claims"] == [f"org-{p.a}"]


def _answered(d, nid):
    next(n for n in d["needs"] if n["id"] == nid).update(status="answered", finding="FND:x")


# ------------------------------------------------------------------ a resolved incident, reopened
@pytest.fixture
def team(A, request, tmp_path, monkeypatch, route_browser):
    oid = make_org(A, _alias(request, "Responder"), "acct-resp")
    other_oid = make_org(A, _alias(request, "Other organization"), "acct-else")
    with _workspace_browsers(
        A, oid, other_oid, ("acct-resp", "acct-else"), tmp_path, monkeypatch, route_browser,
    ) as (c, other, subject):
        yield SimpleNamespace(oid=oid, c=c, other=other, subject=subject)


def _incidents(A, oid, *items):
    A.S.orgs.doc(oid, "incidents").write({"items": [{"ts": time.time(), "at": "2026-10-15T00:00:00Z", "executions": [],
                                                     "event": {"title": "outflow"}, **x} for x in items]})


def _incident(A, oid, iid):
    return next(x for x in A.S.orgs.doc(oid, "incidents").read()["items"] if x["id"] == iid)


def test_a_resolved_incident_is_reopened_as_it_stood(A, team):
    from orrery import history

    # incident ids of their own: S.responding is one set for the server, and other tests leave "i1" in it
    oid, c = team.oid, team.c
    i1, i2 = f"{oid}-i1", f"{oid}-i2"
    plan = {"severity": "act-now", "headline": "Pause the bridge", "actions": []}
    _incidents(A, oid, {"id": i1, "status": "ready", "plan": plan},
               {"id": i2, "status": "error", "plan": None, "error": "The agent did not answer", "retry": None})
    assert c.post(f"/api/orgs/{oid}/incidents/{i1}/reopen").status_code == 409  # open: nothing to reopen
    for iid in (i1, i2):
        assert c.post(f"/api/orgs/{oid}/incidents/{iid}/resolve").status_code == 200
    r = c.post(f"/api/orgs/{oid}/incidents/{i1}/reopen")
    assert r.status_code == 200, r.text
    first = _incident(A, oid, i1)
    assert first["status"] == "ready" and first["plan"] == plan and "resolved_by" not in first \
        and "resolved_at" not in first
    assert c.post(f"/api/orgs/{oid}/incidents/{i2}/reopen").json()["status"] == "error"  # still with why it has no plan
    assert _incident(A, oid, i2)["error"] == "The agent did not answer"
    assert [(e["event"], e["by"]["sub"]) for e in history.entries(oid, "incident", i1)] == [
        ("resolved", team.subject), ("reopened", team.subject)]
    assert c.post(f"/api/orgs/{oid}/incidents/{oid}-nope/reopen").status_code == 404


def test_an_incident_resolved_while_its_plan_was_decided_says_why_it_has_none_when_reopened(A, team):
    oid, c = team.oid, team.c
    i3 = f"{oid}-i3"
    _incidents(A, oid, {"id": i3, "status": "resolved", "plan": None, "resolved_by": {"sub": team.subject, "name": "x"}})
    got = c.post(f"/api/orgs/{oid}/incidents/{i3}/reopen").json()
    # no one decides it now (the server stopped meanwhile): said, and decided again by itself
    assert got["status"] == "error" and "interrupted before its plan was decided" in got["error"] and got["retry"]


def test_only_a_member_acting_for_the_organization_reopens_its_incident(A, team):
    oid = team.oid
    i4 = f"{oid}-i4"
    _incidents(A, oid, {"id": i4, "status": "resolved", "plan": None})
    assert team.other.post(f"/api/orgs/{oid}/incidents/{i4}/reopen").status_code == 403
    assert _incident(A, oid, i4)["status"] == "resolved"


# ------------------------------------------------------------------ a draft set aside, brought back
DRAFT = {"worth_sharing": True, "kind": "incident-report", "title": "Bridge drained", "tlp": "GREEN", "share": [],
         "keep_private": []}


def _shares(A, oid, *items):
    A.S.orgs.doc(oid, "shares").write({"items": [{"at": "2026-10-15T00:00:00Z", "ts": time.time(),
                                                  "trigger": {"kind": "incident", "incident": "i1"}, **x} for x in items]})


def _share(A, oid, sid):
    return next(x for x in A.S.orgs.doc(oid, "shares").read()["items"] if x["id"] == sid)


def test_a_draft_set_aside_is_brought_back_as_it_was(A, team):
    from orrery import history

    oid, c = team.oid, team.c
    _shares(A, oid, {"id": "s1", "key": "incident:i1", "status": "ready", "draft": DRAFT},
            {"id": "s2", "key": "alert:base", "status": "nothing", "draft": {**DRAFT, "worth_sharing": False}})
    assert c.post(f"/api/orgs/{oid}/shares/s1/restore").status_code == 409  # not set aside
    for sid in ("s1", "s2"):
        assert c.post(f"/api/orgs/{oid}/shares/{sid}/dismiss").status_code == 200
    assert _share(A, oid, "s1")["dismissed"]["was"] == "ready"
    r = c.post(f"/api/orgs/{oid}/shares/s1/restore")
    assert r.status_code == 200, r.text
    s1 = _share(A, oid, "s1")
    assert s1["status"] == "ready" and s1["draft"] == DRAFT and "dismissed" not in s1
    assert c.post(f"/api/orgs/{oid}/shares/s2/restore").json()["status"] == "nothing"
    assert [(e["event"], e["by"]["sub"]) for e in history.entries(oid, "share", "s1")] == [
        ("set aside", team.subject), ("brought back", team.subject)]
    # brought back, it is reviewed and approved like any other: and set aside again if need be
    assert c.post(f"/api/orgs/{oid}/shares/s1/dismiss").status_code == 200


def test_what_cannot_be_brought_back_is_said_and_nothing_changes(A, team):
    oid, c = team.oid, team.c
    by = {"by": {"sub": team.subject, "name": team.subject}, "at": "2026-10-15T00:00:00Z"}
    _shares(A, oid, {"id": "s3", "key": "incident:i1", "status": "dismissed", "draft": None, "dismissed": {**by, "was": "drafting"}},
            {"id": "s4", "key": "incident:i2", "status": "dismissed", "draft": DRAFT, "dismissed": {**by, "was": "ready"}},
            {"id": "s5", "key": "incident:i2", "status": "ready", "draft": DRAFT})
    r = c.post(f"/api/orgs/{oid}/shares/s3/restore")
    assert r.status_code == 409 and "no draft was kept" in r.json()["detail"]
    r = c.post(f"/api/orgs/{oid}/shares/s4/restore")  # a newer draft about the same thing waits in Share
    assert r.status_code == 409 and "(s5): review that one" in r.json()["detail"]
    assert [_share(A, oid, s)["status"] for s in ("s3", "s4", "s5")] == ["dismissed", "dismissed", "ready"]
    assert team.other.post(f"/api/orgs/{oid}/shares/s4/restore").status_code == 403


def test_orgs_step_0005_says_what_each_draft_set_aside_was(tmp_path):
    """A draft set aside before Orrery kept what it was says it from what it holds: its draft (ready, or nothing worth
    sharing), else its error, else none (set aside while it was drafted)."""
    from orrery import data_steps, steps

    store = next(s for s in steps.STORES if s.name == "orgs")
    step = next(s for s in data_steps.load_steps(store.steps) if s.label == "0005_drafts_set_aside_say_what_they_were")
    org = tmp_path / "orgs" / "lumen"
    org.mkdir(parents=True)
    (tmp_path / "orgs" / "quiet-org").mkdir()  # nothing kept yet
    by = {"by": {"sub": "s", "name": "n"}, "at": "2026-10-15T00:00:00Z"}
    (org / "shares.json").write_text(json.dumps({"items": [
        {"id": "a", "status": "dismissed", "draft": DRAFT, "dismissed": by},
        {"id": "b", "status": "dismissed", "draft": {**DRAFT, "worth_sharing": False}, "dismissed": by},
        {"id": "c", "status": "dismissed", "draft": None, "error": "the model refused", "dismissed": by},
        {"id": "d", "status": "dismissed", "draft": None, "dismissed": by},
        {"id": "e", "status": "ready", "draft": DRAFT}]}), encoding="utf-8")
    step.run(tmp_path)
    items = json.loads((org / "shares.json").read_text(encoding="utf-8"))["items"]
    assert [x.get("dismissed", {}).get("was") for x in items] == ["ready", "nothing", "error", "drafting", None]
    assert items[0]["dismissed"] == {**by, "was": "ready"} and "dismissed" not in items[4]
    assert not list((tmp_path / "orgs" / "quiet-org").iterdir())
