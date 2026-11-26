"""Reopen saved trial data with a harness, keeping the earlier records."""
from contextlib import contextmanager
import json

import pytest

from conftest import eventually
from test_trial_files import ALPHA, BETA, local  # noqa: F401


@pytest.fixture
def switching_trial(A, local, tmp_path, monkeypatch):
    from agent_backend_switch.backend import BackendChoice, change, read
    from orrery.access import TrialSessions
    from orrery.backend import TrialServices, open_ports
    from orrery.state import REPO

    if not isinstance(A.S.sessions, TrialSessions):
        pytest.skip("requires an installation with the trial's browser sessions")
    state, browser = local

    @contextmanager
    def connect():
        chooser = tmp_path / "identity"
        assert read(chooser).backend == "none"
        choice, _ = change(chooser, BackendChoice("acp", "opencode"), data_variable="ORRERY_DATA_DIR")
        backend = TrialServices(open_ports(state, choice, root=REPO, data_dir=tmp_path,
                                           mcp_url="http://127.0.0.1:65381/mcp/"))
        try:
            with monkeypatch.context() as mode:
                mode.setattr(A.S, "sys", backend)
                mode.setattr(A.S, "actor", state.actor)
                mode.setattr(state, "sys", backend)
                mode.setattr(state.orgs, "sys", backend)
                yield backend
        finally:
            backend.close()
            change(chooser, BackendChoice("none"), data_variable="ORRERY_DATA_DIR")

    return state, browser, connect


def get(browser, path, **kwargs):
    response = browser.get(path, **kwargs)
    assert response.status_code == 200, response.text
    return response.json()


def test_switching_to_acp_replaces_only_identified_mock_disclosure_requests(A, switching_trial, monkeypatch):
    from orrery.agent_runner import Member

    state, browser, connect = switching_trial
    monkeypatch.setattr(A.S, "actor", state.actor)
    workspace = f"/api/orgs/{ALPHA}"
    bridge = {"id": "CP:across", "target": "across", "title": "Across — loss bound", "question": "A loss bound?"}
    legacy = {"id": "CP:base", "target": "base", "title": "Base — loss bound", "question": "Another loss bound?"}
    mock = {"id": "R1", "target": "across", "llm": "mock", "public_question": "An earlier fixed question?"}
    real = {"id": "R2", "target": "other-target", "llm": "known-model", "public_question": "A recorded question?"}
    unknown = {"id": "R3", "target": "base", "llm": "", "public_question": "An earlier question?"}
    triage = {"llm": "analysis-model", "chokepoints": [bridge, legacy], "requests": [mock, real, unknown]}
    store = state.orgs.doc(ALPHA, "triage")

    def prepare(chokepoint):
        response = browser.post(workspace + "/need-draft", json={"chokepoint_id": chokepoint["id"]})
        assert response.status_code == 200, response.text
        return response.json()

    store.write(triage)
    assert prepare(legacy)["llm"] == ""
    prior = prepare(bridge)
    assert prior["question"] == mock["public_question"] and prior["llm"] == "mock"
    reviewed = {"chokepoint_id": bridge["id"], "digest": prior["outgoing"]["digest"]}
    whole_mock = {**triage, "llm": "default:mock"}
    store.write(whole_mock)
    assert prepare(legacy)["llm"] == "default:mock"

    drafted = []

    def draft(member, agent, text, *, data, **kwargs):
        assert agent == "orrery.disclosure-check"
        assert member.context.tri["requests"] == [real, unknown]
        drafted.append(member.model)
        return {"final": {"title": "Review a limit", "public_question": "What is the connected limit?"}}

    with connect() as backend:
        monkeypatch.setattr(Member, "run", draft)
        monkeypatch.setattr(backend.ports.models, "readiness", lambda *_: {"ready": True, "model": "test-harness"})
        assert browser.post(workspace + "/need-draft", json=reviewed).status_code == 404
        assert browser.post(workspace + "/disclose", json=reviewed).status_code == 404
        assert store.read() == whole_mock and drafted == []

        store.write(triage)
        assert get(browser, workspace)["triage"]["requests"] == [real, unknown]
        assert prepare(legacy)["llm"] == ""
        refused = browser.post(workspace + "/disclose", json=reviewed)
        assert refused.status_code == 409 and "prepare the need again" in refused.json()["detail"]
        assert store.read() == triage and drafted == []

        preview = prepare(bridge)
        assert preview["question"] == "What is the connected limit?"
        assert [preview["llm"]] == drafted and preview["llm"] not in ("", "mock", "default:mock")
        requests = store.read()["requests"]
        assert requests[:3] == [mock, real, unknown] and requests[3]["llm"] == preview["llm"]
        assert prepare(bridge)["outgoing"]["digest"] == preview["outgoing"]["digest"] and len(drafted) == 1
        assert browser.post(workspace + "/disclose", json=reviewed).status_code == 409


def test_switching_to_acp_hides_saved_mock_analysis_plans_and_drafts(switching_trial, monkeypatch):
    from orrery import first_line

    state, browser, connect = switching_trial
    workspace = f"/api/orgs/{ALPHA}"
    org = {"name": "Old mock organization", "components": [], "extraction": {"llm": "mock"}}
    triage = {"llm": "default:mock", "answer": "Old mock analysis", "assessments": []}
    mock_incident = {"id": "older-incident", "status": "ready", "llm": "mock", "reported_by": {"name": "A member"},
                     "plan": {"headline": "Old mock plan", "actions": [{"control": "test-control"}]},
                     "event": {"title": "A member reported this event", "source": "team"}}
    real_incident = {"id": "real-incident", "status": "ready", "llm": "real-model",
                     "plan": {"headline": "Real plan"}, "event": {"title": "Real incident"}}
    mock_draft = {"id": "older-draft", "status": "ready", "llm": "default:mock", "key": "incident:older-incident",
                  "draft": {"title": "Old mock draft", "tlp": "AMBER"}, "trigger": {"kind": "incident"}}
    manual_draft = {"id": "manual-draft", "status": "ready", "draft": {"title": "Manual record"}}
    saved = {"org": org, "triage": triage, "incidents": {"items": [mock_incident, real_incident]},
             "shares": {"items": [mock_draft, manual_draft]}}
    for name, document in saved.items():
        state.orgs.doc(ALPHA, name).write(document)
    upload = browser.post(workspace + "/files", data={"paths": json.dumps(["note.txt"])},
                          files=[("files", ("note.txt", b"A workspace document from a member."))])
    assert upload.status_code == 200 and upload.json()["added"] == ["note.txt"], upload.text
    assert get(browser, workspace)["triage"]["answer"] == "Old mock analysis"
    assert get(browser, workspace + "/incidents")["items"][0]["plan"]["headline"] == "Old mock plan"
    assert [item["id"] for item in get(browser, workspace + "/shares")["items"]] == ["older-draft", "manual-draft"]

    with connect():
        detail = get(browser, workspace)
        assert detail["org"] is None and detail["triage"] is None
        assert detail["meta"]["id"] == ALPHA and detail["meta"]["files"] == ["note.txt"]
        assert get(browser, workspace + "/file", params={"path": "note.txt"})["text"] == (
            "A workspace document from a member.")
        hidden, real = get(browser, workspace + "/incidents")["items"]
        assert hidden["id"] == "older-incident" and hidden["event"] == mock_incident["event"]
        assert hidden["reported_by"] == mock_incident["reported_by"] and hidden["plan"] is None
        assert real == real_incident
        assert browser.get(workspace + "/cacao", params={"incident": "older-incident"}).status_code == 404
        assert [item["id"] for item in get(browser, workspace + "/shares")["items"]] == ["manual-draft"]
        assert browser.get(workspace + "/shares/older-draft/outgoing").status_code == 404
        publish = browser.post(workspace + "/shares/older-draft/publish", json={"digest": "prior-preview"})
        assert publish.status_code == 400 and publish.json()["detail"] == "nothing ready to share"
        state.orgs.doc(ALPHA, "triage").write({})
        assert get(browser, workspace)["org"] is None
        state.orgs.doc(ALPHA, "triage").write(triage)
        assert {name: state.orgs.doc(ALPHA, name).read() for name in saved} == saved

        monkeypatch.setattr(first_line, "_draft_share", lambda *_: None)
        started = browser.post(workspace + "/shares", json={"incident": "older-incident"})
        assert started.status_code == 200, started.text
        assert started.json()["id"] != "older-draft"
        assert started.json()["trigger"]["title"] == mock_incident["event"]["title"]
        assert mock_draft in state.orgs.doc(ALPHA, "shares").read()["items"]

    assert get(browser, workspace)["triage"]["answer"] == "Old mock analysis"


def test_switching_to_acp_hides_mock_results_in_verifier_work_and_embargoes(A, switching_trial, monkeypatch):
    from orrery.member_agent import _org_runs

    state, browser, connect = switching_trial
    monkeypatch.setattr(A.S, "registry", state.registry)
    person = {"sub": get(browser, "/api/auth/session")["subject"]}
    embargo = state.registry.relationships.add({
        "id": "trial-embargo", "name": "Trial embargo", "from_role": "researcher", "to_role": "maintainer",
        "created_by": "administrator", "tlp": ["AMBER+STRICT"], "about": ["trial-package"],
        "valid_from": "2026-01-01T00:00:00Z", "release_at": "2027-01-01T00:00:00Z",
        "links": [{"from": ALPHA, "to": BETA}],
    }, person)
    trigger = {"kind": "disclosure", "relationship": embargo["id"]}
    mock = {"id": "older-disclosure", "status": "error", "trigger": trigger, "llm": "mock",
            "error": "Old mock advisory"}
    real = {"id": "real-disclosure", "status": "ready", "trigger": trigger, "llm": "real-model"}
    shares = state.orgs.doc(ALPHA, "shares")
    shares.write({"items": [mock, real]})
    state.orgs.doc(ALPHA, "triage").write({"llm": "default:mock", "chokepoints": [{"id": "mock-chokepoint"}]})
    state.orgs.doc(BETA, "triage").write({"llm": "real-model", "chokepoints": [{"id": "real-chokepoint"}]})

    def visible():
        rows = get(browser, f"/api/orgs/{ALPHA}/disclosures")["embargoes"]
        drafts = next(row["drafts"] for row in rows if row["relationship"] == embargo["id"])
        chokepoints = {point["id"] for run in _org_runs() if run["org"]["id"] in (ALPHA, BETA)
                       for point in run["chokepoints"]}
        return chokepoints, [draft["id"] for draft in drafts]

    assert visible() == ({"mock-chokepoint", "real-chokepoint"}, [mock["id"], real["id"]])
    with connect():
        assert visible() == ({"real-chokepoint"}, [real["id"]])
        assert shares.read()["items"] == [mock, real]


def test_switching_to_acp_preserves_questions_and_excludes_mock_replies_from_new_turns(switching_trial, monkeypatch):
    from orrery import agent_runner
    from orrery.conversations import Conversations

    state, browser, connect = switching_trial
    state.orgs.doc(ALPHA, "org").write({"name": "Old mock organization"})
    state.orgs.doc(ALPHA, "triage").write({"llm": "mock", "answer": "Old mock analysis"})
    state.orgs.doc(ALPHA, "controls").write({"llm": "default:mock", "controls": [{"name": "Old mock control"}]})
    chooser = Conversations(state.orgs.doc(ALPHA, "conversations"), "local-trial-user", "org")
    info = chooser.create("A trial conversation")
    file = chooser.file(info["id"])
    real = {"id": "previous-real", "llm": "real-model", "question": "Earlier real question", "answer": "Earlier real answer",
            "context_id": "real-context", "status": "done"}
    mock = {"id": "previous-mock", "llm": "mock", "question": "A question asked without an agent",
            "answer": "Old mock reply", "context_id": "mock-context", "status": "done", "citations": ["mock reference"],
            "approvals": [{"id": "old-approval", "status": "pending"}],
            "cut": {"continue": {"message": "Continue the old mock reply"}}}
    file.write({"turns": [real, mock]})
    key = f"org:{ALPHA}"
    params = {"key": key, "conversation": info["id"]}
    assert get(browser, "/api/chat", params=params)["turns"][-1]["answer"] == "Old mock reply"
    seen = []

    def answer(member, agent, text, *, data, context_id, **kwargs):
        seen.append((data["conversation"], context_id, text, member.context))
        return {"final": {"answer": "Answer from the connected test agent"}, "context_id": "new-context"}

    with connect() as backend:
        monkeypatch.setattr(agent_runner.Member, "run", answer)
        monkeypatch.setattr(backend.ports.models, "readiness", lambda *_: {"ready": True, "model": "test-harness"})
        turns = get(browser, "/api/chat", params=params)["turns"]
        assert turns[0] == real and turns[1]["question"] == mock["question"]
        assert {"answer", "llm", "context_id", "citations", "approvals", "cut"}.isdisjoint(turns[1])
        assert browser.post("/api/chat", json={**params, "continue": True}).status_code == 409
        assert browser.post("/api/chat/approve", json={**params, "turn": mock["id"], "approval": "old-approval",
                                                       "decision": "decline"}).status_code == 404
        assert file.read()["turns"] == [real, mock]
        started = browser.post("/api/chat", json={**params, "message": "What is next?"})
        assert started.status_code == 200, started.text
        assert eventually(lambda: any(t.get("answer") == "Answer from the connected test agent"
                                      for t in file.read()["turns"]))
        assert file.read()["turns"][:2] == [real, mock]
        conversation, context_id, prompt, context = seen[0]
        assert conversation == [{"question": real["question"], "answer": real["answer"]}]
        assert context_id == "real-context" and "Old mock reply" not in prompt
        assert not context.org and not context.tri and not context.controls
