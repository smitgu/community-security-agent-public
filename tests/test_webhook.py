"""Push from GitHub: a security advisory delivered by webhook is read in OSV's terms and fed to the same fast path,
only when its HMAC-SHA256 signature is right; the webhook is off unless its secret is set, and a delivery is
processed once."""
from __future__ import annotations

import hashlib
import hmac
import json

import pytest

from conftest import client
from risk_triage import extract_org, match, versions
from risk_triage.sources import from_github_advisory, github_range

FILES = {
    "svc/package.json": '{"dependencies": {"lodash": "4.17.20"}}',
    "svc/package-lock.json": '{"packages": {"node_modules/lodash": {"version": "4.17.20"}}}',
}


def _inv():
    return match.inventory("o1", extract_org.extract(FILES), {"components": [{"id": "payments", "paths": ["svc"]}]})


# ------------------------------------------------------------------ GitHub advisories
def test_a_github_range_reads_as_osv_events():
    assert github_range(">= 1.0.0, < 1.2.3") == ([{"introduced": "1.0.0"}, {"fixed": "1.2.3"}], [])
    assert github_range("<= 2.0.0") == ([{"introduced": "0"}, {"last_affected": "2.0.0"}], [])
    assert github_range("= 1.4.2") == ([], ["1.4.2"])
    assert github_range(">= 3.0") == ([{"introduced": "3.0"}], [])


def test_a_github_advisory_becomes_an_advisory_the_match_reads():
    adv = {"ghsa_id": "GHSA-abcd-efgh-ijkl", "cve_id": "CVE-2026-4242", "summary": "Prototype pollution in lodash",
           "description": "`merge` lets an attacker pollute Object.prototype.", "severity": "high",
           "identifiers": [{"type": "GHSA", "value": "GHSA-abcd-efgh-ijkl"}, {"type": "CVE", "value": "CVE-2026-4242"}],
           "published_at": "2026-10-08T09:59:00Z", "updated_at": "2026-10-08T09:59:30Z",
           "vulnerabilities": [{"package": {"ecosystem": "npm", "name": "lodash"}, "vulnerable_version_range": "< 4.17.21",
                                "first_patched_version": {"identifier": "4.17.21"}}]}
    it = from_github_advisory(adv, "2026-10-08T10:00:00Z")
    assert it.id == "GHSA-abcd-efgh-ijkl" and it.severity == "high" and it.stats["aliases"] == ["CVE-2026-4242"]
    assert it.provenance.source_kind == "advisory-db" and it.stats["modified"] == "2026-10-08T09:59:30Z"
    assert versions.SEMVER.osv(it.packages[0]["ranges"])[0][0].hi == versions.SEMVER.parse("4.17.21")
    (m,) = match.match(it, _inv())
    assert m["strength"] == "installed"
    with pytest.raises(ValueError):
        from_github_advisory({"summary": "no id"})


# ------------------------------------------------------------------ the GitHub webhook
ADV = {"action": "published", "security_advisory": {
    "ghsa_id": "GHSA-hook-0001-0001", "summary": "lodash prototype pollution", "description": "", "severity": "critical",
    "identifiers": [{"type": "GHSA", "value": "GHSA-hook-0001-0001"}], "published_at": "2026-10-08T11:59:50Z",
    "vulnerabilities": [{"package": {"ecosystem": "npm", "name": "lodash"}, "vulnerable_version_range": "< 4.17.21"}]}}


def _sign(secret: str, body: bytes) -> str:
    return "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


def test_the_webhook_is_off_by_default_and_refuses_a_wrong_signature(A, monkeypatch):
    monkeypatch.delenv("ORRERY_GITHUB_WEBHOOK_SECRET", raising=False)
    body = json.dumps(ADV).encode()
    c = client(A, None)  # no session: the signature is the authentication
    assert c.post("/api/hooks/github", content=body).status_code == 404
    monkeypatch.setenv("ORRERY_GITHUB_WEBHOOK_SECRET", "s3cret")
    for sig in (None, "sha256=" + "0" * 64, _sign("other", body), _sign("s3cret", body)[:-1] + "0"):
        h = {"x-github-event": "security_advisory", **({"x-hub-signature-256": sig} if sig else {})}
        r = c.post("/api/hooks/github", content=body, headers=h)
        assert r.status_code == 401 and "X-Hub-Signature-256" in r.text, sig
    from orrery.routes import hooks

    assert hooks.signature_ok("s3cret", body, _sign("s3cret", body))
    assert not hooks.signature_ok("s3cret", body + b" ", _sign("s3cret", body))


def test_a_signed_advisory_goes_to_the_fast_path_once(A, monkeypatch):
    from orrery import fast_path

    monkeypatch.setenv("ORRERY_GITHUB_WEBHOOK_SECRET", "s3cret")
    seen = []
    monkeypatch.setattr(fast_path, "on_items", lambda items, source, **kw: seen.append((source, [i.id for i in items])) or [])
    c = client(A, None)
    body = json.dumps(ADV).encode()
    h = {"x-github-event": "security_advisory", "x-github-delivery": "d-1", "x-hub-signature-256": _sign("s3cret", body)}
    r = c.post("/api/hooks/github", content=body, headers=h)
    assert r.status_code == 200 and r.json() == {"accepted": "GHSA-hook-0001-0001"}  # whom it touched is not said
    assert seen == [("github-webhook", ["GHSA-hook-0001-0001"])]
    assert A.S.intel.items["GHSA-hook-0001-0001"].provenance.source_kind == "advisory-db"
    assert c.post("/api/hooks/github", content=body, headers=h).json() == {"duplicate": "d-1"} and len(seen) == 1
    ping = json.dumps({"zen": "hi"}).encode()
    assert c.post("/api/hooks/github", content=ping, headers={"x-github-event": "ping",
                                                              "x-hub-signature-256": _sign("s3cret", ping)}).json() == {"ok": True}
    other = json.dumps({"action": "opened"}).encode()
    r = c.post("/api/hooks/github", content=other, headers={"x-github-event": "issues", "x-github-delivery": "d-2",
                                                            "x-hub-signature-256": _sign("s3cret", other)})
    assert "ignored" in r.json() and len(seen) == 1
