"""What follows a record's publication is done again when it did not all happen (``delivery``): by itself while the
server runs, after each wait of ``AGAIN_AFTER`` and then no more, saying each attempt and the next where the publisher
sees it; by a member at any time, for a share draft's record and for a result posted directly; to the organizations
the record may reach at that attempt only; and never telling the publisher whom it told. The community is the test
session's own: other tests' records may be due too, so each test looks at its own records only."""
from __future__ import annotations

import json
import time
from contextlib import ExitStack
from urllib.parse import quote

import pytest
from conftest import client, eventually, make_org
from test_app import _signed_in_person
from test_need_visibility import _trial_browsers

ANA = {"sub": "acct-ana", "name": "Ana"}


@pytest.fixture
def browsers(A, tmp_path, monkeypatch):
    with ExitStack() as cleanup:
        def open_for(*members):
            if A.S.trial:
                a, b, *others = (oid for oid, _ in members)
                opened = _trial_browsers(A, a, b, tmp_path, monkeypatch, cleanup, others=others)
                monkeypatch.setattr(A.S, "publishing", True)
                return opened
            monkeypatch.setattr(A.S, "request_sync", lambda: None)
            opened = [client(A, sub, org=oid) for oid, sub in members]
            for browser in opened:
                cleanup.callback(browser.close)
            return opened

        yield open_for


def _depends(A, oid: str, target: str) -> None:
    A.S.orgs.doc(oid, "org").write({"components": [{"id": "c", "depends_on": [target]}]})


def _quiet(monkeypatch) -> dict:
    """What a delivery starts at the organizations it tells (their incidents, their agents' triage), recorded instead
    of run; and every attempt started by itself runs here, not in a thread of its own."""
    from orrery import delivery, first_line

    told = {"incidents": [], "triaged": []}
    monkeypatch.setattr(first_line, "_open_incident", lambda oid, ev, *a: told["incidents"].append((oid, ev["record"])))
    monkeypatch.setattr(first_line, "_reassess_item", lambda oid, rid, note: told["triaged"].append((oid, rid)) or True)
    monkeypatch.setattr(delivery, "spawn", lambda fn, *a, **k: fn(*a, **k))
    return told


def _mine(told: dict, rid: str) -> dict:
    """What was started for record ``rid`` alone."""
    return {k: [x for x in v if x[1] == rid] for k, v in told.items()}


def _events(A, monkeypatch) -> list[dict]:
    events: list[dict] = []
    monkeypatch.setattr(A.S, "emit", events.append)
    return events


def _publication_down(A, monkeypatch, times: int | None = None) -> dict:
    """Fail publication a set number of times or until the test restores it."""
    if A.S.trial:
        target, method = A.S.sys.ports.records, "put"
        failure = "the record store is unavailable"
        shown = "could not publish the shared records"
    else:
        target, method = A.S.intel, "add"
        failure = shown = "the shared records could not be indexed"
    write = getattr(target, method)
    state = {"down": True, "calls": 0, "undelivered": shown}

    def fail(*args, **kwargs):
        state["calls"] += 1
        if state["down"] and (times is None or state["calls"] <= times):
            raise RuntimeError(failure)
        return write(*args, **kwargs)

    monkeypatch.setattr(target, method, fail)
    return state


def _publish(A, browser, oid: str, sid: str, target: str, tlp: str = "GREEN", result: str = "partial") -> dict:
    A.S.orgs.doc(oid, "shares").write({"items": [{"id": sid, "status": "ready", "trigger": {"kind": "incident"}, "draft": {
        "kind": "incident-report", "title": f"Relay drained ({sid})", "target": target, "tlp": tlp, "result": result,
        "audience": "everyone", "summary": "the relay signed a drain; block the address", "remedy": "block it",
        "evidence": [], "indicators": [], "share": [], "keep_private": []}}]})
    path = f"/api/orgs/{oid}/shares/{sid}"
    preview = browser.get(f"{path}/outgoing")
    assert preview.status_code == 200, preview.text
    r = browser.post(f"{path}/publish", json={"digest": preview.json()["digest"]})
    assert r.status_code == 200, r.text
    return r.json()


def _item(A, oid: str, sid: str) -> dict:
    return next(x for x in A.S.orgs.doc(oid, "shares").read()["items"] if x["id"] == sid)


def _record(A, rid: str) -> dict:
    d = A.S.community.read()
    return next(x for x in [*(d.get("reports") or []), *(d.get("findings") or [])] if x["id"] == rid)


def test_a_report_not_told_is_told_again_by_itself_after_each_wait_then_waits_for_a_member(A, monkeypatch, browsers):
    from fastapi import HTTPException

    from orrery import delivery, history

    oid = make_org(A, "Varden Relay")
    dep = make_org(A, "Varden Dependent")
    c, _ = browsers((oid, "acct-varden"), (dep, "acct-varden-dependent"))
    subject = _signed_in_person(c, oid)["sub"]
    _depends(A, dep, "varden-bridge")
    told, events = _quiet(monkeypatch), _events(A, monkeypatch)
    publication = _publication_down(A, monkeypatch)
    t0 = time.time()
    out = _publish(A, c, oid, "s-backoff", "varden-bridge")
    assert publication["undelivered"] in out["undelivered"] and out["reached"] is None
    rid = out["report"]
    x = _item(A, oid, "s-backoff")
    assert x["status"] == "published" and x["published"]["attempts"] == 1
    r = x["published"]["retry"]
    assert (r["attempt"], r["of"]) == (2, 5) and t0 + 59 <= r["ts"] <= time.time() + 61
    assert history.entries(oid, "share", "s-backoff")[-1]["undelivered"] == out["undelivered"]
    assert rid not in delivery.retry_due(r["ts"] - 1)  # not before its wait
    for n, wait in enumerate(delivery.AGAIN_AFTER[1:], start=2):
        before = time.time()
        assert rid in delivery.retry_due(r["ts"])
        p = _item(A, oid, "s-backoff")["published"]
        r = p["retry"]
        assert p["attempts"] == n and p["delivering"] is None and r["attempt"] == n + 1
        assert before + wait - 1 <= r["ts"] <= time.time() + wait + 1
    assert rid in delivery.retry_due(r["ts"])  # the last attempt by itself
    p = _item(A, oid, "s-backoff")["published"]
    assert p["attempts"] == delivery.TRIES and p["retry"] is None and "may not all have been told" in p["undelivered"]
    assert rid not in delivery.retry_due(time.time() + 10 ** 6)  # it waits for a member now
    assert _mine(told, rid) == {"incidents": [], "triaged": []}

    publication["down"] = False
    r = c.post(f"/api/orgs/{oid}/shares/s-backoff/deliver")
    assert r.status_code == 200 and r.json() == {"record": rid, "reached": 1}
    p = _item(A, oid, "s-backoff")["published"]
    assert p["undelivered"] is None and p["retry"] is None and p["reached"] == 1
    assert p["delivered_by"]["by"]["sub"] == subject and _record(A, rid).get("delivered")
    assert _mine(told, rid)["triaged"] == [(dep, rid)]
    e = history.entries(oid, "share", "s-backoff")[-1]
    assert (e["event"], e["by"]["sub"], e["reached"]) == ("recipients told", subject, 1)
    with pytest.raises(HTTPException) as refused:
        delivery.share_now(oid, "s-backoff", ANA)
    assert refused.value.status_code == 409 and refused.value.detail == delivery.NOTHING_LEFT
    # the publisher's screens heard of each attempt: what its delivery says, never whom it told
    said = [ev for ev in events if ev["type"] == "delivery" and ev["record"] == rid]
    assert said and all(ev["org"] == oid and set(ev["delivery"]) == set(delivery.PUBLIC) for ev in said)
    assert dep not in json.dumps([ev for ev in events if ev["type"] in ("delivery", "share") and ev.get("org") == oid])


def test_told_again_later_a_record_goes_only_to_those_it_may_reach_then(A, monkeypatch, browsers):
    """A named-recipients report whose first attempt failed: when it is told again by itself, a named recipient that
    no longer depends on what it is about is not told, nor an organization that depends on it now but was not named;
    whom it told, and whom it left out, stay with Orrery."""
    from orrery import delivery, history

    oid = make_org(A, "Osric Relay")
    stays, leaves, joins = make_org(A, "Osric Stays"), make_org(A, "Osric Leaves"), make_org(A, "Osric Joins")
    c, recipient, newcomer = browsers((oid, "acct-osric"), (stays, "acct-osric-stays"), (joins, "acct-osric-joins"))
    for dep in (stays, leaves):
        _depends(A, dep, "osric-bridge")
    told = _quiet(monkeypatch)
    _publication_down(A, monkeypatch, times=1)
    out = _publish(A, c, oid, "s-named", "osric-bridge", tlp="AMBER+STRICT", result="observed")
    rid = out["report"]
    assert out["undelivered"] and sorted(_record(A, rid)["audience_ids"]) == sorted([oid, stays, leaves])
    _depends(A, leaves, "somewhere-else")  # meanwhile: a named recipient no longer depends on it
    _depends(A, joins, "osric-bridge")  # and another organization, never named, now does

    assert rid in delivery.retry_due(out["retry"]["ts"])
    assert eventually(lambda: bool(_mine(told, rid)["incidents"]))  # an incident is opened in a thread of its own
    assert _mine(told, rid) == {"incidents": [(stays, rid)], "triaged": [(stays, rid)]}
    rec = _record(A, rid)
    assert rec["delivery"]["told"] == {stays: True} and rec["delivery"]["reached"] == 1
    assert rec["delivery"]["delivered_by"]["by"] == delivery.RETRY
    p = _item(A, oid, "s-named")["published"]
    assert p["undelivered"] is None and p["reached"] == 1 and "told" not in p
    e = history.entries(oid, "share", "s-named")[-1]
    assert (e["event"], e["by"], e["reached"]) == ("recipients told", delivery.RETRY, 1)
    # what members see of it never says whom it told
    if not A.S.trial:
        monkeypatch.setattr(A.S, "shared_with", lambda oid, key: True)
    for browser in (c, recipient):
        seen = browser.get("/api/community")
        assert seen.status_code == 200, seen.text
        mine = next(r for r in seen.json()["reports"] if r["id"] == rid)
        assert "delivery" not in mine and "delivered" not in mine
    seen = newcomer.get("/api/community")
    assert seen.status_code == 200, seen.text
    assert all(report["id"] != rid for report in seen.json()["reports"])


def test_a_result_posted_directly_whose_delivery_failed_is_told_again_through_its_route(A, monkeypatch, browsers):
    from orrery import delivery, history

    S = A.S
    told = _quiet(monkeypatch)
    prov = make_org(A, "Thessaly Proofs")
    asker = make_org(A, "Thessaly Asker")
    other = make_org(A, "Thessaly Other")
    c, recipient, unrelated = browsers((prov, "acct-thessaly"), (asker, "acct-thessaly-asker"),
                                       (other, "acct-thessaly-other"))
    subject = _signed_in_person(c, prov)["sub"]
    _depends(A, asker, "thessaly-vault")
    need = {"id": "n-thessaly-1", "target": "thessaly-vault", "title": "Thessaly vault bound", "question": "How much?",
            "status": "open", "tlp": "GREEN", "requesters": [{"from": asker, "role": "institution", "tlp": "GREEN"}]}

    def add(d):
        d["needs"].append(need)
        d["verifiers"].append({"id": f"org-{prov}", "name": "Thessaly Proofs", "org": prov,
                               "modules": [{"target": "thessaly-vault", "name": "Thessaly vault"}]})

    S.community.update(add)
    publication = _publication_down(A, monkeypatch, times=1)
    r = c.post("/api/community/findings", json={"verifier_id": f"org-{prov}", "need_id": need["id"],
                                                "result": "partial", "title": "Thessaly vault bound", "tlp": "GREEN"})
    assert r.status_code == 200, r.text
    out = r.json()
    fid = out["finding"]["id"]
    assert publication["undelivered"] in out["delivery"]["undelivered"] and out["reassessed"] == 0
    assert out["delivery"]["retry"]["attempt"] == 2 and "delivery" not in out["finding"]
    assert told["triaged"] == []

    mine = next(f for f in c.get(f"/api/verifiers/org-{prov}").json()["findings"] if f["id"] == fid)
    assert publication["undelivered"] in mine["delivery"]["undelivered"] and set(mine["delivery"]) == set(delivery.PUBLIC)
    path = f"/api/verifiers/org-{prov}/findings/{quote(fid, safe='')}/deliver"
    assert unrelated.post(path).status_code == 403  # another organization's result
    r = c.post(path)
    assert r.status_code == 200 and r.json() == {"record": fid, "reached": 1}
    assert told["triaged"] == [(asker, fid)]
    mine = next(f for f in c.get(f"/api/verifiers/org-{prov}").json()["findings"] if f["id"] == fid)
    assert mine["delivery"]["undelivered"] is None and mine["delivery"]["reached"] == 1
    assert mine["delivery"]["delivered_by"]["by"]["sub"] == subject and "told" not in json.dumps(mine)
    e = history.entries(prov, "need", need["id"])[-1]
    assert (e["event"], e["finding"], e["reached"]) == ("recipients told", fid, 1)
    again = c.post(path)
    assert again.status_code == 409 and again.json()["detail"] == delivery.NOTHING_LEFT
    assert c.post(f"/api/verifiers/org-{prov}/findings/FND%3Anone/deliver").status_code == 404
    # those it reached see the result, never its delivery
    theirs = next(f for f in recipient.get("/api/community").json()["findings"] if f["id"] == fid)
    assert "delivery" not in theirs and "delivered" not in theirs


def test_a_restart_tells_again_at_once_what_a_stopped_attempt_left_and_says_why(A, monkeypatch, browsers):
    """An attempt was running when the server stopped: at the start its record says so and is told again at once,
    under the restart's name, even after its last attempt by itself."""
    from orrery import delivery, first_line

    oid = make_org(A, "Ilmar Relay")
    dep = make_org(A, "Ilmar Dependent")
    browsers((oid, "acct-ilmar"), (dep, "acct-ilmar-dependent"))
    _depends(A, dep, "ilmar-bridge")
    told = _quiet(monkeypatch)
    d = {"kind": "incident-report", "title": "Relay drained (ilmar)", "target": "ilmar-bridge", "tlp": "GREEN",
         "result": "partial", "audience": "everyone", "summary": "s", "indicators": []}
    _publication_down(A, monkeypatch, times=1)
    rid = first_line._publish_report(oid, d, [], publication="k-ilmar", by=ANA)["report"]["id"]
    _publication_down(A, monkeypatch, times=1)
    rid2 = first_line._publish_report(oid, {**d, "title": "Relay drained (ilmar two)"}, [], publication="k-ilmar-2",
                                      by=ANA)["report"]["id"]

    def stopped(rec, dl):  # the first was being told when the server stopped; the second had used every attempt
        dl.update(delivering={"by": ANA, "at": "2026-10-20T00:00:00Z"}, retry=None)

    def exhausted(rec, dl):
        dl.update(attempts=delivery.TRIES, retry=None)

    delivery._change("report", rid, stopped)
    delivery._change("report", rid2, exhausted)
    assert {rid, rid2} <= set(delivery.after_restart())
    first, second = _record(A, rid)["delivery"], _record(A, rid2)["delivery"]
    assert first["undelivered"] == delivery.INTERRUPTED and first["delivering"] is None
    assert second["retry"]["attempt"] == delivery.TRIES + 1 and second["retry"]["of"] == delivery.TRIES + 1
    assert {rid, rid2} <= set(delivery.retry_due())
    for x in (rid, rid2):
        assert _record(A, x).get("delivered") and _record(A, x)["delivery"]["delivered_by"]["by"] == delivery.RESTART
    assert _mine(told, rid)["triaged"] == [(dep, rid)] and _mine(told, rid2)["triaged"] == [(dep, rid2)]



def _fails_once_at_the_second(monkeypatch, told: dict, deps: list[str]) -> dict:
    """Telling the second of ``deps`` fails once (the attempt stops there, as a write that fails part way would);
    ``first``: the one told before it."""
    from orrery import first_line

    state = {"calls": 0, "failed": False, "first": None}

    def reassess(oid, rid, note):
        if oid in deps:
            state["calls"] += 1
            if state["calls"] == 1:
                state["first"] = oid
            elif not state["failed"]:
                state["failed"] = True
                raise RuntimeError("the community could not be written")
        told["triaged"].append((oid, rid))
        return True

    monkeypatch.setattr(first_line, "_reassess_item", reassess)
    return state


def test_a_report_told_again_names_only_the_organizations_told_at_that_attempt(A, monkeypatch, browsers):
    """An attempt that stopped part way told the first dependent: the attempt after it tells only the other, and its
    live event goes to the other alone, so the first is never told twice; how many it reached counts both."""
    from orrery import delivery

    oid = make_org(A, "Corvin Relay")
    deps = [make_org(A, "Corvin First"), make_org(A, "Corvin Second")]
    c, _ = browsers((oid, "acct-corvin"), (deps[0], "acct-corvin-first"))
    for dep in deps:
        _depends(A, dep, "corvin-bridge")
    told, events = _quiet(monkeypatch), _events(A, monkeypatch)
    state = _fails_once_at_the_second(monkeypatch, told, deps)
    out = _publish(A, c, oid, "s-corvin", "corvin-bridge")
    rid = out["report"]
    assert "could not be written" in out["undelivered"]
    first = state["first"]
    [second] = [x for x in deps if x != first]
    assert _record(A, rid)["delivery"]["told"] == {first: True}
    assert rid in delivery.retry_due(out["retry"]["ts"])
    assert sorted(o for o, _ in _mine(told, rid)["triaged"]) == sorted(deps)  # each one once
    said = [ev for ev in events if ev["type"] == "report" and ev["report"]["id"] == rid]
    assert [ev["reached"] for ev in said] == [[second]]
    assert _record(A, rid)["delivery"]["reached"] == 2 and _record(A, rid).get("delivered")


def test_a_result_told_again_names_only_the_organizations_whose_agents_look_at_that_attempt(A, monkeypatch, browsers):
    """The same for a result: the attempt after one that stopped part way names in its live event only the
    organization it told then, so the first one's members are not told of a new result again."""
    from orrery import delivery

    S = A.S
    told, events = _quiet(monkeypatch), _events(A, monkeypatch)
    prov = make_org(A, "Corvin Proofs")
    deps = [make_org(A, "Corvin Asker"), make_org(A, "Corvin Other Asker")]
    c, _ = browsers((prov, "acct-corvin-proofs"), (deps[0], "acct-corvin-asker"))
    for dep in deps:
        _depends(A, dep, "corvin-vault")
    state = _fails_once_at_the_second(monkeypatch, told, deps)
    need = {"id": "n-corvin-1", "target": "corvin-vault", "title": "Corvin vault bound", "question": "How much?",
            "status": "open", "tlp": "GREEN", "requesters": [{"from": deps[0], "role": "institution", "tlp": "GREEN"}]}

    def add(d):
        d["needs"].append(need)
        d["verifiers"].append({"id": f"org-{prov}", "name": "Corvin Proofs", "org": prov,
                               "modules": [{"target": "corvin-vault", "name": "Corvin vault"}]})

    S.community.update(add)
    r = c.post("/api/community/findings", json={
        "verifier_id": f"org-{prov}", "need_id": need["id"], "result": "partial", "title": "Corvin vault bound",
        "tlp": "GREEN"})
    assert r.status_code == 200, r.text
    out = r.json()
    fid = out["finding"]["id"]
    assert "could not be written" in out["delivery"]["undelivered"]
    first = state["first"]
    [second] = [x for x in deps if x != first]
    assert _record(A, fid)["delivery"]["told"] == {first: True}
    assert fid in delivery.retry_due(out["delivery"]["retry"]["ts"])
    assert sorted(o for o, _ in _mine(told, fid)["triaged"]) == sorted(deps)  # each one once
    said = [ev for ev in events if ev["type"] == "finding" and (ev.get("finding") or {}).get("id") == fid]
    assert [ev["reassessed"] for ev in said] == [[second]]
    assert _record(A, fid)["delivery"]["reached"] == 2 and _record(A, fid).get("delivered")
