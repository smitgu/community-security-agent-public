"""Uploaded information in the standard format it fits: documents already in one are read as that format under their
own TLP, a text is classified by the model into the one it fits, and what fits none is kept as facts and typed
indicators, not dropped."""
from __future__ import annotations

import copy
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app" / "server"))
sys.path.insert(0, str(ROOT / "tests"))

from orrery import exports, formats, share  # noqa: E402
from test_standards import CDX, CSAF, STIX  # noqa: E402
from test_trial_files import local  # noqa: E402,F401


def parse(doc) -> tuple[str, list]:
    return formats.parse_document("doc.json", json.dumps(doc).encode())


def test_csaf_keeps_its_own_tlp_and_a_document_without_one_is_green():
    amber = copy.deepcopy(CSAF)
    amber["document"]["distribution"] = {"tlp": {"label": "AMBER"}}
    fmt, items = parse(amber)
    assert fmt == "CSAF 2.0 VEX" and items[0].provenance.tlp == "AMBER"
    white = copy.deepcopy(CSAF)
    white["document"]["distribution"] = {"tlp": {"label": "WHITE"}}  # CSAF 2.0 speaks TLP 1.0
    assert parse(white)[1][0].provenance.tlp == "CLEAR"
    assert parse(CSAF)[1][0].provenance.tlp == "GREEN"  # none given: the community's members, not beyond
    cdx = copy.deepcopy(CDX)
    cdx["metadata"]["distributionConstraints"] = {"tlp": "AMBER_AND_STRICT"}
    assert parse(cdx)[1][0].provenance.tlp == "AMBER+STRICT"


def test_each_standard_format_is_read_as_itself_and_says_how_it_maps():
    sbom = {k: v for k, v in CDX.items() if k != "vulnerabilities"} | {"metadata": {"component": {"name": "gateway"}}}
    openvex = {"@context": "https://openvex.dev/ns/v0.2.0", "@id": "x", "author": "Example Supplier",
               "statements": [{"vulnerability": {"name": "CVE-2099-0003"}, "products": [{"@id": "pkg:npm/examplelib@1.2.3"}],
                               "status": "not_affected", "justification": "vulnerable_code_not_present"}]}
    osv = {"id": "GHSA-aaaa-bbbb-cccc", "modified": "2026-09-01T00:00:00Z", "summary": "x", "aliases": ["CVE-2099-0004"],
           "affected": [{"package": {"ecosystem": "npm", "name": "examplelib"}, "ranges": []}]}
    cacao = {"type": "playbook", "spec_version": "cacao-2.0", "id": "playbook--1", "name": "Pause the bridge",
             "playbook_types": ["mitigation"], "workflow": {"a": {"type": "action", "name": "pause"}},
             "data_marking_definitions": {"m": {"type": "marking-tlp", "tlpv2_level": "TLP:AMBER"}}}
    want = {"CSAF 2.0 VEX": (CSAF, "vex", "vex"), "CycloneDX VEX": (CDX, "vex", "vex"), "CycloneDX SBOM": (sbom, "sbom", "sbom"),
            "OpenVEX": (openvex, "vex", "vex"), "STIX 2.1": (STIX, "report", "stix"), "OSV": (osv, "advisory", "cve"),
            "CACAO 2.0": (cacao, "playbook", "cacao")}
    for name, (doc, kind, row) in want.items():
        fmt, items = parse(doc)
        assert fmt == name and items and all(i.kind == kind for i in items), name
        st = items[0].stats["standard"]
        assert st["format"] == name and st["row"] == row and st["how"] == "parsed" and st["fields"], name
    osv_item = parse(osv)[1][0]
    assert osv_item.provenance.source_kind == "upload"  # shared like any upload, not one organization's lookup
    assert parse(cacao)[1][0].provenance.tlp == "AMBER"
    assert parse(openvex)[1][0].stats["statements"][0]["status"] == "not_affected"
    with pytest.raises(ValueError, match="standard format"):
        parse({"hello": "world"})


def test_a_text_is_classified_and_what_fits_no_field_is_kept():
    text = "Drainer at evil.example used 10.0.0.5 and 0x" + "ab" * 20 + "; CVE-2099-0009. Losses: $2M on Base, $1M on Arbitrum."
    res = {"standard": {"format": "stix 2.1", "why": "an incident report with indicators",
                        "maps": [{"field": "indicators", "as": "indicator.pattern"}]},
           "indicators": [{"type": "domain", "value": "evil.example"}, {"type": "ip", "value": "10.0.0.5"},
                          {"type": "domain", "value": "not-in-the-text.example"}],
           "facts": [{"what": "loss per chain", "value": "$2M on Base, $1M on Arbitrum"}]}
    c = formats.classified(res, text)
    st = c["standard"]
    assert st["format"] == "STIX 2.1" and st["row"] == "stix" and st["how"] == "classified by the model"
    assert st["fit"] == "partial" and st["facts"][0]["what"] == "loss per chain"
    assert [i["value"] for i in c["indicators"]] == ["evil.example", "10.0.0.5"]  # only what the text says
    assert c["vulnerabilities"] == ["CVE-2099-0009"]
    none = formats.classified({"standard": {"format": "a format of its own"}, "facts": []}, text)["standard"]
    assert none["format"] is None and none["fit"] == "outside" and none["row"] is None


def test_typed_indicators_are_kept_and_exported_as_stix_patterns():
    raw = [{"type": "address", "value": "0x" + "ab" * 20, "note": "attacker"}, {"type": "domain", "value": "evil.example"},
           {"type": "hash", "value": "a" * 64}, {"type": "other", "value": "Telegram handle @drainer"}, {"value": ""}]
    kept = share.typed_indicators(raw)
    assert [i["type"] for i in kept] == ["address", "domain", "hash", "other"]  # not only the 0x ones
    assert share.chain_addresses(raw) == ["0x" + "ab" * 20]
    assert formats.stix_pattern("domain", "evil.example") == "[domain-name:value = 'evil.example']"
    assert formats.stix_pattern("hash", "a" * 64) == "[file:hashes.'SHA-256' = '" + "a" * 64 + "']"
    assert formats.stix_pattern("ip", "::1").startswith("[ipv6-addr:")
    assert formats.stix_pattern("other", "x") is None
    f = {"id": "FND:n:1", "request_id": "n", "target": "across", "verifier_id": "org-o", "verifier_name": "O", "result": "partial",
         "title": "t", "summary": "s", "at": "2026-10-08T00:00:00Z", "tlp": "GREEN", "indicators": kept,
         "verification": {"status": "unverified", "why": "not on the trusted verifier list"}}
    bundle = exports.community_stix({"members": [], "verifiers": [], "needs": [], "findings": [f]}, lambda t: t)
    inds = [o for o in bundle["objects"] if o["type"] == "indicator"]
    note = next(o for o in bundle["objects"] if o["type"] == "note")
    assert len(inds) == 3 and all(i["id"] in note["object_refs"] for i in inds)
    assert note["x_orrery_indicators"] == [kept[3]]  # no STIX observable for it: kept in the note


def test_the_standards_list_links_each_row_to_what_was_ingested_in_its_format():
    _, items = parse(CSAF)
    _, stix = parse(STIX)
    rows = formats.ingested(items + stix)
    assert set(rows) == {"vex", "stix"} and rows["vex"][0]["kind"] == "item" and "CSAF 2.0 VEX" in rows["vex"][0]["title"]
    assert formats.ingested(items, may_see=lambda it: False) == {}


def test_standard_counts_use_the_same_visible_items_as_the_listing(A, local, monkeypatch):
    from risk_triage.model import Item, Provenance

    _, browser = local
    standard = {"row": "osv", "format": "OSV", "how": "parsed"}

    def advisory(name, tlp):
        return Item(id=f"OSV:{name}", kind="advisory", title=name, summary="",
                    provenance=Provenance("test", "test", None, "2026-11-09", name, tlp=tlp),
                    stats={"standard": standard, "cwe": [f"CWE-{name}"]})

    visible, hidden = advisory("public", "GREEN"), advisory("restricted", "RED")
    monkeypatch.setattr(A.S.intel, "all", lambda: [visible])
    before = browser.get("/api/standards").json()
    monkeypatch.setattr(A.S.intel, "all", lambda: [visible, hidden])
    after = browser.get("/api/standards").json()
    assert before["counts"]["CWE ids referenced"] == 1
    assert [item["id"] for item in before["ingested"]["osv"]] == [visible.id]
    assert after["counts"] == before["counts"]
    assert after["ingested"] == before["ingested"]
