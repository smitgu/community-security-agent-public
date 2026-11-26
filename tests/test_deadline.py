"""Each finding's act-by, derived from cited signals and the team's own targets, never by the model: CISA KEV means
now, EPSS thresholds set hours to days, a public exploit, related incidents, an incident happening now, the profile's
remediation targets, and "no deadline signal" when there is none; the findings ordered by it on the screen."""
from __future__ import annotations

import math
import sys
from pathlib import Path

import pytest

from risk_triage import deadline
from test_trial_files import ALPHA, local  # noqa: F401

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app" / "server"))

# ------------------------------------------------------------------ act by
NOW = 1_800_000_000.0
SEEN = NOW - 3600


def test_kev_means_now_whatever_else_is_known():
    d = deadline.derive(applicability="assumed", seen_at=SEEN, now=NOW, severity="medium",
                        kev={"cve": "CVE-2026-1", "added": "2026-10-07", "due": "2026-10-28", "source": "CISA KEV"},
                        epss={"cve": "CVE-2026-1", "epss": 0.02})
    assert d["when"] == "now" and d["label"] == "Now" and d["rank"] == 0
    assert d["basis"][0]["signal"] == "kev" and "exploited in the wild" in d["basis"][0]["text"]
    assert {b["signal"] for b in d["basis"]} == {"kev", "epss"}  # every signal stays listed


@pytest.mark.parametrize("p,hours", [(0.97, 24), (0.5, 24), (0.2, 72), (0.1, 72), (0.05, 720), (0.01, 720), (0.009, None)])
def test_epss_thresholds_set_the_act_by_from_when_the_finding_was_first_seen(p, hours):
    d = deadline.derive(applicability="confirmed", seen_at=SEEN, now=NOW, epss={"cve": "CVE-1", "epss": p, "date": "2026-10-08"})
    if hours is None:
        assert d["when"] is None and d["label"] == "No deadline signal" and "below 1 %" in d["basis"][0]["text"]
    else:
        assert d["at"] == SEEN + hours * 3600 and d["label"].startswith("Act by ") and d["set_by"] == "epss"
        assert "FIRST" in d["basis"][0]["text"]


def test_the_organizations_own_remediation_target_and_the_earliest_signal_win():
    targets = deadline.remediation_targets({"Critical": 72, "high": "168", "bogus": 1, "low": -3, "medium": float("nan")})
    assert targets == {"critical": 72.0, "high": 168.0}
    d = deadline.derive(applicability="assumed", seen_at=SEEN, now=NOW, severity="critical", targets=targets)
    assert d["at"] == SEEN + 72 * 3600 and d["set_by"] == "profile" and "(profile)" in d["basis"][0]["text"]
    d = deadline.derive(applicability="assumed", seen_at=SEEN, now=NOW, severity="critical", targets=targets,
                        epss={"cve": "CVE-1", "epss": 0.6})
    assert d["at"] == SEEN + 24 * 3600 and d["set_by"] == "epss"  # the earlier of the two
    assert deadline.derive(applicability="assumed", seen_at=SEEN, now=NOW, severity="low", targets=targets)["when"] is None


def test_a_public_exploit_related_incidents_and_an_incident_happening_now():
    d = deadline.derive(applicability="assumed", seen_at=SEEN, now=NOW, exploit=["https://example.test/poc"])
    assert d["at"] == SEEN + deadline.EXPLOIT_HOURS * 3600 and d["basis"][0]["source"] == "https://example.test/poc"
    d = deadline.derive(applicability="assumed", seen_at=SEEN, now=NOW,
                        related={"count": 120, "years": 3, "title": "Private key compromised", "publisher": "DeFiLlama"})
    assert d["set_by"] == "incidents" and math.isclose(d["at"], SEEN + 3 * 365 / 120 * 86400)
    rare = deadline.derive(applicability="assumed", seen_at=SEEN, now=NOW, related={"count": 3, "years": 3, "title": "x"})
    assert rare["when"] is None  # less often than monthly: no deadline from it
    assert deadline.derive(applicability="assumed", seen_at=SEEN, now=NOW,
                           recent_incident={"title": "Across — exploit", "date": "2026-10-08"})["when"] == "now"
    assert deadline.derive(applicability="assumed", seen_at=SEEN, now=NOW, incident={"id": "i1", "title": "drain"})["when"] == "now"
    # a confirmed exposure is now; an assumed one is not on that basis
    assert deadline.derive(applicability="confirmed", seen_at=SEEN, now=NOW, exposure="malicious package installed")["when"] == "now"
    assert deadline.derive(applicability="assumed", seen_at=SEEN, now=NOW, exposure="malicious package installed")["when"] is None


def test_no_signal_says_so_and_a_ruled_out_finding_has_no_deadline():
    d = deadline.derive(applicability="insufficient", seen_at=SEEN, now=NOW, severity="high")
    assert d == {"when": None, "at": None, "label": "No deadline signal", "basis": [], "rank": deadline.NEVER}
    r = deadline.derive(applicability="ruled_out", seen_at=SEEN, now=NOW, kev={"cve": "CVE-1"})
    assert r["when"] is None and r["rank"] > deadline.NEVER and math.isfinite(r["rank"])
    late = deadline.derive(applicability="assumed", seen_at=NOW - 30 * 86400, now=NOW, epss={"cve": "CVE-1", "epss": 0.6})
    assert late["label"].endswith("(overdue)")


# ------------------------------------------------------------------ the team's remediation targets
def test_a_profile_keeps_the_teams_remediation_targets_and_a_drafted_one_never_sets_them():
    from orrery import profile as prof

    p = prof.normalize({"summary": "s", "remediation_targets": {"critical": 72, "high": "x", "low": 0}})
    assert p["remediation_targets"] == {"critical": 72.0}
    assert "remediation_targets" not in prof.normalize({"summary": "s"})

    class Member:
        model = "test-model"

        def run(self, *a, **kw):
            return {"final": {"summary": "s", "remediation_targets": {"critical": 1}}}

    assert "remediation_targets" not in prof.draft(Member(), "Org")  # the agent never sets a deadline policy


# ------------------------------------------------------------------ act by, from cited signals
def test_findings_are_ordered_now_first_then_by_act_by_and_carry_their_basis(A, local, monkeypatch):
    from risk_triage.model import Item, Provenance

    S = A.S
    _, browser = local
    fastco = ALPHA
    S.orgs.doc(fastco, "org").write({"org_id": fastco, "name": "Actco", "version": "1", "components": [
        {"id": "payments", "name": "Payments", "kind": "service", "paths": ["svc"]}], "dependencies": []})
    for iid, cve in (("GHSA-kev", "CVE-2026-1001"), ("GHSA-epss", "CVE-2026-1002"), ("GHSA-none", "CVE-2026-1003")):
        S.intel.add(Item(id=iid, kind="advisory", title=iid, summary="", severity="medium", stats={"aliases": [cve]},
                         provenance=Provenance("advisory-db", "OSV.dev", None, "2026-10-08T10:00:00Z", "h")))
    monkeypatch.setattr(S.signals, "kev", {"CVE-2026-1001": {"added": "2026-10-08", "due": "2026-10-29", "source": "CISA KEV"}})
    monkeypatch.setattr(S.signals, "epss", {"CVE-2026-1002": {"epss": 0.62, "percentile": 0.99, "date": "2026-10-08"}})
    S.orgs.doc(fastco, "profile").write({"summary": "", "remediation_targets": {"critical": 72}})
    S.orgs.doc(fastco, "triage").write({"at": "2026-10-08T11:00:00Z", "assessments": [
        {"id": "A1", "item_id": "GHSA-none", "component_id": "payments", "priority": "P1", "applicability": "assumed"},
        {"id": "A2", "item_id": "GHSA-epss", "component_id": "payments", "priority": "P3", "applicability": "assumed",
         "seen_at": "2026-10-08T11:00:00Z"},
        {"id": "A3", "item_id": "GHSA-kev", "component_id": "payments", "priority": "P2", "applicability": "assumed"},
        {"id": "A4", "item_id": "GHSA-kev", "component_id": "ledger", "priority": "downgraded", "applicability": "ruled_out"}],
        "chokepoints": []})
    response = browser.get(f"/api/orgs/{fastco}")
    assert response.status_code == 200, response.text
    tri = response.json()["triage"]
    assert [a["id"] for a in tri["assessments"]] == ["A3", "A2", "A1", "A4"]
    kev, epss, none, out = tri["assessments"]
    assert kev["act_by"]["label"] == "Now" and "CISA KEV" in kev["act_by"]["basis"][0]["text"]
    assert epss["act_by"]["when"] == "2026-10-09T11:00:00Z" and epss["act_by"]["set_by"] == "epss"
    assert none["act_by"]["label"] == "No deadline signal"  # a P1 without a signal gets no invented deadline
    assert out["act_by"]["label"].startswith("Ruled out")
    assert tri["actByRules"]["targets"] == {"critical": 72.0}
    from orrery import urgency

    assert {"CVE-2026-1001", "CVE-2026-1002", "CVE-2026-1003"} <= urgency.cited_cves()  # what EPSS is asked for
