"""An abnormal outflow opens an incident and the local browser can request its plan."""
from __future__ import annotations

import asyncio
import itertools
import json
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from conftest import make_org
from test_backend_start import _serve_trial, trial_browser

ROOT = Path(__file__).resolve().parents[1]
SAMPLE = ROOT / "samples" / "organizations" / "kairos-pay"
CONTROLS = [{"id": "pause-conversion", "name": "Pause ETH to USDC conversion", "kind": "pause", "components": ["vault"],
             "steps": [{"where": "Safe{Wallet}", "as": "2 of 3 Safe signers", "do": "SettlementVault.setKeeper(address(0))",
                        "check": "keeper() returns 0x0"}]}]

RUNS = itertools.count(1)


@pytest.fixture
def kairos_assets(A, monkeypatch):
    """Kairos Pay with its sample files, analysis, and saved response control."""
    from orrery import analysis, first_line

    S = A.S
    oid = make_org(A, f"Kairos Pay {next(RUNS)}")  # an organization of each test's own: its own incidents and watch
    files = {str(p.relative_to(SAMPLE)).replace("\\", "/"): p.read_text(encoding="utf-8", errors="replace")
             for p in SAMPLE.rglob("*") if p.is_file()}
    monkeypatch.setattr(S.orgs, "read_files", lambda o: dict(files) if o == oid else {})
    org = {"org_id": oid, "name": "Kairos Pay", "version": "1", "components": [
        {"id": "vault", "name": "SettlementVault", "kind": "contract", "depends_on": ["uniswap", "across"]}],
        "dependencies": []}
    S.orgs.doc(oid, "org").write(org)
    S.orgs.doc(oid, "triage").write({"at": "2026-10-08T11:00:00Z", "assessments": [], "chokepoints": []})
    S.orgs.doc(oid, "controls").write({"at": "2026-10-08T11:00:00Z", "controls": CONTROLS})
    analysis._register_watch(oid, org)
    box = SimpleNamespace(oid=oid, shares=[])
    monkeypatch.setattr(first_line, "_start_share", lambda o, trigger: box.shares.append((o, trigger)))
    try:
        yield box
    finally:
        S.watch.pop(oid, None)


def outflow(A, usd: float) -> None:
    """The chain: 25 quiet blocks from Uniswap, then one block with ``usd`` out."""
    from orrery import watch

    quiet = [{"tx": f"0xq{i}", "src": "uniswap", "dst": "elsewhere", "usd": 1000.0, "from": "0xa", "to": "0xb",
              "asset": "USDC"} for i in range(3)]
    for b in range(25):
        asyncio.run(watch.flow_hook({"number": 23_000_000 + b}, quiet))
    asyncio.run(watch.flow_hook({"number": 23_000_099}, [{"tx": "0xbig", "src": "uniswap", "dst": "elsewhere", "usd": usd,
                                                         "from": "0xa", "to": "0xb", "asset": "USDC"}]))


def settled(A, oid: str, iid: str | None = None, timeout: float = 10) -> dict:
    """The incident (the newest, or ``iid``) once its plan is no longer being decided."""
    end = time.time() + timeout
    while time.time() < end:
        items = A.S.orgs.doc(oid, "incidents").read().get("items") or []
        x = next((x for x in items if x["id"] == iid), None) if iid else (items[0] if items else None)
        if x and x["status"] != "analyzing" and x["id"] not in A.S.responding:
            return x
        time.sleep(0.05)
    raise AssertionError("the plan was still being decided")


def test_a_local_browser_can_decide_a_plan_for_an_outflow_incident(A, kairos_assets, monkeypatch):
    from orrery import history
    from orrery.backend import TRIAL_SIGN_IN, org_principal
    from orrery.mcp_tools import McpApp
    from orrery.task_lifecycle import TaskLifecycle

    S = A.S
    if not S.trial:
        pytest.skip("The local trial uses its own browser and agent port.")
    monkeypatch.setattr(A.MCP, "manager", McpApp().manager)
    monkeypatch.setattr(S, "task_lifecycle", TaskLifecycle())
    actor = type(S).actor.__get__(S)
    monkeypatch.setattr(S, "actor", actor)
    monkeypatch.setattr(S.orgs, "actor", actor)
    # The app fixture retains teams from earlier tests. Publish for the incident's own team here.
    member = org_principal(kairos_assets.oid)
    monkeypatch.setattr(S, "community_members", lambda: [member])
    previous_publication = S.provisioner.last
    monkeypatch.setenv("ORRERY_FEED_REFRESH_MINUTES", "0")
    monkeypatch.setattr(S.intel.cache, "get", lambda *args, **kwargs: pytest.fail("a test requested a feed download"))
    expected = json.loads((ROOT / "app/agent/mock/orrery.response-plan.json").read_text(encoding="utf-8"))["answer"]

    with _serve_trial(A, monkeypatch) as base_url, trial_browser(A, base_url, kairos_assets.oid, monkeypatch) as browser:
        outflow(A, 5.9e6)
        incident = settled(A, kairos_assets.oid)
        assert incident["event"]["title"] == "Abnormal outflow from Uniswap: $5.9M in one block"
        assert incident["status"] == "error" and TRIAL_SIGN_IN in incident["error"]
        assert incident["plan"] is None and incident["retry"]["attempt"] == 2

        iid = incident["id"]
        path = f"/api/orgs/{kairos_assets.oid}/incidents"
        response = browser.post(f"{path}/{iid}/retry")
        assert response.status_code == 200, response.text
        assert response.json()["id"] == iid and response.json()["attempts"] == 0
        ready = settled(A, kairos_assets.oid, iid, timeout=20)
        assert ready["status"] == "ready" and ready["plan"]["headline"] == expected["headline"]
        assert ready["plan"]["actions"][0]["what"] == expected["actions"][0]["what"]
        assert ready["error"] is None and ready["retry"] is None
        event = history.entries(kairos_assets.oid, "incident", iid)[-1]
        assert event["event"] == "decide again" and event["by"]["sub"] == "local-trial-user"

    publication = S.provisioner.last
    assert publication is not previous_publication and publication.finished
    assert not publication.errors and publication.counts.get("shares granted", 0) > 0
