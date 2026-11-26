"""The fast path's mechanical match of a new item against an organization's inventory, without a model: an
installed version in the affected range, a declared range that admits one, a listed address, a dependency, a host;
and which matches open an incident at once rather than only the alert and the triage."""
from __future__ import annotations

from risk_triage import extract_org, match
from risk_triage.model import Item, Provenance

OWN = "0x" + "ab" * 20
FILES = {
    "svc/package.json": '{"dependencies": {"lodash": "4.17.20", "axios": "^1.6.0"}}',
    "svc/package-lock.json": '{"packages": {"node_modules/lodash": {"version": "4.17.20"}}}',
    "svc/config.ts": f'const TREASURY = "{OWN}";\nconst RPC = "https://rpc.example-provider.io/v1";\n',
}
ORG = {"components": [{"id": "payments", "name": "Payments", "paths": ["svc"], "addresses": [OWN],
                       "depends_on": ["across"]}]}


def _inv():
    return match.inventory("o1", extract_org.extract(FILES), ORG)


def _item(iid="GHSA-test", kind="advisory", **kw):
    return Item(id=iid, kind=kind, title=kw.pop("title", iid), summary="",
                provenance=Provenance("advisory-db", "OSV.dev", None, "2026-10-08T10:00:00Z", "h"), **kw)


def _osv(name, introduced, fixed):
    return {"ecosystem": "npm", "name": name, "ranges": [{"type": "SEMVER", "events": [{"introduced": introduced},
                                                                                       {"fixed": fixed}]}]}


# ------------------------------------------------------------------ the match
def test_an_installed_version_in_the_affected_range_matches_with_its_lockfile_and_component():
    found = match.match(_item(packages=[_osv("lodash", "0", "4.17.21")], severity="high"), _inv())
    (m,) = found
    assert m["kind"] == "package" and m["strength"] == "installed" and m["component"] == "payments"
    assert "4.17.20" in m["detail"] and "lockfile" in m["detail"] and "fixed in 4.17.21" in m["detail"]
    assert match.worth_an_incident(_item(severity="high"), found)
    assert not match.match(_item(packages=[_osv("lodash", "0", "4.17.20")]), _inv())  # fixed in the installed version


def test_a_declared_range_without_a_lockfile_matches_weaker_and_raises_no_incident_alone():
    found = match.match(_item(packages=[_osv("axios", "1.6.0", "1.6.8")], severity="critical"), _inv())
    assert [m["strength"] for m in found] == ["declared"]
    assert not match.worth_an_incident(_item(severity="critical"), found)
    # a malicious release does
    assert match.worth_an_incident(_item("MAL-2026-1"), found)


def test_a_version_that_cannot_be_compared_matches_as_unknown_and_is_never_taken_as_unaffected():
    """A dist-tag where a range would be (``"next"``, no lockfile): an advisory for that package raises the alert and
    the triage, saying it could not be compared and why, never nothing; it opens no incident by itself."""
    inv = match.inventory("o1", extract_org.extract({"web/package.json": '{"dependencies": {"left-pad": "next"}}'}), {})
    found = match.match(_item(packages=[_osv("left-pad", "0", "1.3.1")], severity="critical"), inv)
    (m,) = found
    assert m["kind"] == "package" and m["strength"] == "unknown" and m["ref"] == "web/package.json"
    assert "left-pad next could not be compared with the affected range" in m["detail"] and "'next'" in m["detail"]
    assert "fixed in 1.3.1" in m["detail"]
    assert not match.worth_an_incident(_item(severity="critical"), found)
    assert match.worth_an_incident(_item("MAL-2026-2"), found)  # a malicious release does, by its name
    assert not match.match(_item(packages=[_osv("right-pad", "0", "1.0.0")]), inv)  # another package: nothing


def test_a_listed_address_a_dependency_and_a_host_match():
    inv = _inv()
    ioc = _item("IOC:list", kind="ioc", addresses=[OWN.upper().replace("0X", "0x"), "0x" + "9" * 40])
    (m,) = match.match(ioc, inv)
    assert m["kind"] == "address" and m["ref"] == "svc/config.ts:1" and m["component"] == "payments"
    assert match.match(ioc, inv, new_addresses=["0x" + "9" * 40]) == []  # only what was newly listed is matched
    inc = _item("HACK:across-2026-10-08", kind="incident", targets=["across"])
    (t,) = match.match(inc, inv)
    assert t["kind"] == "target" and t["component"] == "payments" and match.worth_an_incident(inc, [t])
    rep = _item("RPT:x", kind="report", targets=["across"])
    assert not match.worth_an_incident(rep, match.match(rep, inv))  # a report about a dependency: alert and triage only
    phish = _item("RPT:y", kind="report", stats={"indicators": [{"type": "domain", "value": "example-provider.io"}]})
    (h,) = match.match(phish, inv)
    assert h["kind"] == "host" and h["what"] == "rpc.example-provider.io" and match.worth_an_incident(phish, [h])
    assert match.match(_item("INC:other", kind="incident", targets=["lido"]), inv) == []


# ------------------------------------------------------------------ an SBOM's components
SBOM = {
    "bomFormat": "CycloneDX", "specVersion": "1.6",
    "metadata": {"component": {"name": "gateway", "purl": "pkg:npm/%40kairos/gateway@1.4.2"}},  # the subject itself
    "components": [
        {"type": "library", "name": "express", "version": "4.17.1", "purl": "pkg:npm/express@4.17.1"},
        {"type": "library", "name": "web3.js", "purl": "pkg:npm/%40solana/web3.js@1.95.6?vcs_url=x#lib",
         "components": [{"type": "library", "name": "requests", "purl": "pkg:pypi/requests@2.31.0"}]},
        {"type": "library", "name": "bar", "purl": "pkg:golang/github.com/acme/bar@v1.2.3"},
        {"type": "library", "name": "commons-text", "purl": "pkg:maven/org.apache.commons/commons-text@1.9"},
        {"type": "library", "name": "left-pad", "purl": "pkg:npm/left-pad"},
        {"type": "library", "name": "vendored-lib", "version": "2.0"},
    ],
}


def test_a_purl_gives_the_ecosystem_name_and_version_as_the_ecosystem_writes_them():
    assert extract_org.purl("pkg:npm/%40solana/web3.js@1.95.6?vcs_url=x#lib") == ("npm", "@solana/web3.js", "1.95.6")
    assert extract_org.purl("pkg:golang/github.com/acme/bar@v1.2.3") == ("golang", "github.com/acme/bar", "v1.2.3")
    assert extract_org.purl("pkg:npm/left-pad") == ("npm", "left-pad", None)
    assert extract_org.purl("npm/express@4.17.1") is None and extract_org.purl(None) is None


def test_an_sboms_components_are_matched_by_purl_like_a_lockfile_and_the_rest_are_listed_with_why():
    import json

    f = extract_org.extract({"sbom/gateway.cdx.json": json.dumps(SBOM)})
    got = {(p.ecosystem, p.name, p.version, p.locked, p.file) for p in f.packages}
    assert got == {("npm", "express", "4.17.1", True, "sbom/gateway.cdx.json"),
                   ("npm", "@solana/web3.js", "1.95.6", True, "sbom/gateway.cdx.json"),
                   ("PyPI", "requests", "2.31.0", True, "sbom/gateway.cdx.json"),  # a nested component too
                   ("Go", "github.com/acme/bar", "1.2.3", True, "sbom/gateway.cdx.json")}
    assert not any(p.name == "@kairos/gateway" for p in f.packages)  # the SBOM's subject is not a dependency
    why = {u["component"]: u["why"] for u in f.sbom_unmatched}
    assert why == {"pkg:maven/org.apache.commons/commons-text@1.9": "pkg:maven is not an ecosystem Orrery matches",
                   "pkg:npm/left-pad": "no version", "vendored-lib": "no package URL (purl)"}
    inv = match.inventory("o1", f, {"components": [{"id": "gw", "paths": ["sbom"]}]})
    (m,) = match.match(_item(packages=[_osv("express", "0", "4.19.2")], severity="high"), inv)
    assert m["strength"] == "installed" and m["ref"] == "sbom/gateway.cdx.json" and m["component"] == "gw"
    assert "(SBOM)" in m["detail"] and match.worth_an_incident(_item(severity="high"), [m])
    assert not match.match(_item(packages=[_osv("express", "0", "4.17.1")]), inv)  # fixed in the listed version


def test_an_sbom_that_is_not_json_is_said_not_skipped():
    f = extract_org.extract({"bom.json": "{not json"})
    assert f.packages == [] and f.sbom_unmatched[0]["component"] == "(the whole SBOM)" and "not JSON" in f.sbom_unmatched[0]["why"]
