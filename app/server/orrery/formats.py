"""Uploaded information in the standard format it fits, and what no standard carries kept as facts.

A document that is already in a standard format is read as that format (``parse_document``): CSAF 2.0 (VEX or an
advisory's product status), CycloneDX (VEX, or an SBOM), OpenVEX, STIX 2.1, OSV, CACAO 2.0. A text that is not
(a post-mortem, a vendor notice) is read by the model, which also says which standard it fits and how its parts
map onto it (``classified``); what it states that no field of that standard carries is kept as structured facts,
and indicators other than chain addresses (domains, IPs, hashes, accounts) as typed indicators, not dropped.

Every item says how it maps (``stats.standard``): the format, the row of the standards list it belongs to, how
that was established (parsed, or classified by the model), which field went where, and the facts kept outside.
The item's view shows it, and the standards list links each row to the documents ingested in its format.
"""
from __future__ import annotations

import json
import re

from risk_triage import sources
from risk_triage.model import Item, Provenance, sha256_text

# format -> the row of the standards list (standards_map.ROWS) it belongs to
ROW = {"CSAF 2.0 VEX": "vex", "CSAF 2.0 advisory": "vex", "CycloneDX VEX": "vex", "CycloneDX SBOM": "sbom",
       "OpenVEX": "vex", "STIX 2.1": "stix", "OSV": "cve", "CACAO 2.0": "cacao"}

# which part of each format Orrery reads, and as what
FIELDS = {
    "CSAF 2.0 VEX": [("vulnerability", "/vulnerabilities[]/cve or ids[]"), ("product and version", "/product_tree (purl)"),
                     ("status", "/vulnerabilities[]/product_status"), ("justification", "/vulnerabilities[]/flags[]/label"),
                     ("publisher", "/document/publisher/name"), ("TLP", "/document/distribution/tlp/label")],
    "CycloneDX VEX": [("vulnerability", "vulnerabilities[].id"), ("product and version", "vulnerabilities[].affects[].ref"),
                      ("status", "vulnerabilities[].analysis.state"), ("justification", "vulnerabilities[].analysis.justification"),
                      ("publisher", "metadata.supplier.name"), ("TLP", "metadata.distributionConstraints.tlp")],
    "CycloneDX SBOM": [("product", "metadata.component"), ("packages", "components[].name / version / purl"),
                       ("services", "services[]"), ("dependencies", "dependencies[]")],
    "OpenVEX": [("vulnerability", "statements[].vulnerability.name"), ("product and version", "statements[].products[].@id"),
                ("status", "statements[].status"), ("justification", "statements[].justification"), ("publisher", "author")],
    "STIX 2.1": [("title and summary", "report.name / description"), ("addresses", "indicator.pattern"),
                 ("vulnerabilities", "vulnerability.name"), ("techniques", "attack-pattern.external_references"),
                 ("actors", "threat-actor / intrusion-set"), ("TLP", "object_marking_refs")],
    "OSV": [("advisory", "id / aliases"), ("packages and versions", "affected[].package / ranges"),
            ("severity", "database_specific.severity"), ("CWE", "database_specific.cwe_ids"), ("remedy", "details (Patches)")],
    "CACAO 2.0": [("playbook", "name / description"), ("kind", "playbook_types"), ("steps", "workflow"),
                  ("TLP", "data_marking_definitions (marking-tlp)")],
}

# what the model may name for a text (anything else is "none": the text fits no standard, and stays facts)
CLASSIFIABLE = ("STIX 2.1", "CSAF 2.0 advisory", "OSV", "CACAO 2.0")


def standard(fmt: str | None, how: str, fields=None, facts=None) -> dict:
    """How an item maps onto a standard: inside (all of it fits), partial (facts kept outside), outside (no standard)."""
    fields = [{"field": f, "as": a} for f, a in (fields if fields is not None else FIELDS.get(fmt or "", []))]
    facts = list(facts or [])
    fit = "outside" if not fmt else "partial" if facts else "inside"
    return {"format": fmt, "row": ROW.get(fmt or ""), "how": how, "fit": fit, "fields": fields, "facts": facts}


def detect(doc) -> str | None:
    """The standard a JSON document is in, by its shape; None when it is in none of them."""
    if not isinstance(doc, dict):
        return None
    cat = str((doc.get("document") or {}).get("category", ""))
    if cat.startswith("csaf"):
        return "CSAF 2.0 VEX" if cat == "csaf_vex" else "CSAF 2.0 advisory"
    if doc.get("bomFormat") == "CycloneDX":
        return "CycloneDX VEX" if doc.get("vulnerabilities") else "CycloneDX SBOM"
    if "openvex" in str(doc.get("@context", "")).lower():
        return "OpenVEX"
    if doc.get("type") == "bundle" and isinstance(doc.get("objects"), list):
        return "STIX 2.1"
    if doc.get("type") == "playbook" and str(doc.get("spec_version", "")).startswith("cacao"):
        return "CACAO 2.0"
    if isinstance(doc.get("id"), str) and (doc.get("affected") or doc.get("aliases") is not None) and doc.get("modified"):
        return "OSV"
    return None


def parse_document(name: str, data: bytes) -> tuple[str, list[Item]]:
    """A document in a standard format, as items that say how they map. ValueError when it is in none."""
    try:
        text = data.decode("utf-8")
        doc = json.loads(text)
    except Exception as e:
        raise ValueError(f"{name}: not JSON ({e})") from e
    fmt = detect(doc)
    at = sources.now_iso()
    if fmt in ("CSAF 2.0 VEX", "CSAF 2.0 advisory"):
        items = sources.from_csaf_vex(doc, text, at)
    elif fmt == "CycloneDX VEX":
        items = sources.from_cyclonedx_vex(doc, text, at)
    elif fmt == "CycloneDX SBOM":
        items = [_sbom(doc, text, at)]
    elif fmt == "OpenVEX":
        items = sources.from_openvex(doc, text, at)
    elif fmt == "STIX 2.1":
        items = [sources.from_stix_bundle(doc, text, at)]
    elif fmt == "OSV":
        it = sources.from_osv(doc, at)
        # uploaded for the community, not fetched for one organization's packages: shared like any document
        it.provenance.source_kind, it.provenance.tlp = "upload", sources.DEFAULT_DOCUMENT_TLP
        items = [it]
    elif fmt == "CACAO 2.0":
        items = [_playbook(doc, text, at)]
    else:
        raise ValueError(f"{name}: not a document in a standard format this reads (CSAF 2.0, CycloneDX, OpenVEX, "
                         "STIX 2.1, OSV, CACAO 2.0); upload it as a report to have it read and classified")
    for it in items:
        it.stats["standard"] = standard(fmt, "parsed")
    return fmt, items


def _sbom(doc: dict, text: str, at: str) -> Item:
    comp = (doc.get("metadata") or {}).get("component") or {}
    pkgs = [{"name": c.get("name"), "version": c.get("version"), **sources._purl_parts(c.get("purl"))}
            for c in doc.get("components") or [] if c.get("name")]
    publisher = ((doc.get("metadata") or {}).get("supplier") or (doc.get("metadata") or {}).get("manufacturer") or {}).get("name") \
        or comp.get("name") or "unknown publisher"
    title = f"{comp.get('name') or 'software'} SBOM: {len(pkgs)} components"
    return Item(
        id=f"SBOM:{doc.get('serialNumber') or sha256_text(text)[:12]}", kind="sbom", title=title,
        summary=f"CycloneDX {doc.get('specVersion') or ''} SBOM by {publisher}: {len(pkgs)} components, "
                f"{len(doc.get('services') or [])} services".strip(),
        provenance=Provenance("upload", publisher, None, at, sha256_text(text),
                              tlp=sources.document_tlp(((doc.get("metadata") or {}).get("distributionConstraints") or {}).get("tlp")),
                              extraction={"method": "parsed", "format": "CycloneDX SBOM"}),
        packages=pkgs, stats={"services": [s.get("name") for s in doc.get("services") or [] if s.get("name")][:40]})


def _playbook(doc: dict, text: str, at: str) -> Item:
    marks = doc.get("data_marking_definitions") or {}
    tlp = next((str(m.get("tlpv2_level") or m.get("tlp_level") or "") for m in (marks.values() if isinstance(marks, dict) else marks)
                if isinstance(m, dict) and m.get("type") == "marking-tlp"), "")
    steps = doc.get("workflow") or {}
    names = [s.get("name") for s in (steps.values() if isinstance(steps, dict) else steps) if isinstance(s, dict) and s.get("name")]
    return Item(
        id=f"CACAO:{doc.get('id') or sha256_text(text)[:12]}", kind="playbook", title=doc.get("name") or "CACAO playbook",
        summary=(doc.get("description") or "") + (f" Steps: {'; '.join(names[:12])}." if names else ""),
        provenance=Provenance("upload", str(doc.get("created_by") or "playbook author"), None, at, sha256_text(text),
                              tlp=sources.document_tlp(tlp), extraction={"method": "parsed", "format": "CACAO 2.0"}),
        stats={"playbook_types": doc.get("playbook_types") or [], "steps": len(names)})


# ---------------------------------------------------------------- texts the model reads


def classified(res: dict, text: str) -> dict:
    """The model's reading of a text as ``stats`` for its item: the standard it fits (one this reads, else none),
    how the fields map, the indicators that literally appear in the text (every type, not only addresses) and the
    facts no standard field carries."""
    st = res.get("standard") if isinstance(res.get("standard"), dict) else {}
    fmt = str(st.get("format") or "")
    fmt = next((f for f in CLASSIFIABLE if f.lower() == fmt.lower()), None)
    maps = [(str(m.get("field") or "")[:60], str(m.get("as") or "")[:80]) for m in st.get("maps") or []
            if isinstance(m, dict) and m.get("field")][:20]
    low = text.lower()
    seen, indicators = set(), []
    for i in res.get("indicators") or []:
        v = str((i or {}).get("value") or "").strip() if isinstance(i, dict) else ""
        if v and v.lower() in low and v.lower() not in seen:  # only what the report itself says
            seen.add(v.lower())
            indicators.append({"type": str(i.get("type") or "other")[:20], "value": v[:300]})
    facts = [{"what": str(f.get("what") or "")[:120], "value": str(f.get("value") or "")[:400]}
             for f in res.get("facts") or [] if isinstance(f, dict) and (f.get("what") or f.get("value"))][:30]
    out = standard(fmt, "classified by the model", maps if fmt else [], facts)
    if fmt == "CSAF 2.0 advisory":
        out["row"] = "cve"  # a vendor's notice about a vulnerability, not product statements read from a document
    out["why"] = str(st.get("why") or "")[:400]
    return {"standard": out, "indicators": indicators[:100],
            "vulnerabilities": sorted(set(re.findall(r"\b(?:CVE-\d{4}-\d{4,}|GHSA(?:-[a-z0-9]{4}){3})\b", text)))[:40]}


def stix_pattern(kind: str, value: str) -> str | None:
    """A typed indicator as a STIX 2.1 pattern; a chain address as the custom observable ``x-orrery-chain-address``
    (STIX has none for it); None for a type STIX has no observable for (it stays a fact)."""
    v = str(value).replace("\\", "\\\\").replace("'", "\\'")
    k = str(kind or "").lower()
    if k == "address" or re.fullmatch(r"0x[0-9a-fA-F]{40}", value):
        return f"[x-orrery-chain-address:value = '{v.lower()}']"
    if k == "ip":
        return f"[{'ipv6-addr' if ':' in value else 'ipv4-addr'}:value = '{v}']"
    if k == "domain":
        return f"[domain-name:value = '{v}']"
    if k == "url":
        return f"[url:value = '{v}']"
    if k == "hash":
        algo = {32: "MD5", 40: "SHA-1", 64: "SHA-256"}.get(len(value))
        return f"[file:hashes.'{algo}' = '{v}']" if algo else None
    if k == "account":
        return f"[user-account:account_login = '{v}']"
    return None


def ingested(items, may_see=lambda it: True) -> dict[str, list[dict]]:
    """Row of the standards list -> the documents and reports ingested in that row's format (what this viewer may see)."""
    out: dict[str, list[dict]] = {}
    for it in items:
        st = (it.stats or {}).get("standard") if isinstance(it.stats, dict) else None
        if not st or not st.get("row") or not may_see(it):
            continue
        lst = out.setdefault(st["row"], [])
        if len(lst) < 12:
            lst.append({"kind": "item", "id": it.id, "title": f"ingested: {it.title} · {st['format']} ({st['how']})", "ref": it.id})
    return out
