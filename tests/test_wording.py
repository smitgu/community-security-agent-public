"""What the screens and the community's seed say is written in the security and assurance register: verification is a
role, not a kind of organization; the standards area is named for all its rows, not for VEX; the verification fund
pays by kind of contribution under a provisional rule, never a share of a need; and the standards view says what is
enforced."""
from __future__ import annotations

import re
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
UI = ROOT / "app" / "web" / "src" / "ui"
sys.path.insert(0, str(ROOT / "app" / "core"))
sys.path.insert(0, str(ROOT / "app" / "server"))

STALE = re.compile(r"I verify protocols|publishing VEX properly|VEX · STIX · CSAF|access control are not enforced|"
                   r"market[- ](?:data|demand|design)|default market|a bounty|demand signals?\b|you earned|"
                   r"individual sponsorship|rewarded from|credited from the pool|Listed by reward")


def test_the_screens_carry_no_stale_or_commerce_wording():
    found = {f.name: m.group(0) for f in sorted(UI.rglob("*.tsx")) for m in [STALE.search(f.read_text(encoding="utf-8"))] if m}
    assert not found, found


# the verification fund pays by kind of contribution (fund_rule, provisional): no screen and no skill gives a need a
# share of it, a top-up or an amount of money (the screens show a percentage of the quarter's fund, never an amount;
# docs/HOW-IT-DECIDES.md step 8)
SHARE_OF_A_NEED = re.compile(r"verification priority|shared verification support|allocation|credited|sponsor|USDC|"
                             r"not funded|is funded|funded from|earns nothing|incentive|"
                             r"fmtUsd\([^)]*(?:fund|contribution|ledger)", re.I)


def test_no_screen_and_no_skill_gives_a_need_a_share_or_a_top_up():
    files = [*sorted(UI.rglob("*.tsx")), *sorted((ROOT / "app" / "agent" / "skills").glob("*/SKILL.md"))]
    found = {f.relative_to(ROOT).as_posix(): m.group(0) for f in files
             for m in [SHARE_OF_A_NEED.search(f.read_text(encoding="utf-8"))] if m}
    assert not found, found


def test_the_community_seed_holds_a_simulated_fund_and_no_rule():
    raw = (ROOT / "app" / "data" / "community.yaml").read_text(encoding="utf-8")
    seed = yaml.safe_load(raw)
    assert seed["fund"]["name"] == "Community verification fund"
    assert set(seed["fund"]) == {"name", "funded_by", "total_usdc_per_quarter", "since", "closed"}
    head = raw.split("fund:")[0]
    assert "PROVISIONAL" in head and "fund_rule.py" in head
    for word in ("market", "bount", "reward", "demand signal"):
        assert word not in head.lower(), word


def test_the_provisional_rule_is_the_one_place_that_says_not_a_bounty():
    from orrery import fund_rule

    assert "Not a bounty" in fund_rule.RULE_TEXT


def test_the_skills_carry_no_commerce_wording():
    words = re.compile(r"\breward|\bmarket\b|aggregate demand|\bbount", re.I)
    found = {f.parent.name: m.group(0) for f in sorted((ROOT / "app" / "agent" / "skills").glob("*/SKILL.md"))
             for m in [words.search(f.read_text(encoding="utf-8"))] if m}
    assert not found, found


# a member's result the trusted verifier list does not count is said to be not on the list (for its target): never
# that the member did not verify
NOT_VERIFIED = re.compile(r"your answer: unverified|published as unverified|unverified results? only|unverified, not "
                          r"credited|its results are unverified|information, not (?:as )?verification|"
                          r"marked unverified")


def test_the_screens_say_a_result_is_not_on_the_list_never_that_a_member_did_not_verify():
    found = {f.name: m.group(0) for f in sorted(UI.rglob("*.tsx")) for m in [NOT_VERIFIED.search(f.read_text(encoding="utf-8"))]
             if m}
    assert not found, found


def test_the_verification_skills_say_not_on_the_list_for_a_result_the_list_does_not_count():
    found = {name: m.group(0) for name in ("orrery-verification", "orrery-triage")
             for m in [NOT_VERIFIED.search((ROOT / "app" / "agent" / "skills" / name / "SKILL.md").read_text(encoding="utf-8"))] if m}
    assert not found, found


def test_the_agents_read_a_result_not_on_the_list_as_its_providers_own_result():
    """What the agents' shared records say of a result the list does not count: its provider's own result, not counted
    as verification (never that the member did not verify)."""
    tools = (ROOT / "app" / "core" / "risk_triage" / "tools.py").read_text(encoding="utf-8")
    assert "its provider's own result, not counted as verification" in tools
    assert not NOT_VERIFIED.search(tools), NOT_VERIFIED.search(tools)


def test_the_screens_say_a_step_of_a_plan_is_approved_and_prepared_not_executed():
    """Orrery executes nothing (it is not connected to the organization's systems): approving a step of a response plan
    prepares what would run, and its controls say so."""
    incidents, signoff = ((UI / f).read_text(encoding="utf-8") for f in ("Incidents.tsx", "SignOff.tsx"))
    assert "Approve &amp; prepare…" in incidents and "Missing for one-click preparation" in incidents
    assert "} Prepare\n" in signoff and "Recorded with the approval" in signoff


def test_every_outcome_code_has_wording():
    import importlib.util

    assert importlib.util.find_spec("risk_triage.wording") is not None, "Tasks need code-based outcome wording"
    from agent_backend_switch.outcomes import NotCompleted, OUTCOME_CODES
    from risk_triage import wording

    assert set(wording.SENTENCES) == OUTCOME_CODES
    for code in sorted(OUTCOME_CODES):
        sentence = wording.sentence(NotCompleted(code, detail="Translated details are not outcome codes."))
        assert isinstance(sentence, str) and sentence.strip()
        assert sentence == wording.SENTENCES[code]
        assert "Translated details" not in sentence
