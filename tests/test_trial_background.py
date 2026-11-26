"""ACP's background entries retain their work without asking a harness to run it."""
import asyncio
from types import SimpleNamespace

import pytest


@pytest.mark.parametrize("mode", ["none", "acp"])
def test_the_trial_bundle_shows_a_quiet_background_notice_only_for_acp(A, tmp_path, monkeypatch, mode):
    from agent_backend_switch.backend import BackendChoice
    from fastapi import Request
    from orrery import state
    from orrery.routes import admin, orgs

    monkeypatch.setattr(state, "STATE_DIR", tmp_path)
    choice = BackendChoice(mode, "test-harness" if mode == "acp" else None)
    workspace = state.State(choice)
    oid = "background-workspace"
    workspace.orgs.ensure(oid, "Background workspace")
    monkeypatch.setattr(workspace.sys, "_ports", SimpleNamespace(choice=choice, health=lambda: {"ok": True}))
    monkeypatch.setattr(orgs, "S", workspace)
    monkeypatch.setattr(admin, "S", workspace)
    monkeypatch.setattr(orgs.access, "who", lambda _: {"sub": "local-trial-user", "org": oid})

    expected = {
        "state": "stopped",
        "service": None,
        "quiet": True,
        "message": ("New records are read and matched by Orrery's own code. Its agents' work on them "
                    "(triage, plans, share drafts) does not start by itself on a harness: it would use your "
                    "harness's model without anyone asking. An analysis you start uses the records your "
                    "organization has at that moment."),
    } if mode == "acp" else None
    assert orgs.get_org(oid, Request({"type": "http"}))["background"] == expected
    organization, = admin.admin_organizations()["organizations"]
    assert organization["background"] == expected


def test_acp_background_work_waits_without_requesting_a_harness(A, tmp_path, monkeypatch):
    from agent_backend_switch.backend import BackendChoice
    from orrery import agent_runner, first_line, state, targeted, watch

    monkeypatch.setattr(state, "STATE_DIR", tmp_path)
    choice = BackendChoice("acp", "test-harness")
    s = state.State(choice)
    oid = "tw13-workspace"
    reason = s.work_stopped(oid)
    assert reason == "On a harness, agent work starts only when you start it."
    monkeypatch.setattr(s.sys, "_ports", SimpleNamespace(choice=choice, health=lambda: {"ok": True}))
    s.orgs.ensure(oid, "TW13 workspace")
    s.orgs.doc(oid, "org").write({"name": "TW13 workspace"})

    for mod in (targeted, first_line, watch):
        monkeypatch.setattr(mod, "S", s)
    monkeypatch.setattr(targeted, "_PENDING", {})
    monkeypatch.setattr(targeted, "_RUNNING", set())
    monkeypatch.setattr(targeted, "_RETRY", {})
    requested = []

    def not_requested(*args, **kwargs):
        requested.append(args)
        raise AssertionError("background work requested a harness")

    monkeypatch.setattr(targeted, "threading", SimpleNamespace(Thread=not_requested))
    monkeypatch.setattr(agent_runner, "run_targeted", not_requested)
    monkeypatch.setattr(watch, "threading", SimpleNamespace(Thread=not_requested))
    monkeypatch.setattr(first_line, "_extract_controls", not_requested)
    monkeypatch.setattr(first_line, "_draft_share", not_requested)
    monkeypatch.setattr(first_line, "_waits_for_platform", not_requested)
    monkeypatch.setattr(s, "llm_for", not_requested)

    assert targeted.triage_item(oid, "new-record")
    targeted.resume(oid)
    assert targeted.pending(oid) == ["new-record"]
    assert not targeted._RETRY

    event = {"kind": "record", "title": "New record"}
    inc = first_line._open_incident(oid, event)
    assert inc["status"] == "waiting" and inc["waiting"] == reason and inc["plan"] is None
    first_line._respond(oid, inc["id"])
    assert first_line.retry_due() == []

    s.watch[oid] = {"addresses": {"0xa"}, "targets": ["uniswap"], "baseline": {"uniswap": 1000}}
    monkeypatch.setattr(watch.detectors, "fires", lambda *args: True)
    monkeypatch.setattr(watch, "_operators_of", lambda target: [oid])
    asyncio.run(watch.flow_hook({"number": 1}, [
        {"src": "uniswap", "dst": "elsewhere", "from": "0xa", "to": "0xb", "usd": 6_000_000, "asset": "USDC"},
    ]))
    assert {a["kind"] for a in s.alerts} == {"org-address", "dependency-outflow"}
    incidents = first_line._incidents(oid).read()["items"]
    assert len(incidents) == 3
    assert all(x["status"] == "waiting" and x["waiting"] == reason and x["plan"] is None for x in incidents)
    share, = first_line._shares(oid).read()["items"]
    assert share["status"] == "waiting" and share["waiting"] == reason
    assert not s.responding
    assert requested == []


def test_acp_retries_matching_and_updates_the_graph_without_a_second_agent_task(A, tmp_path, monkeypatch):
    from agent_backend_switch.backend import BackendChoice
    from risk_triage.model import Item, Provenance
    from orrery import analysis, fast_path, feeds, freshness, org_graph, state, targeted
    from orrery.routes import profile

    monkeypatch.setattr(state, "STATE_DIR", tmp_path)
    s = state.State(BackendChoice("acp", "test-harness"))
    oid = "local-organization"
    s.orgs.ensure(oid)
    s.orgs.doc(oid, "org").write({"name": oid})
    for mod in (analysis, fast_path, freshness, profile, targeted):
        monkeypatch.setattr(mod, "S", s)
    monkeypatch.setattr(s.sys, "health", lambda: {"ok": True})

    def unexpected(*_):
        pytest.fail("an automatic follow-up asked the harness")

    monkeypatch.setattr(analysis, "_extract_controls", unexpected)
    monkeypatch.setattr(profile, "start_draft", unexpected)
    monkeypatch.setattr(s, "reanalyze", unexpected, raising=False)
    assert not profile.draft_after_first_analysis(oid)
    assert not profile._reanalyze_if_changed(oid, {}, {"summary": "New profile"})
    monkeypatch.setattr(targeted, "resume", unexpected)
    monkeypatch.setattr(targeted, "_PENDING", {})
    assert targeted.triage_item(oid, "record")
    assert freshness.poll([], feeds.Schedule([])) == {}
    published = []

    def publish(*args, controls):
        published.append(controls)
        return {"nodes": [], "edges": []}

    monkeypatch.setattr(s, "actor", lambda _oid: None)
    monkeypatch.setattr(org_graph, "publish", publish)
    analysis._publish_org_graph(oid)
    assert published == [[]]

    item = Item("record", "advisory", "Example advisory", "", Provenance("feed", "Example source", None, "", ""))
    s.intel.add(item)
    monkeypatch.setattr(fast_path, "_UNREAD", {})
    monkeypatch.setattr(fast_path, "inventory", lambda name: None)
    matched = []
    monkeypatch.setattr(fast_path, "on_items", lambda items, source, only: matched.append((items, source, only)))
    monkeypatch.setattr(freshness, "soon", lambda _format: None)
    fast_path._cannot_read(oid, OSError("temporary read failure"), [(item, "example-source")])
    assert fast_path.unread_of(oid)["next"]
    assert fast_path.retry_unread(now=float("inf")) == [oid]
    assert matched == [([item], "example-source", oid)]
    assert fast_path.unread_of(oid) is None
