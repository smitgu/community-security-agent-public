"""A need shared on a need-to-know basis is out of reach for an organization it does not name, whatever its id: a new need
never merges into one its organization may not see, what was reviewed is what is merged or nothing is, and every route
and agent tool addressed by a need's id answers for a hidden need exactly as for one that does not exist."""
from __future__ import annotations

from contextlib import ExitStack
import hashlib
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "app" / "core"), str(ROOT / "vendor" / "agent_backend_switch"), str(ROOT / "app" / "server")]

from conftest import client, disclose_need, make_org  # noqa: E402
from test_backend_start import grant_free_browser  # noqa: E402

CP = "CP:across"


@pytest.fixture
def two(A, request, tmp_path, monkeypatch):
    """Organizations ``a`` and ``b`` with the same chokepoint, whose agents wrote the same title in words of their own;
    ``b`` is a provider for another target, so a need about ``across`` does not reach it unless it is GREEN."""
    h = hashlib.sha256(request.node.name.encode()).hexdigest()[:10]
    a, b = make_org(A, f"Asker {h}", f"sub-a-{h}"), make_org(A, f"Other {h}", f"sub-b-{h}")
    title = f"T{h} maximum loss through the route"

    def tri(words):
        return {"chokepoints": [{"id": CP, "target": "across", "title": "across — x", "question": "Q", "exposures": [],
                                 "evidence_needed": ["e"]}],
                "requests": [{"target": "across", "title": title, "question": words, "public_question": words,
                              "evidence_needed": [f"{words} evidence"]}]}

    A.S.orgs.doc(a, "triage").write(tri("words of the first asker"))
    A.S.orgs.doc(b, "triage").write(tri("words of the second"))
    A.S.community.update(lambda d: d["verifiers"].append(
        {"id": f"org-{b}", "name": b, "org": b, "modules": [{"target": "vault-other", "name": "Other"}]}))
    base = f"n-across-{title.lower().replace(' ', '-')[:28].strip('-')}"
    with ExitStack() as cleanup:
        if A.S.trial:
            ca, cb = _trial_browsers(A, a, b, tmp_path, monkeypatch, cleanup)
        else:
            ca, cb = client(A, f"sub-a-{h}"), client(A, f"sub-b-{h}")
            for browser in (ca, cb):
                cleanup.callback(browser.close)
        yield SimpleNamespace(a=a, b=b, base=base, ca=ca, cb=cb)


def _trial_browsers(A, a, b, tmp_path, monkeypatch, cleanup, *, others=()):
    from fastapi.testclient import TestClient

    from agent_backend_switch.backend import BackendChoice, write
    from orrery.backend import TrialServices, open_ports

    state = A.S
    choice = BackendChoice("none")
    write(tmp_path / "identity", choice)
    backend = TrialServices(open_ports(state, choice, root=ROOT, data_dir=tmp_path,
                                      mcp_url="http://127.0.0.1:8787/mcp/"))
    cleanup.callback(backend.close)
    for owner in (state, state.orgs, state.provisioner):
        monkeypatch.setattr(owner, "sys", backend)
    trial_actor = type(state).actor.__get__(state)
    monkeypatch.setattr(state, "actor", trial_actor)
    monkeypatch.setattr(state.orgs, "actor", trial_actor)
    browsers = []
    for oid in (a, b, *others):
        if oid is None:
            continue
        browser = TestClient(A.app, base_url="http://127.0.0.1", client=("127.0.0.1", 50000))
        cleanup.callback(browser.close)
        browsers.append(cleanup.enter_context(grant_free_browser(A, browser, oid, monkeypatch)))
    return browsers


def _need(A, nid: str) -> dict | None:
    return next((n for n in A.S.community.read()["needs"] if n["id"] == nid), None)


def _draft(p, tlp: str = "GREEN") -> dict:
    r = p.cb.post(f"/api/orgs/{p.b}/need-draft", json={"chokepoint_id": CP, "tlp": tlp})
    assert r.status_code == 200, r.text
    return r.json()


def _disclose(p, draft: dict, tlp: str = "GREEN"):
    return p.cb.post(f"/api/orgs/{p.b}/disclose", json={"chokepoint_id": CP, "tlp": tlp, "digest": draft["outgoing"]["digest"]})


def _first(p, tlp: str) -> str:
    r = disclose_need(p.ca, p.a, chokepoint_id=CP, tlp=tlp)
    assert r.status_code == 200, r.text
    return r.json()["need"]["id"]


# ------------------------------------------------------------------ preparing a need
def test_a_same_titled_need_the_organization_may_not_see_is_left_alone(A, two):
    p = two
    before = _draft(p)
    hidden = _first(p, "RED")
    d = _draft(p)
    assert d == before
    assert d["joins"] is None and d["need_id"] is None
    r = _disclose(p, d)
    assert r.status_code == 200, r.text
    new = r.json()["need"]
    assert new["id"] != hidden and new["question"] == "words of the second"
    assert "topic_hash" not in new
    assert [s["from"] for s in _need(A, hidden)["requesters"]] == [p.a]
    seen = {n["id"]: n for n in p.cb.get("/api/community").json()["needs"]}
    assert hidden not in seen and seen[new["id"]]["question"] == "words of the second"
    assert "words of the first asker" not in p.cb.get("/api/community").text


def test_an_explicit_join_counts_only_for_a_need_the_organization_may_see(A, two):
    p = two
    hidden = _first(p, "RED")

    def another_title(tri):
        tri["requests"][0].update(title="Another title altogether", joins_need=hidden)

    A.S.orgs.doc(p.b, "triage").update(another_title)
    d = _draft(p)
    assert d["joins"] is None and d["need_id"] is None and "_asked" not in d
    response = _disclose(p, d)
    assert response.status_code == 200, response.text
    new_id = response.json()["need"]["id"]
    assert [s["from"] for s in _need(A, hidden)["requesters"]] == [p.a]
    assert _need(A, new_id)["question"] == "words of the second"


def test_a_same_titled_need_the_organization_may_see_is_shown_as_a_join(A, two):
    p = two
    first = _first(p, "GREEN")
    d = _draft(p)
    assert d["need_id"] == first
    assert d["joins"]["id"] == first and d["joins"]["institutions"] == 1
    assert d["joins"]["question"] == "words of the first asker" and d["joins"]["title"] == _need(A, first)["title"]
    assert d["joins"]["tlp"] == "GREEN"
    r = _disclose(p, d)
    assert r.status_code == 200, r.text
    n = _need(A, first)
    assert sorted(s["from"] for s in n["requesters"]) == sorted([p.a, p.b]) and n["question"] == "words of the first asker"


def test_an_explicit_join_of_a_visible_need_is_shown_as_a_join(A, two):
    p = two
    first = _first(p, "GREEN")

    def another_title(tri):
        tri["requests"][0].update(title="Yet another title", joins_need=first)

    A.S.orgs.doc(p.b, "triage").update(another_title)
    d = _draft(p)
    assert d["need_id"] == first and d["joins"]["id"] == first


@pytest.mark.parametrize("tlp", ["GREEN", "RED"])
def test_a_requester_disclosing_again_stays_on_its_own_need_without_a_join(A, two, tlp):
    p = two
    first = _first(p, tlp)
    d = p.ca.post(f"/api/orgs/{p.a}/need-draft", json={"chokepoint_id": CP, "tlp": tlp}).json()
    assert d["need_id"] == first and d["joins"] is None
    again = p.ca.post(f"/api/orgs/{p.a}/disclose", json={"chokepoint_id": CP, "tlp": tlp, "digest": d["outgoing"]["digest"],
                                                          "anonymous": False})
    assert again.status_code == 200, again.text
    n = _need(A, first)
    assert [s["from"] for s in n["requesters"]] == [p.a] and n["requesters"][0]["anonymous"] is False


@pytest.mark.parametrize("status", ["answered", "withdrawn"])
def test_a_need_that_is_no_longer_open_never_gives_its_id_away_visible_or_not(A, two, status):
    p = two
    first = _first(p, "GREEN")
    A.S.community.update(lambda c: _need_in(c, first).update(status=status))
    d = _draft(p)
    assert d["joins"] is None and d["need_id"] is None


def _need_in(community: dict, nid: str) -> dict:
    return next(n for n in community["needs"] if n["id"] == nid)


# ------------------------------------------------------------------ what was reviewed still holds, or nothing is merged
CHANGED = "review it again"


def test_a_join_that_appeared_after_the_review_asks_for_a_new_review(A, two):
    p = two
    reviewed = _draft(p)
    assert reviewed["joins"] is None
    first = _first(p, "GREEN")  # visible to it: it would now join
    r = _disclose(p, reviewed)
    assert r.status_code == 409 and CHANGED in r.json()["detail"]
    assert [s["from"] for s in _need(A, first)["requesters"]] == [p.a]
    again = _draft(p)
    assert again["joins"]["id"] == first and again["outgoing"]["digest"] != reviewed["outgoing"]["digest"]
    assert _disclose(p, again).status_code == 200


def test_a_join_that_disappeared_after_the_review_asks_for_a_new_review(A, two):
    p = two
    first = _first(p, "GREEN")
    reviewed = _draft(p)
    assert reviewed["joins"]["id"] == first
    A.S.community.update(lambda c: _need_in(c, first).update(status="answered"))
    r = _disclose(p, reviewed)
    assert r.status_code == 409 and CHANGED in r.json()["detail"]
    assert [s["from"] for s in _need(A, first)["requesters"]] == [p.a]


def test_a_hidden_need_appearing_after_the_review_changes_nothing_for_the_second_organization(A, two):
    p = two
    reviewed = _draft(p)
    assert reviewed["need_id"] is None
    hidden = _first(p, "RED")
    r = _disclose(p, reviewed)
    assert r.status_code == 200, r.text  # exactly as if no need were there: a new need of its own
    assert r.json()["need"]["id"] != hidden
    assert [s["from"] for s in _need(A, hidden)["requesters"]] == [p.a]


@pytest.mark.parametrize("tlp", ["GREEN", "RED"])
def test_under_the_lock_a_need_that_was_not_shown_is_never_merged_into(A, two, monkeypatch, tlp):
    """A visible legacy need added during review requires a new review. A hidden one changes nothing."""
    from orrery.routes import disclosure

    p = two
    reviewed = _draft(p)
    real = disclosure.need_outgoing
    planted = {"id": p.base, "target": "across", "tlp": tlp, "question_type": "q", "title": "Planted", "question": "planted words",
               "evidence_needed": [], "status": "open",
               "requesters": [{"from": p.a, "role": "institution", "anonymous": True, "tlp": tlp}]}

    def then_plant(*args, **kw):
        out = real(*args, **kw)
        A.S.community.update(lambda c: c["needs"].append(planted))
        return out

    with monkeypatch.context() as during_review:
        during_review.setattr(disclosure, "need_outgoing", then_plant)
        r = _disclose(p, reviewed)
    if tlp == "GREEN":
        assert r.status_code == 409 and CHANGED in r.json()["detail"], r.text
        assert _draft(p)["joins"]["id"] == p.base
    else:
        assert r.status_code == 200 and r.json()["need"]["id"] != p.base, r.text
    assert [s["from"] for s in _need(A, p.base)["requesters"]] == [p.a]


def test_under_the_lock_a_join_shown_at_the_review_that_has_closed_is_refused(A, two, monkeypatch):
    from orrery.routes import disclosure

    p = two
    first = _first(p, "GREEN")
    reviewed = _draft(p)
    real = disclosure.need_outgoing

    def then_close(*args, **kw):
        out = real(*args, **kw)
        A.S.community.update(lambda c: _need_in(c, first).update(status="answered"))
        return out

    with monkeypatch.context() as during_review:
        during_review.setattr(disclosure, "need_outgoing", then_close)
        r = _disclose(p, reviewed)
    assert r.status_code == 409 and CHANGED in r.json()["detail"]
    assert [s["from"] for s in _need(A, first)["requesters"]] == [p.a]


# ------------------------------------------------------------------ every path addressed by a need's id
UNKNOWN = "n-no-such-need-anywhere"


def _same(hidden, unknown, hid: str) -> None:
    assert hidden.status_code == unknown.status_code, (hidden.text, unknown.text)
    assert hidden.text.replace(hid, UNKNOWN) == unknown.text


ROUTES = {
    "start a share": lambda p, nid: p.cb.post(f"/api/orgs/{p.b}/shares", json={"need": nid}),
    "withdraw a disclosure": lambda p, nid: p.cb.post(f"/api/orgs/{p.b}/needs/{nid}/withdraw", json={"reason": "why"}),
    "claim": lambda p, nid: p.cb.post(f"/api/community/needs/{nid}/claim", json={"verifier": f"org-{p.b}"}),
    "unclaim": lambda p, nid: p.cb.post(f"/api/community/needs/{nid}/unclaim", json={"verifier": f"org-{p.b}"}),
    "publish a result": lambda p, nid: p.cb.post("/api/community/findings", json={
        "verifier_id": f"org-{p.b}", "need_id": nid, "result": "partial", "title": "t", "summary": "s"}),
    "plan": lambda p, nid: p.cb.post(f"/api/verifiers/org-{p.b}/plan", json={"need_id": nid}),
}


@pytest.mark.parametrize("route", sorted(ROUTES))
def test_a_route_answers_for_a_hidden_need_as_for_no_need_at_all(A, two, route):
    p = two
    hidden = _first(p, "RED")
    before = _need(A, hidden)
    _same(ROUTES[route](p, hidden), ROUTES[route](p, UNKNOWN), hidden)
    assert _need(A, hidden) == before


def test_starting_a_share_from_a_hidden_need_keeps_nothing_of_it(A, two):
    p = two
    hidden = _first(p, "RED")
    r = ROUTES["start a share"](p, hidden)
    assert "words of the first asker" not in r.text
    assert not [x for x in (A.S.orgs.doc(p.b, "shares", {"items": []}).read() or {}).get("items", [])
                if (x.get("trigger") or {}).get("need") == hidden]


def test_a_draft_result_for_a_hidden_need_reads_it_as_for_no_need_at_all(A, two, monkeypatch):
    from orrery import first_line, verifier

    p = two
    hidden = _first(p, "RED")
    keep = []
    monkeypatch.setattr(verifier, "draft_finding", lambda S, v, tasks, nid: {"draft": {"summary": "s"}})
    real = first_line.finding_outgoing
    monkeypatch.setattr(first_line, "finding_outgoing", lambda v, f, target="": keep.append(target) or real(v, f, target))
    url = f"/api/verifiers/org-{p.b}/draft"
    _same(p.cb.post(url, json={"need_id": hidden}), p.cb.post(url, json={"need_id": UNKNOWN}), hidden)
    assert keep == ["", ""]  # the hidden need's target never decides what stays as written


def _provider_context(A, p) -> SimpleNamespace:
    return SimpleNamespace(S=A.S, vid=f"org-{p.b}", verifier={"id": f"org-{p.b}", "org": p.b, "name": p.b}, tasks=[], drafts={},
                           approvals=None, oid=p.b)


def test_the_agent_tools_answer_for_a_hidden_need_as_for_no_need_at_all(A, two):
    from orrery import agent_actions, verifier

    p = two
    hidden = _first(p, "RED")
    A.S.community.update(lambda c: _need_in(c, hidden).update(status="answered", finding="FND:secret"))
    c = _provider_context(A, p)
    for tool, args in ((verifier.need, {"id": hidden}), (agent_actions.draft_result, {"need": hidden})):
        out = tool(c, **args)
        again = tool(c, **{k: UNKNOWN for k in args})
        assert str(out).replace(hidden, UNKNOWN) == str(again), tool.__name__
        assert "FND:secret" not in str(out) and "answered" not in str(out)
    claimed = agent_actions.claim_need(c, hidden)
    assert claimed == agent_actions.claim_need(c, UNKNOWN)


def test_the_agent_tool_that_starts_a_share_answers_for_a_hidden_need_as_for_no_need_at_all(A, two):
    from orrery import agent_actions

    p = two
    hidden = _first(p, "RED")
    c = _provider_context(A, p)
    assert agent_actions.draft_share(c, need=hidden) == agent_actions.draft_share(c, need=UNKNOWN)


def test_a_provider_that_covers_the_target_still_reaches_a_restricted_need(A, two, monkeypatch):
    """Those the policy names lose nothing: the provider that covers what the need is about claims it and publishes for
    it, and starts a share from it, and its organization joins it when it prepares a need of its own."""
    p = two
    hidden = _first(p, "RED")
    A.S.community.update(lambda c: next(v for v in c["verifiers"] if v["id"] == f"org-{p.b}").update(
        modules=[{"target": "across", "name": "Across"}]))
    if A.S.trial:
        state = A.S
        record = next(record for record in state.member_records() if any(item.id == f"NEED:{hidden}" for item in record.items))
        monkeypatch.setattr(state.provisioner, "commons", "trial-eligible-provider")
        monkeypatch.setattr(state.provisioner, "last", None)
        members = [f"organization:{oid}" for oid in (p.a, p.b)]
        assert not state.provisioner.sync([record], members).errors
    else:
        monkeypatch.setattr(A.S, "shared_with", lambda oid, key: True)
    assert ROUTES["claim"](p, hidden).status_code == 200
    assert ROUTES["unclaim"](p, hidden).status_code == 200
    assert ROUTES["start a share"](p, hidden).status_code == 200
    d = _draft(p, "RED")
    assert d["joins"]["id"] == hidden and d["joins"]["question"] == "words of the first asker"
    r = _disclose(p, d, "RED")
    assert r.status_code == 200 and [s["from"] for s in _need(A, hidden)["requesters"]] == [p.a, p.b]


def test_a_provider_may_still_take_back_a_claim_on_a_need_it_no_longer_reaches(A, two):
    p = two
    hidden = _first(p, "RED")
    A.S.community.update(lambda c: _need_in(c, hidden).update(status="in-progress", claims=[f"org-{p.b}"], claimed_by=f"org-{p.b}"))
    assert ROUTES["unclaim"](p, hidden).status_code == 200
    assert "claims" not in _need(A, hidden)


# ------------------------------------------------------------------ the live stream
def test_the_live_event_of_a_need_reaches_only_those_who_may_see_it(A, two):
    from orrery import access
    from orrery.viewer import Viewer

    p = two
    hidden = _first(p, "RED")

    def reaches(oid: str) -> dict | None:
        w = {"org": oid, "sub": f"person-of-{oid}"}
        ev = {"type": "community", "need": _need(A, hidden)}
        return ev if access.visible(ev, w, lambda iid, tlp: Viewer(A.S, w).may_see(iid, tlp, check_share=False)) else None

    assert reaches(p.b) is None
    assert reaches(p.a)["need"]["question"] == "words of the first asker"
    first = _need(A, hidden)
    A.S.community.update(lambda c: _need_in(c, hidden).update(
        tlp="GREEN", requesters=[{**first["requesters"][0], "tlp": "GREEN"}], withdrawn_requesters=[{"from": "gone"}]))
    shown = reaches(p.b)["need"]  # open to every member now: who asked stays with the asker
    assert shown["requesters"][0]["from"] is None and "withdrawn_requesters" not in shown


# ------------------------------------------------------------------ what the agent says it will do
def test_a_disclosure_the_agent_prepares_says_when_it_only_joins_an_existing_need(A, two):
    from orrery import agent_actions

    p = two
    first = _first(p, "GREEN")
    c = SimpleNamespace(S=A.S, oid=p.b, approvals=agent_actions.Approvals(p.b, {"sub": "x", "name": "x"}))
    agent_actions.disclose_need(c, CP, "GREEN")
    summary = c.approvals.items[0]["summary"]
    assert first in summary and "not published" in summary and "words of the second" not in summary


def test_the_agent_tools_say_what_the_teams_rule_publishes(A):
    from orrery import agent_actions

    tool = next(t for t in agent_actions.TOOLS if t.name == "draft_share")
    assert "nothing leaves until" not in tool.description and "without a click" in tool.description
    approvals = agent_actions.Approvals()
    agent_actions.report_incident(SimpleNamespace(approvals=approvals), "Key leaked", "seen at 10:00")
    summary = approvals.items[0]["summary"]
    assert "sharing still waits for approval" not in summary and "without a click" in summary
    assert "GREEN" in summary and "CLEAR" in summary


def test_using_says_what_a_later_withdrawal_does():
    text = (ROOT / "docs" / "USING.md").read_text(encoding="utf-8")
    assert "that it cannot be\n   withdrawn" not in text and "it cannot be withdrawn" not in text
