"""The demos by role: each role Orrery serves (payment provider, bank, system developer, protocol designer,
verifier, auditor, supervisor, researcher, standards body) is a sample organization of its own, with that role's
profile, the screen it looks at first and its first step; the payment provider (Kairos Pay) is the main demo. Each
profile claim cites a line its sample's own files have, the samples stay fictional (no secret, no TLP:RED material that
could be shared outside the demo), and the relationships a role rests on are the registry's records, added once."""
from __future__ import annotations

import re
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
SAMPLES = ROOT / "samples" / "organizations"
sys.path.insert(0, str(ROOT / "app" / "server"))

from orrery import profile, samples  # noqa: E402

SERVED = {"Payment provider", "Bank", "System developer", "Protocol designer", "Verifier", "Auditor", "Supervisor",
          "Researcher", "Standards body"}


def _entries() -> list[dict]:
    return yaml.safe_load((SAMPLES / "samples.yaml").read_text(encoding="utf-8"))


def test_each_role_orrery_serves_is_a_sample_organization_and_kairos_pay_is_the_main_demo():
    entries = _entries()
    assert [s["id"] for s in samples.listed()] == [s["id"] for s in entries]  # every sample has its folder
    assert {s["role"]["label"] for s in entries} == SERVED
    assert [s["id"] for s in entries if s.get("main")] == ["kairos-pay"]
    for s in entries:
        role = s["role"]
        assert role["screen"] in samples.SCREENS and role["looks_at"] and role["first_step"], s["id"]
        assert role.get("section", samples.SCREENS[role["screen"]][0]) in samples.SCREENS[role["screen"]], s["id"]
        assert re.fullmatch(r"[a-z0-9][a-z0-9-]{1,62}", s["id"])
    assert samples.role_of("ashgrove-settlement")["role"]["screen"] == "share"
    assert samples.role_of("kairos-pay")["main"] is True and samples.role_of("not-a-sample") == {}
    first = {a: (samples.role_of(a)["role"]["screen"], samples.role_of(a)["role"]["section"])
             for a in ("larkspur-assurance", "corriden-authority", "wrenfield-lab", "selvane-council")}
    assert first == {"larkspur-assurance": ("use", "audit"), "corriden-authority": ("use", "supervision"),
                     "wrenfield-lab": ("share", "drafts"), "selvane-council": ("admin", "aggregates")}
    # the deployment operator's own organization: its operator acts for it, not the demo person
    assert {s["id"]: samples.account(s) for s in entries}["selvane-council"] == "operator@orrery.test"
    assert {samples.account(s) for s in entries if s["id"] != "selvane-council"} == {"demo@orrery.test"}
    assert "relationships" not in samples.public(entries[-1]) and samples.public(entries[-1])["account"]


def test_the_relationships_a_role_rests_on_are_registry_records_that_check():
    from orrery import relationships

    recs = {r["id"]: relationships.check(r) for r in samples.relationships(now=1_800_000_000)}
    aliases = {s["id"] for s in _entries()}
    assert all(lk[p] in aliases for r in recs.values() for lk in r["links"] for p in ("from", "to"))
    audit, sup, embargo = (recs["larkspur-thornbury-engagement"], recs["corriden-supervision"],
                           recs["wrenfield-wl-2026-007-embargo"])
    # an audit engagement grants the institution's evidence, for its term only
    assert audit["grants"] == ["evidence"] and audit["valid_until"] and audit["links"][0]["from"] == "thornbury-bank"
    # a supervisor reads de-identified figures across the institutions on its links, and acknowledges their reports
    assert sup["grants"] == ["aggregates"] and sup["acknowledge"] and len(sup["links"]) == 3
    # an embargo: the affected parties first, at AMBER+STRICT, released as GREEN at its date
    assert embargo["tlp"] == ["AMBER+STRICT"] and embargo["release_at"] > embargo["valid_from"]
    assert "grants" not in embargo and embargo["about"] == ["custody"]
    assert all(lk["granted_by"] == samples.SEEDED_BY for r in recs.values() for lk in r["links"])


def test_each_profile_has_its_roles_and_cites_lines_its_own_files_have():
    for s in _entries():
        p, folder = s["profile"], SAMPLES / s["id"]
        assert profile.normalize(p)["roles"] == p["roles"] and p["roles"], s["id"]  # only roles Orrery knows
        cited = [e for k in ("protects", "operates", "maintains", "can_verify") for x in p.get(k) or []
                 for e in x["evidence"]]
        assert cited, s["id"]
        for ref in cited:
            path, _, line = ref.rpartition(":")
            lines = (folder / path).read_text(encoding="utf-8").splitlines()
            assert 1 <= int(line) <= len(lines) and lines[int(line) - 1].strip(), (s["id"], ref)


def test_the_samples_stay_fictional_and_hold_nothing_to_withhold():
    for s in _entries():
        for f in (SAMPLES / s["id"]).rglob("*"):
            if not f.is_file():
                continue
            text = f.read_text(encoding="utf-8")
            assert "TLP:RED" not in text, f  # the demo's TLP:RED material is the scenarios', never a sample's
            assert not re.search(r"(?i)(secret|password|private_key|api_key)\s*[=:]\s*(?!REPLACE_ME)\S{8,}", text), f
        readme = (SAMPLES / s["id"] / "README.md").read_text(encoding="utf-8")
        assert "Fictional sample" in readme or "fictional" in readme.lower(), s["id"]


def test_the_samples_carry_no_commerce_wording():
    words = re.compile(r"\b(market|price|pricing|bount\w*|reward\w*|revenue|monetiz\w*)\b", re.I)
    for s in _entries():
        if s["id"] in ("kairos-pay", "ashgrove-settlement"):
            continue  # the first two samples stay as they are
        for f in [SAMPLES / s["id"] / p for p in ("README.md",)] + list((SAMPLES / s["id"]).rglob("*.md")):
            assert not words.search(f.read_text(encoding="utf-8")), f
        assert not words.search(yaml.safe_dump(s)), s["id"]
