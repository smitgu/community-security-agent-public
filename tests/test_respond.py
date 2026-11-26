"""The first line: a plan uses only the organization's own controls, execution produces exactly
what would run, and controls export as CACAO with who and where for every step."""
import json
import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app" / "server"))

from orrery import respond  # noqa: E402

CONTROLS = [
    {"id": "revoke-kms", "name": "Revoke kms:Sign from the treasury signer role", "kind": "revoke", "components": ["vault"],
     "steps": [{"where": "AWS IAM console", "as": "SRE on-call",
                "do": "remove kms:Sign from role treasury-ops-signer", "check": "kms:Sign denied for the role"}],
     "approval": "SRE on-call", "reversible": True, "undo": "re-attach the policy", "missing": ["AWS account id"]},
    {"id": "disable-keeper", "name": "Remove the vault keeper", "kind": "pause", "components": ["vault"],
     "steps": [{"where": "Safe{Wallet}", "as": "2 of 3 Safe signers", "do": "SettlementVault.setKeeper(address(0))",
                "check": "keeper() returns 0x0"}],
     "approval": "2 of 3 Safe signers", "reversible": True},
]


class ScriptedMember:
    """A member's agent that answers every task with ``final``."""

    model = "scripted"

    def __init__(self, final):
        self.final = final
        self.context = SimpleNamespace(ws=SimpleNamespace(files={}))
        self.tasks = []

    def run(self, agent, task, **_):
        definition = json.loads((ROOT / "app" / "agent" / "definitions" / (agent + ".json")).read_text(encoding="utf-8"))
        self.tasks.append({"agent": agent, "tools": definition["tools"]["app"], "task": task})
        return {"final": self.final}


def test_plan_keeps_every_action_and_links_only_known_controls():
    # controls are information, not a limit: a step no control covers stays in the plan with its own steps
    member = ScriptedMember({
        "severity": "act-now", "headline": "Hot wallet misuse", "situation": "keeper signed an unexpected transfer",
        "actions": [{"control": "disable-keeper", "order": 3, "why_now": "stop further sweeps", "basis": ["disable-keeper"]},
                    {"control": "not-a-control", "order": 2, "what": "Export the signing logs", "where": "AWS console",
                     "as": "SRE", "do": "export CloudTrail for the role", "check": "file saved", "by": "02:50",
                     "basis": ["event"]},
                    {"control": "revoke-kms", "order": 1, "why_now": "stop signing", "basis": ["revoke-kms"]}]})
    p = respond.plan(member, CONTROLS, "Kairos", {"title": "Unexpected transfer", "drill": True})
    assert member.context.controls == CONTROLS and "controls" in member.tasks[0]["tools"]  # the controls are a tool
    assert [a["control"] for a in p["actions"]] == ["revoke-kms", None, "disable-keeper"]
    assert p["actions"][1]["do"] == "export CloudTrail for the role" and p["actions"][1]["by"] == "02:50"
    assert p["severity"] == "act-now"


def test_execution_produces_what_would_run():
    files = {"config/addresses.json": '{"eth": {"treasurySafe": {"address": "0x4b4149524f530000000000000000000000000001", '
             '"label": "Treasury Safe (2-of-3)"}, "settlementVault": {"address": "0x4b4149524f530000000000000000000000000003", '
             '"label": "SettlementVault"}, "receiving": {"address": "0x4b4149524f530000000000000000000000000004", "label": "Base"}}}'}
    run = respond.execute(CONTROLS[1], files)
    tx = run["artifact"]["safe_transaction"]
    assert tx["method"] == "setKeeper" and tx["args"] == "address(0)"
    # addresses come from the address book by name, never from the first address found
    assert tx["to"].endswith("0003") and tx["safe"].endswith("0001") and tx["contract"] == "SettlementVault"
    assert respond.execute(CONTROLS[1], {})["artifact"]["safe_transaction"]["to"] is None
    assert tx["signatures_required"] == "2 of 3 Safe signers"
    assert run["status"] == "prepared, not executed" and "nothing runs" in run["note"] and "not connected" in run["note"]
    run = respond.execute(CONTROLS[0], files)
    assert run["artifact"]["steps"][0]["as"] == "SRE on-call" and run["artifact"]["missing"] == ["AWS account id"]


def test_cacao_names_who_and_where_for_every_step():
    pb = respond.cacao("Kairos", "Hot wallet misuse", CONTROLS, ["revoke-kms", "disable-keeper"])
    assert pb["spec_version"] == "cacao-2.0"
    actions = [s for s in pb["workflow"].values() if s["type"] == "action"]
    assert [a["commands"][0]["command"] for a in actions] == ["remove kms:Sign from role treasury-ops-signer",
                                                               "SettlementVault.setKeeper(address(0))"]
    assert {pb["agent_definitions"][a["agent"]]["name"] for a in actions} == {"SRE on-call", "2 of 3 Safe signers"}
    assert all(pb["target_definitions"][a["targets"][0]]["name"] for a in actions)
    start = pb["workflow"][pb["workflow_start"]]
    assert pb["workflow"][start["on_completion"]] is actions[0] or start["on_completion"] in pb["workflow"]


def test_score_reads_trap_verdicts_returned_in_their_own_list():
    from risk_triage import evaluate

    gt = {"critical": [{"id": "C1", "accept_if": "x"}], "traps": [{"id": "T1", "triggered_if": "y"}]}
    v = {"items": [{"id": "C1", "found": True}], "traps": [{"id": "T1", "triggered": False}]}
    sc = evaluate.score(v, gt)
    assert sc["passed"] == 2 and sc["total"] == 2
    v["traps"][0]["triggered"] = True
    assert evaluate.score(v, gt)["passed"] == 1


def test_control_fields_given_as_one_string_become_lists():
    from orrery.respond import normalize_control

    c = normalize_control({"id": "x", "name": "X", "missing": "AWS account id", "evidence": ["a:1"], "steps": {"do": "y"}})
    assert c["missing"] == ["AWS account id"] and c["evidence"] == ["a:1"] and c["steps"] == [{"do": "y"}]
    assert normalize_control({"id": "y", "name": "Y"})["missing"] == []


def test_scores_are_grouped_by_what_each_criterion_needs():
    from risk_triage import evaluate

    gt = {"critical": [{"id": "A"}, {"id": "B", "needs": "shared"}], "traps": [{"id": "T1"}]}
    v = {"items": [{"id": "A", "found": True}, {"id": "B", "found": False}, {"id": "T1", "triggered": False}]}
    by = evaluate.score(v, gt)["byNeeds"]
    assert by == {"files": {"passed": 1, "total": 1}, "shared": {"passed": 0, "total": 1}, "trap": {"passed": 1, "total": 1}}


def test_every_cited_source_of_a_plan_is_checked_and_kept():
    from orrery.respond import check_basis

    files = {"docs/runbook.md": "a\nb\nc\n", "contracts/V.sol": "x\ny"}
    known = {"GHSA-aaaa-bbbb-cccc": "record", "A3": "finding", "CP:across": "chokepoint", "0xabc": "tx", "block 7": "block"}
    final = {"situation_basis": ["docs/runbook.md:2", {"ref": "finding:A3", "fact": "the swap has no staleness check"}],
             "actions": [{"basis": [{"ref": "contracts/V.sol:1-2"}, {"ref": "docs/runbook.md:40"}, {"ref": "0xabc"},
                                    {"ref": "docs/missing.md:3"}, {"ref": "made up"}]}],
             "not_now": [{"what": "x", "basis": [{"ref": "CP:across"}, {"ref": "block 7"}]}]}
    out = check_basis(final, files, known)
    sb = out["situation_basis"]
    assert sb[0] == {"ref": "docs/runbook.md:2", "kind": "file", "ok": True, "quoted": False}
    assert sb[1]["ref"] == "A3" and sb[1]["kind"] == "finding" and sb[1]["fact"]
    ab = out["actions"][0]["basis"]
    assert [b["ok"] for b in ab] == [True, False, True, False, False]
    assert ab[1]["note"] == "not within the file" and ab[3]["note"] == "not in your files" and ab[4]["kind"] == "unknown"
    assert [b["kind"] for b in out["not_now"][0]["basis"]] == ["chokepoint", "block"]


def test_a_quoted_source_is_checked_against_the_cited_lines():
    from orrery.respond import check_basis

    files = {"docs/runbook.md": "intro\nOnly two of three signers can pause the vault.\nmore\n\n\n\n\nThe keeper can be set to zero.\n"}
    final = {"actions": [{"basis": [
        {"ref": "docs/runbook.md:2", "quote": "two of three signers can pause"},
        {"ref": "docs/runbook.md:2", "quote": "keeper can be set to zero"},
        {"ref": "docs/runbook.md:2", "quote": "anyone can pause the vault at will"},
        {"ref": "docs/runbook.md:2"}]}]}
    b = check_basis(final, files, {})["actions"][0]["basis"]
    assert b[0]["quoted"] is True and b[0]["ok"] and b[0]["ref"] == "docs/runbook.md:2"
    assert b[1]["quoted"] is True and b[1]["ref"] == "docs/runbook.md:8" and "line 8" in b[1]["note"]
    assert b[2]["ok"] is False and b[2]["quoted"] is False
    assert b[3]["ok"] is True and b[3]["quoted"] is False


def test_a_quote_that_leaves_words_out_is_found_piece_by_piece():
    from orrery.respond import check_basis

    files = {"docs/runbook.md": "x\n- `kms:Sign` is granted only to the signer role.\n- Outflows are capped.\n- As keeper it can call sweep.\n"}
    final = {"actions": [{"basis": [{"ref": "docs/runbook.md:2-4",
                                     "quote": "`kms:Sign` is granted only to the signer role. ... As keeper it can call sweep."},
                                    {"ref": "incident 3dfc15d8ca"}]}]}
    b = check_basis(final, files, {"3dfc15d8ca": "incident"})["actions"][0]["basis"]
    assert b[0]["ok"] and b[0]["quoted"] is True
    assert b[1]["ok"] and b[1]["kind"] == "incident" and b[1]["ref"] == "3dfc15d8ca"


def test_each_part_of_a_capability_carries_checked_sources():
    from orrery.respond import check_control, normalize_control

    files = {"docs/runbook.md": "x\nSafe signers call setKeeper(address(0)).\nTarget: 2 signatures within 1 hour.\n",
             "contracts/V.sol": "function setKeeper(address k) external onlyOwner {\n"}
    c = normalize_control({
        "id": "vault-revoke-keeper", "name": "Revoke keeper",
        "steps": [{"do": "setKeeper(address(0))", "basis": [{"ref": "contracts/V.sol:1", "quote": "setKeeper(address k) external onlyOwner"}]}],
        "basis": {"who": [{"ref": "docs/runbook.md:2", "quote": "Safe signers call setKeeper"}],
                  "time_to_effect": [{"ref": "docs/runbook.md:3", "quote": "2 signatures within 1 hour"}],
                  "undo": [{"ref": "docs/runbook.md:2", "quote": "the keeper can be restored at once"}],
                  "colour": [{"ref": "docs/runbook.md:2"}]}})
    out = check_control(c, files)
    assert out["steps"][0]["basis"][0]["quoted"] is True
    assert out["basis"]["who"][0]["quoted"] and out["basis"]["time_to_effect"][0]["quoted"]
    assert out["basis"]["undo"][0]["ok"] is False  # words that are not in the file are shown as such
    assert "colour" not in out["basis"]
    assert out["evidence"] == ["docs/runbook.md:2", "docs/runbook.md:3", "contracts/V.sol:1"]


def test_a_capability_read_before_part_by_part_sources_keeps_its_evidence_checked():
    from orrery.respond import check_control, normalize_control

    out = check_control(normalize_control({"id": "c", "name": "C", "evidence": ["docs/a.md:1", "docs/a.md:9"]}), {"docs/a.md": "one\n"})
    assert out["evidence"] == ["docs/a.md:1"] and [b["ok"] for b in out["evidence_checked"]] == [True, False]


def test_a_plan_that_says_act_now_without_steps_goes_back_to_the_agent():
    from orrery.respond import review_plan

    assert "no actions" in review_plan({"severity": "act-now", "actions": []})[0]
    assert "cite no sources" in review_plan({"severity": "watch", "actions": [{"what": "Pause bridging"}]})[0]
    assert review_plan({"severity": "act-now", "actions": [{"what": "x", "basis": [{"ref": "docs/a.md:1"}]}]}) == []
    assert review_plan({"severity": "no-action", "actions": []}) == []


def test_a_plan_whose_steps_are_numbered_in_words_or_name_a_control_oddly_is_still_made():
    # the agent numbered one step "2" and gave a list where a control id belongs: the plan keeps both, in order
    member = ScriptedMember({
        "severity": "watch", "headline": "Uniswap outflow", "situation": "s",
        "actions": [{"control": ["disable-keeper"], "order": "2", "what": "Hold conversions", "basis": ["event"]},
                    {"control": "revoke-kms", "order": 1, "basis": ["revoke-kms"]},
                    {"control": None, "what": "Watch the pool", "basis": ["event"]}]})
    p = respond.plan(member, CONTROLS, "Kairos", {"title": "Abnormal outflow from Uniswap: $5.9M in one block"})
    assert [a.get("what") or a["control"] for a in p["actions"]] == ["revoke-kms", "Hold conversions", "Watch the pool"]
    assert p["actions"][1]["control"] is None


# ------------------------------------------------------------------ the sign-off a step's files state
def test_a_stated_sign_off_says_how_many_people_it_needs():
    assert respond.people_needed("2 of 3 Safe signers (CFO, CTO, Head of Treasury Ops)") == (2, "2 of 3")
    assert respond.people_needed("two-of-three hardware signers")[0] == 2
    assert respond.people_needed("needs two signatures from the treasury committee")[0] == 2
    assert respond.people_needed("Four-eyes review by SRE")[0] == 2
    assert respond.people_needed("the Compliance Officer and the General Counsel decide")[0] == 2
    assert respond.people_needed("CFO, CTO and Head of Treasury Ops")[0] == 3
    assert respond.people_needed("both signers of the treasury Safe")[0] == 2
    for one in ("SRE on-call", "1 of 1 signer", "the security lead approves", "SRE pauses both chains", ""):
        assert respond.people_needed(one) is None, one


def test_the_approval_shows_the_stated_sign_off_and_what_one_click_cannot_give():
    src = [{"ref": "docs/runbook.md:16", "kind": "file", "ok": True, "quoted": True}]
    multi = {**CONTROLS[1], "who": "Treasury Ops", "basis": {"who": src, "approval": src}}
    s = respond.signoff(multi)
    assert s["approval"] == "2 of 3 Safe signers" and s["approval_sources"] == src and s["who"] == "Treasury Ops"
    assert s["alone"] is False and s["people"] == 2 and s["people_words"] == "2 of 3" and s["limits"] == []
    assert s["runs_as"] == {"people": 2, "words": "2 of 3"}  # its step is run as 2 of 3 Safe signers too
    one = respond.signoff({**CONTROLS[0], "who": "SRE on-call", "basis": {"who": src, "approval": src}})
    assert one["alone"] is True and one["people"] == 1 and one["limits"] == [] and one["runs_as"] is None
    as_many = respond.signoff({**CONTROLS[0], "steps": [{"as": "two of three signers", "do": "x"}],
                               "basis": {"who": src, "approval": src}})
    assert as_many["people"] == 1 and as_many["alone"] is False  # one approver, but run as several
    none = respond.signoff({"id": "x", "name": "x", "approval": "unknown", "who": ""})
    assert none["approval"] is None and none["who"] is None and none["alone"] is True
    assert any("No file states the sign-off" in x for x in none["limits"]) and any("who may run it" in x for x in none["limits"])
    unsourced = respond.signoff({**CONTROLS[0], "who": "SRE", "basis": {"approval": [{**src[0], "ok": False}]}})
    assert any("cites no line found" in x for x in unsourced["limits"])


def test_an_execution_keeps_the_sign_off_its_approver_confirmed_and_refuses_another():
    import pytest

    bob = {"sub": "sub-bob", "name": "Bob"}
    c = {**CONTROLS[1], "who": "Treasury Ops"}
    with pytest.raises(ValueError, match="confirm the sign-off"):
        respond.confirmed(c, None, bob)
    with pytest.raises(ValueError, match="changed since you saw it"):
        respond.confirmed(c, {"digest": respond.signoff({**c, "approval": "1 of 3"})["digest"]}, bob)
    k = respond.confirmed(c, {"digest": respond.signoff(c)["digest"]}, bob)
    assert k["confirmed_by"] == bob and k["approval"] == "2 of 3 Safe signers" and k["alone"] is False and k["confirmed_at"]


def test_the_approval_says_whether_the_confirming_persons_groups_are_named_and_never_guesses():
    from orrery.identity import organization_groups

    c = {**CONTROLS[1], "who": "Head of Treasury Ops"}
    assert respond.runner_check(c, ["/kairos-pay/treasury-ops"])["met"] is True
    no = respond.runner_check(c, ["/kairos-pay/admins"])
    assert no["met"] is False and "/kairos-pay/admins" in no["note"] and "cannot tell" in no["note"]
    assert "in no group" in respond.runner_check(c, [])["note"]
    unknown = respond.runner_check(c, None)
    assert unknown["met"] is False and "does not know your groups" in unknown["note"]
    # The organization profile supplies the signed-in person's groups when available.
    assert organization_groups({"organization": "kairos-pay", "groups": ["/treasury-ops", "/admins"]}) == [
        "/admins", "/treasury-ops"]
    assert organization_groups({"organization": "kairos-pay", "groups": []}) == []  # in no group: none
    assert organization_groups({}) is None
    kept = respond.confirmed(c, {"digest": respond.signoff(c)["digest"]}, {"sub": "s", "name": "n"}, ["/treasury-ops"])
    assert kept["you"]["met"] is True and kept["you"]["named"] == ["/treasury-ops"]


def test_orgs_step_0003_says_a_step_was_prepared_not_executed(tmp_path):
    """A step approved before was recorded as executed in a sandbox: it was prepared, and nothing ran. The history,
    appended to only, stays as it was."""
    import json

    from orrery import data_steps, steps

    store = next(s for s in steps.STORES if s.name == "orgs")
    step = next(s for s in data_steps.load_steps(store.steps) if s.label == "0003_steps_prepared_not_executed")
    org = tmp_path / "orgs" / "kairos-pay"
    org.mkdir(parents=True)
    (tmp_path / "orgs" / "quiet-org").mkdir()  # no incidents yet
    run = {"control": "pause-settlement", "at": "2026-10-20T00:00:00Z", "artifact": {"steps": []}, "note": "n"}
    (org / "incidents.json").write_text(json.dumps({"items": [
        {"id": "i1", "executions": [{**run, "status": "executed (sandbox)"}]}, {"id": "i2", "executions": []}]}),
        encoding="utf-8")
    history = '{"subject": "incident", "event": "executed", "id": "i1"}\n'
    (org / "history.jsonl").write_text(history, encoding="utf-8")
    step.run(tmp_path)
    got = json.loads((org / "incidents.json").read_text(encoding="utf-8"))
    assert got == {"items": [{"id": "i1", "executions": [{**run, "status": "prepared, not executed"}]},
                             {"id": "i2", "executions": []}]}
    assert (org / "history.jsonl").read_text(encoding="utf-8") == history
    assert not (tmp_path / "orgs" / "quiet-org" / "incidents.json").exists()
