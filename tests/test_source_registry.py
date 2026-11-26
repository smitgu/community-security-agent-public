"""The sources Orrery reads are the sources registry's: what is shipped, what a record may say, and each format read
from documents recorded from the real sources (``tests/fixtures/sources``; nothing is fetched live). A new source in a
format Orrery reads is configuration only: it is read, scoped to the members it concerns, and asked with its
credential from the environment, with no change in code."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import httpx
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app" / "core"))
sys.path.insert(0, str(ROOT / "app" / "server"))

from orrery import commons, feeds, intel, readers, relationships, signals  # noqa: E402
from orrery.labels import LabelIndex  # noqa: E402

FIX = ROOT / "tests" / "fixtures" / "sources"
AT = "2026-10-15T00:00:00Z"


def fixture(name: str) -> str:
    return (FIX / name).read_text(encoding="utf-8")


def src(rec: dict) -> feeds.Source:
    return feeds.source_of(feeds.check(rec))


def new(**more) -> dict:
    return {"id": "test_source", "name": "Test source", "url": "https://feeds.example/test", "interval": 3600,
            "why": "test", "terms": "test terms", "enabled": True, **more}


class Resp:
    def __init__(self, text: str = "", status: int = 200, headers: dict | None = None):
        self.text, self.status_code, self.headers = text, status, headers or {}

    def raise_for_status(self):
        if self.status_code >= 400:
            raise httpx.HTTPStatusError(f"HTTP {self.status_code}", request=None, response=None)


# ------------------------------------------------------------------ what is shipped
def test_the_shipped_sources_are_the_built_in_defaults_and_the_optional_ones_are_off():
    recs = {r["id"]: r for r in feeds.shipped_checked()}
    on = {k for k, r in recs.items() if r["enabled"]}
    assert on == {"osv_modified", "osv_query", "defillama_hacks", "kev", "ofac_eth", "epss", "aadapt", "fbi_psa_bybit",
                  "actors", "github_advisories"}
    assert {k: recs[k]["format"] for k in ("jvn", "attack_enterprise", "isac")} == {
        "jvn": "rss", "attack_enterprise": "attack-stix", "isac": "stix"}
    assert all(r["built_in"] and r["terms"] and r["why"] for r in recs.values())
    assert recs["isac"]["auth"]["env"] == "ORRERY_SOURCE_ISAC_TOKEN" and recs["isac"]["tlp"] == "AMBER"
    # every format whose items are shared records has its reader
    assert set(readers.READERS) == set(feeds.ITEMS)


@pytest.mark.parametrize("bad,why", [
    ({"format": "pdf"}, "format: one of"),
    ({"format": "rss", "url": "https://user:pw@feeds.example/x"}, "no credentials"),
    ({"format": "rss", "url": "http://127.0.0.1:7101/v1/x"}, "Orrery's own machine"),
    ({"format": "rss", "url": "file:///etc/passwd"}, "http or https"),
    ({"format": "rss", "url": ""}, "http or https"),
    ({"format": "rss", "auth": {"env": "OPENAI_API_KEY"}}, "ORRERY_SOURCE_"),
    ({"format": "rss", "headers": {"Authorization": "Bearer x"}}, "carries a credential"),
    ({"format": "kev", "concerns": ["kairos"]}, "serves every organization"),
    ({"format": "stix", "concerns": []}, "name the members it is for"),
    ({"format": "stix", "concerns": ["nobody"]}, "not members"),
    ({"format": "rss", "interval": 30}, "at least 60"),
    ({"format": "rss", "floor": 7200}, "at most the interval"),
    ({"format": "rss", "options": {"cluster": "x"}}, "takes publisher"),
    ({"format": "addresses", "options": {"item": "IOC:x"}}, "options.title"),
    ({"format": "rss", "terms": ""}, "terms of use"),
    ({"format": "curated-actors", "url": "https://feeds.example/actors.yaml"}, "Orrery's own file"),
    ({"format": "kev", "tlp": "AMBER"}, "its TLP is CLEAR"),  # a setting the format would ignore is refused, not ignored
    ({"format": "curated-actors", "url": "app/data/actors.yaml", "auth": {"env": "ORRERY_SOURCE_X"}}, "not fetched"),
])
def test_a_source_record_that_is_not_complete_or_not_safe_is_refused(bad, why):
    with pytest.raises(feeds.Invalid) as e:
        feeds.check(new(**bad), known=lambda alias: alias == "kairos")
    assert why in str(e.value)


def test_one_epss_source_at_a_time():
    others = feeds.shipped_checked()
    with pytest.raises(feeds.Invalid):
        feeds.check(new(id="epss2", format="epss", url="https://epss.example/api"), others=others)
    assert feeds.check(new(id="epss2", format="epss", url="https://epss.example/api", enabled=False), others=others)


# ------------------------------------------------------------------ each format, from recorded documents
def test_jvn_ipedia_rss_is_read_with_its_security_fields():
    # a synthetic RSS 1.0 feed in the shape of JVN iPedia's (one channel, three invented entries)
    r = readers.read(src(new(format="rss", url="https://advisories.example/en/rss/new.rdf")), fixture("jvndb_new_en.rdf"),
                     AT, LabelIndex())
    assert sorted(r.items) == ["EXADV-2026-000201", "EXADV-2026-000202", "EXADV-2026-000203"]
    mt = r.items["EXADV-2026-000203"]
    assert mt.kind == "advisory" and mt.title == "Multiple vulnerabilities in Fabrikam Portal"
    assert mt.severity == "critical" and mt.stats["aliases"] == ["CVE-2026-700301", "CVE-2026-700302"]
    assert {c["product"] for c in mt.stats["cpe"]} == {"Fabrikam Portal", "Fabrikam Portal Premium"}
    assert mt.date == "2026-10-07" and mt.provenance.publisher == "Example Advisory Feed - New Entry"
    assert mt.provenance.extraction["source"] == "test_source" and "<" not in mt.summary
    assert r.items["EXADV-2026-000202"].severity == "high"


def test_an_rss_2_feed_is_read_as_notices_with_the_cves_they_name():
    r = readers.read(src(new(format="rss", url="https://www.cisa.gov/cybersecurity-advisories/all.xml")),
                     fixture("cisa-advisories.excerpt.xml"), AT, LabelIndex())
    assert len(r.items) == 3 and all(i.id.startswith("RSS:") and i.kind == "advisory" for i in r.items.values())
    first = next(i for i in r.items.values() if i.title == "Swann Communications SWIFI-SE2KIC")
    assert "CVE-2026-107605" in first.stats["aliases"] and first.date and first.provenance.url.startswith("https://www.cisa.gov/")


def test_attack_enterprise_gives_its_techniques_and_leaves_out_revoked_and_deprecated_ones():
    text = fixture("enterprise-attack.excerpt.json")
    r = readers.read(src(new(format="attack-stix")), text, AT, LabelIndex())
    assert sorted(r.items) == ["T1195", "T1195.002"]  # T1066 is revoked, T1153 deprecated
    sub = r.items["T1195.002"]
    assert sub.kind == "technique" and sub.techniques == ["Initial Access"] and sub.stats["subtechnique_of"] == "T1195"
    assert sub.provenance.publisher.startswith("MITRE Enterprise ATT&CK v") and "(Citation:" not in sub.summary
    assert sub.related[0] == "https://attack.mitre.org/techniques/T1195/002"
    # only the platforms an administrator keeps
    r = readers.read(src(new(format="attack-stix", options={"platforms": ["SaaS"]})), text, AT, LabelIndex())
    assert sorted(r.items) == ["T1195"]


def test_a_csaf_advisory_a_cyclonedx_vex_and_an_osv_record_are_read_as_their_formats():
    csaf = readers.read(src(new(format="csaf")), fixture("synthetic-advisory.csaf.json"), AT, LabelIndex())
    vex = next(iter(csaf.items.values()))
    assert csaf.note == "CSAF 2.0 advisory" and vex.kind == "vex" and vex.provenance.publisher == "Quillmere Instruments PSIRT"
    assert len(csaf.items) == 2  # one item for each of the two vulnerabilities
    assert {s["status"] for s in vex.stats["statements"]} >= {"affected", "fixed"}
    cdx = readers.read(src(new(format="cyclonedx")), fixture("cyclonedx-vex.json"), AT, LabelIndex())
    assert cdx.note == "CycloneDX VEX" and any("CVE-2020-25649" in i for i in cdx.items)
    osv = readers.read(src(new(format="osv")), fixture("osv-GHSA-c2qf-rxjj-qqgw.json"), AT, LabelIndex())
    adv = osv.items["GHSA-c2qf-rxjj-qqgw"]
    assert adv.provenance.source_kind == "feed" and adv.packages[0]["name"] == "semver"  # a shared record, not one org's
    with pytest.raises(ValueError, match="not csaf"):  # the URL gave another format than the record says
        readers.read(src(new(format="csaf")), fixture("cyclonedx-vex.json"), AT, LabelIndex())


def test_a_kev_catalog_in_cisas_schema_is_configuration_only(tmp_path, monkeypatch):
    vendor = {"title": "Vendor catalog", "vulnerabilities": [{"cveID": "CVE-2026-4242", "dateAdded": "2026-10-14"}]}
    pages = {feeds.SOURCES["kev"].url: fixture("known_exploited_vulnerabilities.excerpt.json"),
             "https://vendor.example/kev.json": json.dumps(vendor)}
    monkeypatch.setattr(feeds.httpx, "get", lambda url, **kw: Resp(pages[url], 200, {"ETag": '"1"'}))
    monkeypatch.setattr(feeds, "SOURCES", dict(feeds.SOURCES))
    feeds.load([*feeds.shipped_checked(), {**feeds.check(new(id="vendor_kev", name="Vendor KEV", format="kev",
                                                             url="https://vendor.example/kev.json")), "built_in": False}])
    sig = signals.Signals(feeds.FeedCache(tmp_path / "cache"), tmp_path)
    sig.refresh_kev()
    first = json.loads(fixture("known_exploited_vulnerabilities.excerpt.json"))["vulnerabilities"][0]["cveID"]
    assert sig.kev_for([first])["source"] == "CISA KEV" and sig.kev_for(["cve-2026-4242"])["source"] == "Vendor KEV"
    assert {e["feed"] for e in sig.source_entries() if e["kind"] == "exploited"} == {"kev", "vendor_kev"}
    feeds.load(feeds.shipped_checked())  # turned off: it lists nothing any more
    sig.follow_registry()
    assert sig.kev_for(["CVE-2026-4242"]) is None


# ------------------------------------------------------------------ a new source is configuration
def test_a_new_source_in_a_supported_format_is_read_by_the_store_with_no_code(tmp_path, monkeypatch):
    jvn = new(id="jvn_test", name="JVN iPedia (test)", format="rss", url="https://jvn.example/rss/jvndb_new.rdf",
              terms="JVN's terms of use")
    sent = {}

    def get(url, **kw):
        sent[url] = kw.get("headers") or {}
        return Resp(fixture("jvndb_new_en.rdf"), 200, {"ETag": '"j"'}) if url == jvn["url"] else Resp("", 503)

    monkeypatch.setattr(feeds.httpx, "get", get)
    monkeypatch.setattr(feeds, "SOURCES", dict(feeds.SOURCES))
    feeds.load([*feeds.shipped_checked(), {**feeds.check(jvn), "built_in": False}])
    (tmp_path / "actors.yaml").write_text("actors: []\n", encoding="utf-8")
    store = intel.IntelStore(LabelIndex(), tmp_path, tmp_path / "actors.yaml")
    store.load()
    assert "EXADV-2026-000203" in store.items and store.items["EXADV-2026-000203"].provenance.extraction["source"] == "jvn_test"
    entry = next(x for x in store.sources if x["feed"] == "jvn_test")
    assert entry["format"] == "rss" and entry["terms"] == "JVN's terms of use" and entry["count"] == 3
    assert entry["concerns"] == "all" and entry["enabled"] is True
    # a source that failed is listed with why, not left out
    failed = next(x for x in store.sources if x["feed"] == "defillama_hacks")
    assert failed["stale"] is True and "503" in failed["error"]
    # turned off: what it gave leaves the store
    feeds.load(feeds.shipped_checked())
    gone = store.follow_registry()
    assert {i.id for i in gone} >= {"EXADV-2026-000203"} and "EXADV-2026-000203" not in store.items
    assert all(x["feed"] != "jvn_test" for x in store.sources)


def test_a_source_for_some_members_reaches_them_alone_and_asks_with_its_credential(tmp_path, monkeypatch):
    envelope = {"more": True, "objects": [
        {"type": "identity", "id": "identity--isac", "name": "Payments ISAC"},
        {"type": "report", "id": "report--1", "name": "Drainer kit sold to affiliates", "created_by_ref": "identity--isac",
         "published": "2026-10-14T08:00:00Z", "description": "A drainer kit targets payment processors."},
        {"type": "indicator", "id": "indicator--1", "pattern": "[x-orrery-chain-address:value = '0x" + "ab" * 20 + "']"}]}
    isac = new(id="isac_test", name="Payments ISAC", format="stix", url="https://isac.example/taxii2/collections/c1/objects/",
               concerns=["kairos"], tlp="AMBER", auth={"env": "ORRERY_SOURCE_ISAC_TEST_TOKEN", "scheme": "Bearer"},
               headers={"Accept": "application/taxii+json;version=2.1"})
    sent = []
    monkeypatch.setattr(feeds.httpx, "get", lambda url, **kw: sent.append(kw.get("headers") or {})
                        or Resp(json.dumps(envelope), 200, {"ETag": '"e"'}))
    monkeypatch.setattr(feeds, "SOURCES", dict(feeds.SOURCES))
    feeds.load([{**feeds.check(isac, known=lambda a: a == "kairos"), "built_in": False}])
    (tmp_path / "actors.yaml").write_text("actors: []\n", encoding="utf-8")
    monkeypatch.delenv("ORRERY_SOURCE_ISAC_TEST_TOKEN", raising=False)
    store = intel.IntelStore(LabelIndex(), tmp_path, tmp_path / "actors.yaml")
    store.load()
    assert sent == [] and "ORRERY_SOURCE_ISAC_TEST_TOKEN is not set" in store.errors[0]  # nothing sent without it
    monkeypatch.setenv("ORRERY_SOURCE_ISAC_TEST_TOKEN", "t0k3n-value")
    store.load()
    assert sent[-1]["Authorization"] == "Bearer t0k3n-value" and sent[-1]["Accept"].startswith("application/taxii+json")
    (it,) = [i for i in store.items.values() if i.kind == "report"]
    entry = next(x for x in store.sources if x["feed"] == "isac_test")
    assert "t0k3n" not in json.dumps(entry) and entry["concerns"] == {"members": 1}
    assert "first page" in entry["note"]  # the collection has more: said, not hidden
    assert it.provenance.tlp == "AMBER" and it.addresses == ["0x" + "ab" * 20]
    # its records reach the members it concerns alone, whatever its TLP would give
    members = ["organization:kairos", "organization:other"]
    pol = commons.audience_policy({"needs": []}, members, {"kairos": members[0], "other": members[1]},
                                  relationships=relationships.shipped(), concerns=feeds.concerns(),
                                  dependents=lambda t: {"other"})
    (rec,) = commons.records_from_items([it], pol)
    assert rec.audience == ["organization:kairos"] and rec.restricted
    assert rec.decision.via["organization:kairos"] == ["source:isac_test"]
