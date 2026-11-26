"""Verification contribution calculations, ranking and data migration."""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app" / "core"))
sys.path.insert(0, str(ROOT / "app" / "server"))

TARGET = "lido"
BASIS = "its staking-oracle harness was reviewed by the community"


def _keys(obj) -> set[str]:
    if isinstance(obj, dict):
        return set(obj) | {k for v in obj.values() for k in _keys(v)}
    if isinstance(obj, list):
        return {k for v in obj for k in _keys(v)}
    return set()


def test_the_rule_lives_in_one_module_that_says_it_is_provisional():
    from orrery import fund_rule

    assert fund_rule.PROVISIONAL is True
    assert "PROVISIONAL" in fund_rule.__doc__.splitlines()[0]
    assert fund_rule.RULE_TEXT.startswith("Provisional rule:") and "Not a bounty" in fund_rule.RULE_TEXT
    assert set(fund_rule.SHARES) == set(fund_rule.TYPES) == {"verification", "required", "own-analysis"}
    assert sum(fund_rule.SHARES.values()) == pytest.approx(1)
    assert fund_rule.described() == {"provisional": True, "rule": fund_rule.RULE_ID, "text": fund_rule.RULE_TEXT,
                                     "types": fund_rule.TYPES, "shares": fund_rule.SHARES}
    assert fund_rule.quarter("2026-10-28T09:00:00Z") == "2026-Q4" and fund_rule.quarter("2027-03-31") == "2027-Q1"
    defined = re.compile(r"^(?:SHARES|RULE_TEXT|RULE_ID)\s*=", re.M)
    found = [p.relative_to(ROOT).as_posix() for p in (ROOT / "app" / "server").rglob("*.py")
             if defined.search(p.read_text(encoding="utf-8"))]
    assert found == ["app/server/orrery/fund_rule.py"], found


def test_a_quarter_is_split_by_kind_then_equally_and_no_need_has_a_share():
    from orrery import fund_rule

    out = fund_rule.split(250000, {"CT-a": "verification", "CT-b": "verification", "CT-c": "own-analysis"})
    assert out["amounts"] == {"CT-a": 62500, "CT-b": 62500, "CT-c": 75000}
    assert out["kinds"]["verification"]["each"] == 62500 and out["kinds"]["own-analysis"]["count"] == 1
    assert out["kinds"]["required"] == {"share": 0.2, "part": 50000, "count": 0, "each": None}
    assert out["unspent"] == 50000
    assert not {k for k in _keys(out) if "need" in k}


def test_a_result_stays_its_providers_contribution_when_its_directory_entry_is_gone():
    """A result's contribution is its provider's organization's, as its provider id says (``org-<alias>``), whatever
    the directory says now: an organization whose profile names nothing any more keeps it, and its share."""
    from orrery import fund

    community = {"fund": {"since": "2026-Q4"}, "members": [], "verifiers": [],
                 "needs": [{"id": "n-1", "requesters": [{"from": "a", "at": "2026-10-01"}]}],
                 "findings": [{"id": "F1", "request_id": "n-1", "verifier_id": "org-p", "verifier_name": "P",
                               "at": "2026-10-20T00:00:00Z", "result": "no-issue-found", "tlp": "GREEN",
                               "contribution": {"id": "CT-1", "type": "verification", "at": "2026-10-20T00:00:00Z"}},
                              {"id": "F2", "request_id": "n-1", "verifier_id": "v-sample", "verifier_name": "Sample",
                               "at": "2026-10-21T00:00:00Z", "tlp": "GREEN",
                               "contribution": {"id": "CT-2", "type": "verification", "at": "2026-10-21T00:00:00Z"}}]}
    assert [(c["id"], c["org"]) for c in fund.collect(community)] == [("CT-1", "p"), ("CT-2", None)]
    assert [c["id"] for c in fund.org_view(community, "p", now="2026-10-28T00:00:00Z")["contributions"]] == ["CT-1"]


def test_needs_are_listed_by_the_agents_rank_else_by_how_many_ask_then_the_oldest(A):
    from orrery import verifier

    me = {"id": "org-x", "name": "X", "org": "x", "modules": [{"target": TARGET}]}
    listed = [{"id": "org-x", "organization": "x", "targets": [TARGET], "since": "2026-01-01T00:00:00Z",
               "basis": BASIS, "approved_by": {"sub": "op"}, "approved_at": "2026-01-01T00:00:00Z"}]
    asks = lambda n, at: [{"from": f"o{i}", "role": "institution", "at": at} for i in range(n)]  # noqa: E731
    needs = [
        {"id": "a", "target": TARGET, "title": "a", "status": "open", "requesters": asks(2, "2026-09-10")},
        {"id": "b", "target": TARGET, "title": "b", "status": "open", "requesters": asks(3, "2026-09-20")},
        {"id": "c", "target": TARGET, "title": "c", "status": "in-progress", "requesters": asks(2, "2026-09-01")},
        {"id": "d", "target": TARGET, "title": "d", "status": "answered", "finding": "F-d", "requesters": asks(5, "2026-08-01")},
        {"id": "e", "target": TARGET, "title": "e", "status": "open", "requesters": asks(1, "2026-10-01")},
        {"id": "f", "target": TARGET, "title": "f", "status": "answered", "finding": "F-f", "requesters": asks(4, "2026-08-01")},
    ]
    counted = {"status": "verified", "entry": "org-y"}
    findings = [{"id": "F-d", "request_id": "d", "verifier_id": "org-y", "verification": counted},
                {"id": "F-f", "request_id": "f", "verifier_id": "org-x", "verification": {**counted, "entry": "org-x"}}]

    def order(recommendations=None):
        community = {"members": [], "verifiers": [me], "needs": needs, "findings": findings,
                     "recommendations": recommendations or {}}
        tasks = verifier.open_needs(me, community, [], {}, {}, lambda t: None, lambda t: t, trusted_list=listed)
        return [t["need"]["id"] for t in tasks]

    # answered by another, while x's result would count and it has published none: after the open ones
    assert order() == ["b", "c", "a", "e", "d"]
    assert order({"org-x": {"items": [{"need": "e", "rank": 1}]}}) == ["e", "b", "c", "a", "d"]


def test_community_step_0004_classifies_the_fund_its_ledger_and_the_needs(tmp_path):
    from orrery import data_steps, steps

    store = next(s for s in steps.STORES if s.name == "community")
    step = next(s for s in data_steps.load_steps(store.steps) if s.label == "0004_fund_by_contribution_type")
    step.run(tmp_path)  # no community stored yet: nothing to change
    assert not (tmp_path / "community.json").exists()
    counted = {"status": "verified", "entry": "org-ash", "first_party": None}
    before = {
        "pool": {"name": "Community verification fund", "period": "2026-Q4", "total_usdc": 250000,
                 "funded_by": "member subscriptions", "weights": {"institution": 1.0, "supervisor": 3.0}},
        "ledger": [{"at": "2026-10-20T00:00:00Z", "to": "org-ash", "need": "n-1", "amount": 1200.5, "source": "pool"},
                   {"at": "2026-10-20T00:00:00Z", "to": "org-ash", "need": "n-1", "amount": 50, "source": "sponsorship"}],
        "members": [{"id": "m-sample", "name": "Sample Bank", "sample": True}],
        "verifiers": [{"id": "org-ash", "name": "Ashgrove", "org": "ash"}, {"id": "v-sample", "name": "Sample Lab"}],
        "needs": [
            {"id": "n-1", "target": "across", "status": "answered", "finding": "F1",
             "requesters": [{"from": "kairos", "role": "institution", "at": "2026-10-02", "sponsor_usdc": 50},
                            {"from": "m-sample", "role": "institution", "at": "2026-09-18"}]},
            {"id": "n-own", "target": "across", "status": "answered", "finding": "F4",
             "requesters": [{"from": "ash", "role": "institution", "at": "2026-10-03"}]},
        ],
        "findings": [
            {"id": "F2", "request_id": "n-1", "verifier_id": "org-ash", "at": "2026-10-21T00:00:00Z", "verification": counted},
            {"id": "F1", "request_id": "n-1", "verifier_id": "org-ash", "at": "2026-10-20T00:00:00Z", "verification": counted},
            {"id": "F3", "request_id": "n-1", "verifier_id": "org-other", "at": "2026-10-22T00:00:00Z",
             "verification": {"status": "unverified", "why": "not on the list", "first_party": None}},
            {"id": "F4", "request_id": "n-own", "verifier_id": "org-ash", "at": "2026-10-23T00:00:00Z", "verification": counted},
            {"id": "F5", "request_id": "n-1", "verifier_id": "v-sample", "at": "2026-10-24T00:00:00Z", "verification": counted},
            # its organization's profile names nothing any more, so the directory has no entry for it
            {"id": "F6", "request_id": "n-1", "verifier_id": "org-gone", "at": "2026-10-25T00:00:00Z", "verification": counted},
        ],
        "reports": [{"id": "REPORT:kairos:1", "org": "kairos", "at": "2026-10-25T00:00:00Z"}],
    }
    (tmp_path / "community.json").write_text(json.dumps(before), encoding="utf-8")
    step.run(tmp_path)
    after = json.loads((tmp_path / "community.json").read_text(encoding="utf-8"))
    assert set(after) == {"fund", "ledger", "members", "verifiers", "needs", "findings", "reports"}
    assert after["ledger"] == []
    assert after["fund"] == {"name": "Community verification fund", "funded_by": "member subscriptions",
                             "total_usdc_per_quarter": 250000, "since": "2026-Q4", "closed": []}
    kairos, sample = after["needs"][0]["requesters"]
    assert set(kairos) == {"from", "role", "at", "contribution"} and set(sample) == {"from", "role", "at"}
    assert {k: kairos["contribution"][k] for k in ("type", "at")} == {"type": "own-analysis", "at": "2026-10-02"}
    made = {f["id"]: f.get("contribution") for f in after["findings"]}
    assert made["F1"]["type"] == "verification" and made["F1"]["at"] == "2026-10-20T00:00:00Z"
    assert made["F2"] is None and made["F3"] is None and made["F4"] is None and made["F5"] is None
    assert made["F6"]["type"] == "verification"  # its provider id names its organization, entry or not
    assert after["reports"][0]["contribution"]["type"] == "own-analysis"
    every = [kairos["contribution"], made["F1"], made["F6"], after["reports"][0]["contribution"]]
    assert all(c["id"].startswith("CT-") and "review" not in c for c in every)
    assert len({c["id"] for c in every}) == 4
    # which result answered each need, and every verdict, stay as they were
    for n_before, n_after in zip(before["needs"], after["needs"]):
        assert {k: v for k, v in n_after.items() if k != "requesters"} == {k: v for k, v in n_before.items()
                                                                          if k != "requesters"}
    assert [{k: v for k, v in f.items() if k != "contribution"} for f in after["findings"]] == before["findings"]
