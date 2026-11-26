"""Whether a result is its provider's own declaration: a result about what its provider operates or maintains (its
profile's ``operates`` or ``maintains`` when it is published) is that provider's declaration (first party, ISO/IEC
17000), counted or not like any other; what its profile says it can verify does not make it one. The verdict kept with
the result says so (``first_party``), and so do the needs the provider sees before it publishes, the exports, the
agents' tools and the chokepoints. A result published before Orrery recorded it says that it was not recorded."""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app" / "core"))
sys.path.insert(0, str(ROOT / "app" / "server"))

from conftest import make_org  # noqa: E402
from test_conversations import conversation_browser as workspace_browser  # noqa: E402, F401


def _need(S, asker: str, target: str) -> str:
    nid = f"n-first-party-{target}-{time.time_ns()}"
    S.community.update(lambda d: d["needs"].append({
        "id": nid, "target": target, "title": f"About {target}", "question": "What bounds it?",
        "evidence_needed": ["a bound"], "status": "open",
        "requesters": [{"from": asker, "role": "institution", "at": "2026-10-20"}]}))
    return nid


@pytest.fixture
def ash(A, monkeypatch, workspace_browser):
    """An organization with the sample Ashgrove Settlement's profile (it operates the x402 facilitator and can verify
    Across), and an open need of another organization's about each. The askers' re-assessment is recorded instead of
    run."""
    from orrery import first_line
    from orrery.routes import orgs as org_routes

    S = A.S
    monkeypatch.setattr(S, "triage_item", lambda oid, item_id, note="", matches=None: False)
    monkeypatch.setattr(first_line, "_open_incident", lambda oid, ev: None)
    stamp = time.time_ns()
    oid = make_org(A, f"First party {stamp}")
    asker = make_org(A, f"First party asker {stamp}")
    S.orgs.meta(oid).write({**S.orgs.meta(oid).read(), "sample": "ashgrove-settlement"})
    assert org_routes.ensure_sample_profile(oid) is True
    browser = workspace_browser(oid, f"acct-fp-{stamp}")
    return {"S": S, "oid": oid, "vid": f"org-{oid}", "asker": asker, "c": browser,
            "needs": {t: _need(S, asker, t) for t in ("x402-facilitator", "across")}}


def _publish(ash, nid: str, **kw) -> dict:
    r = ash["c"].post("/api/community/findings", json={
        "verifier_id": ash["vid"], "need_id": nid, "result": "no-issue-found", "title": "Settlement checked",
        "summary": "s", "tlp": "GREEN", **kw})
    assert r.status_code == 200, r.text
    return r.json()


def _kept(S, fid: str) -> dict:
    return next(f for f in S.community.read()["findings"] if f["id"] == fid)


def test_a_result_about_what_its_provider_operates_is_kept_as_its_first_party_declaration(A, ash):
    out = _publish(ash, ash["needs"]["x402-facilitator"])
    assert out["verification"]["first_party"] is True
    kept = _kept(ash["S"], out["finding"]["id"])["verification"]
    assert kept["first_party"] is True and kept["status"] == "unverified"  # its own declaration, counted or not


def test_a_result_about_what_its_provider_can_only_verify_is_not_first_party(A, ash):
    p = ash["S"].orgs.doc(ash["oid"], "profile").read()
    assert not [x for x in p["operates"] + p["maintains"] if x["target"] == "across"]
    assert [x["target"] for x in p["can_verify"]] == ["x402-facilitator", "across"]
    out = _publish(ash, ash["needs"]["across"])
    assert out["verification"]["first_party"] is False
    assert _kept(ash["S"], out["finding"]["id"])["verification"]["first_party"] is False


def test_the_first_party_word_is_the_profiles_at_publication_and_a_later_profile_change_does_not_rewrite_it(A, ash):
    S, oid = ash["S"], ash["oid"]
    before = _publish(ash, ash["needs"]["across"])
    p = S.orgs.doc(oid, "profile").read()
    S.orgs.doc(oid, "profile").write({**p, "maintains": [{"target": "across", "name": "Across fork-test harness"}]})
    assert _kept(S, before["finding"]["id"])["verification"]["first_party"] is False
    now = _publish(ash, _need(S, ash["asker"], "across"))
    assert now["verification"]["first_party"] is True


def test_the_provider_sees_before_it_publishes_whether_its_result_would_be_first_party(A, ash):
    from orrery import member_agent, verifier

    x402, across = ash["needs"]["x402-facilitator"], ash["needs"]["across"]
    tasks = {t["need"]["id"]: t for t in ash["c"].get(f"/api/verifiers/{ash['vid']}").json()["tasks"]}
    assert tasks[x402]["firstParty"] is True and tasks[across]["firstParty"] is False
    v = member_agent._provider(ash["vid"])
    said = {n["need"]: n for n in verifier.list_needs(SimpleNamespace(verifier=v, tasks=member_agent._verifier_tasks(v)))["needs"]}
    assert said[x402]["your_result_is_first_party"] is True and said[across]["your_result_is_first_party"] is False


def test_the_provider_agent_can_recover_only_its_own_publication_receipts_even_after_withdrawal(A, ash, request):
    from orrery import verifier

    published = _publish(ash, ash["needs"]["across"])["finding"]["id"]
    def change(d):
        own = next(f for f in d["findings"] if f["id"] == published)
        own["withdrawal"] = {"at": "2026-11-02T00:00:00Z", "superseded_by": "replacement"}
        d["findings"].append({"id": "foreign-private", "verifier_id": "other-provider", "title": "foreign-secret"})
    A.S.community.update(change)
    # This deliberately incomplete foreign row tests filtering, not a persisted public record. The module's shared
    # app state must not carry it into later fund/reconciliation tests that correctly expect complete records.
    request.addfinalizer(lambda: A.S.community.update(lambda d: d.update(findings=[f for f in d["findings"] if f["id"] != "foreign-private"])))
    context = SimpleNamespace(S=A.S, verifier={"id": ash["vid"], "org": ash["oid"], "name": "Own provider"},
                              ws=SimpleNamespace(files={}))
    receipt = verifier.provider_workspace(context)
    assert [r["id"] for r in receipt["your_results"]] == [published]
    assert receipt["your_results"][0]["state"] == "superseded"
    assert receipt["your_results"][0]["superseded_by"] == "replacement"
    assert receipt["your_results"][0]["verification"]["first_party"] is False
    assert "foreign-secret" not in json.dumps(receipt)
    assert "simulated" in receipt["fund_note"] and "not an actual payout" in receipt["fund_note"]


def test_exports_agent_tools_and_chokepoints_carry_whether_a_result_is_first_party(A, ash):
    from test_agent import ADV, FINAL, OLD, READS, ScriptedAgent, shared, workspace

    from orrery import commons, exports, race
    from risk_triage.agent_triage import run_agent_triage
    from risk_triage.tools import context, shared_records

    out = _publish(ash, ash["needs"]["x402-facilitator"], bound={"value": "≤ $10k per day", "method": "settlement log"})
    f = _kept(ash["S"], out["finding"]["id"])
    note = next(o for o in exports.community_stix({"findings": [f]}, lambda t: t)["objects"] if o["type"] == "note")
    assert note["x_orrery_verification"]["first_party"] is True
    assert exports.intoto_statement(f)["predicate"]["verification"]["first_party"] is True
    # one whose provider's relation was not recorded says so; false is carried too
    for first in (None, False):
        g = {**f, "verification": {**f["verification"], "first_party": first}}
        assert exports.intoto_statement(g)["predicate"]["verification"]["first_party"] is first
    it = commons.finding_item(f)
    rec = shared_records(context(workspace(), shared((it,))), target=f["target"])["records"][0]
    assert rec["first_party"] is True
    # a scenario's result is a verifier's of the scenario's community, never the provider of what it is about
    assert race.SCENARIO_VERIFIED["first_party"] is False

    bound = commons.finding_item({**f, "id": "finding:lumen", "target": "ext:lumen-bridge",
                                  "verification": {"status": "verified", "entry": "org-lab", "first_party": True}})
    final = json.loads(json.dumps(FINAL))
    final["findings"] = final["findings"][:1]
    final["chokepoints"][0]["loss_bound"] = {"status": "verified", "record": "finding:lumen"}
    with ScriptedAgent([{"calls": READS, "reply": final}]) as llm:
        cp = run_agent_triage(llm, "o", "Test", workspace(), shared((ADV, OLD, bound))).result.chokepoints[0]
    assert cp.verified_by[0]["first_party"] is True and cp.loss_bound["first_party"] is True
    # a counted bound its provider declared about what it operates is said to be that: counted, never verified
    assert "Counted bound: ≤ $10k per day (" in cp.question and "its provider's own declaration" in cp.question
    from orrery.ladder import ladder_for_chokepoint

    rung = next(r for r in ladder_for_chokepoint(cp, None, {}) if r["level"] == 5)
    assert rung["status"] == "present" and "its provider's own declaration" in rung["detail"]


def test_community_step_0002_says_an_earlier_verdict_did_not_record_it(tmp_path):
    from orrery import data_steps, steps

    store = next(s for s in steps.STORES if s.name == "community")
    step = next(s for s in data_steps.load_steps(store.steps) if s.label == "0002_verdicts_say_whether_first_party")
    step.run(tmp_path)  # no community stored yet: nothing to change
    assert not (tmp_path / "community.json").exists()
    (tmp_path / "community.json").write_text(json.dumps({"needs": [], "findings": [
        {"id": "FND:1", "verification": {"status": "verified", "entry": "org-a", "since": "2026-10-01T00:00:00Z"}},
        {"id": "FND:2", "verification": {"status": "unverified", "why": "A is not on the community's trusted verifier list"}},
    ]}), encoding="utf-8")
    step.run(tmp_path)
    got = json.loads((tmp_path / "community.json").read_text(encoding="utf-8"))
    assert [f["verification"] for f in got["findings"]] == [
        {"status": "verified", "entry": "org-a", "since": "2026-10-01T00:00:00Z", "first_party": None},
        {"status": "unverified", "why": "A is not on the community's trusted verifier list", "first_party": None}]


def test_orgs_step_0004_says_a_kept_verdict_did_not_record_it(tmp_path):
    """What an organization keeps of a result's verdict (an answer it published, the results about a chokepoint's
    target and its counted loss bound) says, when kept before Orrery recorded it, that it was not recorded."""
    from orrery import data_steps, steps

    store = next(s for s in steps.STORES if s.name == "orgs")
    step = next(s for s in data_steps.load_steps(store.steps) if s.label == "0004_verdicts_say_whether_first_party")
    org = tmp_path / "orgs" / "ashgrove-settlement"
    org.mkdir(parents=True)
    (tmp_path / "orgs" / "quiet-org").mkdir()  # nothing kept yet
    (org / "shares.json").write_text(json.dumps({"items": [
        {"id": "s1", "status": "published", "published": {"finding": "F1", "verification": {"status": "verified"}}},
        {"id": "s2", "status": "published", "published": {"report": "R1"}},
        {"id": "s3", "status": "ready", "published": None}]}), encoding="utf-8")
    (org / "triage.json").write_text(json.dumps({"assessments": [], "chokepoints": [
        {"id": "CP:across", "verified_by": [{"id": "F1", "verified": True}],
         "loss_bound": {"status": "verified", "value": "≤ $1M", "item": "F1"}},
        {"id": "CP:base", "verified_by": [], "loss_bound": {"status": "missing", "note": "no verified bound"}}]}),
        encoding="utf-8")
    step.run(tmp_path)
    shares = json.loads((org / "shares.json").read_text(encoding="utf-8"))["items"]
    assert shares[0]["published"]["verification"] == {"status": "verified", "first_party": None}
    assert shares[1]["published"] == {"report": "R1"} and shares[2]["published"] is None
    cps = json.loads((org / "triage.json").read_text(encoding="utf-8"))["chokepoints"]
    assert cps[0]["verified_by"] == [{"id": "F1", "verified": True, "first_party": None}]
    assert cps[0]["loss_bound"] == {"status": "verified", "value": "≤ $1M", "item": "F1", "first_party": None}
    assert cps[1]["loss_bound"] == {"status": "missing", "note": "no verified bound"}
    assert not list((tmp_path / "orgs" / "quiet-org").iterdir())
