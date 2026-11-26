"""A disclosed need's title is whole words: the question's first sentence when it is short enough, else cut at a word
boundary and marked as cut, never mid-word (every member reads it in the community record)."""
from __future__ import annotations

import shutil
from types import SimpleNamespace

import pytest

LONG = ("What key share isolation and policy enforcement controls prevent an institutional MPC custody provider or an "
        "insider from executing unapproved withdrawals? Evidence: the quorum and the policy engine's audit.")


@pytest.fixture
def org(A, monkeypatch):
    from orrery.routes import disclosure

    S = A.S
    S.orgs.ensure("title-org", "Title Org")
    S.orgs.doc("title-org", "triage").write({"chokepoints": [{"id": "CP:custody", "target": "custody", "title": "MPC custody",
                                                              "exposures": [], "question": "q", "evidence_needed": []}]})
    asked = {}
    monkeypatch.setattr(disclosure, "_request_for", lambda oid, tri, cp, draft_missing: asked["req"])
    yield disclosure, asked
    shutil.rmtree(S.orgs.root / "title-org", ignore_errors=True)


def test_a_long_question_gives_a_title_cut_at_a_word_and_marked(org):
    disclosure, asked = org
    asked["req"] = {"public_question": LONG}
    d = disclosure._draft_need("title-org", "CP:custody")
    title = d["title"]
    # disclosing it is recorded as sharing from the asker's own risk analysis
    assert d["contribution"]["type"] == "own-analysis"
    assert title.endswith("…") and len(title) <= 121
    assert LONG.startswith(title[:-1].rstrip()) and LONG[len(title[:-1].rstrip())] == " "  # it ends where a word ends
    assert "MPC custody provider" in title


def test_a_short_question_is_its_own_title_and_an_agents_title_is_kept_whole(org):
    disclosure, asked = org
    asked["req"] = {"public_question": "Who receives the payouts? And how often?"}
    assert disclosure._draft_need("title-org", "CP:custody")["title"] == "Who receives the payouts?"
    asked["req"] = {"title": "Payout recipients of the Pendle market", "public_question": LONG}
    assert disclosure._draft_need("title-org", "CP:custody")["title"] == "Payout recipients of the Pendle market"


def test_a_drafted_request_keeps_concurrent_changes_to_the_analysis(A, monkeypatch):
    from orrery.routes import disclosure

    oid = "request-draft-race"
    A.S.orgs.ensure(oid, "Draft Race")
    doc = A.S.orgs.doc(oid, "triage")
    cp = {"id": "CP:custody", "target": "custody", "title": "MPC custody"}
    before = {"chokepoints": [cp], "requests": [{"id": "R2", "target": "insurance"}], "memo": "before"}
    doc.write(before)

    def draft(*args, **kwargs):
        def edit(current):
            current["memo"] = "updated"
            current["requests"].append({"id": "R3", "target": "escrow"})

        doc.update(edit)
        return {"final": {"public_question": "Who receives the payouts?"}}

    monkeypatch.setattr(disclosure, "_member", lambda *args: (SimpleNamespace(run=draft, model="test-model"),))
    try:
        created = disclosure._request_for(oid, before, cp)
        assert created["id"] == "R4"
        latest = doc.read()
        assert latest["memo"] == "updated"
        assert [request["id"] for request in latest["requests"]] == ["R2", "R3", "R4"]
    finally:
        shutil.rmtree(A.S.orgs.root / oid, ignore_errors=True)
