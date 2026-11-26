"""TW11: what the local trial says. Every bundled outcome code, the local harness codes included, has an Orrery
sentence; and a result produced by the mock backend (backend ``none``) carries the trial's run line, as the bundled
ACP backend's already does (vendor/agent_backend_switch/agent_backend_switch/adapters/acp/adapter.py: a ``notice`` progress event, which its
``publish`` also collects into ``RunInfo.notices``).

The run projection traced: app/server/orrery/state.py gives a trial actor risk_triage.llm.LocalAgentClient over
``backend.ports.agent``, which factory.open_backend builds for backend ``none`` as factory.RuledAgent around
mock.agent.ScriptedAgent. LocalAgentClient.run returns the TaskResult whose ``run`` (RunInfo) the answer carries, and
forwards the ``notice`` progress that app/server/orrery/race.py ``_lane`` shows as a step label. The fixture is that
chain on a temporary app root with one scripted text answer and no tool calls (no MCP session, no app started).
The line is said once: after the mock's own notice, with a higher progress sequence, and never twice where the port
already said it. Platform wording and its tests (tests/test_wording.py) are unchanged.
"""
from __future__ import annotations

from contextlib import nullcontext
import json

import pytest

from agent_backend_switch.outcomes import LOCAL_OUTCOME_CODES, OUTCOME_CODES, NotCompleted, Pause
from risk_triage import wording

RUN_LINE = "Sent as written: the local trial has no pseudonymization."
AGENT = "orrery.chat"


@pytest.mark.parametrize("code", sorted(OUTCOME_CODES))
def test_every_bundled_outcome_code_has_an_orrery_sentence(code):
    assert code in wording.SENTENCES, f"no Orrery sentence for {code}"
    said = wording.sentence(NotCompleted(code, detail="Translated details are not outcome codes."))
    assert said == wording.SENTENCES[code]
    assert isinstance(said, str) and said.strip() and said.endswith(".")
    assert "Translated details" not in said


def test_the_local_harness_codes_are_bundled_and_worded():
    assert {"harness_unavailable", "harness_failed", "iteration_limit"} <= LOCAL_OUTCOME_CODES <= OUTCOME_CODES
    missing = sorted(LOCAL_OUTCOME_CODES - set(wording.SENTENCES))
    assert not missing, f"local outcome codes without an Orrery sentence: {missing}"


def test_only_local_harness_wording_uses_the_display_notice():
    outcome = NotCompleted("harness_failed", detail="Provider diagnostic for the local log.",
        outcome={"local_harness": {"label": "Example agent", "notice": "The model declined to answer."}})
    assert wording.sentence(outcome, local_harness=True) == (
        "The local agent (Example agent) failed: The model declined to answer."
    )
    assert wording.sentence(outcome, platform_name="Example Tasks") == wording.SENTENCES["harness_failed"]


def test_platform_texts_take_the_name_from_the_handoff():
    from agent_backend_switch.loader import Handoff

    name = "Example Tasks"
    handoff = Handoff.parse({
        "handoff": 1, "gateway_url": "http://127.0.0.1:9999", "issuer": "https://example.test/realm",
        "platform_client_id": "example", "platform": {"name": name, "version": "1.0", "program": "example"},
        "adapter": {"entry": "example_adapter:connect", "version": "1.0", "folder": "adapter", "sha256": "a" * 64,
                    "serves": {"ports": {}, "api": 1, "extensions": []}},
    })
    pause = Pause("input", "example-input", "Select a record for the agent backend to review.")
    assert wording.waiting(pause, platform_name=handoff.platform["name"]) == (
        "Orrery is waiting for your decision in Example Tasks. Select a record for the agent backend to review. "
        "Orrery continues once you decide."
    )
    assert wording.sentence("auth_required", platform_name=handoff.platform["name"]) == (
        "Sign in to Example Tasks again before continuing."
    )
    assert wording.sentence("auth_required") == "Sign in to the agent backend again before continuing."


@pytest.fixture
def mock_backend_agent(tmp_path):
    """The backend ``none`` agent exactly as factory.open_backend builds it, on a one-answer script."""
    from agent_backend_switch.capabilities import MOCK_RECORD, LocalDefinition
    from agent_backend_switch.factory import RuledAgent
    from agent_backend_switch.mock.agent import ScriptedAgent

    (tmp_path / "app" / "agent" / "mock").mkdir(parents=True)
    (tmp_path / "app" / "agent" / "mock" / f"{AGENT}.json").write_text(json.dumps({"answer": "A fixed answer."}),
                                                                         encoding="utf-8")
    definition = {"output": {"media_type": "text/plain"}, "tools": {"app": []}}
    agents = {AGENT: LocalDefinition(AGENT, definition, "digest")}
    scripted = ScriptedAgent(tmp_path, None, "http://127.0.0.1:9/mcp", agents,
                             replies_dir=tmp_path / "app" / "agent" / "mock")
    return RuledAgent(scripted, MOCK_RECORD, "mock")


def test_a_mock_backend_result_shows_the_trial_run_line(mock_backend_agent):
    progress = []
    from agent_backend_switch.mock.agent import MOCK_NOTICE
    from risk_triage.llm import LocalAgentClient

    person = LocalAgentClient(mock_backend_agent, person="user:example", organization="example", name="Mock",
                              running=nullcontext)
    result = person.run(AGENT, "Hello", on_progress=progress.append)

    assert result.state == "completed" and result.answer_text == "A fixed answer."
    assert result.run.pseudonymization is None
    # the run the answer carries: the line once
    assert result.run.notices.count(RUN_LINE) == 1, result.run.notices
    # the step the race lane shows from a notice: the mock's own notice kept, the line once after it
    assert [p.text for p in progress if p.kind == "notice"] == [MOCK_NOTICE, RUN_LINE], progress
    seqs = [p.seq for p in progress]
    assert seqs == sorted(set(seqs)), seqs
