"""The fast path end to end in the server, with a test backend and no model calls: a new item is
matched against an organization's files without a model and its alert and incident are raised within seconds
(measured with a stand-in clock); the agent's targeted triage of that item follows and is merged into the
analysis consistently with the full one; a CVE newly exploited in the wild alerts at once; and the source
scheduler passes what it found on."""
from __future__ import annotations

import threading

import pytest

from conftest import WAIT, make_org
from test_conversations import conversation_browser  # noqa: F401

OWN = "0x" + "cd" * 20
FILES = {
    "svc/package.json": '{"dependencies": {"lodash": "4.17.20"}}',
    "svc/package-lock.json": '{"packages": {"node_modules/lodash": {"version": "4.17.20"}}}',
    "svc/config.ts": f'const TREASURY = "{OWN}";\n',
}
T = 1_791_460_800.0  # 2026-10-08T12:00:00Z


@pytest.fixture(scope="module")
def fastco(A):
    S = A.S
    oid = make_org(A, "Fastco", "acct-fast")
    S.orgs.doc(oid, "org").write({"org_id": oid, "name": "Fastco", "version": "1", "components": [
        {"id": "payments", "name": "Payments", "kind": "service", "paths": ["svc"], "addresses": [OWN],
         "depends_on": ["across"]}], "dependencies": []})
    S.orgs.doc(oid, "triage").write({"at": "2026-10-08T11:00:00Z", "assessments": [], "chokepoints": []})
    return oid


@pytest.fixture
def world(A, fastco, monkeypatch):
    """Fastco's files, a stand-in clock for the timings, and what the fast path raised."""
    from orrery import first_line

    S = A.S
    real = S.orgs.read_files
    monkeypatch.setattr(S.orgs, "read_files", lambda oid: dict(FILES) if oid == fastco else real(oid))
    monkeypatch.setattr(S.timings, "clock", lambda: T)
    got = {"events": [], "incidents": [], "triage": [], "opened": threading.Event()}
    monkeypatch.setattr(S, "emit", got["events"].append)
    monkeypatch.setattr(first_line, "_open_incident",
                        lambda oid, ev: (got["incidents"].append((oid, ev)), got["opened"].set()))
    monkeypatch.setattr(S, "triage_item", lambda oid, iid, note="", matches=None: got["triage"].append((oid, iid, matches)) or True)
    return got


def _advisory(iid, published, tlp="CLEAR", severity="high"):
    from risk_triage.model import Item, Provenance

    return Item(id=iid, kind="advisory", title=f"Prototype pollution ({iid})", summary="merge pollutes Object.prototype",
                provenance=Provenance("advisory-db", "OSV.dev (npm)", None, "2026-10-08T11:59:58Z", "h",
                                      published_at=published, tlp=tlp),
                severity=severity, stats={"modified": published, "aliases": ["CVE-2026-7777"]},
                packages=[{"ecosystem": "npm", "name": "lodash",
                           "ranges": [{"type": "SEMVER", "events": [{"introduced": "0"}, {"fixed": "4.17.21"}]}]}])


# ------------------------------------------------------------------ the fast path
def test_a_new_advisory_raises_the_alert_and_the_incident_within_seconds_for_the_organization_it_touches(A, fastco, world,
                                                                                                       monkeypatch):
    """Within seconds because the match needs no model: the alert is raised before ``on_items`` returns and nothing
    asks a model (the targeted triage it queues, ``world["triage"]``, runs after)."""
    from orrery import fast_path

    def no_model(*args, **kwargs):
        raise AssertionError("the fast path asked a model")

    monkeypatch.setattr(A.S, "llm_for", no_model)
    it = _advisory("GHSA-fast-0001-0001", "2026-10-08T11:59:18Z")
    A.S.intel.add(it)
    rows = fast_path.on_items([it], "osv", fetched_at="2026-10-08T11:59:58Z")
    assert [r["org"] for r in rows] == [fastco]
    alert = next(e for e in world["events"] if e["type"] == "alert" and e.get("record") == it.id)
    assert alert["org"] == fastco and alert["kind"] == "record-match" and "4.17.20" in alert["title"]
    # timed with the stand-in clock: published 11:59:18, fetched 11:59:58, matched 12:00:00
    assert alert["timing"]["basis"] == "modified" and alert["timing"]["fetchedAfter"] == 40.0
    assert alert["timing"]["detectedAfter"] == 42.0
    assert world["opened"].wait(WAIT)
    oid, ev = world["incidents"][0]
    assert oid == fastco and ev["kind"] == "record-match" and ev["record"] == it.id and ev["timing"]["detectedAfter"] == 42.0
    (t_oid, t_iid, matches), = world["triage"]
    assert (t_oid, t_iid) == (fastco, it.id) and matches[0]["strength"] == "installed"
    # one alert per thing: the same version again changes nothing
    assert fast_path.on_items([it], "osv") == []


def test_an_item_an_organization_may_not_read_is_not_matched_for_it(A, fastco, world):
    from orrery import fast_path

    it = _advisory("RPT:red-0001", "2026-10-08T11:59:18Z", tlp="RED")
    assert fast_path.on_items([it], "upload") == [] and world["triage"] == []


@pytest.mark.parametrize("platform_name", [None, "Connected platform"])
def test_a_storage_failure_names_the_backend_when_it_has_a_display_name(A, monkeypatch, platform_name):
    from orrery import fast_path
    from orrery.backend import BackendError

    monkeypatch.setattr(A.S.sys, "platform_name", platform_name, raising=False)
    reason = fast_path._reason(BackendError(503, "storage unavailable", "GET /files"))
    assert reason == f"{platform_name or 'Storage'} answered 503: storage unavailable"


def test_files_that_cannot_be_read_are_shown_and_read_again_and_what_arrived_meanwhile_is_matched(
    A, fastco, world, monkeypatch, conversation_browser,
):
    """When storage returns 503, the watch reports the missing inventory and matches the waiting record after retry."""
    from orrery import fast_path, freshness
    from orrery.backend import BackendError

    S = A.S
    browser = conversation_browser(fastco, "acct-fast")
    readable = {"now": False}

    def read_files(oid):
        if oid == fastco and not readable["now"]:
            raise BackendError(503, "service 'storage_service' is unavailable on this Gateway: Tool not found: "
                                      "storage_service", "GET /v1/storage/records/orrery-svc__a/download")
        return dict(FILES) if oid == fastco else {}

    monkeypatch.setattr(S.orgs, "read_files", read_files)
    monkeypatch.setattr(fast_path, "_UNREAD", {})
    fast_path.forget(fastco)
    assert ("npm", "lodash", "4.17.20") not in fast_path.packages()
    u = fast_path.unread_of(fastco)
    assert "Tool not found: storage_service" in u["error"] and u["tries"] == 1 and u["waiting"] == 0
    assert any(e["type"] == "files-unread" and e["org"] == fastco and e["unread"] for e in world["events"])
    it = _advisory("GHSA-unread-0001", "2026-10-08T11:59:18Z")
    A.S.intel.add(it)
    assert fast_path.on_items([it], "osv") == [] and fast_path.unread_of(fastco)["waiting"] == 1
    # the organization's own screen says so; the source list counts it without naming it
    response = browser.get(f"/api/orgs/{fastco}")
    assert response.status_code == 200, response.text
    assert response.json()["filesUnread"]["waiting"] == 1
    monkeypatch.setenv("ORRERY_FEED_REFRESH_MINUTES", "0")
    osv = next(s for s in freshness.source_list() if s.get("feed") == "osv_query")
    assert osv["refreshOff"] is True
    assert osv["unread"]["organizations"] == 1 and fastco not in str(osv)
    # not before it is due; then read again: the record that waited is matched, and the screen clears
    assert fast_path.retry_unread(now=0) == []
    readable["now"] = True
    assert fast_path.retry_unread(now=fast_path._UNREAD[fastco]["next"] + 1) == [fastco]
    assert fast_path.unread_of(fastco) is None
    assert any(e["type"] == "alert" and e.get("record") == it.id and e["org"] == fastco for e in world["events"])
    assert ("npm", "lodash", "4.17.20") in fast_path.packages()


def test_a_new_address_on_a_list_and_an_incident_at_a_dependency_open_incidents(A, fastco, world):
    from risk_triage.model import Item, Provenance

    from orrery import fast_path

    lst = Item(id="IOC:test-list", kind="ioc", title="Test sanctions list", summary="",
               provenance=Provenance("feed", "test", None, "2026-10-08T12:00:00Z", "h"), addresses=["0x" + "9" * 40, OWN])
    rows = fast_path.on_items([lst], "ofac_eth", new_addresses={"IOC:test-list": [OWN]})
    assert [r["matches"][0]["kind"] for r in rows] == ["address"] and rows[0]["incident"] is True
    inc = Item(id="HACK:across-2026-10-08", kind="incident", title="Across — bridge exploit", summary="",
               provenance=Provenance("feed", "DeFiLlama hacks dataset", None, "2026-10-08T12:00:00Z", "h",
                                     published_at="2026-10-08"), targets=["across"])
    rows = fast_path.on_items([inc], "defillama_hacks")
    assert rows[0]["matches"][0]["kind"] == "target" and rows[0]["timing"]["basis"] == "fetch"


def test_the_scheduler_passes_what_a_source_brought_to_the_fast_path_and_reschedules_it(A, monkeypatch):
    from orrery import fast_path, feeds, freshness

    S, seen = A.S, []
    it = _advisory("GHSA-sched-0001", "2026-10-08T11:59:18Z")
    monkeypatch.setattr(S.osv, "changes", lambda ecos: [it])
    monkeypatch.setattr(S.osv, "last", {"osv_modified": {"ok": True, "conditional": True}})
    monkeypatch.setattr(fast_path, "on_items", lambda items, source, **kw: seen.append((source, [i.id for i in items])) or [])
    monkeypatch.setattr(fast_path, "ecosystems", lambda cached_only=False: {"npm"})
    monkeypatch.setattr(S, "emit", lambda ev: None)
    now = [5000.0]
    sched = feeds.Schedule(["osv_modified"], clock=lambda: now[0], env={})
    assert freshness.poll(sched.due(), sched) == {"osv_modified": 1}
    # under the source's registry id, which the sources list looks its detection delay up by
    assert seen == [("osv_modified", ["GHSA-sched-0001"])] and sched.next["osv_modified"] == 5000.0 + 120
    assert sched.due() == []


# ------------------------------------------------------------------ the targeted triage
def test_targeted_findings_replace_the_same_record_and_component_keep_their_id_and_add_new_ones():
    from orrery import targeted

    tri = {"at": "2026-10-08T09:00:00Z", "assessments": [
        {"id": "A1", "item_id": "GHSA-1", "component_id": "payments", "priority": "P2", "applicability": "assumed",
         "user_need": 0.5, "seen_at": "2026-10-08T09:00:00Z"},
        {"id": "A2", "item_id": "INC:x", "component_id": "payments", "priority": "watch", "applicability": "insufficient"}]}
    new = [{"id": "A1", "item_id": "GHSA-1", "component_id": "payments", "priority": "P1", "applicability": "confirmed",
            "user_need": 0.9},
           {"id": "A2", "item_id": "GHSA-9", "component_id": "payments", "priority": "P3", "applicability": "assumed",
            "user_need": 0.4}]
    targeted.merge(tri, new, ["GHSA-1", "GHSA-9"], seconds=61.0, answer="GHSA-1 applies", at="2026-10-08T12:01:01Z")
    by = {a["item_id"]: a for a in tri["assessments"]}
    assert by["GHSA-1"]["id"] == "A1" and by["GHSA-1"]["priority"] == "P1"
    assert by["GHSA-1"]["seen_at"] == "2026-10-08T09:00:00Z"  # first seen when the full analysis found it
    assert by["GHSA-9"]["id"] == "A3" and by["GHSA-9"]["seen_at"] == "2026-10-08T12:01:01Z"
    assert by["INC:x"]["id"] == "A2"  # untouched
    assert [a["id"] for a in tri["assessments"]] == ["A1", "A3", "A2"]  # by priority, as the full analysis orders them
    assert tri["stats"]["byPriority"] == {"P1": 1, "P3": 1, "watch": 1}
    assert tri["updates"][0]["records"] == ["GHSA-1", "GHSA-9"] and tri["updates"][0]["seconds"] == 61.0


def test_a_full_analysis_keeps_first_seen_times_and_what_targeted_triage_found_while_it_ran():
    from orrery import targeted
    from orrery.timing import epoch

    started = epoch("2026-10-08T12:00:00Z")
    previous = {"at": "2026-10-08T09:00:00Z", "assessments": [
        {"id": "A1", "item_id": "GHSA-1", "component_id": "payments", "seen_at": "2026-10-08T09:00:00Z", "priority": "P2"},
        {"id": "A7", "item_id": "GHSA-late", "component_id": "payments", "priority": "P1", "seen_at": "2026-10-08T12:05:00Z",
         "targeted": {"at": "2026-10-08T12:05:00Z", "records": ["GHSA-late"]}},
        {"id": "A8", "item_id": "GHSA-early", "component_id": "payments", "priority": "P3",
         "targeted": {"at": "2026-10-08T11:00:00Z", "records": ["GHSA-early"]}}]}
    tri = {"at": "2026-10-08T12:10:00Z", "assessments": [
        {"id": "A1", "item_id": "GHSA-1", "component_id": "payments", "priority": "P2"},
        {"id": "A2", "item_id": "GHSA-2", "component_id": "payments", "priority": "P3"}]}
    targeted.stamp(previous, tri, started)
    by = {a["item_id"]: a for a in tri["assessments"]}
    assert by["GHSA-1"]["seen_at"] == "2026-10-08T09:00:00Z"
    assert by["GHSA-late"]["priority"] == "P1" and by["GHSA-late"]["seen_at"] == "2026-10-08T12:05:00Z"
    assert "GHSA-early" not in by  # found before the full analysis started: the full analysis read it


def test_a_targeted_triage_waits_for_the_backend_then_runs_once_and_updates_the_analysis(A, fastco, monkeypatch):
    from risk_triage.agent_triage import TargetedTriage
    from risk_triage.model import Assessment

    from orrery import agent_runner, targeted

    S, events, done = A.S, [], threading.Event()
    monkeypatch.setattr(S.orgs, "read_files", lambda oid: dict(FILES))
    monkeypatch.setattr(S, "emit", lambda ev: (events.append(ev), ev.get("type") == "triage" and done.set()))
    calls = []

    def run(S_, oid, org, name, files, ids, **kw):
        calls.append((oid, ids, kw.get("matches")))
        return TargetedTriage([Assessment("A1", ids[0], "payments", "lodash prototype pollution", "confirmed",
                                          ["merge() is called on request bodies"], [], [], 0.8, 0.9, "P1")],
                              "It applies.", {"seconds": 1}, [])

    monkeypatch.setattr(agent_runner, "run_targeted", run)
    monkeypatch.setattr(S.sys, "health", lambda force=False: {"ok": False})
    assert targeted.triage_item(fastco, "GHSA-wait-0001", "a new advisory", [{"kind": "package"}]) is True
    assert targeted.pending(fastco) == ["GHSA-wait-0001"] and calls == []  # The backend is not ready yet.
    assert targeted.triage_item(fastco, "GHSA-wait-0002", "another") is True
    monkeypatch.setattr(S.sys, "health", lambda force=False: {"ok": True})
    targeted.resume(fastco)
    assert done.wait(WAIT)
    assert len(calls) == 1 and calls[0][1] == ["GHSA-wait-0001", "GHSA-wait-0002"]  # together, in one run
    tri = S.orgs.doc(fastco, "triage").read()
    a = next(x for x in tri["assessments"] if x["item_id"] == "GHSA-wait-0001")
    assert a["priority"] == "P1" and a["targeted"]["records"] == ["GHSA-wait-0001", "GHSA-wait-0002"] and a["seen_at"]
    from orrery import history  # what this run gave the finding, by the agent, is in the organization's history

    (e,) = [x for x in history.entries(fastco, "finding", "GHSA-wait-0001|payments") if x["event"] == "assessed"]
    assert (e["run"], e["state"], e["priority"], e["by"]["agent"]) == ("targeted", "confirmed", "P1", "orrery-triage")
    assert S.timings.row("GHSA-wait-0001", fastco).get("triaged")
    assert targeted.pending(fastco) == []
    assert targeted.triage_item(make_org(A, "Unanalysed", "acct-un"), "GHSA-x") is False


# ------------------------------------------------------------------ exploited in the wild
def test_a_cve_newly_exploited_in_the_wild_alerts_the_organizations_whose_findings_cite_it(A, fastco, world, monkeypatch):
    from risk_triage.model import Item, Provenance

    from orrery import fast_path

    S = A.S
    S.intel.add(Item(id="GHSA-epss", kind="advisory", title="GHSA-epss", summary="", stats={"aliases": ["CVE-2026-1002"]},
                     provenance=Provenance("advisory-db", "OSV.dev", None, "2026-10-08T10:00:00Z", "h")))
    S.orgs.doc(fastco, "triage").write({"at": "2026-10-08T11:00:00Z", "chokepoints": [], "assessments": [
        {"id": "A2", "item_id": "GHSA-epss", "component_id": "payments", "priority": "P3", "applicability": "assumed"}]})
    monkeypatch.setattr(S.signals, "kev", {"CVE-2026-1002": {"added": "2026-10-08", "name": "lodash merge",
                                                             "source": "Vendor KEV"}})
    # a second catalog in KEV's format (its registry id vendor_kev) lists it: the detection is that source's
    rows = fast_path.on_kev(["CVE-2026-1002"], "vendor_kev")
    # every organization whose findings cite it (others in this session may too), each once
    assert [(r["org"], r["item"]) for r in rows if r["org"] == fastco] == [(fastco, "GHSA-epss")]
    assert world["opened"].wait(WAIT) and world["incidents"][-1][1]["severity"] == "critical"
    assert any(e["type"] == "triage" and e["org"] == fastco for e in world["events"])
    alert = next(e for e in world["events"] if e["type"] == "alert" and e.get("org") == fastco and e["record"] == "GHSA-epss")
    assert alert["source"] == "vendor_kev" and "Vendor KEV" in alert["title"]
    assert S.timings.last_for_source("vendor_kev")["item"] == "KEV:CVE-2026-1002"
    assert fast_path.on_kev(["CVE-2026-1002"], "vendor_kev") == []  # once
