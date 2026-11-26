"""TW13 health and status responses through the saved-none bundle and real routes."""
import asyncio
from dataclasses import replace
import json
import time

import pytest

from live_stream import Stream, _live
from test_trial_files import ALPHA, local  # noqa: F401 - the saved-none fixture

BANNER = "Local trial — not protected. Use sample data only."
NONE_BANNER = BANNER + " No agent is connected: agent replies are mock text, not analyses."
LACKS = ["pseudonymization", "egress_control", "organization_policy", "approval", "audit", "sign_in"]
TRIAL = {
    "banner": NONE_BANNER + " Missing: pseudonymization of model calls, egress control, organization policy, "
                            "platform approvals, audit records, sign-in.",
    "link_label": "What is missing",
    "status": [
        {"port": port, "implementation": "mock", "real": False, "description": description, "lacks": LACKS}
        for port, description in (
            ("agent", "Agent: the mock agent (no model). Answers are fixed examples, not analyses.\n"
                      "Masking: not available in the local trial. No model is called: the agent is a mock."),
            ("identity", "Sign-in: none (local trial). Anyone using this computer's browser, and any program on this computer, "
                         "acts as you."),
            ("records", "Storage: this computer only. Not encrypted by the app, not backed up. No separation between "
                        "organizations: you are a member of each."),
            ("knowledge", "Search over shared records and the provenance graph: not available in the local trial."),
            ("disclosure", "What is shared is prepared by the trial's provider on this computer. It looks for your "
                           "listed terms, the app's own patterns and common secret formats; it does not look for names, "
                           "places or other personal data."),
            ("models", "Model: mock."),
        )
    ],
}


def _get(browser, path):
    response = browser.get(path)
    assert response.status_code == 200, response.text
    return response.json()


def test_the_saved_none_health_probe_keeps_its_fields_and_describes_the_trial(A, local, monkeypatch):
    from orrery.routes.status import STARTED
    from risk_triage import __version__

    _, browser = local
    browser.cookies.clear()  # the startup probe has no signed-in session
    chain = {"head": 123, "lastBlockTime": 456, "blocksSeen": 7, "uptime": 8}
    monkeypatch.setattr(A.S.monitor, "status", lambda: {**chain, "rpc": "private connection"})
    monkeypatch.setattr(A.S.intel, "items", {"fixture": object()})

    assert _get(browser, "/api/health") == {
        "version": __version__, "started": STARTED, "chain": chain, "intel": 1,
        "backend": {"ok": True, "state": "trial", "version": None, "compatible": None},
        "trial": TRIAL,
    }


def test_trial_health_does_not_claim_readiness_before_the_bundle_is_open(local, monkeypatch):
    state, browser = local
    browser.cookies.clear()
    with monkeypatch.context() as patch:
        patch.setattr(state.sys, "_ports", None)
        body = _get(browser, "/api/health")
    assert body["backend"] == {"ok": False, "state": "trial", "version": None, "compatible": None}
    assert body["trial"] == {"banner": "Local trial — not protected. Use sample data only. "
                                       "The local backend is not ready.", "status": []}
    assert "platform" not in body


def test_the_saved_none_browser_can_still_read_meta_and_status(A, local, monkeypatch):
    from orrery.access import TrialSessions
    from orrery.identity import CURRENT

    _, browser = local
    # Even when a status caller has a resolved trial actor, it must not look up platform agent readiness.
    monkeypatch.setattr(A.S, "person_of", lambda _: CURRENT.get())
    meta = _get(browser, "/api/meta")
    assert meta["trial"] == TRIAL and "platform" not in meta
    assert [org["id"] for org in meta["orgs"]] == [ALPHA]
    assert {"version", "categories", "clusters", "intel", "samples"} <= meta.keys()
    assert meta["backend"]["state"] == "trial"
    assert meta["backend"]["agent"] is None and meta["backend"]["named_agents"] is None

    status = _get(browser, "/api/backend")
    assert set(status) == {"trial", "health", "commons", "named_agents", "members", "syncing", "agent"}
    assert status["trial"] == TRIAL and status["health"] == {"ok": True, "state": "trial", "trial": True}
    if isinstance(A.S.sessions, TrialSessions):
        assert "organization:" + ALPHA in status["members"]
    else:
        assert type(status["members"]) is int
    assert status["agent"] is None and status["named_agents"] is None
    assert _get(browser, "/api/models")["trial"] == TRIAL


@pytest.fixture
def trial_operator(A, local):
    from orrery.access import TrialSessions

    if not isinstance(A.S.sessions, TrialSessions):
        pytest.skip("requires the trial's operator session")
    return local[1]


def test_a_head_to_head_run_is_refused_without_an_agent(A, trial_operator, monkeypatch):
    started = []

    async def start(*args):
        started.append(args)
        return {"id": "would-have-started"}

    monkeypatch.setattr(A.S, "race_start", start)
    response = trial_operator.post("/api/admin/race/runs", json={"scenario": "kairos-now", "model": "mock"})
    assert response.status_code == 409, response.text
    assert response.json() == {"error": "A head-to-head run needs an agent: both sides and the judge are models."}
    assert started == []


def test_a_saved_mock_run_is_omitted_from_results_and_counts(A, trial_operator, monkeypatch):
    from orrery import race

    browser = trial_operator
    before = _get(browser, "/api/admin/race")["quota"]["used"]
    prefix = time.strftime("%Y%m%d-%H%M%S")
    real, mock, mixed = (f"{prefix}-test-{kind}" for kind in ("real", "mock", "mixed"))
    folder = A.STATE_DIR / "race"
    runs = [folder / f"{rid}.json" for rid in (real, mock, mixed)]
    monkeypatch.setattr(race.evidence, "pool", lambda records, _: {"runs": [r["id"] for r in records]})

    def save(path, model, plain=None):
        path.write_text(json.dumps({
            "id": path.stem, "scenario": "kairos-now", "started": "fixture", "status": "done", "model": model,
            "arms": {"plain": {"model": plain or model, "tokens": 40}, "orrery": {"model": model, "tokens": 60}},
        }), encoding="utf-8")

    try:
        save(runs[0], "fixture:model")
        save(runs[1], "default:mock")
        save(runs[2], "fixture:model", plain="mock")
        ids = {r["id"] for r in _get(browser, "/api/race/runs")["runs"]}
        assert ids.intersection({real, mock, mixed}) == {real}
        evidence_runs = _get(browser, "/api/race/evidence?model=fixture:model")["runs"]
        assert evidence_runs == [real]
        assert _get(browser, "/api/admin/race")["quota"]["used"] == before + 1
        for rid in (mock, mixed):
            assert browser.get(f"/api/race/runs/{rid}").status_code == 404
    finally:
        for path in runs:
            path.unlink(missing_ok=True)


def test_the_trial_stream_sends_health_and_publication_as_backend_events(A, local, monkeypatch):
    from orrery import access

    state, browser = local
    sid = browser.cookies.get(A.S.cookies.name(access.COOKIE))
    assert sid

    async def test():
        streams = [Stream(A, sid, query=query, host="127.0.0.1") for query in (b"", b"backend_events=1")]
        await asyncio.gather(*(stream.open() for stream in streams))
        try:
            monkeypatch.setattr(state, "bus", A.S.bus)
            monkeypatch.setattr(state, "loop", asyncio.get_running_loop())
            assert state.watch_health() is True
            state._sync_once()
            for stream in streams:
                assert await stream.until(lambda: stream.got('"phase":"sync-done"')), stream.chunks
                events = [(name, event) for name, event in stream.frames() if "phase" in event]
                assert [name for name, _ in events] == ["backend"] * 3
                assert [event["type"] for _, event in events] == ["backend"] * 3
                assert [event["phase"] for _, event in events] == ["health", "sync-start", "sync-done"]
                assert events[0][1]["ok"] is True and events[0][1]["state"] == "trial"
                assert events[2][1]["report"]["failed"] is False
        finally:
            await asyncio.gather(*(stream.close() for stream in streams))

    _live(A, test)


def test_the_start_window_can_read_trial_status_without_a_platform_publisher(local):
    from orrery.access import cli_key_path

    _, browser = local
    browser.cookies.clear()
    browser.headers["Authorization"] = "Bearer " + cli_key_path().read_text(encoding="utf-8").strip()
    status = _get(browser, "/api/backend")
    assert status["trial"] == TRIAL
    assert status["agent"] is None and status["named_agents"] is None
    assert "organization:" + ALPHA in status["members"]


def test_the_trial_banner_lists_only_declared_lacks_once_in_document_order(local, monkeypatch):
    state, browser = local
    records = state.sys.ports.records_by_port
    for port, record in records.items():
        lacks = {"agent": ("sign_in", "audit"), "records": ("approval", "audit", "pseudonymization")}.get(port, ())
        monkeypatch.setitem(records, port, replace(record, lacks=lacks))

    trial = _get(browser, "/api/meta")["trial"]
    assert trial["banner"] == (NONE_BANNER + " Missing: pseudonymization of model calls, platform approvals, "
                                            "audit records, sign-in.")
    assert [row["lacks"] for row in trial["status"]] == [
        ["sign_in", "audit"], [], ["approval", "audit", "pseudonymization"], [], [], [],
    ]
