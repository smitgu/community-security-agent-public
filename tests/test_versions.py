"""Versions compared as each ecosystem orders them (``risk_triage.versions``): Semantic Versioning 2.0.0's precedence
for npm, crates.io and Go (numeric pre-release identifiers as numbers, build metadata ignored), PEP 440 for PyPI;
declared ranges as npm, Cargo and pip read them; and what cannot be compared is said, never taken as unaffected."""
from __future__ import annotations

import json

import pytest

from risk_triage import extract_org, match, tools, versions
from risk_triage.model import PackageRef
from risk_triage.sources import from_github_advisory, from_osv

SV = versions.SEMVER
PY = versions.PEP440


def test_semver_precedence_is_section_11s():
    chain = ["1.0.0-alpha", "1.0.0-alpha.1", "1.0.0-alpha.beta", "1.0.0-beta", "1.0.0-beta.2", "1.0.0-beta.11",
             "1.0.0-rc.1", "1.0.0", "2.0.0", "2.1.0", "2.1.1"]
    parsed = [SV.parse(v) for v in chain]
    assert all(a < b for a, b in zip(parsed, parsed[1:])), chain
    assert sorted(reversed(parsed)) == parsed
    # numeric identifiers compare as numbers, and below alphanumeric ones
    assert SV.parse("1.0.0-beta.2") < SV.parse("1.0.0-beta.10") < SV.parse("1.0.0-beta.x")
    assert SV.parse("1.0.0-rc.9") < SV.parse("1.0.0-rc.10")
    # build metadata plays no part
    assert SV.parse("1.0.0+build.7") == SV.parse("1.0.0") and SV.parse("1.0.0-beta.10+exp.sha.5114f85") == SV.parse("1.0.0-beta.10")
    assert SV.parse("v1.2.3") == SV.parse("1.2.3") and SV.parse("not a version") is None


def test_pep440_orders_pre_post_dev_releases_and_epochs():
    chain = ["1.0.dev0", "1.0a1", "1.0b2", "1.0rc1", "1.0", "1.0.post1", "1.0.1", "1.1", "1!0.1"]
    parsed = [PY.parse(v) for v in chain]
    assert all(a < b for a, b in zip(parsed, parsed[1:])), chain
    assert PY.parse("4.2rc1") < PY.parse("4.2") and PY.parse("4.2.0") == PY.parse("4.2")
    assert PY.parse("1.0.0-SNAPSHOT") is None


def _osv(introduced, fixed, eco="npm", name="left-pad"):
    return {"id": "GHSA-test-0000-0000", "summary": "test advisory", "details": "", "published": "2026-10-01T00:00:00Z",
            "database_specific": {"severity": "HIGH"},
            "affected": [{"package": {"ecosystem": eco, "name": name},
                          "ranges": [{"type": "SEMVER", "events": [{"introduced": introduced}, {"fixed": fixed}]}]}]}


def _installed_npm(version):
    files = {"app/package.json": json.dumps({"dependencies": {"left-pad": version}}),
             "app/package-lock.json": json.dumps({"lockfileVersion": 3, "packages": {
                 "": {"dependencies": {"left-pad": version}}, "node_modules/left-pad": {"version": version}}})}
    return match.inventory("acme", extract_org.extract(files))


@pytest.mark.parametrize("installed,introduced,fixed,affected", [
    ("1.0.0-beta.1", "1.0.0-beta.1", "1.0.0-beta.10", True),
    ("1.0.0-beta.2", "1.0.0-beta.1", "1.0.0-beta.10", True),  # beta.2 < beta.10: was missed
    ("1.0.0-beta.9", "1.0.0-beta.1", "1.0.0-beta.10", True),  # was missed
    ("1.0.0-beta.10", "1.0.0-beta.1", "1.0.0-beta.10", False),
    ("1.0.0-beta.10", "1.0.0-beta.1", "1.0.0-beta.3", False),  # beta.10 > beta.3: was a false hit
    ("1.0.0", "1.0.0-beta.1", "1.0.0-beta.10", False),
    ("1.0.0-rc.1", "0", "1.0.0", True),  # a pre-release comes before its release
])
def test_an_osv_advisory_matches_an_installed_pre_release_by_semver_precedence(installed, introduced, fixed, affected):
    found = match.match(from_osv(_osv(introduced, fixed)), _installed_npm(installed))
    assert [m["strength"] for m in found] == (["installed"] if affected else [])


def _github(eco, name, vulnerable, patched=None):
    v = {"package": {"ecosystem": eco, "name": name}, "vulnerable_version_range": vulnerable}
    if patched:
        v["first_patched_version"] = {"identifier": patched}
    return from_github_advisory({"ghsa_id": "GHSA-test-1111-1111", "summary": "t", "severity": "high",
                                 "vulnerabilities": [v]})


def test_a_pypi_pre_release_is_compared_by_pep_440():
    gh = _github("pip", "django", "< 4.2", "4.2")
    hit = lambda req: [m["strength"] for m in match.match(gh, match.inventory("acme", extract_org.extract({"requirements.txt": req})))]
    assert hit("django==4.2rc1\n") == ["installed"]  # a pre-release of 4.2, before it: was taken as 4.2 itself
    assert hit("django==4.1.13\n") == ["installed"]
    assert hit("django==4.2\n") == [] and hit("django==4.2.post1\n") == []
    assert hit("django>=4.2,<5\n") == [] and hit("django>=4.1,<5\n") == ["declared"]
    assert hit("django~=4.2.0\n") == [] and hit("django~=4.1\n") == ["declared"]  # ~=4.1 is >=4.1, <5.dev0


def test_declared_ranges_read_as_npm_and_cargo_read_them():
    def admits(scheme, spec, version):
        v = scheme.parse(version)
        return any(iv.contains(v) for iv in scheme.spec(spec))

    assert admits(SV, "^1.2.3", "1.9.0") and not admits(SV, "^1.2.3", "2.0.0") and not admits(SV, "^1.2.3", "2.0.0-rc.1")
    assert admits(SV, "^0.2.3", "0.2.9") and not admits(SV, "^0.2.3", "0.3.0")
    assert admits(SV, "^0.0.3", "0.0.3") and not admits(SV, "^0.0.3", "0.0.4")
    assert admits(SV, "~1.2.3", "1.2.9") and not admits(SV, "~1.2.3", "1.3.0")
    assert admits(SV, "1.2.x", "1.2.7") and not admits(SV, "1.2.x", "1.3.0")
    assert admits(SV, "1.2.3 - 2.3", "2.3.9") and not admits(SV, "1.2.3 - 2.3", "2.4.0")
    assert admits(SV, ">=1.0.0 <1.2.0 || >=2.0.0", "2.5.0") and not admits(SV, ">=1.0.0 <1.2.0 || >=2.0.0", "1.5.0")
    assert admits(SV, "1.2.3", "1.2.3") and not admits(SV, "1.2.3", "1.2.4")  # npm: a bare version is that version
    assert SV.spec("github:acme/left-pad") is None and SV.spec("next") is None
    # Cargo: a bare version is a caret requirement, "=" pins it
    assert admits(versions.CARGO, "1.2", "1.9.0") and not admits(versions.CARGO, "1.2", "2.0.0")
    assert not admits(versions.CARGO, "=1.2.3", "1.2.4") and admits(versions.CARGO, ">= 1.2, < 1.5", "1.4.0")


def test_a_cargo_dependency_admits_what_its_caret_requirement_admits():
    cargo = '[dependencies]\nserde = "1.0"\n'
    inv = match.inventory("acme", extract_org.extract({"Cargo.toml": cargo}))
    adv = from_osv(_osv("1.0.150", "1.0.180", eco="crates.io", name="serde"))
    assert [m["strength"] for m in match.match(adv, inv)] == ["declared"]  # "1.0" is ^1.0: 1.0.150 can resolve


def test_what_cannot_be_compared_is_said_not_taken_as_unaffected():
    ap = from_osv(_osv("0", "1.2.3")).packages[0]
    chk = tools._version_check(PackageRef("npm", "left-pad", None, "github:acme/left-pad", False, "app/package.json"), ap)
    assert "not_compared" in chk and not chk.get("range_admits_affected")
    py = from_osv(_osv("0", "2.0", eco="PyPI", name="foo")).packages[0]
    chk = tools._version_check(PackageRef("PyPI", "foo", "1.0.0-SNAPSHOT", "==1.0.0-SNAPSHOT", True, "requirements.txt"), py)
    assert "not a version under PEP 440" in chk["not_compared"]
    assert tools.versions_not_read([PackageRef("PyPI", "foo", "1.0.0-SNAPSHOT", "", True, "requirements.txt")]) == [
        {"ecosystem": "PyPI", "name": "foo", "file": "requirements.txt",
         "why": "1.0.0-SNAPSHOT is not a version under PEP 440"}]
    # a bound of the advisory's range that cannot be read is named, and the range read wider (unbounded there)
    odd = from_osv(_osv("0", "one.two")).packages[0]
    chk = tools._version_check(PackageRef("npm", "left-pad", "9.9.9", "9.9.9", True, "app/package-lock.json"), odd)
    assert chk["in_affected_range"] and chk["range_not_read"] == ["one.two"]


def test_ranges_are_written_as_they_read():
    (iv,), _ = SV.osv([{"type": "ECOSYSTEM", "events": [{"introduced": "1.0.0"}, {"fixed": "1.2.3"}]}])
    assert str(iv) == ">= 1.0.0, < 1.2.3"
    (iv,), _ = SV.osv([{"type": "ECOSYSTEM", "events": [{"introduced": "0"}, {"last_affected": "2.0.0"}]}])
    assert str(iv) == "<= 2.0.0" and iv.contains(SV.parse("2.0.0")) and not iv.contains(SV.parse("2.0.1-rc.1"))
    (iv,), _ = SV.osv([], ["1.4.2"])
    assert str(iv) == "= 1.4.2"
