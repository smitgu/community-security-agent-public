"""What informed it: a scripted (mock) result is neither counted nor named; real decisions beside it still are."""
from __future__ import annotations

import itertools

from conftest import make_org

RUNS = itertools.count(1)
STEP = {"control": "pause", "what": "Pause the payout release job",
        "basis": [{"kind": "file", "ref": "runbook.md", "ok": True, "quote": "stop the job"}]}
FINDING = {"id": "a1", "title": "Real finding", "applicability": "applicable", "priority": "P1",
           "evidence": [{"kind": "file", "ref": "runbook.md", "excerpt": "stop the job"}]}


def _incident(iid: str, llm: str, steps: int) -> dict:
    return {"id": iid, "llm": llm, "status": "done", "event": {"title": "outflow"},
            "plan": {"severity": "watch", "actions": [dict(STEP) for _ in range(steps)]}}


def _evidence(A, oid: str) -> dict:
    from orrery.routes.triage import org_evidence

    return org_evidence(oid)


def test_only_scripted_results_are_not_counted_and_say_so(A):
    oid = make_org(A, f"Scripted {next(RUNS)}")
    A.S.orgs.doc(oid, "triage").write({"llm": "mock", "assessments": [FINDING], "chokepoints": []})
    A.S.orgs.doc(oid, "controls").write({"llm": "default:mock", "controls": [{"id": "pause", "name": "Pause the payout release job"}]})
    A.S.orgs.doc(oid, "incidents").write({"items": [_incident("i1", "mock", 1)]})
    out = _evidence(A, oid)
    assert out["decisions"] == 0 and out["rows"] == [] and out["scripted"] is True
    assert "Pause the payout release job" not in str(out)


def test_no_analysis_at_all_is_not_called_scripted(A):
    oid = make_org(A, f"Nothing {next(RUNS)}")
    out = _evidence(A, oid)
    assert out["decisions"] == 0 and out["rows"] == [] and out["scripted"] is False


def test_real_decisions_count_beside_scripted_ones(A):
    oid = make_org(A, f"Mixed {next(RUNS)}")
    A.S.orgs.doc(oid, "triage").write({"llm": "claude", "assessments": [FINDING], "chokepoints": []})
    A.S.orgs.doc(oid, "controls").write({"llm": "mock", "controls": [{"id": "pause", "name": "Pause the payout release job"}]})
    A.S.orgs.doc(oid, "incidents").write({"items": [_incident("real", "claude", 1), _incident("fake", "mock", 2)]})
    out = _evidence(A, oid)
    assert out["decisions"] == 2  # the finding and the real incident's one step; the scripted plan's two steps are left out
    assert out["scripted"] is True
    kinds = {x["kind"] for r in out["rows"] for x in r["examples"]}
    assert kinds == {"finding", "response"}
    ids = {x["id"] for r in out["rows"] for x in r["examples"]}
    assert not any(i.startswith("fake") for i in ids)
    assert all(r["info"] != "capability" for r in out["rows"])  # the scripted control set names nothing
