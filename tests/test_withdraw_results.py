"""Withdrawals preserve the published history, reopen answered parts, and replace a result atomically."""
from __future__ import annotations

import json
import sys
from contextlib import ExitStack
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "app" / "core"), str(ROOT / "vendor" / "agent_backend_switch"), str(ROOT / "app" / "server")]
from conftest import client, make_org  # noqa: E402
from test_app import _signed_in_person  # noqa: E402
from test_need_visibility import _trial_browsers  # noqa: E402


@pytest.fixture
def results(A, request, tmp_path, monkeypatch):
    from orrery import delivery, result_changes

    oid = make_org(A, f"results {request.node.name}", "result-alice")
    other = make_org(A, f"other {request.node.name}", "result-bob")
    nid, vid, fid = f"need-{oid}", f"org-{oid}", f"FND:{oid}:old"
    finding = {"id": fid, "request_id": nid, "target": "across", "verifier_id": vid, "verifier_name": oid,
               "result": "no-issue-found", "title": "Route checked", "summary": "The route was checked", "scope": "route",
               "at": "2026-10-31T00:00:00Z", "tlp": "GREEN", "evidence": [], "methods": [],
               "verification": {"status": "verified", "first_party": False}, "delivery": {"told": {other: True}}}
    need = {"id": nid, "target": "across", "title": "Check route", "question": "What remains?", "evidence_needed": [],
            "requesters": [{"from": other, "role": "institution", "anonymous": True}], "status": "answered", "finding": fid}

    def add(d):
        d["needs"].append(need)
        d["findings"].append(finding)
        d["verifiers"].append({"id": vid, "name": oid, "org": oid, "modules": [{"target": "across"}]})

    A.S.community.update(add)
    notices = []
    real_notify = result_changes.notify
    monkeypatch.setattr(result_changes, "notify", lambda fid: notices.append(fid) or {"pending": 0})
    monkeypatch.setattr(delivery, "run", lambda *args: {"reached": 0, "undelivered": None})
    with ExitStack() as cleanup:
        if A.S.trial:
            c, bob = _trial_browsers(A, oid, other, tmp_path, monkeypatch, cleanup)
            subject = "local-trial-user"
        else:
            c, bob = client(A, "result-alice"), client(A, "result-bob")
            for browser in (c, bob):
                cleanup.callback(browser.close)
            subject = _signed_in_person(c, oid)["sub"]
        yield SimpleNamespace(oid=oid, other=other, nid=nid, vid=vid, fid=fid, c=c, bob=bob, subject=subject,
                              notices=notices, notify=real_notify)


def stored(A, p):
    d = A.S.community.read()
    return next(f for f in d["findings"] if f["id"] == p.fid), next(n for n in d["needs"] if n["id"] == p.nid)


def test_withdrawing_a_result_reopens_the_need_and_keeps_original_and_person_history(A, results):
    from orrery import history, trusted

    p = results
    path = f"/api/verifiers/{p.vid}/findings/{p.fid}/withdraw"
    assert p.bob.post(path, json={"reason": "Not ours"}).status_code == 403
    assert p.c.post(path, json={"reason": ""}).status_code == 400
    r = p.c.post(path, json={"reason": "A later check found a gap"})
    assert r.status_code == 200, r.text
    old, n = stored(A, p)
    assert old["summary"] == "The route was checked" and old["withdrawal"]["at"]
    assert not trusted.verified(old)
    assert n["status"] == "open" and not n.get("finding")
    assert p.notices == [p.fid]
    h = history.entries(p.oid, "need", p.nid)
    assert h[-1]["event"] == "result withdrawn" and h[-1]["by"]["sub"] == p.subject
    assert p.c.post(path, json={"reason": "Again"}).status_code == 409


def test_another_active_complete_result_keeps_the_need_answered(A, results):
    p = results
    def add(d):
        old = next(f for f in d["findings"] if f["id"] == p.fid)
        d["findings"].append({**old, "id": p.fid + "-other", "verifier_id": f"org-{p.other}"})
    A.S.community.update(add)
    assert p.c.post(f"/api/verifiers/{p.vid}/findings/{p.fid}/withdraw", json={"reason": "Rechecked"}).status_code == 200
    _, n = stored(A, p)
    assert n["status"] == "answered" and n["finding"] == p.fid + "-other"


def test_replacement_is_one_publication_and_keeps_both_results_linked(A, results, monkeypatch, request):
    from orrery import first_line, pseudonymize, trusted

    p = results
    reviewer = {"sub": "reviewer", "name": "Reviewer"}
    verifiers = A.S.registry.verifiers
    verifiers.add(trusted.approved({"organization": p.oid, "targets": ["across"], "basis": "Review of route checks"},
                                   reviewer), reviewer)
    request.addfinalizer(lambda: verifiers.remove(p.vid, reviewer))
    if not A.S.trial:
        monkeypatch.setattr(first_line, "finding_outgoing", lambda *a, **kw: {"view": {}, "replacements": []})
        monkeypatch.setattr(pseudonymize, "apply_to_finding", lambda f, outgoing: f)
    payload = {"verifier_id": p.vid, "need_id": p.nid, "result": "partial", "title": "A narrower check",
               "summary": "Only part was checked", "supersedes": p.fid, "reason": "The prior scope was too broad"}
    r = p.c.post("/api/community/findings", json=payload)
    assert r.status_code == 200, r.text
    newer = r.json()["finding"]
    old, n = stored(A, p)
    assert old["withdrawal"]["superseded_by"] == newer["id"] and newer["supersedes"] == p.fid
    assert n["status"] == "open" and n["partly"] == [newer["id"]]
    assert p.notices == [p.fid]
    assert p.c.post("/api/community/findings", json=payload).status_code == 409


def test_withdrawing_a_signal_keeps_the_other_asker_and_hides_old_private_signals(A, results):
    from orrery import commons, history, viewer

    p = results
    A.S.community.update(lambda d: next(n for n in d["needs"] if n["id"] == p.nid)["requesters"].append(
        {"from": p.oid, "role": "institution", "anonymous": True, "exposure_band": "1–10M"}))
    path = f"/api/orgs/{p.oid}/needs/{p.nid}/withdraw"
    r = p.c.post(path, json={"reason": "We no longer use this route"})
    assert r.status_code == 200, r.text
    _, n = stored(A, p)
    assert len(n["requesters"]) == 1 and n["requesters"][0]["from"] == p.other
    assert n["status"] == "answered"
    assert history.entries(p.oid, "need", p.nid)[-1]["event"] == "disclosure withdrawn"
    assert "withdrawn_requesters" not in viewer.redact_need(n, p.other)
    assert "withdrawn_requesters" not in commons.need_item(n).stats
    assert p.c.post(path, json={"reason": "Again"}).status_code == 409


def test_withdrawing_the_last_signal_marks_the_need_withdrawn_without_deleting_it(A, results):
    p = results
    r = p.bob.post(f"/api/orgs/{p.other}/needs/{p.nid}/withdraw", json={"reason": "Resolved here"})
    assert r.status_code == 200, r.text
    _, n = stored(A, p)
    assert n["status"] == "withdrawn" and n["requesters"] == []
    assert p.c.post(f"/api/community/needs/{p.nid}/claim", json={"verifier": p.vid}).status_code == 409


def test_a_failed_notice_is_visible_and_retried_without_losing_the_withdrawal(A, results, monkeypatch):
    from orrery import delivery, first_line, result_changes, viewer

    p = results
    monkeypatch.setattr(result_changes, "notify", p.notify)
    A.S.orgs.doc(p.other, "triage").write({"chokepoints": [{"id": "CP:x", "verified_by": [{"id": p.fid}],
                                                          "loss_bound": {"status": "verified"}}]})
    def unavailable(*args, **kwargs):
        raise RuntimeError("record store unavailable")

    if A.S.trial:
        records = A.S.member_records

        def withdrawn_record():
            return [record for record in records() if any(item.id == p.fid for item in record.items)]

        monkeypatch.setattr(A.S, "publishing", True)
        monkeypatch.setattr(A.S, "member_records", withdrawn_record)
        monkeypatch.setattr(A.S, "community_members", lambda: [f"organization:{oid}" for oid in (p.oid, p.other)])
        port = A.S.sys.ports.records

    with monkeypatch.context() as failure:
        if A.S.trial:
            failure.setattr(port, "put", unavailable)
        else:
            failure.setattr(delivery, "_indexed_for_delivery", unavailable)
        r = p.c.post(f"/api/verifiers/{p.vid}/findings/{p.fid}/withdraw", json={"reason": "Private explanation"})
    assert r.status_code == 200 and "record store unavailable" in r.json()["notice"]["error"]
    old, n = stored(A, p)
    assert old["withdrawal"] and n["status"] == "open"
    assert old["withdrawal_delivery"]["pending"] == [p.other]
    other_view = viewer.finding_view(old, p.other)
    assert "withdrawal_private" not in other_view and "Private explanation" not in str(other_view)
    if not A.S.trial:
        monkeypatch.setattr(delivery, "_indexed_for_delivery", lambda item: None)
    looked = []
    monkeypatch.setattr(first_line, "_reassess_item", lambda *a: looked.append(a) or True)
    retry = p.c.post(f"/api/verifiers/{p.vid}/findings/{p.fid}/withdrawal-notice")
    assert retry.status_code == 200 and retry.json()["pending"] == 0
    assert len(looked) == 1 and looked[0][0] == p.other
    if A.S.trial:
        record, = (record for record in A.S.member_records() if any(item.id == p.fid for item in record.items))
        published = port.get(A.S.provisioner.trial_owner, f"{record.key}--data")
        assert published is not None
        assert "Withdrawn or superseded" in json.loads(published.content)["items"][0]["summary"]
        assert "Private explanation" not in published.content.decode()
    tri = A.S.orgs.doc(p.other, "triage").read()["chokepoints"][0]
    assert tri["verified_by"] == [] and tri["loss_bound"]["status"] == "missing"
    retried = []
    monkeypatch.setattr(result_changes, "notify", retried.append)
    result_changes.retry_due()
    assert p.fid not in retried


def test_an_old_inflight_delivery_cannot_leave_a_new_recipient_with_only_the_withdrawn_result(A, results):
    from orrery import delivery, result_changes

    p = results
    A.S.community.update(lambda d: result_changes.mark(d, p.fid, p.vid, "Rechecked", {"sub": "a", "name": "A"}))
    A.S.community.update(lambda d: next(f for f in d["findings"] if f["id"] == p.fid)["withdrawal_delivery"].update(
        pending=[], told=[p.other], indexed=True))
    delivery._told("finding", p.fid, p.oid, True)
    old, _ = stored(A, p)
    assert old["withdrawal_delivery"]["pending"] == [p.oid]
    assert old["withdrawal_delivery"]["indexed"] is False


def test_redisclosing_the_same_need_does_not_count_the_original_contribution_twice():
    from orrery import fund

    contribution = {"id": "CT-one", "type": "own-analysis", "at": "2026-11-01T00:00:00Z"}
    signal = {"from": "o", "anonymous": True, "contribution": contribution}
    community = {"needs": [{"id": "n", "title": "Need", "requesters": [signal], "withdrawn_requesters": [signal]}]}
    assert [c["id"] for c in fund.collect(community)] == ["CT-one"]
