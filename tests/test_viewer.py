"""What an organization sees in the community view.
The view shows restricted records when the audience policy and current record grants both permit them.
It reports audience counts and shows each requester's identity to that requester.
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app" / "core"))
sys.path.insert(0, str(ROOT / "vendor" / "agent_backend_switch"))
sys.path.insert(0, str(ROOT / "app" / "server"))

from orrery import access, commons, relationships, share, viewer  # noqa: E402

SUBJECTS = {oid: f"organization:{oid}" for oid in ("kairos", "pellridge", "other", "lab")}  # their principals


def _finding(fid: str, tlp: str, need: str = "n1", verifier: str = "org-lab") -> dict:
    return {"id": fid, "request_id": need, "target": "across", "verifier_id": verifier, "verifier_name": "Lab",
            "result": "issue-found", "title": f"result {fid}", "summary": "s", "tlp": tlp, "at": "2026-10-05T00:00:00Z",
            "verification": {"status": "unverified", "why": "not on the trusted verifier list"}}


def _report(rid: str, tlp: str, audience: list[str]) -> dict:
    r = share.report_item("kairos", "Kairos Pay", {"title": rid, "summary": "s", "tlp": tlp, "target": "across"}, [])
    return {**r, "id": rid, "audience_ids": audience}


class ViewerState:
    """Community records, audience policy, and the grants used by the view."""

    def __init__(self, community: dict, shared: dict[str, set[str]] | None = None):
        self.community = community
        self.shared = shared  # Granted record keys by organization. None follows the audience policy.
        self.asked: list[str] = []

    def policy(self):
        member_of = {**SUBJECTS, "org-lab": "organization:lab"}
        return commons.audience_policy(self.community, sorted(SUBJECTS.values()), member_of,
                                       community_members=sorted(SUBJECTS.values()),
                                       dependents=lambda t: (self.community.get("dependents") or {}).get(t, ()),
                                       relationships=relationships.shipped())

    def item_records(self):
        items = ([commons.finding_item(f) for f in self.community.get("findings", [])]
                 + [commons.report_shared_item(r) for r in self.community.get("reports", [])])
        return commons.records_from_items(items, self.policy())

    def member_records(self):
        return self.item_records() + commons.community_records(self.community, sorted(SUBJECTS.values()), self.policy())

    def shared_with(self, oid, key):
        self.asked.append(oid)
        if self.shared is None:
            return any(f"organization:{oid}" in (r.audience or []) for r in self.member_records() if r.key == key)
        return key in self.shared.get(oid, set())


COMMUNITY = {
    "needs": [{"id": "n1", "target": "across", "status": "answered", "requesters": [
        {"from": "kairos", "role": "institution", "anonymous": True},
        {"from": "pellridge", "role": "institution", "anonymous": False}]}],
    "members": [
        {"id": "m-velmora", "name": "Velmora", "sample": True, "depends_on": ["across"]},
        {"id": "kairos", "name": "Kairos Pay", "sample": False, "depends_on": ["across"]},  # joined anonymously (old data)
        {"id": "pellridge", "name": "Pellridge", "sample": False, "depends_on": ["across", "lido"]},
    ],
    "findings": [_finding("FND:open", "GREEN"), _finding("FND:strict", "AMBER+STRICT")],
    "reports": [_report("REPORT:kairos:1", "AMBER+STRICT", ["kairos", "pellridge"])],
    "verifiers": [{"id": "org-lab", "name": "Lab", "org": "lab", "modules": [{"target": "across"}]}],
    "recommendations": {"org-lab": {"summary": "lab's own ranking"}, "org-kairos": {"summary": "kairos' own"}},
}


def test_a_restricted_result_reaches_only_its_audience():
    S = ViewerState(COMMUNITY)
    for oid, sees in (("kairos", True), ("pellridge", True), ("lab", True), ("other", False)):
        v = viewer.Viewer(S, {"org": oid})
        d = viewer.community_view(COMMUNITY, v)
        assert ("FND:strict" in {f["id"] for f in d["findings"]}) is sees, oid
        assert "FND:open" in {f["id"] for f in d["findings"]}
    op = viewer.Viewer(S, {"sub": "pat", "operator": True})
    assert not op.may_see("FND:strict", "AMBER+STRICT")  # the operator is not a named recipient either


def test_a_restricted_record_also_needs_a_record_grant():
    """A restricted record stays hidden until the named organization receives its grant."""
    S = ViewerState(COMMUNITY, shared={"kairos": set()})
    v = viewer.Viewer(S, {"sub": "bob", "org": "kairos"})
    assert not v.may_see("FND:strict", "AMBER+STRICT")
    assert S.asked == ["kairos"]  # Checks the grant for the signed-in organization.
    assert v.may_see("FND:open", "GREEN")  # an open record is not asked about
    assert S.asked == ["kairos"]


def test_a_restricted_item_never_published_reaches_no_one():
    v = viewer.Viewer(ViewerState({"needs": [], "findings": [], "reports": []}), {"org": "kairos"})
    assert not v.may_see("FND:unknown", "RED") and v.may_see("FND:unknown", "GREEN")


def test_reach_is_a_count_and_who_asked_only_for_the_asker():
    S = ViewerState(COMMUNITY)
    d = viewer.community_view(COMMUNITY, viewer.Viewer(S, {"org": "pellridge"}))
    (rep,) = d["reports"]
    assert "audience_ids" not in rep and rep["audience_count"] == 2
    assert [x["from"] for x in d["needs"][0]["requesters"]] == [None, "pellridge"]
    assert d["recommendations"] == {}
    # to others, an organization that asked only anonymously is not listed, and a member is listed with only
    # what it disclosed under its name
    o = viewer.community_view(COMMUNITY, viewer.Viewer(S, {"org": "other"}))
    assert {m["id"]: m["depends_on"] for m in o["members"]} == {"m-velmora": ["across"], "pellridge": ["across"]}
    assert [x["from"] for x in o["needs"][0]["requesters"]] == [None, None]
    mine = viewer.community_view(COMMUNITY, viewer.Viewer(S, {"org": "kairos"}))
    assert any(m["id"] == "kairos" for m in mine["members"])  # its own entry it sees
    assert mine["recommendations"] == {"org-kairos": {"summary": "kairos' own"}}


def test_live_events_carry_counts_and_restricted_items_only_to_their_audience():
    S = ViewerState(COMMUNITY)

    def may(oid):
        v = viewer.Viewer(S, {"org": oid})
        return lambda iid, tlp: v.may_see(iid, tlp, check_share=False)

    rep = COMMUNITY["reports"][0]
    ev = {"type": "report", "report": rep, "reached": ["pellridge", "other"]}
    e = dict(ev)
    assert access.visible(e, {"org": "pellridge"}, may("pellridge"))
    assert e["reached"] == ["pellridge"] and e["reached_count"] == 2 and e["report"]["audience_count"] == 2
    assert "audience_ids" not in e["report"]
    e = dict(ev)  # reached, but not in the report's audience: nothing
    assert not access.visible(e, {"org": "other"}, may("other"))

    fnd = {"type": "finding", "finding": COMMUNITY["findings"][1], "reassessed": ["kairos", "pellridge"]}
    e = dict(fnd)
    assert access.visible(e, {"org": "other"}, may("other"))
    assert e["finding"] is None and e["reassessed"] == [] and e["reassessed_count"] == 2
    e = dict(fnd)
    assert access.visible(e, {"org": "kairos"}, may("kairos"))
    assert e["finding"]["id"] == "FND:strict" and e["reassessed"] == ["kairos"]
    e = dict(fnd)  # without a policy at hand, a restricted item goes nowhere
    assert access.visible(e, {"org": "kairos"}) and e["finding"] is None

    it = {"type": "intel", "item": {"id": "REPORT:kairos:1", "provenance": {"tlp": "AMBER+STRICT"},
                                    "stats": {"audience_ids": ["kairos", "pellridge"]}}}
    assert not access.visible(dict(it), {"org": "other"}, may("other"))
    e = dict(it)
    assert access.visible(e, {"org": "kairos"}, may("kairos")) and e["item"]["stats"] == {"audience_count": 2}


def test_a_need_above_green_and_who_signed_it_are_seen_only_by_those_it_concerns():
    """A member that signed an AMBER need is listed as depending on its target only to those the need concerns."""
    c = {**COMMUNITY, "needs": [{"id": "n2", "target": "lido", "status": "open", "tlp": "AMBER",
                                 "requesters": [{"from": "pellridge", "role": "institution", "tlp": "AMBER", "anonymous": False}]}],
         "verifiers": [{"id": "org-lab", "name": "Lab", "org": "lab", "modules": [{"target": "lido"}]}]}
    S = ViewerState(c)
    for oid, sees in (("pellridge", True), ("lab", True), ("other", False), ("kairos", False)):
        d = viewer.community_view(c, viewer.Viewer(S, {"org": oid}))
        assert ("n2" in {n["id"] for n in d["needs"]}) is sees, oid
        listed = {m["id"]: m["depends_on"] for m in d["members"]}
        assert ("lido" in listed.get("pellridge", [])) is sees, oid
