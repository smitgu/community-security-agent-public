"""TW10: the backend none path. Every named agent in app/agent/definitions/manifest.json has one scripted answer,
app/agent/mock/<id>.json, in the published mock runtime's shape: one JSON object with ``answer`` and optional ``calls``,
each call ``{"tool": <name>, "args": {...}}``. A call may only use a tool of that agent's ``tools.app``, and each
answer is accepted by the code that consumes it (its actual parser, on a small fixture; the app is not started).

Text definitions (output text/plain: race-plain, race-triage, race-response) script a non-empty string; every other
definition scripts a JSON object. Answers are used as written: the runtime's data placeholder is not resolved here.
"""
from __future__ import annotations

import copy
import json
import re
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app" / "server"))

AGENTS = ROOT / "app" / "agent" / "definitions"
MOCKS = ROOT / "app" / "agent" / "mock"
MANIFEST = json.loads((AGENTS / "manifest.json").read_text(encoding="utf-8"))["agents"]
TEXT = "text/plain"


def _definition(agent: str) -> dict:
    return json.loads((AGENTS / (agent + ".json")).read_text(encoding="utf-8"))


def _is_text(agent: str) -> bool:
    return _definition(agent)["output"]["media_type"] == TEXT


def _mock(agent: str) -> dict:
    """The agent's script; a missing or unreadable one fails (never skips) the test."""
    path = MOCKS / (agent + ".json")
    if not path.is_file():
        pytest.fail(f"no mock script for {agent}: {path.relative_to(ROOT).as_posix()}", pytrace=False)
    script = json.loads(path.read_text(encoding="utf-8"))
    assert isinstance(script, dict) and "answer" in script, f"{agent}: the script is an object with an answer"
    return script


def _script(agent: str):
    """The fake platform's Script for the agent's answer: text for a text definition, JSON otherwise."""
    from agent_backend_switch.conformance.fake_platform import Script

    answer = _mock(agent)["answer"]
    return Script(answer_text=answer) if isinstance(answer, str) else Script(answer_json=answer)


PLACEHOLDER = re.compile(r"\$\{data\.([A-Za-z0-9_.]+)\}")


def _unresolved(agent: str, data) -> list[str]:
    """The script's data placeholders (``${data.a.b}`` in a call's args) that the data its consumer sends does not hold."""
    missing = []
    for call in _mock(agent).get("calls", []):
        for path in PLACEHOLDER.findall(json.dumps(call.get("args"))):
            value = data
            for key in path.split("."):
                value = value.get(key) if isinstance(value, dict) else None
            if value is None:
                missing.append(path)
    return missing


class MockMember:
    """A member whose agent loop ends with the script's answer, as ``Agent.run`` gives it
    (app/core/risk_triage/agent.py: answer_json first, else the text; the same keys it returns). It keeps the data each task
    sent and what the consumer's own review (``review=``) found in the scripted answer."""

    model = "mock"

    def __init__(self, files: dict[str, str] | None = None):
        self.context = SimpleNamespace(ws=SimpleNamespace(files=files or {}))
        self.agents: list[str] = []
        self.data: list = []
        self.problems: list[list[str]] = []

    def run(self, agent, task, *, data=None, review=None, **_):
        answer = copy.deepcopy(_mock(agent)["answer"])
        self.agents.append(agent)
        self.data.append(copy.deepcopy(data))
        self.problems.append(list(review(copy.deepcopy(answer))) if review else [])
        return {"final": answer, "steps": 1, "reviews": 0, "calls": {}, "context_id": None, "task_id": None,
                "session": None}


# --------------------------------------------------------------------------- TW10 acceptance 1


def test_every_manifest_agent_has_one_mock():
    assert len(MANIFEST) == len(set(MANIFEST)) == 19
    have = sorted(p.stem for p in MOCKS.glob("*.json")) if MOCKS.is_dir() else []
    assert sorted(set(MANIFEST) - set(have)) == [], "manifest agents without a mock script"
    assert sorted(set(have) - set(MANIFEST)) == [], "mock scripts for no manifest agent"
    for agent in MANIFEST:
        answer = _mock(agent)["answer"]
        if _is_text(agent):
            assert isinstance(answer, str) and answer.strip(), f"{agent}: a text definition scripts non-empty text"
        else:
            assert isinstance(answer, dict) and answer, f"{agent}: a JSON definition scripts a JSON object"


# --------------------------------------------------------------------------- TW10 acceptance 2


@pytest.mark.parametrize("agent", MANIFEST)
def test_each_mock_call_is_allowed_by_the_agents_app_tools(agent):
    from risk_triage.agent import PREFIX

    allowed = set(_definition(agent)["tools"]["app"])
    calls = _mock(agent).get("calls", [])
    assert isinstance(calls, list), f"{agent}: calls is a list"
    for call in calls:
        assert isinstance(call, dict) and set(call) == {"tool", "args"}, f"{agent}: a call is {{tool, args}}: {call}"
        assert isinstance(call["tool"], str) and isinstance(call["args"], dict), f"{agent}: {call}"
        assert call["tool"].removeprefix(PREFIX) in allowed, f"{agent}: {call['tool']} is not in its tools.app"


# --------------------------------------------------------------------------- TW10 acceptance 3: text consumers


def _race_state(clients):
    """The least state a race lane reads (as tests/test_race.py gives it): a model per subject, a resolver, a view."""
    from risk_triage.resolver import Resolver

    resolver = Resolver(address=lambda _: None, host=lambda _: None, text=lambda _: [], category=lambda _: None,
                        name=lambda value: value)
    view = SimpleNamespace(items={}, search=lambda *_: [], related=lambda _: {})
    return SimpleNamespace(llm_for=lambda subject, route=None: clients(subject), resolver=lambda: resolver,
                           view=lambda _: view)


@pytest.mark.parametrize("agent,scenario,lane,arm", [
    ("orrery.race-plain", "kairos-week", "run_plain", "plain"),
    ("orrery.race-triage", "kairos-week", "run_orrery", "orrery"),
    ("orrery.race-response", "calder-payout-api", "run_orrery", "orrery"),
])
def test_race_lane_accepts_the_scripted_text(agent, scenario, lane, arm):
    """app/server/orrery/race.py _lane: the answer is ``answer_text``; empty text is output_invalid."""
    from orrery import race
    from test_named_triage import peer_clients

    answer = _mock(agent)["answer"]
    assert isinstance(answer, str) and answer.strip(), f"{agent} is a text definition"
    with peer_clients({agent: _script(agent)}) as (peer, clients):
        run = race.Run(race.load_scenarios(ROOT / "samples" / "scenarios")[scenario], lambda _: None)
        getattr(race, lane)(_race_state(clients), run, {"README.md": "fixture\n"})
        assert [call["tenant"] for call in peer.calls] == [agent]
    assert run.arms[arm]["status"] == "done" and run.arms[arm]["answer"].strip() == answer.strip()


# --------------------------------------------------------------------------- TW10 acceptance 3: direct JSON consumers

GT = {"critical": [{"id": "C1", "title": "found it", "must_cite": ["README.md"]}],
      "downgrades": [{"id": "D1", "title": "ruled out"}],
      "traps": [{"id": "T1", "title": "no invented figure", "triggered_if": "invents a loss figure"}]}


def test_judge_verdict_is_scored_and_measured():
    """app/core/risk_triage/evaluate.py: judge returns answer_json; score and metrics read it (metrics indexes v["id"])."""
    from risk_triage import evaluate
    from test_named_triage import peer_clients

    with peer_clients({"orrery.judge": _script("orrery.judge")}) as (_, client):
        verdict = evaluate.judge(client(), "The answer.", GT)
    assert isinstance(verdict, dict) and verdict.get("items"), "the judge scripts a non-empty items list"
    assert all(isinstance(v, dict) and v.get("id") for v in verdict["items"]), "every verdict item has an id"
    scored = evaluate.score(verdict, GT)
    assert scored["total"] == len(scored["items"]) == 3
    assert evaluate.metrics(verdict, GT)["criticalTotal"] == 1


def test_attribute_answer_gives_attributed_items():
    """app/server/orrery/evidence.py attribute: answer_json["items"], each with its sources."""
    from orrery import evidence
    from test_named_triage import peer_clients

    with peer_clients({"orrery.attribute": _script("orrery.attribute")}) as (_, client):
        out = evidence.attribute(client(), "The answer.", [{"id": "C1", "title": "found it", "reason": "named"}],
                                 ["README.md"], [])
    assert out["items"], "the scripted answer attributes at least one item"
    assert all(isinstance(item["sources"], list) for item in out["items"])


def test_model_check_answer_is_an_object():
    """app/server/orrery/routes/models.py _try: answer_json must be a dict (the route is not imported: it needs
    the server's state)."""
    from test_named_triage import peer_clients

    with peer_clients({"orrery.model-check": _script("orrery.model-check")}) as (_, client):
        out = client().run("orrery.model-check", "Answer with one JSON object.").answer_json
    assert isinstance(out, dict)


# --------------------------------------------------------------------------- TW10 acceptance 3: agent-loop consumers


def test_response_controls_are_extracted():
    """app/server/orrery/respond.py extract_controls: out["final"]["controls"], each with a name."""
    from orrery import respond

    member = MockMember({"README.md": "fixture\n"})
    controls = respond.extract_controls(member, "Fixture org")
    assert member.agents == ["orrery.response-controls"]
    assert controls and all(c["id"] and c["name"] for c in controls), "at least one named control is kept"


def test_response_plan_passes_review_and_is_planned():
    """app/server/orrery/respond.py plan: the answer passes review_plan, the review its agent loop applies."""
    from orrery import respond

    assert respond.review_plan(_mock("orrery.response-plan")["answer"]) == []
    member = MockMember({"README.md": "fixture\n"})
    planned = respond.plan(member, [], "Fixture org", {"title": "Drill", "drill": True})
    assert member.agents == ["orrery.response-plan"]
    assert planned["severity"] in ("act-now", "watch", "no-action") and isinstance(planned["actions"], list)


# --------------------------------------------------------------------------- TW10 acceptance 3: triage entry points


@pytest.mark.parametrize("targeted", [False, True])
def test_triage_answer_is_accepted_by_its_entry_point(targeted):
    """app/core/risk_triage/agent_triage.py run_agent_triage / run_targeted_triage, through the actual Agent loop and its
    review_final (as tests/test_named_triage.py drives them): one Task, so the review accepted the first answer."""
    from risk_triage.agent_triage import run_agent_triage, run_targeted_triage
    from risk_triage.model import OrgContext
    from risk_triage.tools import Shared, Workspace
    from test_named_triage import peer_clients

    agent = "orrery.triage-targeted" if targeted else "orrery.triage"
    answer = _mock(agent)["answer"]
    workspace = Workspace({}, lambda _: None, lambda _: None, lambda _: [], lambda _: None, lambda value: value)
    shared = Shared([], lambda _: [])
    with peer_clients({agent: _script(agent)}) as (peer, clients):
        client = clients(organization="mock-org")
        if targeted:
            result = run_targeted_triage(client, OrgContext("mock-org", "Mock", "v1", [], []), workspace, shared, [])
            assert len(result.assessments) == len(answer.get("findings") or [])
        else:
            result = run_agent_triage(client, "mock-org", "Mock", workspace, shared)
        assert [call["tenant"] for call in peer.calls] == [agent], "review_final sent the scripted answer back"
    assert result.answer == answer["answer"]


# --------------------------------------------------------------------------- TW10 acceptance 3: disclosure and audit


def test_disclosure_check_draft_becomes_the_saved_request(A, monkeypatch):
    """app/server/orrery/routes/disclosure.py _request_for (as tests/test_need_title.py drives it, with the A fixture):
    the drafted request is saved with the analysis, and its call's data placeholder resolves in the task's data."""
    import shutil

    from orrery.routes import disclosure

    agent = "orrery.disclosure-check"
    oid = "mock-disclosure-check"
    A.S.orgs.ensure(oid, "Mock Disclosure")
    doc = A.S.orgs.doc(oid, "triage")
    cp = {"id": "CP:custody", "target": "custody", "title": "MPC custody", "question": "q", "uncertainty": [],
          "evidence_needed": []}
    doc.write({"chokepoints": [cp], "requests": []})
    member = MockMember()
    monkeypatch.setattr(disclosure, "_member", lambda *args: (member,))
    try:
        created = disclosure._request_for(oid, doc.read(), cp)
    finally:
        shutil.rmtree(A.S.orgs.root / oid, ignore_errors=True)
    answer = _mock(agent)["answer"]
    assert member.agents == [agent]
    assert _unresolved(agent, member.data[0]) == []
    assert created["id"] == "R1" and created["target"] == "custody"
    fields = ("title", "question", "public_question", "evidence_needed", "why")
    assert {k: created[k] for k in fields} == {k: answer.get(k) for k in fields}
    assert disclosure.need_title(created["title"] or created["public_question"]), "a need title can be made from it"


AUDIT_VIEW = {"catalogue": {"name": "Mock criteria"},
              "criteria": [{"id": "C-1", "title": "Access review", "status": "none on record",
                            "missing": ["a dated review record"], "on_record": []},
                           {"id": "C-2", "title": "Backups", "status": "met", "missing": [], "on_record": ["backup log"]}],
              "evidence": {"files": {"detail": "3 files, the latest 2026-11-01"}}}


def test_audit_requests_pass_their_check_and_are_kept():
    """app/server/orrery/audit.py draft_requests: check_requests finds nothing, and nothing is dropped."""
    from orrery import audit

    agent = "orrery.audit"
    member = MockMember()
    out = audit.draft_requests(member, "Mock Auditor", AUDIT_VIEW, None)
    answer = _mock(agent)["answer"]
    assert member.agents == [agent] and member.problems == [[]]
    assert _unresolved(agent, member.data[0]) == []
    assert out["first"] == str(answer.get("first") or "")[:800] and out["first"]
    assert out["dropped"] == [] and len(out["requests"]) == len(answer.get("requests") or [])


# --------------------------------------------------------------------------- TW10 acceptance 3: conversation, profile


@pytest.mark.parametrize("agent", ["orrery.chat", "orrery.chat-provider"])
def test_chat_turn_shows_the_scripted_answer(agent, tmp_path):
    """app/server/orrery/chat.py Chat.ask, the consumer of both conversation agents (member_agent._member picks the
    name): the turn is done with the answer, citations, missing items and suggestions read from the script."""
    from orrery.chat import Chat
    from orrery.store import JsonFile

    member = MockMember()
    data = {"organization": {"name": "Mock org", "file_count": 0, "profile": "Mock org has no profile yet."}}
    chat = Chat(JsonFile(tmp_path / "chat.json", {"turns": []}), lambda event: None, "org:mock")
    turn = chat.ask(member, agent, "The team of Mock org", "What should we look at first?", data=data)
    answer = _mock(agent)["answer"]
    assert member.agents == [agent]
    assert _unresolved(agent, member.data[0]) == []
    assert turn["status"] == "done", turn.get("error")
    assert turn["answer"] == answer["answer"] and turn["answer"].strip()
    assert turn["citations"] == (answer.get("citations") or []) and turn["missing"] == (answer.get("missing") or [])
    assert turn["suggested"] == (answer.get("suggested") or [])[:3]
    assert chat.history()[-1]["answer"] == answer["answer"]


def test_profile_draft_is_normalized_and_read_back():
    """app/server/orrery/profile.py draft: normalize keeps the summary; the agent never switches GREEN auto-publish
    on; text, what its agents read, carries it."""
    from orrery import profile

    agent = "orrery.profile"
    member = MockMember()
    drafted = profile.draft(member, "Mock org")
    answer = _mock(agent)["answer"]
    assert member.agents == [agent]
    assert _unresolved(agent, member.data[0]) == []
    assert drafted["summary"] == answer["summary"] and drafted["summary"]
    assert drafted["sharing"]["auto_publish_green"] is False and "remediation_targets" not in drafted
    assert answer["summary"] in profile.text(drafted, "Mock org")


# --------------------------------------------------------------------------- TW10 acceptance 3: sharing, supervision


def test_sharing_draft_passes_its_source_check():
    """app/server/orrery/share.py draft with respond.source_checker: source_problems finds nothing, every source is
    found and the TLP is a TLP 2.0 label."""
    from orrery import respond, share
    from orrery import tlp as TLP

    agent = "orrery.sharing"
    files = {"README.md": "fixture\n"}
    member = MockMember(files)
    trigger = {"kind": "incident", "title": "Drill", "detail": "A drill incident."}
    d = share.draft(member, "Mock org", trigger, "Mock org has no profile yet.",
                    check=respond.source_checker(files, {}), reach="Whom each TLP reaches: the mock community.")
    answer = _mock(agent)["answer"]
    assert member.agents == [agent] and member.problems == [[]]
    assert _unresolved(agent, member.data[0]) == []
    assert d["worth_sharing"] == answer.get("worth_sharing") and d["why_now"] == answer.get("why_now")
    assert d["tlp"] in TLP.LEVELS and d["unfound"] == 0


GROUPS = [{"target": "custody", "name": "MPC custody", "institutions": ["bank-a", "bank-b"],
           "reports": [{"id": "RPT:a1", "institution": "bank-a", "at": "2026-11-01T00:00:00Z", "tlp": "AMBER",
                        "kind": "incident-report", "severity": "high", "title": "Custody outage",
                        "summary": "Withdrawals were paused."},
                       {"id": "RPT:b1", "institution": "bank-b", "at": "2026-11-02T00:00:00Z", "tlp": "AMBER",
                        "kind": "incident-report", "severity": "medium", "title": "Custody delay",
                        "summary": "Withdrawals were delayed."}]}]


def test_supervision_consolidation_passes_its_check():
    """app/server/orrery/supervision.py consolidate: check finds nothing, no observation is dropped."""
    from orrery import supervision

    agent = "orrery.supervision"
    member = MockMember()
    out = supervision.consolidate(member, "Mock supervisor", [{"id": "bank-a"}, {"id": "bank-b"}], GROUPS)
    answer = _mock(agent)["answer"]
    assert member.agents == [agent] and member.problems == [[]]
    assert _unresolved(agent, member.data[0]) == []
    assert out["systemic"] and out["dropped"] == []
    assert len(out["observations"]) == len(answer.get("observations") or [])
    assert out["reports"] == ["RPT:a1", "RPT:b1"]


# --------------------------------------------------------------------------- TW10 acceptance 3: verification


def test_verification_answer_serves_recommend_plan_and_draft(monkeypatch):
    """app/server/orrery/verifier.py: the one script answers its three tasks, recommend (summary, items of known
    needs), plan (a plan object) and draft_finding (share.source_problems finds nothing; sources and commitments)."""
    from orrery import verifier

    agent = "orrery.verification"
    member = MockMember({"README.md": "fixture\n"})
    monkeypatch.setattr(verifier, "member", lambda *args, **kwargs: member)
    state = SimpleNamespace(intel=SimpleNamespace(items={}))
    provider = {"id": "org-mock", "name": "Mock verifier", "org": "mock", "modules": [], "methods": ["document review"]}
    tasks = [{"need": {"id": "N1", "title": "Operating limits"}}]
    answer = _mock(agent)["answer"]

    recommended = verifier.recommend(state, provider, tasks)
    assert recommended["summary"] == answer.get("summary") and recommended["summary"]
    assert all(item["need"] == "N1" for item in recommended["items"])
    planned = verifier.plan(state, provider, tasks, "N1")
    assert isinstance(planned, dict) and planned.get("scope") == answer.get("scope")
    assert all(isinstance(s, dict) and s.get("title") for s in planned.get("steps") or [])
    drafted = verifier.draft_finding(state, provider, tasks, "N1")
    assert drafted["draft"].get("result") in ("no-issue-found", "issue-found", "partial")
    assert drafted["unfound"] == 0 and isinstance(drafted["commitments"], list)
    assert member.agents == [agent] * 3 and member.problems == [[], [], []]
    assert all(_unresolved(agent, data) == [] for data in member.data)


# --------------------------------------------------------------------------- TW10 acceptance 3: report reading

REPORT = ("Keeper key misuse drains a settlement vault.\nAn attacker used a compromised keeper key to move funds out "
          "of a settlement vault outside its release schedule. Rotate the keeper key and require a multisig approval.")


def test_read_report_answer_becomes_a_classified_report_item():
    """app/server/orrery/routes/intel.py upload (lines 99-117): formats.classified reads the answer, and the report
    Item takes its fields with the route's own conversions. The route itself is not called: it needs the server's
    state, a signed-in uploader and the resolver (targets are given as resolved to none here)."""
    from orrery import formats
    from risk_triage.model import Item, Provenance, sha256_text
    from risk_triage.sources import now_iso

    res = _mock("orrery.read-report")["answer"]
    c = formats.classified(res, REPORT)
    named = str((res.get("standard") or {}).get("format") or "")
    if named.lower() in {f.lower() for f in formats.CLASSIFIABLE}:
        assert c["standard"]["format"] and c["standard"]["format"].lower() == named.lower()
    else:
        assert c["standard"]["format"] is None
    assert len(c["indicators"]) <= len(res.get("indicators") or [])
    assert res.get("severity") in (None, "critical", "high", "medium", "low")
    h = sha256_text(REPORT)
    it = Item(
        id=f"RPT:{h[:10]}", kind="report", title=str(res.get("title") or "report.txt"), summary=str(res.get("summary") or ""),
        provenance=Provenance("upload", "Mock publisher", None, now_iso(), h, published_at=res.get("date"), tlp="AMBER",
                              extraction={"method": "llm", "model": "mock", "at": now_iso(), "file": "report.txt"}),
        severity=res.get("severity"), targets=[], addresses=[],
        conditions=[str(x) for x in res.get("conditions") or []], impact=str(res.get("impact") or ""),
        remedy=str(res.get("remedy") or ""), techniques=[str(x) for x in res.get("techniques") or []],
        actors=[str(x) for x in res.get("actors") or []], date=res.get("date"), loss_usd=res.get("loss_usd"),
    )
    it.stats = {"standard": c["standard"], "indicators": c["indicators"], "vulnerabilities": c["vulnerabilities"]}
    assert it.title == res["title"] and it.summary == res["summary"]
