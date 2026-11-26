"""What each source format becomes (``feeds.FORMATS``, those whose items are shared records): ``read`` turns what a
source gave into items. Each item keeps the source it came from (``provenance.extraction.source``: a source that
concerns some members only reaches them alone) and carries at least the source's TLP. A reader that finds nothing
usable raises, so the last good copy stays (``feeds.FeedCache``) and the source says why.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field

import yaml

from risk_triage import sources
from risk_triage.model import Item, sha256_text

from . import formats
from . import tlp as TLP


@dataclass
class Read:
    items: dict[str, Item]
    kind: str  # what the sources list says it gives
    count: int
    note: str = ""
    addresses: list[str] = field(default_factory=list)  # an address list's addresses, for the globe's ``cluster``
    cluster: str | None = None


def _aadapt(src, text: str, at: str, labels) -> Read:
    items = sources.from_aadapt(yaml.safe_load(text), text, at)
    return Read({i.id: i for i in items}, "technique", len(items))


def _defillama(src, text: str, at: str, labels) -> Read:
    rows = json.loads(text)
    if not isinstance(rows, list) or not rows:
        raise ValueError("the feed returned nothing usable")
    classes, incidents = sources.from_defillama(rows, text, labels.find_by_name_prefix, at)
    return Read({i.id: i for i in classes + incidents}, "incident", len(rows),
                note=f"{len(classes)} incident classes, {len(incidents)} notable incidents drawn")


def _addresses(src, text: str, at: str, labels) -> Read:
    o = src.options
    it = sources.from_address_list(text, at, item=o["item"], title=o["title"], publisher=o["publisher"], url=src.url,
                                   summary=o.get("summary") or "", severity=o.get("severity"),
                                   targets=o.get("targets") or [], actors=o.get("actors") or [],
                                   published=o.get("published"))
    if not it.addresses:
        raise ValueError("the source lists no address")
    return Read({it.id: it}, "ioc", len(it.addresses), addresses=it.addresses, cluster=o.get("cluster"))


def _rss(src, text: str, at: str, labels) -> Read:
    items = sources.from_rss(text, at, url=src.url, publisher=src.options.get("publisher"))
    cves = len({c for i in items for c in i.stats.get("aliases") or []})
    return Read({i.id: i for i in items}, "advisory", len(items), note=f"{len(items)} entries naming {cves} CVEs")


def _stix(src, text: str, at: str, labels) -> Read:
    doc = json.loads(text)
    note = ""
    if isinstance(doc, dict) and doc.get("type") != "bundle" and isinstance(doc.get("objects"), list):
        if doc.get("more"):  # a TAXII 2.1 envelope with further pages: said, not hidden
            note = "the collection has more objects than its first page; Orrery reads the first page"
        doc = {"type": "bundle", "id": f"bundle--{sha256_text(src.url)[:32]}", "objects": doc["objects"]}
    if formats.detect(doc) != "STIX 2.1" or not doc.get("objects"):
        raise ValueError("not a STIX 2.1 bundle with objects")
    it = sources.from_stix_bundle(doc, text, at)
    it.provenance.url = it.provenance.url or src.page or src.url
    it.stats["standard"] = formats.standard("STIX 2.1", "parsed")
    return Read({it.id: it}, "report", len(doc["objects"]), note=note or f"{len(doc['objects'])} STIX objects")


def _attack(src, text: str, at: str, labels) -> Read:
    items = sources.from_attack(json.loads(text), text, at, src.options.get("platforms"))
    return Read({i.id: i for i in items}, "technique", len(items),
                note=f"{len(items)} techniques (revoked and deprecated ones are left out)")


def _document(*expected: str):
    """One document in a standard format at the URL, read as ``formats.parse_document`` reads an upload."""
    def read(src, text: str, at: str, labels) -> Read:
        fmt, items = formats.parse_document(f"{src.name}.json", text.encode("utf-8"))
        if fmt not in expected:
            raise ValueError(f"the URL gave a {fmt} document, not {src.format}")
        for it in items:
            it.provenance.url = it.provenance.url or src.page or src.url
            it.provenance.fetched_at = at or it.provenance.fetched_at
        return Read({i.id: i for i in items}, items[0].kind if items else "vex", len(items), note=fmt)
    return read


def _osv(src, text: str, at: str, labels) -> Read:
    doc = json.loads(text)
    recs = doc.get("vulns") if isinstance(doc, dict) and isinstance(doc.get("vulns"), list) else doc
    recs = recs if isinstance(recs, list) else [recs]
    items = []
    for v in recs:
        if formats.detect(v) != "OSV":
            raise ValueError("not an OSV record")
        it = sources.from_osv(v, at)
        # fetched for the community, not for one organization's packages: a shared record like any public one
        it.provenance.source_kind = "feed"
        it.stats["standard"] = formats.standard("OSV", "parsed")
        items.append(it)
    return Read({i.id: i for i in items}, "advisory", len(items))


READERS = {"aadapt": _aadapt, "defillama-hacks": _defillama, "addresses": _addresses, "rss": _rss, "stix": _stix,
           "attack-stix": _attack, "csaf": _document("CSAF 2.0 VEX", "CSAF 2.0 advisory"),
           "cyclonedx": _document("CycloneDX VEX", "CycloneDX SBOM"), "osv": _osv}


def read(src, text: str, fetched_at: str, labels) -> Read:
    """What ``src`` gave, as items that keep their source and carry at least its TLP. Raises when nothing is usable."""
    r = READERS[src.format](src, text, fetched_at, labels)
    if not r.items:
        raise ValueError("the source gave nothing usable")
    for it in r.items.values():
        it.provenance.extraction = {**(it.provenance.extraction or {}), "source": src.name}
        it.provenance.tlp = TLP.strictest([it.provenance.tlp or "CLEAR", src.tlp])
    return r
