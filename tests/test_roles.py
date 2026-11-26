"""The roles beyond an organization's own analysis, each from its sample organization and the demo's relationships
(``samples.yaml``), with the first step its role button opens, run with a scripted model:

* the auditor (Larkspur Assurance) reads Thornbury Trust Bank's evidence on record against NIST CSF 2.0 under its audit
  engagement, each read in the bank's history, and its agent drafts the evidence requests for the gaps;
* the supervisor (Corriden Financial Authority) sees the reports of the institutions it supervises consolidated
  across them, de-identified figures with no count below the threshold, and its agent's consolidation;
* the researcher (Wrenfield Lab) has its agent draft the advisory under its embargo, at AMBER+STRICT to the vendor
  first and to every member as GREEN at the release, and scores its detector on its bench next to the live rule;
* the deployment's operator (the standards body, Selvane Sharing Council) reads de-identified figures across the
  community and exports the standards input report with members' notes, with no member named.

What one organization reads of another is a relationship's grant in force, never its role."""
from __future__ import annotations

from contextlib import ExitStack
import json
import shutil
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from jsonschema import Draft202012Validator

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app" / "core"))
sys.path.insert(0, str(ROOT / "app" / "server"))

from conftest import ACCOUNTS, client, platform_tests  # noqa: E402
from test_backend_start import grant_free_browser
from workflow_peer import WorkflowAnswers, WorkflowPeer

SAMPLES = ROOT / "samples" / "organizations"
NAMES = {"kairos-pay": "Kairos Pay", "thornbury-bank": "Thornbury Trust Bank", "ashgrove-settlement": "Ashgrove Settlement",
         "quillon-systems": "Quillon Systems", "larkspur-assurance": "Larkspur Assurance",
         "corriden-authority": "Corriden Financial Authority", "wrenfield-lab": "Wrenfield Lab",
         "selvane-council": "Selvane Sharing Council"}


class Scripted(WorkflowAnswers):
    """Outside-model answers observed through the real SDK Task peer."""


def _files(alias: str) -> dict[str, str]:
    folder = SAMPLES / alias
    if not folder.is_dir():
        return {}
    return {str(p.relative_to(folder)).replace("\\", "/"): p.read_text(encoding="utf-8")
            for p in folder.rglob("*") if p.is_file()}


def _session_subject(browser, alias):
    response = browser.get("/api/auth/session")
    assert response.status_code == 200, response.text
    session = response.json()
    assert session["signedIn"] and session["org"] == alias
    return session["subject"]


def _connected_role_organization(A, alias, name, monkeypatch):
    gateway, backend = A._test_gateway
    assert A.S.sys is backend
    support = platform_tests()
    data = Path(A.STATE_DIR)
    if alias not in gateway.organizations:
        support.add_test_organization(gateway, backend.auth, data, alias, f"acct-{alias}")

    organization = gateway.keycloak.organizations[gateway.organizations[alias]]
    monkeypatch.setattr(organization, "name", name)
    if alias in backend.auth.service_identities:
        return
    admins = gateway.keycloak.group(organization, "admins")
    # A seed organization may already exist without a demo administrator.
    with monkeypatch.context() as setup:
        setup.setattr(admins, "members", admins.members | {gateway.person("demo")})
        support.enable_test_service(gateway, backend.auth, data, alias)


@pytest.fixture
def demo(A, monkeypatch, tmp_path):
    """The demo's sample organizations (each one's workspace, as a member's sign-in makes it), the demo's
    relationships taken up from samples.yaml, a member's session for each and a scripted model for their agents; the
    registries, the community, the shared items and the workspaces are put back after the test."""
    from orrery import samples

    S = A.S
    connected = getattr(A, "_test_gateway", None)
    before, verifiers = S.registry.relationships.all(), S.registry.verifiers.all()
    seeded = S.registry.relationships.file.path.with_name("samples-seeded.json")
    community = S.community.read()
    items = set(S.intel.items)
    for alias, name in NAMES.items():
        if connected is not None:
            _connected_role_organization(A, alias, name, monkeypatch)
        S.orgs.ensure(alias, name)
        monkeypatch.setitem(ACCOUNTS, f"acct-{alias}", alias)
    monkeypatch.setattr(S, "request_sync", lambda: None)
    box = SimpleNamespace(model=Scripted({}), connected=connected is not None)
    monkeypatch.setattr(S, "view", lambda member: SimpleNamespace(items={}, search=lambda *a, **k: [],
                                                                  related=lambda *a, **k: []))
    monkeypatch.setattr(S.orgs, "read_files", _files)
    box.S, box.added = S, samples.seed(S)
    with ExitStack() as cleanup:
        if S.trial:
            box.as_ = _trial_role_browsers(A, box, tmp_path, monkeypatch, cleanup)
            box.subject = lambda alias: "local-trial-user"
            box.model_name = "mock"
        else:
            peer = cleanup.enter_context(WorkflowPeer(lambda: box.model))
            subjects = {}
            if connected is None:
                cleanup.enter_context(peer.bound(S))
            else:
                def scripted_tasks(who, *, oid=None, route=None, startup=False):
                    actor = peer.actor(getattr(who, "org", None) or oid)
                    return peer.client(actor, oid=oid, route=route)

                monkeypatch.setattr(S, "llm_for", scripted_tasks)

            def sign_in(alias):
                browser = client(A, f"acct-{alias}")
                cleanup.callback(browser.close)
                if connected is not None:
                    subjects[alias] = _session_subject(browser, alias)
                return browser

            box.as_ = sign_in
            box.subject = subjects.__getitem__ if connected is not None else lambda alias: f"acct-{alias}"
            box.model_name = "scripted"
        yield box
    S.registry.relationships.file.write({"records": before})
    S.registry.verifiers.file.write({"records": verifiers})
    seeded.unlink(missing_ok=True)
    S.community.update(lambda d: (d.clear(), d.update(community)))
    for iid in set(S.intel.items) - items:
        S.intel.items.pop(iid, None)
    for alias in NAMES:
        shutil.rmtree(S.orgs.root / alias, ignore_errors=True)


def _trial_role_browsers(A, box, tmp_path, monkeypatch, cleanup):
    from fastapi.testclient import TestClient

    from agent_backend_switch.backend import BackendChoice, write
    from agent_backend_switch.mock import agent as mock_agent
    from orrery.backend import TrialServices, open_ports

    state = A.S
    choice = BackendChoice("none")
    write(tmp_path / "identity", choice)
    backend = TrialServices(open_ports(state, choice, root=ROOT, data_dir=tmp_path,
                                      mcp_url="http://127.0.0.1:8787/mcp/"))
    cleanup.callback(backend.close)
    for owner in (state, state.orgs, state.provisioner):
        monkeypatch.setattr(owner, "sys", backend)
    actor = type(state).actor.__get__(state)
    monkeypatch.setattr(state, "actor", actor)
    monkeypatch.setattr(state.orgs, "actor", actor)
    agent = backend.ports.agent._agent
    run = agent.run

    def record_message(name, *, text, **kwargs):
        box.model.messages.append(text)
        return run(name, text=text, **kwargs)

    def answer(folder, name):
        answers = box.model.answers
        return {"answer": answers.pop(0) if len(answers) > 1 else answers[0]}

    monkeypatch.setattr(agent, "run", record_message)
    monkeypatch.setattr(mock_agent, "load_script", answer)

    def sign_in(alias):
        browser = TestClient(A.app, base_url="http://127.0.0.1", client=("127.0.0.1", 50000))
        cleanup.callback(browser.close)
        with monkeypatch.context() as opening:
            return cleanup.enter_context(grant_free_browser(A, browser, alias, opening))

    return sign_in


def _settled(read, timeout: float = 15) -> dict:
    end = time.time() + timeout
    while time.time() < end:
        state = read()
        if state and state.get("status") != "drafting":
            return state
        time.sleep(0.05)
    raise AssertionError("the agent's work did not finish")


def test_the_demo_takes_up_its_relationships_once_when_their_parties_are_organizations(demo):
    from orrery import history, samples

    S = demo.S
    assert sorted(demo.added) == ["corriden-supervision", "larkspur-thornbury-engagement", "wrenfield-wl-2026-007-embargo"]
    assert samples.seed(S) == []  # once each
    entries = history.platform_entries("relationship", "corriden-supervision")
    assert entries[-1]["event"] == "added" and entries[-1]["by"] == samples.SEEDED_BY
    # one the operator removed is not added again
    S.registry.relationships.remove("wrenfield-wl-2026-007-embargo", {"sub": "op", "name": "op"})
    assert samples.seed(S) == [] and S.registry.relationships.get("wrenfield-wl-2026-007-embargo") is None
    # a session takes up only the listed sample organizations and leaves other workspaces alone
    assert samples.take_up(S, [{"alias": "not-a-sample", "name": "Elsewhere"}]) == []
    assert not S.orgs.exists("not-a-sample")


def test_each_role_tells_its_agents_what_to_put_first_and_grants_nothing():
    from orrery import profile as prof

    assert set(prof.ROLE_FOCUS) == set(prof.ROLES)
    for role in ("supervisor", "auditor", "researcher", "standards body"):
        t = prof.text(prof.normalize({"summary": "s", "roles": [role]}), "Org")
        assert f"Write for a {role}: {prof.ROLE_FOCUS[role]}." in t
    assert "never as an opinion or a certification" in prof.ROLE_FOCUS["auditor"]
    assert "no count below the community's threshold" in prof.ROLE_FOCUS["supervisor"]


# ------------------------------------------------------------------ the auditor
def _thornbury_on_record(S) -> None:
    """Thornbury Trust Bank's analysis and decisions on record: an inventory, suppliers, a chokepoint, findings, a
    review, response controls, an incident with its plan and a step executed."""
    from orrery import history

    oid = "thornbury-bank"
    S.orgs.doc(oid, "org").write({"components": [{"id": "safe", "name": "Treasury Safe", "depends_on": ["safe-infra", "custody"]},
                                                 {"id": "cctp", "name": "CCTP settlement", "depends_on": ["circle"]}]})
    S.orgs.doc(oid, "triage").write({"at": "2026-10-14T09:00:00Z", "chokepoints": [
        {"id": "CP:custody", "target": "custody", "title": "Custody provider", "verified_by": []}],
        "assessments": [{"id": "A1", "item_id": "GHSA-xxxx-yyyy-zzzz", "component_id": "safe", "applicability": "assumed",
                         "priority": "P2", "title": "t"},
                        {"id": "A2", "item_id": "AADAPT-T1", "component_id": "cctp", "applicability": "insufficient",
                         "priority": "P3", "title": "t"}]})
    S.orgs.doc(oid, "controls").write({"at": "2026-10-14T09:10:00Z", "controls": [
        {"id": "pause-cctp", "name": "Hold CCTP transfers", "approval": "head of security and the treasurer"}]})
    S.orgs.doc(oid, "incidents").write({"items": [{"id": "i1", "at": "2026-10-14T10:00:00Z", "status": "ready",
                                                   "plan": {"actions": []}, "event": {"kind": "team-report"}}]})
    person = {"sub": "s-tb", "name": "Tom Bank"}
    history.review(oid, S.orgs.doc(oid, "triage").read()["assessments"][0], "confirmed", person)
    history.append(oid, "incident", "i1", "executed", person, control="pause-cctp")


def test_auditor_reads_the_banks_evidence_under_its_engagement_and_its_agent_drafts_the_requests(demo):
    from orrery import audit, history

    S = demo.S
    _thornbury_on_record(S)
    auditor = demo.as_("larkspur-assurance")
    work = auditor.get("/api/orgs/larkspur-assurance/work").json()
    (e,) = work["audit"]["engagements"]
    assert (e["institution"], e["state"], e["name"]) == ("thornbury-bank", "in force", "Audit engagement")
    assert {c["id"] for c in work["criteria"]} == {"nist-csf-2.0", "iso-iec-27001-2022", "fisc-safety-standards"}

    # the role's first screen: the bank's gap view against NIST CSF 2.0
    v = auditor.get("/api/orgs/larkspur-assurance/audit/thornbury-bank?catalogue=nist-csf-2.0").json()
    rows = {x["id"]: x for x in v["criteria"]}
    assert v["own"] is False and v["engagement"]["id"] == "larkspur-thornbury-engagement"
    assert rows["ID.AM-02"]["status"] == "on record"  # an inventory is on record
    assert rows["GV.SC-07"]["status"] == "partly" and rows["GV.SC-07"]["missing"] == ["needs"]
    assert rows["RS.CO-02"]["status"] == "none on record"  # nothing shared yet
    assert v["evidence"]["executions"]["count"] == 1
    assert v["evidence"]["executions"]["detail"] == ("1 steps approved with the sign-off confirmed (prepared, not "
                                                     "executed: Orrery is not connected)")
    assert "GV.SC-04" in rows and rows["GV.SC-04"]["title"] == "Suppliers are known and prioritized by criticality"
    # what it reads is counts and dates, never the bank's content
    assert "Treasury Safe" not in json.dumps(v) and "head of security" not in json.dumps(v)
    # FISC and ISO 27001 by identifier with Orrery's own titles; a group no evidence speaks to is for the site
    fisc = auditor.get("/api/orgs/larkspur-assurance/audit/thornbury-bank?catalogue=fisc-safety-standards").json()
    assert {x["id"]: x["status"] for x in fisc["criteria"]}["設"] == "outside"
    # the bank sees who read its evidence, under which engagement (once an hour per person)
    reads = [x for x in history.entries("thornbury-bank", "audit") if x["event"] == "evidence read"]
    assert len(reads) == 1 and reads[0]["by"]["for"] == "larkspur-assurance" and reads[0]["id"] == e["relationship"]
    over = demo.as_("thornbury-bank").get("/api/orgs/thornbury-bank/work").json()["audit"]["over"]
    assert over[0]["auditor"] == "larkspur-assurance" and over[0]["reads"] == 1

    # the first step: the auditor's agent drafts the evidence requests; a control that is no gap goes back to it
    demo.model = Scripted({"first": "Suppliers first: custody holds client reserves.",
                           "requests": [{"criterion": "GV.SC-07", "ask": "the custody provider's assessment and its "
                                         "review this year", "why": "no need disclosed about it"},
                                        {"criterion": "ID.AM-02", "ask": "the inventory", "why": "x"}]},
                          {"revise": {"requests": {"1": None}}})
    r = auditor.post("/api/orgs/larkspur-assurance/audit/thornbury-bank/requests", json={"catalogue": "nist-csf-2.0"})
    assert r.status_code == 200 and r.json()["status"] == "drafting"
    key = "thornbury-bank|nist-csf-2.0"
    done = _settled(lambda: S.orgs.doc("larkspur-assurance", "audit").read().get("requests", {}).get(key))
    assert done["status"] == "ready", done
    assert [x["criterion"] for x in done["requests"]] == ["GV.SC-07"] and done["dropped"] == []
    assert done["by"]["sub"] == demo.subject("larkspur-assurance") and done["llm"] == demo.model_name
    # the task names the controls and the counts, not the institution
    assert "Thornbury" not in demo.model.messages[0] and "GV.SC-07" in demo.model.messages[0]
    assert "is not one of the controls with nothing or part on record" in demo.model.messages[1]
    assert auditor.get(f"/api/orgs/larkspur-assurance/audit/thornbury-bank?catalogue=nist-csf-2.0").json()["requests"][
        "requests"][0]["ask"].startswith("the custody provider")

    # another organization, or the auditor once the engagement has ended: refused, with why
    no = demo.as_("corriden-authority").get("/api/orgs/corriden-authority/audit/thornbury-bank")
    assert no.status_code == 403 and "no audit engagement with Thornbury Trust Bank" in no.json()["detail"]
    ends = audit.engagements(S, "larkspur-assurance")[0]["valid_until"]
    with pytest.raises(audit.Refused, match="ended on"):
        audit.may_read(S, "larkspur-assurance", "thornbury-bank", now=time.time() + 91 * 86400)
    assert ends > e["valid_from"]
    # the bank reads its own gap view, recorded nowhere
    own = demo.as_("thornbury-bank").get("/api/orgs/thornbury-bank/audit/thornbury-bank").json()
    assert own["own"] is True and len([x for x in history.entries("thornbury-bank", "audit")]) == 1


def test_an_evidence_grant_is_time_bound_forward_and_only_a_listed_relationships():
    from orrery import relationships

    base = {"id": "eng", "name": "Audit engagement", "from_role": "institution", "to_role": "auditor",
            "created_by": "parties", "tlp": ["AMBER"], "grants": ["evidence"], "links": [{"from": "a", "to": "b"}]}
    with pytest.raises(relationships.Invalid, match="time-bound"):
        relationships.check(base)
    ok = relationships.check({**base, "valid_until": "2027-01-01T00:00:00Z"})
    assert ok["grants"] == ["evidence"]
    with pytest.raises(relationships.Invalid, match="forward"):
        relationships.check({**base, "valid_until": "2027-01-01T00:00:00Z", "direction": "both"})
    with pytest.raises(relationships.Invalid, match="grants"):
        relationships.check({**base, "grants": ["everything"]})
    with pytest.raises(relationships.Invalid, match="only a relationship that lists its parties"):
        relationships.check({"id": "every", "name": "x", "from_role": "a", "to_role": "b", "created_by": "analysis",
                             "derived": "members", "tlp": ["GREEN"], "grants": ["aggregates"]})
    with pytest.raises(relationships.Invalid, match="no embargo"):
        relationships.check({**base, "tlp": ["AMBER+STRICT"], "grants": ["aggregates"], "valid_from": "2026-01-01T00:00:00Z",
                             "release_at": "2026-02-01T00:00:00Z", "about": ["custody"]})


# ------------------------------------------------------------------ the supervisor
def _report(S, org: str, rid: str, target: str, tlp: str, title: str) -> str:
    from orrery.commons import report_shared_item

    rep = {"id": f"REPORT:{org}:{rid}", "kind": "incident", "title": title, "summary": f"{title}: what happened",
           "publisher": S.org_name(org), "verifier_name": S.org_name(org), "org": org, "at": "2026-10-14T12:00:00Z",
           "tlp": tlp, "severity": "high", "targets": [target], "addresses": [], "conditions": [""], "indicators": [],
           "methods": ["first-hand observation"], "report_kind": "incident-report", "audience": "everyone",
           "audience_ids": [org] if tlp == "AMBER+STRICT" else []}
    S.community.update(lambda d: d.setdefault("reports", []).append(rep))
    S.intel.add(report_shared_item(rep))
    return rep["id"]


def test_supervisor_consolidates_its_institutions_reports_and_reads_figures_none_below_the_threshold(demo, monkeypatch):
    from orrery import aggregates, supervision

    S = demo.S
    for oid, deps in (("kairos-pay", ["across", "base"]), ("thornbury-bank", ["custody", "base"]),
                      ("ashgrove-settlement", ["base", "x402-facilitator"])):
        S.orgs.doc(oid, "org").write({"components": [{"id": "c", "depends_on": deps}]})
    k = _report(S, "kairos-pay", "1", "across", "AMBER+STRICT", "Across fill delayed")
    t = _report(S, "thornbury-bank", "1", "across", "AMBER+STRICT", "Across route held")
    a = _report(S, "ashgrove-settlement", "1", "x402-facilitator", "AMBER", "Settle failures")
    q = _report(S, "quillon-systems", "1", "custody", "AMBER+STRICT", "Not supervised here")
    recipient = "organization:corriden-authority"
    if S.trial:
        monkeypatch.setattr(S.provisioner, "commons", "trial-supervision-reports")
        monkeypatch.setattr(S.provisioner, "last", None)
        ids = {k, t, a, q}
        reports = [record for record in S.member_records() if ids.intersection(item.id for item in record.items)]
        members = [recipient, *(f"organization:{oid}" for oid in
                                ("kairos-pay", "thornbury-bank", "ashgrove-settlement", "quillon-systems"))]
        port = S.sys.ports.records
        assert not S.provisioner.sync(reports, members).errors
    else:
        monkeypatch.setattr(S, "shared_with", lambda oid, key: True)
    sup = demo.as_("corriden-authority")
    v = sup.get("/api/orgs/corriden-authority/supervision").json()
    assert [x["id"] for x in v["institutions"]] == ["ashgrove-settlement", "kairos-pay", "thornbury-bank"]
    first = v["groups"][0]
    assert first["target"] == "across" and first["across"] and sorted(first["institutions"]) == ["Kairos Pay",
                                                                                                    "Thornbury Trust Bank"]
    assert {r["id"] for g in v["groups"] for r in g["reports"]} == {k, t, a}  # not another institution's
    # de-identified: three institutions are fewer than twice the threshold, so no figure is shown at all (a count of all
    # three would say what each of them has, and the supervisor knows them by name)
    assert v["figures"]["tables"] == [] and "Fewer than 6 organizations" in v["figures"]["note"]
    assert v["figures"]["threshold"] == aggregates.threshold() == 3
    # Reports still awaiting publication count toward the pending total.
    if S.trial:
        for record in reports:
            if any(item.id in {k, t, a} for item in record.items):
                port.unshare(S.provisioner.trial_owner, f"{record.key}--data", recipient)
    else:
        monkeypatch.setattr(S, "shared_with", lambda oid, key: False)
    waiting = sup.get("/api/orgs/corriden-authority/supervision").json()
    assert waiting["reports"] == 0 and waiting["waiting"] == 3
    if S.trial:
        assert not S.provisioner.sync(reports, members).errors
    else:
        monkeypatch.setattr(S, "shared_with", lambda oid, key: True)
    # the institutions' reports ask the supervisor for a receipt
    S.uses.follow(S.member_records(), S.community_members())
    assert any(x["acknowledge"] == ["corriden-supervision"] for x in S.uses.receipts("organization:corriden-authority"))
    # the first step: its agent consolidates; its task names the institutions and the reports by number, and an
    # observation naming a report that was not given goes back to it
    inst, reps = supervision.labels(v["groups"])
    demo.model = Scripted({"systemic": f"Across is behind {inst['Kairos Pay']}'s and {inst['Thornbury Trust Bank']}'s incidents.",
                           "observations": [{"about": "across", "reports": [reps[k], reps[t]], "common": "held fills",
                                             "ask": "report fill delays above 2 hours", "severity": "high"},
                                            {"about": "custody", "reports": ["R9"], "common": "x", "ask": "y"}]},
                          {"revise": {"observations": {"1": None}}})
    r = sup.post("/api/orgs/corriden-authority/supervision/consolidate")
    assert r.status_code == 200, r.text
    done = _settled(lambda: S.orgs.doc("corriden-authority", "supervision").read().get("consolidation", {}).get("all"))
    assert done["status"] == "ready" and [o["about"] for o in done["observations"]] == ["across"]
    assert done["observations"][0]["reports"] == [k, t]  # read back to the records
    assert done["systemic"] == "Across is behind Kairos Pay's and Thornbury Trust Bank's incidents."
    assert "none of the groups" in demo.model.messages[1]
    task = demo.model.messages[0]
    assert "Kairos Pay" not in task and "Thornbury" not in task and "REPORT:" not in task and q not in task
    # fewer institutions than the threshold: no figure at all
    assert aggregates.figures(S, ["kairos-pay", "thornbury-bank"])["tables"] == []
    # an organization that supervises no one cannot consolidate
    assert demo.as_("wrenfield-lab").post("/api/orgs/wrenfield-lab/supervision/consolidate").status_code == 409


def test_no_figure_says_what_each_of_a_known_set_of_organizations_has(A, demo):
    """A count is shown only when at least the threshold have it and at least the threshold do not: the reader knows
    the organizations the set holds (a supervisor its institutions by name), so a count of all of them, or of all but a
    few, would say what each has."""
    from orrery import aggregates

    S = demo.S
    six = ["kairos-pay", "thornbury-bank", "ashgrove-settlement", "quillon-systems", "larkspur-assurance", "wrenfield-lab"]
    for i, oid in enumerate(six):
        S.orgs.doc(oid, "org").write({"components": [{"id": "c", "depends_on": ["base"] + (["across"] if i < 3 else [])
                                                      + (["circle"] if i < 4 else [])}]})
    S.orgs.doc("kairos-pay", "incidents").write({"items": [{"id": "i1", "at": "2026-10-14T10:00:00Z", "event": {"kind": "team"},
                                                            "reported_by": {"sub": "s", "name": "n"}}]})
    # exactly the threshold: each of them would be named by any count, so no figure at all
    three = aggregates.figures(S, six[:3])
    assert three["tables"] == [] and three["population"] is None
    # twice the threshold: a count of all six (base) or all but two (circle) is left out; three of six is shown
    rows = {t["id"]: t for t in aggregates.figures(S, six)["tables"]}
    assert [(r["key"], r["count"]) for r in rows["dependencies"]["rows"]] == [("across", 3)]
    assert rows["dependencies"]["left_out"] == 2 and rows["incidents"]["rows"] == []
    assert [aggregates.shown(n, 6, 3) for n in range(7)] == [False, False, False, True, False, False, False]


def test_a_supervisors_need_counts_as_a_supervisors_by_its_relationship_never_by_its_profile(demo):
    """A signal is a supervisor's when the asker supervises institutions here (a relationship in force that grants it
    aggregates), whatever profiles say."""
    from conftest import disclose_need
    from orrery import commons

    S = demo.S
    tri = {"assessments": [], "chokepoints": [{"id": "CP:across", "target": "across", "title": "Across — route bound",
                                                "question": "How much?", "exposures": [], "evidence_needed": ["a bound"]}],
           "requests": [{"target": "across", "title": "Across route bound", "question": "q",
                         "public_question": "How much can an institution lose through Across?", "evidence_needed": ["a bound"]}]}
    for oid in ("corriden-authority", "wrenfield-lab"):
        S.orgs.doc(oid, "triage").write(tri)
    # a profile that says supervisor makes no supervisor's signal; Wrenfield supervises no one
    S.orgs.doc("wrenfield-lab", "profile").write({"summary": "", "roles": ["supervisor"], "sharing": {}})
    for oid, role in (("corriden-authority", "supervisor"), ("wrenfield-lab", "institution")):
        c = demo.as_(oid)
        assert c.post(f"/api/orgs/{oid}/need-draft", json={"chokepoint_id": "CP:across"}).json()["role"] == role
        r = disclose_need(c, oid, chokepoint_id="CP:across", include_band=False)
        assert r.status_code == 200, r.text
        sig = next(x for x in r.json()["need"]["requesters"] if x["from"] == oid)
        assert sig["role"] == role
    need = next(n for n in S.community.read()["needs"] if any(x["from"] == "corriden-authority" for x in n["requesters"]))
    item = next(i for i in commons.community_records(S.community.read())[0].items if i.id == f"NEED:{need['id']}")
    assert (item.stats["supervisors"], item.stats["institutions"]) == (1, 1)


def test_the_aggregate_threshold_is_never_below_three(monkeypatch):
    from orrery import aggregates

    monkeypatch.setenv("ORRERY_AGGREGATE_MIN", "2")
    with pytest.raises(ValueError, match="below 3"):
        aggregates.threshold()
    monkeypatch.setenv("ORRERY_AGGREGATE_MIN", "5")
    assert aggregates.threshold() == 5


# ------------------------------------------------------------------ the researcher
ADVISORY = {"worth_sharing": True, "why_now": "Institutions relying on the time lock hold large withdrawals with it.",
            "kind": "advisory", "target": "custody", "title": "Policy engine time lock can be skipped",
            "result": "issue-found", "scope": "Quillon policy engine 3.2.0", "summary": "The time lock is measured from "
            "the request's own time.", "indicators": [], "what_stopped_it": "", "impact": "large withdrawals skip review",
            "remedy": "require approvals for large withdrawals", "evidence": [],
            "share": [{"what": "the time lock is measured from the time the request carries", "answers": "",
                       "source": "findings/WL-2026-007.md:4", "quote": "the time lock is measured from the time"}],
            "keep_private": [], "tlp": "GREEN", "audience": "dependents"}


def test_a_reviewed_advisory_is_shared_under_its_embargo_and_released_to_the_community(demo):
    S = demo.S
    oid = "wrenfield-lab"
    browser = demo.as_(oid)
    response = browser.get(f"/api/orgs/{oid}/disclosures")
    assert response.status_code == 200, response.text
    (embargo,) = response.json()["embargoes"]
    assert embargo["state"] == "in force" and [p["id"] for p in embargo["parties"]] == ["quillon-systems"]
    if S.trial:
        files = [(path, text.encode()) for path, text in _files(oid).items()]
        uploaded = browser.post(f"/api/orgs/{oid}/files", files=[("files", entry) for entry in files])
        assert uploaded.status_code == 200 and len(uploaded.json()["added"]) == len(files)
    sid = "ready-embargoed-advisory"
    S.orgs.doc(oid, "shares").write({"items": [{
        "id": sid, "status": "ready", "at": "2026-10-14T10:00:00Z", "ts": time.time(),
        "trigger": {"kind": "disclosure", "relationship": embargo["relationship"]},
        "draft": {**ADVISORY, "tlp": "AMBER+STRICT"},
    }]})
    _publish_under_embargo(demo, browser, embargo, sid)


def _publish_under_embargo(demo, res, e, sid):
    from orrery import first_line
    from orrery.commons import audience_policy, records_from_items
    from orrery.relationships import when

    S = demo.S
    # its review says it is held under the embargo, and shows it as every member will read it at the release
    o = res.get(f"/api/orgs/wrenfield-lab/shares/{sid}/outgoing").json()
    assert (o["tlp"], o["prepared_as"]) == ("AMBER+STRICT", "GREEN") and o["embargo"]["held"]
    assert o["embargo"]["parties"] == ["Quillon Systems"] and o["embargo"]["release_at"] == e["release_at"]
    # approved, it reaches the vendor and the publisher only, until the release; then every member, as GREEN
    if S.trial or demo.connected:
        published = res.post(f"/api/orgs/wrenfield-lab/shares/{sid}/publish", json={"digest": o["digest"]})
        assert published.status_code == 200, published.text
        out = published.json()
    else:
        out = first_line._publish_share("wrenfield-lab", sid,
                                        approved_by={"sub": demo.subject("wrenfield-lab"), "name": "Rae"},
                                        seen=o["digest"])
    assert out["embargo"]["relationship"] == e["relationship"]
    it = S.intel.items[out["report"]]
    assert it.stats["embargo"] == e["relationship"]  # the one record this embargo releases
    pol = S.policy()
    (rec,) = records_from_items([it], pol)
    assert rec.decision.tlp == "AMBER+STRICT"
    assert rec.decision.audience == ["organization:quillon-systems", "organization:wrenfield-lab"]
    assert rec.decision.acknowledge == {"organization:quillon-systems": ["wrenfield-wl-2026-007-embargo"]}
    later = audience_policy(S.community.read(), S.members(), S.member_of(), relationships=S.registry.relationships.all(),
                            community_members=S.community_members(), now=when(e["release_at"]) + 1)
    assert later.decide(rec).tlp == "GREEN" and later.decide(rec).audience is not None  # every community member
    assert set(later.decide(rec).audience) >= {"organization:corriden-authority", "organization:kairos-pay"}
    # outside the embargo's window nothing is drafted under it
    S.registry.relationships.change(e["relationship"], {**S.registry.relationships.get(e["relationship"]),
                                                        "valid_from": "2020-01-01T00:00:00Z",
                                                        "release_at": "2020-02-01T00:00:00Z"}, {"sub": "op", "name": "op"})
    assert res.post("/api/orgs/wrenfield-lab/disclosures", json={"relationship": e["relationship"]}).status_code == 409


def test_no_advisory_is_drafted_under_an_embargo_before_the_researcher_loaded_its_files(demo, monkeypatch):
    S = demo.S
    if not S.trial:
        monkeypatch.setattr(S.sys, "health", lambda force=False: {"ok": True})
    res = demo.as_("wrenfield-lab")
    (e,) = res.get("/api/orgs/wrenfield-lab/disclosures").json()["embargoes"]
    assert not S.orgs.meta("wrenfield-lab").read().get("files")
    demo.model = Scripted(ADVISORY)
    r = res.post("/api/orgs/wrenfield-lab/disclosures", json={"relationship": e["relationship"]})
    assert r.status_code == 409 and "load them first" in r.json()["detail"]
    assert not (S.orgs.doc("wrenfield-lab", "shares").read() or {}).get("items") and not demo.model.messages


def test_researcher_scores_its_detector_on_its_bench_next_to_the_live_rule_and_exports_it(demo):
    from orrery import detectors

    S = demo.S
    res = demo.as_("wrenfield-lab")
    d = res.get("/api/orgs/wrenfield-lab/detectors").json()
    assert [x["path"] for x in d["detectors"]] == ["detectors/fast-drain.json"] and d["refused"] == []
    assert d["benches"][0]["episodes"] == 6 and d["benches"][0]["incidents"] == 3
    r = res.post("/api/orgs/wrenfield-lab/detectors/score",
                 json={"detector": "detectors/fast-drain.json", "bench": "bench/bridge-outflows.json"}).json()
    s, live = r["score"], r["live"]
    # its detector catches the drain staged below $5M that the live rule misses, at the cost of one false alarm
    assert (s["detected"], s["missed"], s["false_alarms"]) == (2, 1, 1)
    assert (live["detected"], live["missed"], live["false_alarms"]) == (1, 2, 0)
    staged = {x["episode"]: x for x in s["episodes"]}["staged-drain"]
    assert staged["detected"] and staged["latency"] == 0
    assert not {x["episode"]: x for x in live["episodes"]}["staged-drain"]["detected"]
    exp = res.get(f"/api/orgs/wrenfield-lab/detectors/scores/{r['id']}/export")
    doc = exp.json()
    assert doc["detector"]["params"]["min_usd"] == 1e6 and doc["score"]["detected"] == 2 and "episodes" not in doc["score"]
    assert doc["scored"]["bench"]["sha256"] and "over $1,000,000" in doc["rule"]["fires_when"]
    # a detector is a rule, never code: one that is not complete is refused with what is wrong
    with pytest.raises(detectors.Invalid, match="kind is one of outflow"):
        detectors.check_detector({"orrery_detector": 1, "id": "x", "name": "x", "kind": "python", "params": {}})
    with pytest.raises(detectors.Invalid, match="params.min_usd"):
        detectors.check_detector({"orrery_detector": 1, "id": "x", "name": "x", "kind": "outflow",
                                  "params": {**detectors.LIVE["params"], "min_usd": "a lot"}})
    assert res.post("/api/orgs/wrenfield-lab/detectors/score",
                    json={"detector": "README.md", "bench": "bench/bridge-outflows.json"}).status_code == 400
    assert demo.model.messages == []  # scoring is code only


def _watch_alerts(watch, outflows: list[float]) -> list[int]:
    """Run the live watch on one block per outflow (from ``across``, which an organization depends on); the blocks its
    outflow rule alerted on."""
    import asyncio

    async def publish(_event):
        return None

    fake = SimpleNamespace(watch={"o": {"addresses": set(), "targets": ["across"], "baseline": {"across": 1e5}}},
                           alerts=[], intel=SimpleNamespace(items={}), bus=SimpleNamespace(publish=publish),
                           resolver=lambda: SimpleNamespace(name=lambda t: t), work_stopped=lambda _oid: False)
    watch.S = fake
    for n, usd in enumerate(outflows, 1):
        flows = [{"src": "across", "dst": "elsewhere", "usd": usd, "from": "0xa", "to": "0xb", "asset": "USDC", "tx": f"t{n}"}]
        asyncio.run(watch.flow_hook({"number": n}, flows))
    return [a["block"] for a in fake.alerts if a["kind"] == "dependency-outflow"]


def test_the_live_watch_runs_the_rule_detectors_are_scored_against(A, monkeypatch):
    from orrery import detectors, watch

    p = detectors.LIVE["params"]
    assert (p["min_usd"], p["over_baseline"], p["over_peak"], p["warmup_blocks"]) == (5e6, 8.0, 3.0, 20)
    monkeypatch.setattr(watch, "S", watch.S)  # put back after the test
    monkeypatch.setattr(watch, "_open_incident", lambda oid, ev: None)
    monkeypatch.setattr(watch, "_operators_of", lambda target: [])
    quiet = [1e5] * 25
    # after the warm-up, an outflow over $5M, 8x the recent rate and 3x the recent peak alerts; within it, none does
    assert _watch_alerts(watch, quiet[:19] + [6e6]) == []
    assert _watch_alerts(watch, quiet + [6e6]) == [26]
    assert _watch_alerts(watch, quiet + [4.9e6]) == []  # below the rule's floor
    # the very rule a detector is scored against: changing it changes what the live watch alerts on
    monkeypatch.setitem(detectors.LIVE, "params", {**p, "min_usd": 1e6})
    assert _watch_alerts(watch, quiet + [2e6]) == [26]


# ------------------------------------------------------------------ the deployment's operator (a standards body)
@pytest.fixture
def standards_input_validator():
    schema = json.loads((ROOT / "docs/standards-input-report/schema.json").read_text(encoding="utf-8"))
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema, format_checker=Draft202012Validator.FORMAT_CHECKER)


def test_exported_report_is_a_valid_standards_input_report(demo, standards_input_validator):
    from orrery.standards_input import report
    from risk_triage import __version__

    exported = report(demo.S)
    standards_input_validator.validate(exported)
    assert (exported["format"], exported["version"], exported["tlp"]) == ("standards-input-report", "0.1", "GREEN")
    assert exported["generator"] == {"name": "Orrery", "version": __version__}
    assert "rows" not in exported and all("records" not in entry for entry in exported["entries"])


def test_specification_example_is_valid(standards_input_validator):
    example = json.loads((ROOT / "docs/standards-input-report/example.json").read_text(encoding="utf-8"))
    standards_input_validator.validate(example)


def test_report_names_no_member_and_no_record(demo):
    from orrery.standards_input import report

    exported = json.dumps(report(demo.S), ensure_ascii=False).casefold()
    private = set(NAMES) | set(NAMES.values())
    for record in demo.S.member_records():
        private.update({record.key, record.publisher, *(item.id for item in record.items)})
    assert not [name for name in sorted(private) if name and name.casefold() in exported]


def test_operator_reads_deidentified_figures_and_exports_the_standards_input_report(A, demo):
    from orrery import history

    S = demo.S
    # services only these organizations of the session depend on (other tests' organizations depend on others)
    for oid in ("kairos-pay", "thornbury-bank", "ashgrove-settlement", "quillon-systems"):
        S.orgs.doc(oid, "org").write({"components": [{"id": "c", "depends_on": ["svc-four"] + (["svc-one"] if oid == "kairos-pay"
                                                                                                else [])}]})
    if S.trial:
        op = demo.as_("selvane-council")
        operator = demo.subject("selvane-council")
    else:
        op = client(A, "acct-op", operator=True, org="selvane-council")
        operator = _session_subject(op, "selvane-council") if demo.connected else "acct-op"
        # Members on a managed deployment need the operator role for these routes.
        assert demo.as_("kairos-pay").get("/api/admin/aggregates").status_code == 403
        assert demo.as_("kairos-pay").get("/api/admin/standards-input").status_code == 403
    fig = op.get("/api/admin/aggregates").json()
    assert fig["population"] >= 8  # the whole community: the sample organizations and the session's others
    deps = next(t for t in fig["tables"] if t["id"] == "dependencies")
    assert ("svc-four", 4) in [(r["key"], r["count"]) for r in deps["rows"]]
    assert "svc-one" not in [r["key"] for r in deps["rows"]] and deps["left_out"] >= 1  # one member: not shown

    # a member's note on a candidate is prepared for GREEN and passed on anonymously
    kp = demo.as_("kairos-pay")
    bad = kp.post("/api/orgs/kairos-pay/standards/notes/preview", json={"row": "cve", "note": "x"})
    assert bad.status_code == 404 and "not a candidate" in bad.json()["detail"]
    note = "Kairos Pay needs per-fact disclosure: our answers to a need would otherwise show our settlement float."
    pv = kp.post("/api/orgs/kairos-pay/standards/notes/preview", json={"row": "answers", "note": note}).json()
    assert "Kairos Pay" not in pv["text"] and "[[TERM:" in pv["text"]
    assert kp.post("/api/orgs/kairos-pay/standards/notes", json={"row": "answers", "note": note, "seen": "other"}).status_code == 409
    saved = kp.post("/api/orgs/kairos-pay/standards/notes", json={"row": "answers", "note": note, "seen": pv["digest"]})
    assert saved.status_code == 200 and saved.json()["text"] == pv["text"]
    assert [e["event"] for e in history.entries("kairos-pay", "standards note")] == ["passed on"]

    # The role's first step is to export the standards input report.
    rep = op.get("/api/admin/standards-input").json()
    assert rep["threshold"] == 3
    entries = {entry["id"]: entry for entry in rep["entries"]}
    assert {"cve", "answers", "distribution", "tlp"} <= set(entries) and entries["answers"]["candidate"]
    assert rep["notes"] == [{"entry": "answers", "text": pv["text"], "month": saved.json()["at"][:7]}]
    assert "kairos-pay" not in json.dumps(rep) and "Kairos Pay" not in json.dumps(rep)
    md = op.get("/api/admin/standards-input?format=md&download=1")
    assert md.status_code == 200 and md.text.startswith("# Standards input report")
    assert 'filename="orrery-standards-input.md"' in md.headers["content-disposition"]
    assert f"| (candidate) {entries['answers']['standard']} |" in md.text
    assert f"- **{entries['answers']['standard']}** ({saved.json()['at'][:7]}): {pv['text']}" in md.text
    exported = history.platform_entries("standards input")
    assert exported[0]["event"] == "exported" and exported[0]["by"]["sub"] == operator
    download = op.get("/api/admin/standards-input?format=json&download=1")
    assert 'filename="orrery-standards-input.json"' in download.headers["content-disposition"]
    assert {key: value for key, value in download.json().items() if key != "generated"} == {
        key: value for key, value in rep.items() if key != "generated"}
    # withdrawn, it no longer passes on
    assert kp.delete(f"/api/orgs/kairos-pay/standards/notes/{saved.json()['id']}").status_code == 200
    assert op.get("/api/admin/standards-input").json()["notes"] == []
    assert demo.model.messages == []  # the figures and the report are code only
