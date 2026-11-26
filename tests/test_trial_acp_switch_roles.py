"""Saved drafts and report extraction when a trial connects a harness."""

from test_trial_acp_switch import get, switching_trial  # noqa: F401
from test_trial_files import ALPHA, BETA, local  # noqa: F401


def test_an_acp_trial_keeps_the_saved_profile_without_its_old_mock_draft(switching_trial):
    state, browser, connect = switching_trial
    workspace = f"/api/orgs/{ALPHA}"
    confirmed = {"summary": "Profile confirmed by the team", "source": "edited by the team", "llm": "mock"}
    draft = {"summary": "Earlier fixed profile draft", "llm": "default:mock"}
    state.orgs.doc(ALPHA, "profile").write(confirmed)
    state.orgs.doc(ALPHA, "profile-draft").write(draft)
    assert get(browser, workspace + "/profile")["draft"] == draft
    assert get(browser, workspace)["profileDraft"] is True

    with connect():
        response = get(browser, workspace + "/profile")
        assert response["profile"] == confirmed and response["draft"] is None
        assert get(browser, workspace)["profileDraft"] is False
        assert state.orgs.doc(ALPHA, "profile-draft").read() == draft
        newer = {"summary": "Draft from the connected agent", "llm": "real-model"}
        state.orgs.doc(ALPHA, "profile-draft").write(newer)
        assert get(browser, workspace + "/profile")["draft"] == newer


def test_an_acp_trial_uses_its_own_recommendations_and_keeps_earlier_role_work(switching_trial, A, monkeypatch):
    from orrery import aggregates

    state, browser, connect = switching_trial
    monkeypatch.setattr(A.S, "community", state.community)
    vid = f"org-{ALPHA}"
    workspace = f"/api/orgs/{ALPHA}"
    requester = {"name": "A member"}
    audit = {"llm": "mock", "first": "Earlier fixed audit draft", "by": requester, "status": "ready"}
    consolidation = {"llm": "default:mock", "systemic": "Earlier fixed consolidation", "by": requester, "status": "ready"}
    real = {"llm": "real-model", "systemic": "Actual consolidation", "by": requester, "status": "ready"}
    audit_key = f"{ALPHA}|nist-csf-2.0"
    state.orgs.doc(ALPHA, "audit").write({"requests": {audit_key: audit}})
    state.orgs.doc(ALPHA, "supervision").write({"consolidation": {"all": consolidation, "earlier": real}})
    at = "2026-11-25T00:00:00Z"
    state.orgs.doc(ALPHA, "org").write({"components": [{"depends_on": ["across"]}]})
    state.orgs.doc(ALPHA, "triage").write({"at": at, "llm": "mock"})
    state.orgs.doc(ALPHA, "controls").write({"at": at, "llm": "mock", "controls": [{"name": "Old control"}]})
    state.orgs.doc(ALPHA, "incidents").write({"items": [{"at": at, "llm": "mock", "plan": {"headline": "Old plan"}}]})
    need = state.community.read()["needs"][0]["id"]
    recommendation = {"llm": "mock", "summary": "Earlier fixed recommendation", "items": [{"need": need, "rank": 1}]}

    def prepare(community):
        community["verifiers"].append({"id": vid, "org": ALPHA, "name": "Verifier", "modules": []})
        community["recommendations"] = {vid: recommendation}

    state.community.update(prepare)
    audit_url = workspace + f"/audit/{ALPHA}"
    supervision_url = workspace + "/supervision"
    verifier_url = f"/api/verifiers/{vid}"
    saved_audit = get(browser, audit_url)
    assert saved_audit["requests"] == audit and saved_audit["institution"]["analysed"] == at
    assert saved_audit["evidence"]["inventory"]["count"] == saved_audit["evidence"]["controls"]["count"] == 1
    assert aggregates.figures(state, [ALPHA, BETA], k=1)["analysed"] == 1
    assert get(browser, supervision_url)["consolidation"]["all"] == consolidation
    assert get(browser, verifier_url)["recommendation"]["summary"] == recommendation["summary"]

    with connect():
        audit_view = get(browser, audit_url)
        assert audit_view["requests"] is None and audit_view["institution"]["analysed"] is None
        assert audit_view["evidence"]["inventory"]["count"] == audit_view["evidence"]["controls"]["count"] == 0
        assert audit_view["evidence"]["incidents"]["detail"] == "1 incidents, 0 with a plan"
        figures = aggregates.figures(state, [ALPHA, BETA], k=1)
        assert figures["analysed"] is None
        assert next(table for table in figures["tables"] if table["id"] == "dependencies")["rows"] == []
        assert get(browser, supervision_url)["consolidation"] == {"earlier": real}
        verifier = get(browser, verifier_url)
        assert verifier["recommendation"] is None
        assert next(task for task in verifier["tasks"] if task["need"]["id"] == need)["agent"] is None
        assert vid not in get(browser, "/api/community")["recommendations"]
        assert state.orgs.doc(ALPHA, "audit").read()["requests"][audit_key] == audit
        assert state.orgs.doc(ALPHA, "supervision").read()["consolidation"]["all"] == consolidation
        assert state.community.read()["recommendations"][vid] == recommendation


def test_an_acp_trial_leaves_old_report_extraction_off_screen_and_out_of_agent_input(switching_trial, A, monkeypatch):
    from orrery.agent_runner import shared
    from orrery.backend import org_principal
    from risk_triage.model import Item, Provenance

    state, browser, connect = switching_trial
    monkeypatch.setattr(A.S, "intel", state.intel)
    mock_id = "RPT:earlier"
    real_id = "RPT:parsed"
    for item_id, method in ((mock_id, "llm"), (real_id, "parsed")):
        source = Provenance("upload", "Test publisher", None, "2026-11-25", item_id,
                            extraction={"method": method, "model": "mock"})
        state.save_report(Item(item_id, "report", item_id, "Report text", source))
    state.load_reports()
    publication = state.provisioner.sync(state.member_records(), state.community_members())
    assert not publication.errors
    member = org_principal(ALPHA)
    assert {it.id for it in shared(state, member).items} >= {mock_id, real_id}
    assert get(browser, f"/api/items/{mock_id}")["id"] == mock_id

    with connect():
        state.load_reports()
        assert browser.get(f"/api/items/{mock_id}").status_code == 404
        assert get(browser, f"/api/items/{real_id}")["id"] == real_id
        assert mock_id not in {it["id"] for it in get(browser, "/api/intel")["items"]}
        assert {it.id for it in shared(state, member).items} & {mock_id, real_id} == {real_id}
        assert len(list(state.reports.glob("*.json"))) == 2
    state.load_reports()
    assert get(browser, f"/api/items/{mock_id}")["id"] == mock_id
