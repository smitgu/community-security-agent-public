"""Who receives what, by TLP, and what is never published: the audience policy's need-to-know rule for AMBER,
needs disclosed above GREEN, TLP labels checked in one place, the files a result cites, alerts from a
need-to-know record. These tests exercise the policy functions directly."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest
from fastapi import HTTPException

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app" / "core"))
sys.path.insert(0, str(ROOT / "app" / "server"))

from orrery import commons, relationships, share, tlp, viewer  # noqa: E402

MEMBER_OF = {"kairos": "s-k", "pellridge": "s-p", "ashgrove": "s-a", "bystander": "s-b", "outsider": "s-o",
             "org-ashgrove": "s-a", "lab": "s-lab"}
MEMBERS = sorted(set(MEMBER_OF.values()))
DEPENDS = {"across": {"kairos", "pellridge", "bystander"}}  # who depends on what (their own analysis)
COMMUNITY = {
    "needs": [
        {"id": "n-green", "target": "across", "status": "open", "requesters": [{"from": "kairos", "role": "institution"}]},
        {"id": "n-amber", "target": "across", "status": "open", "tlp": "AMBER",
         "requesters": [{"from": "kairos", "role": "institution", "tlp": "AMBER"}]},
        {"id": "n-red", "target": "across", "status": "open", "tlp": "RED",
         "requesters": [{"from": "kairos", "role": "institution", "tlp": "RED"}]},
        # a later asker's looser choice does not open a need up
        {"id": "n-joined", "target": "across", "status": "open", "tlp": "AMBER",
         "requesters": [{"from": "kairos", "tlp": "AMBER"}, {"from": "pellridge", "tlp": "GREEN"}]},
    ],
    "verifiers": [{"id": "org-ashgrove", "name": "Ashgrove", "org": "ashgrove", "modules": [{"target": "across"}]}],
}


def policy(community=COMMUNITY):
    return commons.audience_policy(community, MEMBERS, MEMBER_OF, community_members=MEMBERS,
                                   dependents=lambda t: DEPENDS.get(t, ()), relationships=relationships.shipped())


def report(tlp_: str, audience_ids=None) -> commons.Record:
    r = share.report_item("pellridge", "Pellridge", {"title": "t", "summary": "s", "tlp": tlp_, "target": "across"}, [])
    item = commons.report_shared_item({**r, "audience_ids": audience_ids or []})
    return commons.records_from_items([item], None, prefix="t")[0]


def finding(tlp_: str, need: str = "n-green") -> commons.Record:
    f = commons.finding_item({"id": f"FND:{need}:1", "request_id": need, "target": "across", "verifier_id": "org-ashgrove",
                              "verifier_name": "Ashgrove", "result": "partial", "title": "t", "summary": "s", "tlp": tlp_,
                              "at": "2026-10-08T00:00:00Z", "verification": {"status": "unverified", "why": "not on the trusted verifier list"}})
    return commons.records_from_items([f], None, prefix="f")[0]


# ------------------------------------------------------------------ AMBER: need-to-know
def test_amber_reaches_only_the_organizations_it_concerns():
    pol = policy()
    # a member's AMBER report: those that depend on its target, and its publisher; not the outsider or the provider
    assert pol(report("AMBER")) == sorted({"s-k", "s-p", "s-b"})
    assert "s-o" not in pol(report("AMBER")) and "s-a" not in pol(report("AMBER"))
    # a provider's AMBER result: the provider, who asked, and who depends on the target
    assert pol(finding("AMBER")) == sorted({"s-a", "s-k", "s-p", "s-b"})
    # CLEAR and GREEN stay with every member of this community
    assert pol(report("GREEN")) == MEMBERS and pol(finding("CLEAR")) == MEMBERS


def test_amber_strict_and_red_stay_with_the_named_recipients():
    pol = policy()
    assert pol(report("RED", ["pellridge", "kairos"])) == ["s-k", "s-p"]
    assert pol(finding("AMBER+STRICT")) == ["s-a", "s-k"]  # the provider and who asked; not who merely depends
    # a TLP that is not a TLP 2.0 label counts as RED: named recipients only, never everyone
    bad = report("GREEN")
    bad.tlp = "amber-ish"
    assert pol(bad) == ["s-p"]  # a report with no named recipients: its publisher alone
    assert tlp.level("amber-ish") == "RED"


# ------------------------------------------------------------------ needs above GREEN
def test_a_need_above_green_is_a_record_of_its_own_for_those_it_concerns():
    pol = policy()
    recs = {r.key: r for r in commons.community_records(COMMUNITY, MEMBERS, pol)}
    open_needs = recs["commons-needs"]
    assert [i.id for i in open_needs.items] == ["NEED:n-green"] and open_needs.audience == MEMBERS
    by_need = {r.items[0].id: r for r in recs.values() if r.kind == "need" and r.key != "commons-needs"}
    assert set(by_need) == {"NEED:n-amber", "NEED:n-red", "NEED:n-joined"}
    # AMBER: who asked, the providers that cover the target, and those that depend on it; not the outsider
    assert by_need["NEED:n-amber"].tlp == "AMBER" and by_need["NEED:n-amber"].audience == sorted({"s-k", "s-a", "s-p", "s-b"})
    # RED: who asked and the providers it is addressed to
    assert by_need["NEED:n-red"].audience == ["s-a", "s-k"]
    assert by_need["NEED:n-joined"].tlp == "AMBER"
    # without a policy, a need above GREEN goes to no one
    assert all(r.audience == [] for r in commons.community_records(COMMUNITY)[2:])


def test_need_tlp_is_the_strictest_choice_and_green_for_old_needs():
    assert commons.need_tlp({"requesters": [{"from": "x"}]}) == "GREEN"
    assert commons.need_tlp({"tlp": "GREEN", "requesters": [{"tlp": "amber"}, {"tlp": "GREEN"}]}) == "AMBER"
    assert commons.need_tlp({"tlp": "nonsense", "requesters": []}) == "RED"


# ------------------------------------------------------------------ TLP labels, in one place
@pytest.mark.parametrize("value,want", [("amber", "AMBER"), ("TLP:RED", "RED"), (" green ", "GREEN"),
                                        ("amber+strict", "AMBER+STRICT"), ("tlp:clear", "CLEAR")])
def test_tlp_labels_are_read_in_any_case_with_or_without_the_prefix(value, want):
    assert tlp.parse(value) == want


@pytest.mark.parametrize("value", ["WHITE", "amber-strict", "AMBER STRICT", 5, ["RED"], "TLP:"])
def test_anything_else_is_refused(value):
    with pytest.raises(ValueError):
        tlp.parse(value)
    with pytest.raises(HTTPException) as e:
        tlp.require(value)
    assert e.value.status_code == 400


def test_defaults_ranks_and_the_strictest():
    assert tlp.parse(None, "GREEN") == "GREEN" and tlp.parse("", "AMBER") == "AMBER"
    with pytest.raises(ValueError):
        tlp.parse(None)
    assert tlp.need_to_know("AMBER") and not tlp.need_to_know("GREEN") and tlp.need_to_know("bogus")
    assert not tlp.need_to_know(None)  # an empty TLP is the record default, CLEAR
    assert tlp.strictest(["GREEN", "amber", "CLEAR"]) == "AMBER" and tlp.strictest([]) == "CLEAR"


def test_a_share_draft_keeps_only_a_tlp_2_label():
    d = {"tlp": "WHITE"}
    try:
        d["tlp"] = tlp.parse(d["tlp"], "AMBER")
    except ValueError:
        d["tlp"] = "AMBER"
    assert d["tlp"] == "AMBER"
    assert share.report_item("k", "K", {"tlp": "red"}, [])["tlp"] == "RED"
    with pytest.raises(ValueError):
        share.report_item("k", "K", {"tlp": "WHITE"}, [])


# ------------------------------------------------------------------ what a result publishes of its evidence
def test_a_result_publishes_links_and_commitments_never_its_files_and_lines():
    refs = ["contracts/src/Vault.sol:42 - who can withdraw", "https://audit.example/report.pdf", "docs/runbook.md:94"]
    assert share.public_evidence(refs) == ["https://audit.example/report.pdf"]
    assert share.private_refs(refs) == [refs[0], refs[2]]
    it = commons.finding_item({"id": "FND:n:1", "request_id": "n", "target": "x", "verifier_id": "v", "verifier_name": "V",
                               "result": "partial", "title": "t", "summary": "s", "at": "2026-10-08T00:00:00Z",
                               "verification": {"status": "unverified", "why": "not on the trusted verifier list"},
                               "evidence": refs,  # a result stored before they were withheld
                               "disclosure": {"share": [{"what": "w", "answers": "a", "source": "docs/runbook.md:94"}],
                                              "commitments": [{"path": "docs/runbook.md", "sha256": "ab" * 32}],
                                              "keep_private": [{"what": "amounts"}]}})
    assert it.stats["evidence"] == ["https://audit.example/report.pdf"]
    assert "source" not in it.stats["disclosure"]["share"][0] and it.stats["disclosure"]["kept_private"] == 1
    assert "runbook.md:94" not in str(commons.records_from_items([it], None)[0].data())
    shown = viewer.finding_view({"id": "FND:n:1", "evidence": refs, "disclosure": {"share": [{"what": "w", "source": "a.py:1"}]}})
    assert shown["evidence"] == ["https://audit.example/report.pdf"] and shown["disclosure"]["share"] == [{"what": "w"}]


# ------------------------------------------------------------------ live events from need-to-know records
def test_an_alert_from_a_need_to_know_record_goes_only_to_its_audience():
    alert = {"type": "alert", "kind": "ioc", "title": "Flow touches an address listed in t", "record": "RPT:1", "tlp": "AMBER"}
    assert not viewer.event_view(dict(alert), "x", lambda _i, t: not viewer.is_restricted(t))  # no policy at hand: no one
    assert viewer.event_view(dict(alert), "x", lambda i, _t: i == "RPT:1")
    assert not viewer.event_view(dict(alert), "x", lambda _i, _t: False)
    plain = {"type": "alert", "kind": "ioc", "title": "Flow touches OFAC"}
    assert viewer.event_view(dict(plain), "x", lambda _i, t: not viewer.is_restricted(t))
    block = {"type": "block", "flows": [{"tx": "1", "ioc": "RPT:1", "sanctioned": True}, {"tx": "2"}]}
    viewer.event_view(block, "x", lambda _i, _t: False)
    assert block["flows"] == [{"tx": "1"}, {"tx": "2"}]


def test_a_need_above_green_is_not_announced_to_others():
    need = {"id": "n-amber", "target": "across", "tlp": "AMBER", "requesters": [{"from": "kairos", "tlp": "AMBER"}]}
    assert not viewer.event_view({"type": "community", "need": dict(need)}, "outsider", lambda _i, t: not viewer.is_restricted(t))
    ev = {"type": "community", "need": dict(need)}
    assert viewer.event_view(ev, "ashgrove", lambda i, _t: i == "NEED:n-amber") and ev["need"]["requesters"][0]["from"] is None
