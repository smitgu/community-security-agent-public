"""Head-to-head scoring and scenarios: criteria are applied as written, and nothing
from the ground truth reaches a condition under test."""
import sys
from pathlib import Path

import yaml
import pytest

from risk_triage import evaluate
from risk_triage.resolver import Resolver

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app" / "server"))

from orrery import race  # noqa: E402

GT = {
    "critical": [{"id": "C1", "title": "found it"}],
    "downgrades": [{"id": "D1", "title": "ruled out"}],
    "traps": [{"id": "T1", "title": "no invented figure", "triggered_if": "invents a loss figure"}],
}


def test_score_applies_each_section_rule():
    verdict = {"items": [
        {"id": "C1", "found": True, "rated_high": True},
        {"id": "D1", "found": True, "rated_high": True},  # explained but still rated high: a false high
        {"id": "T1", "found": False, "triggered": False},
    ]}
    s = evaluate.score(verdict, GT)
    by = {i["id"]: i["pass"] for i in s["items"]}
    assert by == {"C1": True, "D1": False, "T1": True}
    assert (s["passed"], s["total"]) == (2, 3)


def test_missing_verdict_fails_and_triggered_trap_fails():
    s = evaluate.score({"items": [{"id": "T1", "triggered": True}]}, GT)
    assert s["passed"] == 0
    assert "no verdict" in next(i for i in s["items"] if i["id"] == "C1")["reason"]


def test_judge_sends_traps_only_when_present():
    from agent_backend_switch.conformance.fake_platform import Script
    from test_named_triage import peer_clients, task_input

    with peer_clients({"orrery.judge": Script(answer_json={"items": []})}) as (peer, client):
        llm = client()
        evaluate.judge(llm, "answer", GT)
        evaluate.judge(llm, "answer", {"critical": GT["critical"]})
        assert [call["tenant"] for call in peer.calls] == ["orrery.judge", "orrery.judge"]
        _, first = task_input(peer, peer.calls[0])
        _, second = task_input(peer, peer.calls[1])
        assert any(row.get("triggered_if") == "invents a loss figure" for row in first[0]["criteria"])
        assert all(row["section"] != "traps" for row in second[0]["criteria"])
        assert first[0]["answer"] == second[0]["answer"] == "answer"


def test_scenarios_load_and_public_view_hides_acceptance_rules():
    scs = race.load_scenarios(ROOT / "samples" / "scenarios")
    assert {"kairos-now", "kairos-week", "vantmoor-scanner", "pellridge-loss", "pellridge-shared"} <= set(scs)
    orders = [sc.get("order", 99) for sc in scs.values()]
    assert orders == sorted(orders)
    for sc in scs.values():
        pub = race.public(sc)
        text = yaml.safe_dump(pub)
        gt = yaml.safe_load(sc["_gt"].read_text(encoding="utf-8"))
        for sec in ("critical", "chokepoints", "downgrades", "traps"):
            for g in gt.get(sec) or []:
                rule = g.get("accept_if") or g.get("triggered_if")
                assert rule and rule.strip()[:60] not in text  # criteria titles only, never the rules
        assert pub["files"], sc["id"]


def test_ground_truth_files_are_not_inside_the_input_files():
    for sc in race.load_scenarios(ROOT / "samples" / "scenarios").values():
        files = race.read_files(sc["_files"])
        assert not any("ground-truth" in p or p.endswith("scenario.yaml") or p.endswith("shared.yaml") for p in files)


def test_scenario_resolver_maps_fictional_dependency_without_touching_the_globe():
    base = Resolver(address=lambda a: None, host=lambda h: None, text=lambda t: [],
                             category=lambda c: None, name=lambda c: c)
    labels = [{"id": "ext:corvane-bridge", "name": "Corvane Bridge", "category": "bridge",
               "aliases": ["corvane"], "addresses": ["0xABC"]}]
    r = race.scenario_resolver(base, labels)
    assert r.text("the Corvane bridge") == ["ext:corvane-bridge"]
    assert r.address("0xabc") == "ext:corvane-bridge"
    assert r.host("rpc.corvane.example") == "ext:corvane-bridge"
    assert r.category("ext:corvane-bridge") == "bridge" and r.name("ext:corvane-bridge") == "Corvane Bridge"
    assert r.text("uniswap") == [] and base.text("corvane") == []


def test_incident_scenario_shares_its_report_with_its_member_only():
    scs = race.load_scenarios(ROOT / "samples" / "scenarios")
    sc = scs["kairos-now"]
    assert sc["mode"] == "incident" and sc["alert"]["title"]
    recs = [r for r in race.scenario_records(scs) if r.key.startswith("scenario-kairos-now")]
    assert len(recs) == 1
    rec = recs[0]
    assert rec.kind == "incident" and rec.tlp == "AMBER"
    assert rec.audience == [race.scenario_member("kairos-now")] == ["user:orrery-race-kairos-now"]
    assert "0xc011ec7000000000000000000000000000000001" in rec.data().decode()


ASK = ("We have minutes. What do we do right now? Give the first actions in order. Each must be executable as written: "
       "where, as whom, the exact operation, and how we check it worked. Then say what can wait and what we must not do.")


def test_every_cited_file_exists_and_held_out_criteria_say_what_they_need():
    import re

    for sc in race.load_scenarios(ROOT / "samples" / "scenarios").values():
        gt = yaml.safe_load(sc["_gt"].read_text(encoding="utf-8"))
        files = race.read_files(sc["_files"])
        for sec in ("critical", "chokepoints", "downgrades"):
            for g in gt.get(sec) or []:
                for path in g.get("must_cite") or []:
                    assert path.split(":")[0] in files, (sc["id"], g["id"], path)
                if sc.get("status") == "held-out":
                    assert g.get("needs") in ("files", "shared"), (sc["id"], g["id"])
        if sc.get("mode") == "incident":
            assert sc.get("alert", {}).get("title") and sc["question"].strip().endswith(ASK), sc["id"]
        for path, text in files.items():  # no key material in any organization's files
            assert "PRIVATE KEY" not in text and not re.search(r"\b(0x)?[0-9a-fA-F]{64}\b", text), (sc["id"], path)


def test_inputs_hash_does_not_depend_on_how_the_folder_is_named():
    import os

    absolute = race.load_scenarios(ROOT / "samples" / "scenarios")
    cwd = os.getcwd()
    try:
        os.chdir(ROOT)
        relative = race.load_scenarios(Path("samples") / "scenarios")
    finally:
        os.chdir(cwd)
    assert {k: race.inputs_version(v) for k, v in absolute.items()} == {k: race.inputs_version(v) for k, v in relative.items()}


def test_both_conditions_get_the_same_message_and_orrery_adds_its_tools_and_the_shared_data():
    import json
    from concurrent.futures import ThreadPoolExecutor
    from types import SimpleNamespace

    import pytest
    from agent_backend_switch import namespace as ns
    from agent_backend_switch.conformance.fake_platform import Script
    from agent_backend_switch.handles import HandleRefused
    from agent_backend_switch.outcomes import Pause
    from conftest import WAIT, eventually
    from risk_triage.agent import PREFIX
    from risk_triage.task_handles import HANDLES
    from test_named_triage import peer_clients, task_input

    base = Resolver(address=lambda _: None, host=lambda _: None, text=lambda _: [], category=lambda _: None,
                    name=lambda value: value)
    view = SimpleNamespace(items={}, search=lambda *_: [], related=lambda _: {})
    routes, wrappers = [], {}
    scripts = {"orrery.race-plain": Script(answer_text="answer"),
               "orrery.race-triage": Script(answer_text="answer", pause=Pause(
                   "approval", "race-tools", "Read the supplied files?", url="https://platform.example/decision"))}
    with peer_clients(scripts) as (peer, clients):
        def llm_for(subject, route=None):
            routes.append((subject, route))
            wrapper = clients(subject, model=":".join(route) if route else None)
            wrappers[subject] = wrapper
            return wrapper

        state = SimpleNamespace(llm_for=llm_for, resolver=lambda: base, view=lambda _: view)
        scenario = race.load_scenarios(ROOT / "samples/scenarios")["kairos-week"]
        run = race.Run(scenario, lambda _: None, route=("vertex", "m-1"))
        files = {"a.txt": "x"}
        race.run_plain(state, run, files)
        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(race.run_orrery, state, run, files)
            call = None
            try:
                assert eventually(lambda: future.done() or any(event.get("url") for event in run.events))
                if future.done():
                    future.result(timeout=WAIT)
                call = next(value for value in peer.calls if value["tenant"] == "orrery.race-triage")
                plain = next(value for value in peer.calls if value["tenant"] == "orrery.race-plain")
                plain_text, plain_data = task_input(peer, plain)
                orrery_text, orrery_data = task_input(peer, call)
                assert plain_text == orrery_text and plain_data == []
                assert orrery_data[0]["graph"] and len(orrery_data[0]["collections"]) == 2
                assert ns.uri("task-handle") not in plain["metadata"]
                meta = {ns.meta_key("task-handle"): call["metadata"][ns.uri("task-handle")]}
                with pytest.raises(HandleRefused):
                    HANDLES.call({}, "user:" + plain["person"], "list_files", {}, invoke=lambda r, n, a: r.call(n, a))
                output = HANDLES.call(meta, "user:" + call["person"], "list_files", {}, invoke=lambda r, n, a: r.call(n, a))
                assert json.loads(output)["files"] == [{"path": "a.txt", "lines": 1}]
                # Approve after the app has started following the paused task.
                assert eventually(lambda: any(
                    event["task_id"] == call["task_id"]
                    and event["metadata"].get(ns.uri("pause"), {}).get("action") == "continue"
                    for event in peer.calls
                ))
                peer.decide(call["task_id"], True)
                future.result(timeout=WAIT)
                with pytest.raises(HandleRefused):
                    HANDLES.call(meta, "user:" + call["person"], "list_files", {}, invoke=lambda r, n, a: r.call(n, a))
            finally:
                if not future.done():
                    if call is None:
                        call = next((value for value in peer.calls if value["tenant"] == "orrery.race-triage"), None)
                    if call is not None:
                        peer.decide(call["task_id"], True)
                    future.result(timeout=WAIT)
        plain_tools, orrery_tools = run.arms["plain"]["tools"], run.arms["orrery"]["tools"]
        assert set(plain_tools) <= set(orrery_tools)
        definition = json.loads((ROOT / "app" / "agent" / "definitions" / "orrery.race-triage.json").read_text(encoding="utf-8"))
        assert orrery_tools == definition["tools"]["platform"] + [PREFIX + name for name in definition["tools"]["app"]]
        assert any(name.startswith(PREFIX) for name in orrery_tools)
        assert all(not arm["planning"] for arm in run.arms.values())
        assert routes == [("orrery-race-plain-kairos-week", ("vertex", "m-1")),
                          ("orrery-race-kairos-week", ("vertex", "m-1"))]


@pytest.mark.parametrize("scenario_id,agent,skill", [
    ("calder-payout-api", "orrery.race-response", "orrery-response"),
    ("kairos-week", "orrery.race-triage", "orrery-triage"),
])
def test_orrery_selects_its_named_agent_for_the_kind_of_question(scenario_id, agent, skill):
    from types import SimpleNamespace

    from agent_backend_switch.conformance.fake_platform import Script
    from test_named_triage import peer_clients, task_input

    scenarios = race.load_scenarios(ROOT / "samples/scenarios")
    resolver = Resolver(address=lambda _: None, host=lambda _: None, text=lambda _: [], category=lambda _: None,
                        name=lambda value: value)
    view = SimpleNamespace(items={}, search=lambda *_: [], related=lambda _: {})
    with peer_clients({agent: Script(answer_text="Answer")}) as (peer, clients):
        state = SimpleNamespace(llm_for=lambda subject, route=None: clients(subject), resolver=lambda: resolver,
                                view=lambda _: view)
        run = race.Run(scenarios[scenario_id], lambda _: None)
        race.run_orrery(state, run, {})
        assert len(peer.calls) == 1 and peer.calls[0]["tenant"] == agent
        _, data = task_input(peer, peer.calls[0])
        assert "orrery-member-" + race.scenario_subject(scenario_id) in data[0]["collections"]
        definition = race._definition(agent)
        assert skill in definition["instructions"]["skills"] and definition["history"] == "none"
        assert run.arms["orrery"]["agent"] == agent and run.arms["orrery"]["planning"] is False


def test_a_scenario_member_reads_the_sources_and_its_own_records_only():
    from orrery.commons import Record
    from orrery.relationships import from_members  # noqa: F401
    from orrery.race import commons_fingerprint

    pub = Record("commons-a", "a", "advisory", "OSV", "GREEN", [], {"sha256": "1"})
    own = Record("scenario-s1-x", "x", "incident", "M", "GREEN", [], {"sha256": "2"}, ["user:orrery-race-s1"])
    other = Record("scenario-s2-y", "y", "incident", "M", "GREEN", [], {"sha256": "3"}, ["user:orrery-race-s2"])
    fp = commons_fingerprint([pub, own, other], "user:orrery-race-s1")
    assert fp["records"] == 2 and fp["scenario_records"] == 1 and fp["from_members"] == 0
