"""Who receives what is decided by the relationship records of the registry, not by code: the shipped records give
the community's rules (``test_confidentiality.py``), an administrator's records add parties in a direction, for a
while or under an embargo released at its date, and a relationship may ask for receipts; every grant and use is
logged. Pure parts first (no server), then the administrator API and an organization's own view."""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app" / "core"))
sys.path.insert(0, str(ROOT / "app" / "server"))

from orrery import commons, relationships, share, viewer  # noqa: E402
from orrery.relationships import Invalid, Policy, Uses, check, when  # noqa: E402

MEMBER_OF = {o: f"organization:{o}" for o in ("kairos", "meridia", "lab", "vendor", "other", "dependent")}
MEMBERS = sorted(MEMBER_OF.values())
P = MEMBER_OF  # a member's principal
DEPENDS = {"across": {"dependent"}}
T0, T1 = "2026-11-01T00:00:00Z", "2026-11-15T00:00:00Z"


def policy(*extra, now=T0, community=None):
    return commons.audience_policy(community or {"needs": [], "verifiers": []}, MEMBERS, MEMBER_OF,
                                   relationships=[*relationships.shipped(), *[check(r) for r in extra]],
                                   community_members=MEMBERS, dependents=lambda t: DEPENDS.get(t, ()), now=when(now))


def report(org: str, tlp: str, at: str = "2026-11-02T00:00:00Z", target: str = "across", named=(),
           embargo: str | None = None) -> commons.Record:
    """A member's report as published; ``embargo``: the embargo it was published under (its mark)."""
    r = share.report_item(org, org.title(), {"title": f"{org} report", "summary": "s", "tlp": tlp, "target": target}, [])
    item = commons.report_shared_item({**r, "at": at, "audience_ids": list(named), "embargo": embargo})
    return commons.records_from_items([item], None, prefix="t")[0]


def supervisor(direction="forward", tlp=("AMBER+STRICT",), **more) -> dict:
    return {"id": "supervisor-of", "name": "Supervisor of", "from_role": "institution", "to_role": "supervisor",
            "created_by": "administrator", "tlp": list(tlp), "direction": direction,
            "links": [{"from": "kairos", "to": "meridia"}], **more}


# ------------------------------------------------------------------ the registry decides, not code
def test_the_shipped_records_are_the_community_rules_and_the_policy_reads_them():
    shipped = {r["id"]: r for r in relationships.shipped()}
    assert set(shipped) == {"membership", "depends-on", "asked", "answers", "named-recipient"}
    assert all(r["derived"] for r in shipped.values())
    rec = report("kairos", "AMBER")
    assert policy()(rec) == [P["dependent"], P["kairos"]]  # those that depend on its target, and its publisher
    # an administrator narrows "Depends on" to what every member reads anyway: AMBER no longer flows along it
    narrowed = [{**r, "tlp": ["CLEAR", "GREEN"]} if r["id"] == "depends-on" else r for r in relationships.shipped()]
    pol = commons.audience_policy({"needs": []}, MEMBERS, MEMBER_OF, relationships=narrowed,
                                  dependents=lambda t: DEPENDS.get(t, ()))
    assert pol(rec) == [P["kairos"]]
    d = policy().decide(rec)
    assert d.via == {P["dependent"]: ["depends-on"], P["kairos"]: ["published"]} and d.restricted


# ------------------------------------------------------------------ direction, about, validity
def test_a_relationship_carries_records_in_its_direction_only():
    mine, theirs = report("kairos", "AMBER+STRICT"), report("meridia", "AMBER+STRICT")
    fwd = policy(supervisor("forward"))
    assert fwd(mine) == [P["kairos"], P["meridia"]] and fwd.decide(mine).via[P["meridia"]] == ["supervisor-of"]
    assert fwd(theirs) == [P["meridia"]]  # the supervisor's own record does not flow back
    back = policy(supervisor("backward"))
    assert back(mine) == [P["kairos"]] and back(theirs) == [P["kairos"], P["meridia"]]
    both = policy(supervisor("both"))
    assert both(mine) == [P["kairos"], P["meridia"]] and both(theirs) == [P["kairos"], P["meridia"]]
    # only the levels it carries: an AMBER report goes to those that depend on it, not along this relationship
    assert P["meridia"] not in fwd(report("kairos", "AMBER"))


def test_about_and_validity_limit_what_a_relationship_carries():
    rec = report("kairos", "RED", target="across")
    about = policy(supervisor(tlp=("RED",), about=["lido"]))
    assert P["meridia"] not in about(rec)
    assert P["meridia"] in policy(supervisor(tlp=("RED",), about=["across"]))(rec)
    later = supervisor(tlp=("RED",), valid_from="2026-12-01T00:00:00Z")
    assert P["meridia"] not in policy(later)(rec) and P["meridia"] in policy(later, now="2026-12-02T00:00:00Z")(rec)
    ended = supervisor(tlp=("RED",), valid_until="2026-10-31T00:00:00Z")
    assert P["meridia"] not in policy(ended)(rec)
    assert relationships.boundaries([check(later), check(ended)]) == [when("2026-10-31T00:00:00Z"),
                                                                       when("2026-12-01T00:00:00Z")]


def test_an_anonymous_asker_is_never_a_relationships_sending_side():
    community = {"needs": [{"id": "n1", "target": "across", "tlp": "RED", "status": "open",
                            "requesters": [{"from": "kairos", "tlp": "RED", "anonymous": True}]}], "verifiers": []}
    need = commons.need_record(community["needs"][0])
    pol = policy(supervisor(tlp=("RED",)), community=community)
    assert pol(need) == [P["kairos"]]  # the asker reads its own need; its supervisor learns nothing of it
    community["needs"][0]["requesters"][0]["anonymous"] = False
    assert policy(supervisor(tlp=("RED",)), community=community)(need) == [P["kairos"], P["meridia"]]


# ------------------------------------------------------------------ an embargo
def embargo(**more) -> dict:
    return {"id": "disclosure-across", "name": "Coordinated disclosure", "from_role": "researcher",
            "to_role": "affected party", "created_by": "administrator", "tlp": ["AMBER+STRICT"], "about": ["across"],
            "valid_from": T0, "release_at": T1, "links": [{"from": "lab", "to": "vendor"}], **more}


EMBARGO = "disclosure-across"


def test_an_embargo_reaches_its_parties_first_and_every_member_as_green_at_its_release():
    rec = report("lab", "AMBER+STRICT", at="2026-11-03T00:00:00Z", embargo=EMBARGO)
    before = policy(embargo(), now="2026-11-10T00:00:00Z").decide(rec)
    assert before.tlp == "AMBER+STRICT" and before.audience == [P["lab"], P["vendor"]] and before.restricted
    after = policy(embargo(), now=T1).decide(rec)  # a member's record: every member of this community
    assert after.tlp == "GREEN" and after.audience == MEMBERS and not after.restricted
    assert after.reasons(P["other"]) == ["membership"]
    # what the researcher published under it before the embargo, or after its release, is not held or released by it
    for at in ("2026-10-20T00:00:00Z", "2026-11-16T00:00:00Z"):
        d = policy(embargo(), now="2026-11-20T00:00:00Z").decide(report("lab", "AMBER+STRICT", at=at, embargo=EMBARGO))
        assert d.tlp == "AMBER+STRICT" and d.audience == [P["lab"]]
    # nor a RED record, nor one about another target
    assert policy(embargo(), now=T1).decide(report("lab", "RED", at="2026-11-03T00:00:00Z", embargo=EMBARGO)).tlp == "RED"
    assert policy(embargo(), now=T1).decide(report("lab", "AMBER+STRICT", at="2026-11-03T00:00:00Z",
                                                    target="lido", embargo=EMBARGO)).tlp == "AMBER+STRICT"
    # the release is what every reader sees: the record is published GREEN, every member's
    recs = commons.records_from_items(rec.items, policy(embargo(), now=T1), prefix="t")
    assert recs[0].tlp == "GREEN" and recs[0].audience == MEMBERS and not recs[0].restricted


def test_an_embargo_releases_only_the_advisory_published_under_it():
    """Not every AMBER+STRICT record of its from-party about its targets while it is in force: another report of the
    same publisher, a result answering another organization's need, or a record another party published are never
    carried along it or released by it."""
    later = policy(embargo(), now=T1)
    held = policy(embargo(), now="2026-11-10T00:00:00Z")
    # the lab's other AMBER+STRICT report about the same target, in the window, not published under the embargo
    other = report("lab", "AMBER+STRICT", at="2026-11-03T00:00:00Z")
    assert held.decide(other).audience == [P["lab"]] and later.decide(other).tlp == "AMBER+STRICT"
    # a result the lab published for another organization's AMBER+STRICT need about the target: the asker's TLP holds
    community = {"needs": [{"id": "n1", "target": "across", "tlp": "AMBER+STRICT", "status": "answered",
                            "requesters": [{"from": "kairos", "tlp": "AMBER+STRICT"}]}], "verifiers": []}
    f = commons.records_from_items([commons.finding_item({
        "id": "FND:n1:1", "request_id": "n1", "title": "n1 — verification result", "summary": "the answer",
        "verifier_name": "Lab", "verifier_id": "lab", "at": "2026-11-03T00:00:00Z", "result": "partial", "target": "across",
        "tlp": "AMBER+STRICT", "verification": {"status": "unverified", "why": "not on the list"}})], None, prefix="f")[0]
    d = policy(embargo(), now=T1, community=community).decide(f)
    assert d.tlp == "AMBER+STRICT" and d.audience == [P["kairos"], P["lab"]]
    # a record the vendor (the embargo's to-party) marked with it is not its from-party's: never released
    theirs = report("vendor", "AMBER+STRICT", at="2026-11-03T00:00:00Z", embargo=EMBARGO)
    assert later.decide(theirs).tlp == "AMBER+STRICT" and later.decide(theirs).audience == [P["vendor"]]


def test_a_released_item_is_shown_to_every_member_whatever_its_own_tlp_said():
    rec = report("lab", "AMBER+STRICT", at="2026-11-03T00:00:00Z", embargo=EMBARGO)

    class FakeS:
        def __init__(self, now):
            self.now = now

        def member_records(self):
            return commons.records_from_items([rec.items[0]], policy(embargo(), now=self.now), prefix="t")

        def shared_with(self, oid, key):
            return True

    iid = FakeS(T1).member_records()[0].items[0].id
    assert not viewer.Viewer(FakeS("2026-11-10T00:00:00Z"), {"org": "other"}).may_see(iid, "AMBER+STRICT")
    assert viewer.Viewer(FakeS("2026-11-10T00:00:00Z"), {"org": "vendor"}).may_see(iid, "AMBER+STRICT")
    assert viewer.Viewer(FakeS(T1), {"org": "other"}).may_see(iid, "AMBER+STRICT")


# ------------------------------------------------------------------ receipts and uses
def test_a_relationship_that_asks_for_receipts_logs_each_use_until_it_is_acknowledged(tmp_path):
    rec = report("kairos", "AMBER+STRICT")
    pol = policy(supervisor(acknowledge=True))
    recs = commons.records_from_items(rec.items, pol, prefix="t")
    assert recs[0].decision.acknowledge == {P["meridia"]: ["supervisor-of"]}
    uses = Uses(tmp_path / "uses.jsonl")
    assert uses.follow(recs, MEMBERS) == 2  # to the supervisor along its relationship, and to its publisher
    assert uses.follow(recs, MEMBERS) == 0  # nothing changed: nothing logged again
    (due,) = uses.receipts(P["meridia"])
    assert due["record"] == recs[0].key and due["acknowledge"] == ["supervisor-of"] and due["from"] == [P["kairos"]]
    assert uses.receipts(P["kairos"]) == []  # the publisher owes no receipt for its own record
    assert uses.sent(P["kairos"])[recs[0].key] == {"record": recs[0].key, "title": recs[0].title,
                                                   "items": [i.id for i in recs[0].items], "awaiting": 1, "acknowledged": 0}
    with pytest.raises(LookupError):
        uses.acknowledge(P["other"], recs[0].key, {"sub": "x", "name": "X"})
    e = uses.acknowledge(P["meridia"], recs[0].key, {"sub": "u-m", "name": "Mira"})
    assert e["by"]["name"] == "Mira" and uses.receipts(P["meridia"]) == []
    assert uses.sent(P["kairos"])[recs[0].key]["acknowledged"] == 1
    # the relationship ends: the record no longer reaches the supervisor, which is logged too
    gone = commons.records_from_items(rec.items, policy(), prefix="t")
    assert uses.follow(gone, MEMBERS) == 1
    last = uses.entries(member=P["meridia"])[0]
    assert last["event"] == "withdrawn" and last["via"] == ["supervisor-of"]


# ------------------------------------------------------------------ what a record may say
@pytest.mark.parametrize("bad,why", [
    ({"derived": "members", "tlp": ["GREEN", "AMBER"]}, "never reach every member"),
    ({"derived": "dependents", "tlp": ["AMBER", "RED"]}, "never every organization"),
    ({"tlp": ["AMBER+STRICT", "RED"], "release_at": T1, "valid_from": T0}, "embargo carries AMBER+STRICT"),
    ({"tlp": ["AMBER+STRICT"], "release_at": T1, "about": ["across"]}, "embargo holds"),
    ({"tlp": ["AMBER+STRICT"], "release_at": T1, "valid_from": T0, "about": ["across"], "direction": "both"},
     "an embargo is forward"),
    ({"tlp": ["AMBER+STRICT"], "release_at": T1, "valid_from": T0, "about": ["across"], "direction": "backward"},
     "an embargo is forward"),
    ({"tlp": ["AMBER+STRICT"], "release_at": T1, "valid_from": T0}, "names the targets"),
    ({"created_by": "parties", "direction": "both"}, "the parties create is forward"),
    ({"created_by": "parties", "direction": "backward"}, "the parties create is forward"),
    ({"links": [{"from": "kairos", "to": "nobody"}]}, "not a member"),
    ({"links": [{"from": "kairos", "to": "kairos"}]}, "not linked to itself"),
    ({"created_by": "analysis"}, "only derived"),
    ({"direction": "sideways"}, "direction"),
    ({"valid_from": T1, "valid_until": T0}, "after valid_from"),
    ({"valid_from": "2026-11-01"}, "its zone"),
    ({"tlp": ["WHITE"]}, "not a TLP 2.0 label"),
])
def test_a_record_that_would_break_a_guarantee_is_refused(bad, why):
    rec = {**supervisor(), "derived": None, **bad}
    if rec.get("derived"):
        rec.pop("links")
    with pytest.raises(Invalid) as e:
        check(rec, known=lambda p: p in MEMBER_OF)
    assert why in str(e.value)


def test_a_derived_relationship_keeps_whom_it_connects():
    dep = next(r for r in relationships.shipped() if r["id"] == "depends-on")
    assert check({**dep, "tlp": ["CLEAR", "GREEN"], "acknowledge": True}, before=dep)["tlp"] == ["CLEAR", "GREEN"]
    for change in ({"derived": "members"}, {"links": [{"from": "kairos", "to": "lab"}]}, {"direction": "both"}):
        with pytest.raises(Invalid):
            check({**dep, **change}, before=dep)


def test_whom_each_tlp_reaches_is_said_from_the_records():
    recs = [*relationships.shipped(), check(supervisor(tlp=("AMBER+STRICT", "RED"))), check(embargo())]
    name = {"meridia": "Meridia FSA", "vendor": "Vendorco", "kairos": "Kairos Pay"}.get
    r = relationships.reach(recs, "kairos", lambda a: name(a) or a, now=when("2026-11-02T00:00:00Z"))
    assert r["report"]["GREEN"] == ["every member"]
    assert r["report"]["AMBER"] == ["the organizations that depend on what it is about", relationships.SAYS["report"]["named"],
                                    "you"]
    assert r["report"]["RED"] == ["the organizations that depend on what it is about, named as its recipients",
                                  "Meridia FSA (Supervisor of)", "you"]
    assert r["need"]["RED"] == ["the providers that cover what it is about", "Meridia FSA (Supervisor of; when you sign it)",
                                "you and the others who asked"]
    assert r["need"]["AMBER"] == ["the organizations that depend on what it is about",
                                  "the providers that cover what it is about", "you and the others who asked"]
    lab = relationships.reach(recs, "lab", lambda a: name(a) or a, now=when("2026-11-02T00:00:00Z"))
    assert any("Vendorco (Coordinated disclosure; only the advisory you publish under it; about across; every member from "
               "2026-11-15" in x for x in lab["report"]["AMBER+STRICT"])
    # an embargo carries no answer and no need
    assert not any("Vendorco" in x for k in ("answer", "need") for x in lab[k]["AMBER+STRICT"])
    text = relationships.reach_text(recs, "kairos", "answer", lambda a: name(a) or a)
    assert text.startswith("Whom each TLP reaches") and "- AMBER: " in text and "those who asked" in text
