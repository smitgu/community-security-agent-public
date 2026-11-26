"""A share draft is published once (``first_line._publish_share``): an approval claims it from ready to publishing in
one change, under the drafts' lock, with the draft's publication key; a second approval meanwhile, or after, is
refused; a publication that fails leaves the draft ready again with why, unless its record reached others (then it
is published); when what follows its record's publication fails, the draft is published all the same and says its
recipients may not all have been told, and they are told again (``delivery``: by itself, by a member, after a
restart); the team's rule leaves a draft as its publication settled it; and a restart settles a draft caught
publishing by its key, telling the recipients of a record that reached the community before them."""
from __future__ import annotations

import threading
from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi.testclient import TestClient

from conftest import WAIT, client, make_org

ANA = {"sub": "acct-ana", "name": "Ana"}
BEN = {"sub": "acct-ben", "name": "Ben"}


@pytest.fixture
def halden(A, monkeypatch):
    from orrery import first_line, state
    from orrery.backend import TrialServices, open_ports, require_choice

    S = A.S
    oid = make_org(A, "Halden Relay", "acct-ana")
    monkeypatch.setattr(first_line.S, "reanalyze", lambda oid, note: False)
    monkeypatch.setattr(S, "request_sync", lambda: None)
    read_files = S.orgs.read_files
    monkeypatch.setattr(S.orgs, "read_files", lambda alias: {"ops/relay.md": "the relay runs on a host of its own\n"}
                        if alias == oid else read_files(alias))
    if not S.trial:
        yield oid
        return

    # This test uses the app's routes without the lifespan, so open the trial ports here.
    choice = require_choice(state.STATE_DIR)
    trial = TrialServices(open_ports(S, choice, root=state.REPO, data_dir=state.STATE_DIR,
                                     mcp_url="http://127.0.0.1:8787/mcp/"))
    monkeypatch.setattr(S, "sys", trial)
    monkeypatch.setattr(S.orgs, "sys", trial)
    monkeypatch.setattr(S.provisioner, "sys", trial)
    monkeypatch.setattr(S, "actor", state.State.actor.__get__(S))
    monkeypatch.setattr(S.orgs, "actor", S.actor)
    try:
        yield oid
    finally:
        trial.close()


@pytest.fixture
def publication_client(A, halden, monkeypatch):
    from orrery import access

    sessions = A.S.sessions
    if isinstance(sessions, access.TrialSessions):
        monkeypatch.setitem(sessions.organizations, halden, {"alias": halden, "name": "Halden Relay"})
        link = sessions.binding.issue_link("http://127.0.0.1")
        session_id = sessions.binding.consume(parse_qs(urlsplit(link).query)["key"][0])
        assert session_id
        sessions.select(session_id, halden)
        browser = TestClient(A.app, base_url="http://127.0.0.1", client=("127.0.0.1", 50000))
        browser.cookies.set(A.S.cookies.name(access.COOKIE), session_id)
        browser.headers["x-orrery-csrf"] = sessions.binding.csrf(session_id)
    else:
        browser = client(A, "acct-ana")
    try:
        yield browser
    finally:
        browser.close()


def _ready(A, oid: str, sid: str) -> str:
    """A ready draft, and the digest of its preview (what a member reviews before approving)."""
    from orrery import first_line

    A.S.orgs.doc(oid, "shares").write({"items": [{"id": sid, "status": "ready", "trigger": {"kind": "incident"}, "draft": {
        "kind": "incident-report", "title": f"Relay drained ({sid})", "target": "base", "tlp": "GREEN",
        "result": "observed", "audience": "everyone", "summary": "the relay signed a drain; block the address",
        "remedy": "Block 0x" + "cd" * 20, "evidence": [], "indicators": [], "share": [], "keep_private": []}}]})
    return first_line.share_outgoing(oid, _item(A, oid, sid))["digest"]


def _item(A, oid: str, sid: str) -> dict:
    return next(x for x in A.S.orgs.doc(oid, "shares").read()["items"] if x["id"] == sid)


def _reports(A, oid: str, sid: str) -> list[dict]:
    return [r for r in A.S.community.read().get("reports") or [] if r.get("org") == oid and sid in r.get("title", "")]


def test_two_approvals_at_once_publish_one_report(A, halden, monkeypatch, publication_client):
    """Two members approve the same ready draft at the same moment: one report reaches the others, the second
    approval is refused, and the draft keeps the approval that published it."""
    from fastapi import HTTPException

    from orrery import first_line

    digest = _ready(A, halden, "s-twice")
    inside, second_done = threading.Event(), threading.Event()
    real = first_line.share_outgoing

    def gated(oid, x):  # the first approval prepares what is shared; the second comes meanwhile
        if not inside.is_set():
            inside.set()
            second_done.wait(WAIT)
        return real(oid, x)

    monkeypatch.setattr(first_line, "share_outgoing", gated)
    out, refused = {}, {}

    def second():
        inside.wait(WAIT)
        try:
            out["ben"] = first_line._publish_share(halden, "s-twice", BEN, digest)
        except HTTPException as e:
            refused["ben"] = (e.status_code, e.detail)
        second_done.set()

    t = threading.Thread(target=second)
    t.start()
    out["ana"] = first_line._publish_share(halden, "s-twice", ANA, digest)
    t.join(WAIT)
    assert len(_reports(A, halden, "s-twice")) == 1
    assert list(out) == ["ana"] and refused == {"ben": (409, "another approval is publishing this draft now: it is "
                                                              "published once")}
    item = _item(A, halden, "s-twice")
    assert item["status"] == "published" and item["published"]["approved_by"]["sub"] == "acct-ana"
    assert _reports(A, halden, "s-twice")[0]["publication"] == item["publication"]
    from orrery import history

    assert [e["by"]["sub"] for e in history.entries(halden, "share", "s-twice") if e["event"] == "published"] == ["acct-ana"]
    # an approval after it was published is refused too, through the route as well
    with pytest.raises(HTTPException) as e:
        first_line._publish_share(halden, "s-twice", BEN, digest)
    assert e.value.status_code == 409 and "published already" in e.value.detail
    r = publication_client.post(f"/api/orgs/{halden}/shares/s-twice/publish", json={"digest": digest})
    assert r.status_code == 409 and len(_reports(A, halden, "s-twice")) == 1


def test_a_publication_that_failed_before_reaching_anyone_is_ready_again_with_why(A, halden, monkeypatch):
    from orrery import first_line

    digest = _ready(A, halden, "s-fail")
    real = first_line._publish_report
    calls = []

    def once_down(*a, **k):
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("the community could not be written")
        return real(*a, **k)

    monkeypatch.setattr(first_line, "_publish_report", once_down)
    with pytest.raises(RuntimeError):
        first_line._publish_share(halden, "s-fail", ANA, digest)
    item = _item(A, halden, "s-fail")
    assert item["status"] == "ready" and not _reports(A, halden, "s-fail")
    assert "nothing reached others" in item["publish_error"] and "could not be written" in item["publish_error"]
    first_line._publish_share(halden, "s-fail", ANA, digest)  # approved again: published, once
    assert _item(A, halden, "s-fail")["status"] == "published" and len(_reports(A, halden, "s-fail")) == 1


def test_a_publication_whose_delivery_failed_is_published_and_not_published_again(A, halden, monkeypatch):
    from fastapi import HTTPException

    from orrery import first_line

    digest = _ready(A, halden, "s-half")
    real_add = A.S.intel.add
    calls = []

    def add_once_down(it):
        calls.append(it)
        if len(calls) == 1:
            raise RuntimeError("the shared records could not be indexed")
        return real_add(it)

    monkeypatch.setattr(A.S.intel, "add", add_once_down)
    out = first_line._publish_share(halden, "s-half", ANA, digest)  # in the community; what follows it failed
    item = _item(A, halden, "s-half")
    assert item["status"] == "published" and item["published"]["report"] == _reports(A, halden, "s-half")[0]["id"]
    assert "its recipients may not all have been told" in item["published"]["undelivered"] == out["undelivered"]
    assert item["published"]["retry"]["attempt"] == 2  # told again by itself (tests/test_delivery.py)
    with pytest.raises(HTTPException) as e:
        first_line._publish_share(halden, "s-half", BEN, digest)
    assert e.value.status_code == 409 and len(_reports(A, halden, "s-half")) == 1


def test_the_community_takes_one_report_per_publication_key(A, halden):
    from orrery import first_line

    d = {"kind": "incident-report", "title": "Relay drained (s-key)", "target": "base", "tlp": "GREEN",
         "result": "partial", "audience": "everyone", "summary": "s", "indicators": []}
    one = first_line._publish_report(halden, d, [], publication="k-one", by=ANA)
    again = first_line._publish_report(halden, d, [], publication="k-one", by=BEN)
    assert again["again"] and again["report"]["id"] == one["report"]["id"] and len(_reports(A, halden, "s-key")) == 1


def test_a_restart_settles_a_draft_caught_publishing(A, halden):
    from orrery import first_line, history

    S = A.S
    S.orgs.doc(halden, "shares").write({"items": [
        {"id": "s-reached", "status": "publishing", "publication": "k-reached", "trigger": {"kind": "incident"},
         "publishing": {"by": ANA, "at": "2026-10-17T00:00:00Z"}, "draft": {"title": "x", "tlp": "GREEN"}},
        {"id": "s-not", "status": "publishing", "publication": "k-not", "trigger": {"kind": "incident"},
         "publishing": {"by": ANA, "at": "2026-10-17T00:00:00Z"}, "draft": {"title": "y", "tlp": "GREEN"}}]})
    S.community.update(lambda d: d.setdefault("reports", []).append(
        {"id": "REPORT:halden-relay:reached", "org": halden, "title": "x", "publication": "k-reached",
         "summary": "The relay recovered.", "at": "2026-10-17T00:00:00Z", "delivered": "2026-10-17T00:00:01Z"}))
    first_line._resume_shares(halden)
    reached, not_yet = _item(A, halden, "s-reached"), _item(A, halden, "s-not")
    assert reached["status"] == "published" and reached["published"]["record"] == "REPORT:halden-relay:reached"
    assert reached["published"]["undelivered"] is None  # its recipients were told before the restart
    assert not_yet["status"] == "ready" and "approve it again" in not_yet["interrupted"]
    assert history.entries(halden, "share", "s-not")[-1]["event"] == "publication interrupted"
    assert history.entries(halden, "share", "s-reached")[-1]["event"] == "published"


def _quiet(monkeypatch):
    """What a delivery starts at the dependents (their incidents, their agents' triage), recorded instead of run."""
    from orrery import first_line

    from orrery import delivery

    told = {"incidents": [], "triaged": []}
    monkeypatch.setattr(delivery, "spawn", lambda fn, *a, **k: fn(*a, **k))  # an attempt by itself, here
    monkeypatch.setattr(first_line, "_open_incident", lambda oid, ev, *a: told["incidents"].append((oid, ev["record"])))
    monkeypatch.setattr(first_line, "_reassess_item", lambda oid, rid, note: told["triaged"].append((oid, rid)) or True)
    return told


def _down_once(monkeypatch, obj, name: str, why: str):
    real, calls = getattr(obj, name), []

    def once(*a, **k):
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError(why)
        return real(*a, **k)

    monkeypatch.setattr(obj, name, once)


def test_a_report_whose_recipients_were_not_all_told_is_delivered_by_its_key_and_after_a_restart(A, halden, monkeypatch):
    """A record whose delivery failed part way is delivered whole when its key is published again, and a restart that
    finds a draft it caught publishing, with its record in the community but not delivered, tells the recipients
    itself (at once, by ``retries``), under the restart's name."""
    from orrery import delivery, first_line, history

    _quiet(monkeypatch)
    d = {"kind": "incident-report", "title": "Relay drained (s-undelivered)", "target": "base", "tlp": "GREEN",
         "result": "observed", "audience": "everyone", "summary": "s", "indicators": []}
    _down_once(monkeypatch, A.S.intel, "add", "the shared records could not be indexed")
    out = first_line._publish_report(halden, d, [], publication="k-undelivered", by=ANA)
    assert "could not be indexed" in out["delivery"]["undelivered"] and out["reached"] is None
    (rep,) = [r for r in A.S.community.read()["reports"] if r.get("publication") == "k-undelivered"]
    assert not rep.get("delivered")
    again = first_line._publish_report(halden, d, [], publication="k-undelivered", by=BEN)
    assert again["again"] and again["report"]["id"] == rep["id"] and _record(A, rep["id"]).get("delivered")
    assert again["delivery"]["delivered_by"]["by"] == BEN and rep["id"] in A.S.intel.items

    # another one, and the server stops while its recipients are being told
    rid = first_line._publish_report(halden, {**d, "title": "Relay drained (s-restart)"}, [], publication="k-restart",
                                     by=ANA)["report"]["id"]

    def stopped(r, dl):
        r.pop("delivered", None)
        dl.update(delivering={"by": ANA, "at": "2026-10-17T00:00:01Z"})

    delivery._change("report", rid, stopped)
    A.S.orgs.doc(halden, "shares").write({"items": [
        {"id": "s-restart", "status": "publishing", "publication": "k-restart", "trigger": {"kind": "incident"},
         "publishing": {"by": ANA, "at": "2026-10-17T00:00:00Z"}, "draft": {"title": "x", "tlp": "GREEN"}}]})
    first_line._resume_shares(halden)
    x = _item(A, halden, "s-restart")
    assert x["status"] == "published" and x["published"]["record"] == rid
    assert rid in delivery.after_restart()
    x = _item(A, halden, "s-restart")
    assert x["published"]["undelivered"] == delivery.INTERRUPTED and x["published"]["retry"]["after"] == "restart"
    assert rid in delivery.retry_due()
    x = _item(A, halden, "s-restart")
    assert x["published"]["undelivered"] is None and x["published"]["delivered_by"]["by"] == delivery.RESTART
    assert _record(A, rid).get("delivered")
    events = [e["event"] for e in history.entries(halden, "share", "s-restart")]
    assert events[-2:] == ["published", "recipients told"]
    assert history.entries(halden, "share", "s-restart")[-2]["undelivered"] == delivery.INTERRUPTED


def test_a_draft_being_published_is_not_set_aside_and_the_refusal_says_why(A, halden, publication_client):
    A.S.orgs.doc(halden, "shares").write({"items": [
        {"id": "s-busy", "status": "publishing", "publication": "k-busy", "trigger": {"kind": "incident"},
         "publishing": {"by": ANA, "at": "2026-10-17T00:00:00Z"}, "draft": {"title": "x", "tlp": "GREEN"}}]})
    r = publication_client.post(f"/api/orgs/{halden}/shares/s-busy/dismiss")
    assert r.status_code == 409 and "it is being published now" in r.json()["detail"]
    assert "set aside already" not in r.json()["detail"] and _item(A, halden, "s-busy")["status"] == "publishing"


def _record(A, rid: str) -> dict:
    d = A.S.community.read()
    return next(x for x in [*(d.get("reports") or []), *(d.get("findings") or [])] if x["id"] == rid)
