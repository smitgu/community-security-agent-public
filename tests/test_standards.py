"""Standard documents are parsed and respected; the ladder shows where they stop."""
from __future__ import annotations

import json
import sys
from pathlib import Path

from risk_triage import sources
from risk_triage.model import (Assessment, Chokepoint, Component, Evidence, Item, OrgContext, PackageRef, Provenance,
                               sha256_text, to_dict)

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app" / "server"))

from orrery.ladder import ladder, ladder_for_chokepoint  # noqa: E402
from test_trial_files import ALPHA, local  # noqa: E402,F401

# fictional supplier and product, shaped like real CSAF 2.0 / CycloneDX 1.5 documents
CSAF = {
    "document": {"category": "csaf_vex", "csaf_version": "2.0", "title": "Example VEX",
                 "publisher": {"category": "vendor", "name": "Example Supplier", "namespace": "https://example.invalid"},
                 "tracking": {"id": "EX-2026-001"}},
    "product_tree": {"branches": [{"category": "vendor", "name": "Example Supplier", "branches": [
        {"category": "product_version", "name": "1.2.3", "product": {
            "name": "examplelib 1.2.3", "product_id": "P1",
            "product_identification_helper": {"purl": "pkg:npm/examplelib@1.2.3"}}}]}]},
    "vulnerabilities": [{"cve": "CVE-2099-0001", "product_status": {"known_not_affected": ["P1"]},
                         "flags": [{"label": "vulnerable_code_not_in_execute_path", "product_ids": ["P1"]}]}],
}
CDX = {
    "bomFormat": "CycloneDX", "specVersion": "1.5",
    "metadata": {"supplier": {"name": "Example Supplier"}},
    "components": [{"bom-ref": "lib", "name": "examplelib", "version": "1.2.3", "purl": "pkg:npm/examplelib@1.2.3"}],
    "vulnerabilities": [{"id": "CVE-2099-0002", "analysis": {"state": "exploitable", "detail": "reachable from the public API"},
                         "affects": [{"ref": "lib"}]}],
}
STIX = {
    "type": "bundle", "id": "bundle--00000000-0000-4000-8000-000000000001",
    "objects": [
        {"type": "identity", "id": "identity--1", "name": "Example ISAC"},
        {"type": "report", "id": "report--1", "name": "Drainer wave", "created_by_ref": "identity--1", "published": "2026-09-30T00:00:00Z",
         "object_marking_refs": ["marking-definition--f88d31f6-486f-44da-b317-01333bde0b82"]},
        {"type": "indicator", "id": "indicator--1", "pattern": "[x-crypto-wallet:address = '0x000000000000000000000000000000000000dEaD']"},
        {"type": "attack-pattern", "id": "attack-pattern--1", "name": "Address Poisoning",
         "external_references": [{"source_name": "aadapt", "external_id": "ADT3020.001"}]},
        {"type": "threat-actor", "id": "threat-actor--1", "name": "Example Group"},
    ],
}


def prov():
    return Provenance("test", "test", None, "2026-10-03T00:00:00Z", sha256_text("x"))


def test_parsers():
    v = sources.from_csaf_vex(CSAF, json.dumps(CSAF))[0]
    st = v.stats["statements"][0]
    assert (v.kind, v.stats["vuln"], st["name"], st["version"], st["status"]) == ("vex", "CVE-2099-0001", "examplelib", "1.2.3", "not_affected")
    c = sources.from_cyclonedx_vex(CDX, json.dumps(CDX))[0]
    assert c.stats["statements"][0]["status"] == "affected"
    r = sources.from_stix_bundle(STIX, json.dumps(STIX))
    assert r.addresses == ["0x000000000000000000000000000000000000dead"]
    assert r.provenance.publisher == "Example ISAC" and r.provenance.tlp == "AMBER"
    assert r.techniques == ["ADT3020.001 Address Poisoning"] and r.actors == ["Example Group"]


PKG = PackageRef("npm", "examplelib", "1.2.3", "1.2.3", True, "svc/package.json")
ADV = Item(id="GHSA-xxxx-yyyy-zzzz", kind="advisory", title="examplelib flaw", summary="", provenance=prov(), severity="high",
           packages=[{"ecosystem": "npm", "name": "examplelib",
                      "ranges": [{"type": "SEMVER", "events": [{"introduced": "0"}, {"fixed": "2.0.0"}]}]}],
           stats={"aliases": ["CVE-2099-0001"]})


def _org():
    return OrgContext("o", "o", "v", [Component(id="svc", name="svc", kind="service", paths=["svc"], packages=[PKG])], [])


def _assessment(state: str) -> Assessment:
    return Assessment("A1", ADV.id, "svc", ADV.title, state, "agent", [], [], [], 0.8, 0.5,
                      "downgraded" if state == "ruled_out" else "P1",
                      downgrade_reason="supplier VEX: not_affected" if state == "ruled_out" else None)


def test_ladder_shows_the_supplier_statement_and_the_generated_vex():
    vex = sources.from_csaf_vex(CSAF, json.dumps(CSAF))[0]
    items = {i.id: i for i in (ADV, vex)}
    by = {r["level"]: r for r in ladder(_assessment("ruled_out"), ADV, _org(), items, [])}
    assert by[2]["status"] == "present" and "not_affected" in by[2]["detail"]
    assert by[5]["status"] == "generated" and "known_not_affected" in by[5]["detail"]


def test_ladder_says_when_no_supplier_statement_exists():
    other = Item(id="VEX:none", kind="vex", title="unrelated", summary="", provenance=prov(), stats={"vuln": "CVE-0000-0000", "statements": []})
    rungs = {r["level"]: r for r in ladder(_assessment("confirmed"), ADV, _org(), {ADV.id: ADV, other.id: other}, [])}
    assert rungs[2]["status"] == "absent"
    assert rungs[6]["name"] == "Above the standards"


def _first_rung(item_id: str, item: Item | None) -> dict:
    a = _assessment("insufficient")
    a.item_id = item_id
    return ladder(a, item, _org(), {}, [])[0]


def test_a_finding_that_names_no_record_rests_on_your_files():
    """The agent names a finding it found in the files alone ``agent:<title>``: no record is missing from the store."""
    for item_id in ("agent:x402-facilitator-failure-semantics-unknown", ""):
        r = _first_rung(item_id, None)
        assert r["status"] == "absent" and r["detail"] == "this finding rests on your files"
        assert "store" not in r["detail"] and r["refs"] == []


def test_a_finding_that_names_a_record_the_store_lacks_names_it():
    r = _first_rung("GHSA-gone-gone-gone", None)
    assert r["status"] == "absent" and r["detail"] == "GHSA-gone-gone-gone is no longer in the store"


def test_a_finding_whose_record_is_in_the_store_keeps_its_public_record():
    r = _first_rung(ADV.id, ADV)
    assert r["status"] == "present" and ADV.id in r["detail"] and ADV.id in r["refs"]


def test_each_rung_names_what_it_rests_on_for_the_screen_to_open():
    vex = sources.from_csaf_vex(CSAF, json.dumps(CSAF))[0]
    items = {i.id: i for i in (ADV, vex)}
    a = _assessment("ruled_out")
    a.evidence = [Evidence("file", "svc/package.json:3", "", "mechanical")]
    a.actions = [{"type": "vex", "label": "Record VEX"}, {"type": "playbook", "label": "Draft playbook"}]
    cp = Chokepoint("CP:across", "across", "dependency", "Across — loss bound", 0.5, True, [], [ADV.id], 0.4, "q", [], "",
                    verified_by=[{"id": "FND:1", "by": "Lab", "result": "partial", "scope": "s"}],
                    exposures=[{"component": "svc", "name": "svc", "relation": "calls", "support": "parsed",
                                "evidence": "svc/client.py:12"}],
                    loss_bound={"status": "verified", "value": "$1M", "by": "Lab", "item": "FND:1"})
    by = {r["level"]: r["refs"] for r in ladder(a, ADV, _org(), items, [cp])}
    assert by[1] == [ADV.id]  # no URL on this record: no empty ref
    assert by[2] == [vex.id] and by[3] == ["svc/package.json:3"] and by[4] == ["component:svc"]
    assert by[5] == ["action:vex", "action:playbook", "export:vex"]
    assert by[6] == ["CP:across"]
    rungs = {r["level"]: r for r in ladder_for_chokepoint(cp, _org(), items)}
    assert rungs[1]["refs"] == [ADV.id]
    assert rungs[3]["refs"] == ["component:svc", "svc/client.py:12"]
    assert rungs[5]["refs"] == ["FND:1"] and rungs[6]["refs"] == ["FND:1"]
    # the top rung names the candidate standards, not a single catch-all
    assert "candidates" in rungs[6]["standard"] and "market" not in rungs[6]["standard"]


def test_the_ladder_opens_a_stored_finding_with_when_it_was_first_seen(A, local):
    """A finding as the analysis stores it (first seen, written by a targeted triage) opens its ladder."""
    from orrery import targeted

    S = A.S
    _, browser = local
    oid = ALPHA
    S.orgs.doc(oid, "org").write({"org_id": oid, "name": "Ladder Co", "version": "1", "components": [
        {"id": "svc", "name": "svc", "kind": "service", "paths": ["svc"],
         "packages": [{"ecosystem": "npm", "name": "examplelib", "version": "1.2.3", "spec": "1.2.3", "locked": True,
                       "file": "svc/package.json"}]}], "dependencies": []})
    S.intel.add(ADV)
    tri = targeted.merge({"at": "2026-10-08T11:00:00Z", "assessments": [], "chokepoints": []},
                         [to_dict(_assessment("confirmed"))], [ADV.id], at="2026-10-08T12:00:00Z")
    assert tri["assessments"][0]["seen_at"] == "2026-10-08T12:00:00Z" and tri["assessments"][0]["targeted"]
    S.orgs.doc(oid, "triage").write(tri)
    try:
        r = browser.get(f"/api/orgs/{oid}/ladder", params={"kind": "assessment", "id": "A1"})
        assert r.status_code == 200, r.text
        assert [x["level"] for x in r.json()["rungs"]] == [1, 2, 3, 4, 5, 6]
    finally:
        S.intel.items.pop(ADV.id, None)
