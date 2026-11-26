"""The organization profile and the sharing side: pure parts (no model calls)."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app" / "core"))
sys.path.insert(0, str(ROOT / "app" / "server"))

from orrery import commons, profile, relationships, share  # noqa: E402


def test_profile_normalizes_and_makes_an_organization_a_provider_for_what_it_operates():
    p = profile.normalize({"summary": "Pays merchants.", "operates": [{"target": "x402-facilitator", "name": "Facilitator"}],
                           "maintains": {"target": "kairos-sdk", "packages": "kairos-sdk@1.2"},
                           "sharing": {"default_tlp": "amber", "auto_publish_green": 1}})
    assert profile.targets(p) == {"x402-facilitator", "kairos-sdk"}
    assert p["maintains"][0]["packages"] == ["kairos-sdk@1.2"] and p["sharing"]["default_tlp"] == "AMBER"
    e = profile.provider_entry("kairos", "Kairos Pay", p)
    assert e["id"] == "org-kairos" and e["org"] == "kairos" and {m["target"] for m in e["modules"]} == profile.targets(p)
    assert profile.provider_entry("x", "X", profile.normalize({"summary": "only defends itself"})) is None
    assert "Operates for others: Facilitator (x402-facilitator)" in profile.text(p, "Kairos Pay")


def test_a_report_shares_indicators_and_hashes_but_not_the_files():
    d = {"kind": "incident-report", "title": "Keeper misuse", "target": "settlement-vault", "result": "observed",
         "summary": "Two bridge calls outside the schedule.", "what_stopped_it": "removing kms:Sign from the role",
         "indicators": [{"type": "address", "value": "0x" + "ab" * 20}, {"type": "ip", "value": "203.0.113.7"}],
         "evidence": ["docs/runbook.md:94 - who can sign"], "share": [{"what": "the sequence", "answers": "everyone"}],
         "keep_private": [{"what": "amounts", "why": "not needed to act"}], "tlp": "AMBER", "audience": "everyone"}
    commits = share.commitments(lambda p: b"runbook" if p == "docs/runbook.md" else None, d)
    assert commits and commits[0]["path"] == "docs/runbook.md" and len(commits[0]["sha256"]) == 64
    r = share.report_item("kairos", "Kairos Pay", d, commits)
    assert r["addresses"] == ["0x" + "ab" * 20] and "203.0.113.7" in r["summary"] and "kms:Sign" in r["summary"]
    assert r["disclosure"]["kept_private"] == 1 and r["disclosure"]["commitments"] == commits
    it = commons.report_shared_item({**r, "audience_ids": ["kairos", "pellridge"]})
    assert it.kind == "incident" and it.stats["audience_ids"] == ["kairos", "pellridge"]


def test_a_restricted_report_reaches_only_its_named_recipients():
    r = share.report_item("kairos", "Kairos Pay", {"title": "t", "summary": "s", "tlp": "AMBER+STRICT", "target": "x"}, [])
    item = commons.report_shared_item({**r, "audience_ids": ["kairos", "pellridge"]})
    rec = commons.records_from_items([item], None, prefix="t")[0]
    pol = commons.audience_policy({"needs": []}, ["orrery-kairos", "orrery-pellridge", "orrery-other"],
                                  {"kairos": "orrery-kairos", "pellridge": "orrery-pellridge", "other": "orrery-other"},
                                  relationships=relationships.shipped())
    assert pol(rec) == ["orrery-kairos", "orrery-pellridge"]


def test_each_trigger_asks_for_what_that_situation_needs():
    assert "disclosed a need" in share.task_for({"kind": "need", "target": "x", "question": "q?"}, "Kairos")
    assert "has an incident" in share.task_for({"kind": "incident", "title": "t", "plan": {}}, "Kairos")
    assert "depend on it" in share.task_for({"kind": "alert", "target": "x", "title": "t"}, "Kairos")


def test_a_result_without_its_verdict_is_never_shared_as_one():
    """Every result keeps the verdict it was published with (``trusted.verdict``): one built without is a fault where
    it was made, and fails there, never shared or exported as unverified by default."""
    import pytest

    from orrery import exports

    bare = {"id": "FND:n1:1", "title": "t", "summary": "s", "verifier_name": "Lab", "verifier_id": "v1",
            "at": "2026-10-04T00:00:00Z", "result": "partial", "target": "x", "tlp": "GREEN"}
    with pytest.raises(KeyError):
        commons.finding_item(bare)
    with pytest.raises(KeyError):
        exports.intoto_statement(bare)


def test_what_members_publish_stays_in_their_community():
    """A member's GREEN report and a provider's result stay in their community.
    The head-to-head scenario uses the same backend and has separate members.
    """
    r = share.report_item("kairos", "Kairos Pay", {"title": "t", "summary": "s", "tlp": "GREEN", "target": "x"}, [])
    rep = commons.records_from_items([commons.report_shared_item(r)], None, prefix="t")[0]
    fnd = commons.records_from_items([commons.finding_item({
        "id": "FND:n1:1", "title": "t", "summary": "s", "verifier_name": "Lab", "verifier_id": "v1", "at": "2026-10-04T00:00:00Z",
        "result": "partial", "target": "x", "tlp": "GREEN", "verification": {"status": "unverified", "why": "not listed"}})],
        None, prefix="f")[0]
    members = ["orrery-kairos", "orrery-other", "orrery-race-s1"]
    pol = commons.audience_policy({"needs": []}, members, {"kairos": "orrery-kairos", "other": "orrery-other"},
                                  community_members=["orrery-kairos", "orrery-other"], relationships=relationships.shipped())
    assert pol(rep) == ["orrery-kairos", "orrery-other"]
    assert pol(fnd) == ["orrery-kairos", "orrery-other"]
    recs = commons.community_records({"needs": [], "verifiers": []}, ["orrery-kairos", "orrery-other"])
    assert all(r.audience == ["orrery-kairos", "orrery-other"] for r in recs)


# ------------------------------------------------------------------ a draft's sources, checked before approval
RUNBOOK = "# Runbook\nThe vault keeper is rotated weekly by Treasury Ops.\nPausing needs 2 of 3 Safe signers.\n"


def _check():
    from orrery.respond import source_checker

    return source_checker({"docs/runbook.md": RUNBOOK}, {"GHSA-aaaa-bbbb-cccc": "record"})


DRAFTED = {"share": [
    {"what": "keys rotate weekly", "answers": "q1", "source": "docs/runbook.md:2", "quote": "rotated weekly by Treasury Ops"},
    {"what": "pausing takes two signers", "answers": "q2", "source": "docs/runbook.md:2", "quote": "2 of 3 Safe signers"},
    {"what": "a made-up fact", "answers": "q3", "source": "docs/runbook.md:2", "quote": "rotated every hour by anyone"},
    {"what": "no source at all", "answers": "q4"},
    {"what": "the advisory", "answers": "q5", "source": "GHSA-aaaa-bbbb-cccc"}],
    "evidence": ["docs/runbook.md:3 - the threshold", "docs/missing.md:1 - nowhere", "https://example.org/advisory"]}


def test_a_drafts_unfound_quotes_and_sources_are_listed_before_approval():
    c = share.sources_checked(DRAFTED, _check())
    s = c["checked"]["share"]
    assert s[0]["ok"] and s[0]["quoted"]
    assert s[1]["ok"] and s[1]["quoted"]  # the words are on the next line: within two lines of the citation, as for plans
    assert s[2]["ok"] is False and s[2]["note"] == "the quoted words are not in this file"
    assert s[3] is None and s[4]["ok"] and s[4]["kind"] == "record"
    ev = c["checked"]["evidence"]
    assert [(b["ref"], b["ok"]) for b in ev] == [("docs/runbook.md:3", True), ("docs/missing.md:1", False)]  # links aside
    assert c["unfound"] == 3
    problems = share.source_problems(DRAFTED, _check())
    assert len(problems) == 3 and "share[2]" in problems[0] and "share[3]" in problems[1] and "docs/missing.md:1" in problems[2]
    assert share.source_problems({"share": "one string", "evidence": []}, _check()) == [
        "share[0] (“”) names no source: give the <path>:<line> (with the exact words) or the record id it comes from, or remove it"]


class _Member:
    """An organization's agent that drafts ``final`` and is told, once, what the checker could not find."""

    model = "scripted"

    def __init__(self, final, fixed=None):
        self.final, self.fixed, self.problems = final, fixed, None

    def run(self, agent, task, *, review=None, **_):
        self.problems = review(self.final) if review else None
        return {"final": self.fixed if self.problems and self.fixed is not None else self.final, "steps": 1}


def test_a_share_draft_goes_back_to_its_agent_with_what_was_not_found_and_keeps_what_was():
    import pytest

    m = _Member({**DRAFTED, "tlp": "GREEN"}, fixed={**DRAFTED, "tlp": "GREEN", "share": DRAFTED["share"][:2]})
    reach = relationships.reach_text(relationships.shipped(), "kairos", "report")
    d = share.draft(m, "Kairos", {"kind": "incident", "title": "t"}, "", check=_check(), reach=reach)
    assert len(m.problems) == 3  # sent back once
    assert d["unfound"] == 1 and d["checked"]["share"][0]["ok"]  # the revised draft, still one unfound evidence line
    with pytest.raises(ValueError):  # a draft is never made without its sources checked
        share.draft(m, "Kairos", {"kind": "incident"}, "", reach=reach)
    with pytest.raises(ValueError):  # nor without saying whom each TLP reaches
        share.draft(m, "Kairos", {"kind": "incident"}, "", check=_check())


def test_a_verifiers_draft_result_is_checked_by_the_same_checker(monkeypatch):
    from types import SimpleNamespace

    from orrery import verifier

    m = _Member({"result": "partial", "title": "t", **DRAFTED})
    m.context = SimpleNamespace(ws=SimpleNamespace(files={"docs/runbook.md": RUNBOOK}))
    monkeypatch.setattr(verifier, "member", lambda S, v, tasks: m)
    S = SimpleNamespace(intel=SimpleNamespace(items={"GHSA-aaaa-bbbb-cccc": None}), orgs=SimpleNamespace(exists=lambda o: False))
    r = verifier.draft_finding(S, {"id": "org-x", "name": "X", "org": "x"}, [], "n1")
    assert r["unfound"] == 3 and r["checked"]["share"][2]["note"] == "the quoted words are not in this file"
    assert len(m.problems) == 3 and r["draft"]["title"] == "t"
