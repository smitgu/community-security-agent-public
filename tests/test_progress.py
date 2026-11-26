"""What the screen is told while an organization's agent analyses it: each agent event keeps the stage it belongs to
(``step``: start, agent, complete, error) and carries the agent's own step number apart (``n``), so that the live
progress counts the steps, the reads and the shared-record lookups as they happen."""
from __future__ import annotations

import pytest


@pytest.fixture
def org(A, monkeypatch):
    S = A.S
    S.orgs.ensure("progress-org", "Progress Org")
    monkeypatch.setattr(S.orgs, "read_files", lambda oid: {"README.md": "the payment service"})
    seen: list[dict] = []
    monkeypatch.setattr(S, "emit", seen.append)
    yield S, seen
    import shutil

    shutil.rmtree(S.orgs.root / "progress-org", ignore_errors=True)
    S.jobs.pop("progress-org", None)
    S.job_errors.pop("progress-org", None)


def test_an_agent_step_stays_an_agent_event_with_its_number_apart(org, monkeypatch):
    from orrery import agent_runner, analysis

    S, seen = org

    def run(S_, oid, name, files, on_event, **kw):  # the agent reads a file and looks up a shared record, then stops
        on_event("tool", {"tool": "read_file", "args": {"path": "README.md"}, "step": 7})
        on_event("tool", {"tool": "threat_intel", "args": {"query": "key compromise"}, "step": 26})
        on_event("observation", {"tool": "threat_intel", "ok": True, "summary": "2 records", "step": 26})
        raise RuntimeError("stopped here by the test")

    monkeypatch.setattr(agent_runner, "run", run)
    analysis._run_analysis("progress-org", "")
    progress = [e for e in seen if e["type"] == "progress"]
    assert [e["step"] for e in progress] == ["start", "agent", "agent", "agent", "error"]
    agent = [e for e in progress if e["step"] == "agent"]
    assert [(e["kind"], e.get("tool"), e["n"]) for e in agent] == [
        ("tool", "read_file", 7), ("tool", "threat_intel", 26), ("observation", "threat_intel", 26)]
    assert agent[1]["input"] == "key compromise"
