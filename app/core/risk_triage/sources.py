"""Normalizers from public sources into ``Item``.

Fetching is left to the caller (it decides caching and freshness); these
functions only turn a source's own format into items and keep the provenance:
who published it, where it came from, when it was fetched, and its hash.
"""
from __future__ import annotations

import re
import time
from collections import defaultdict
from datetime import datetime, timezone

from .model import Item, Provenance, sha256_text


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _clean(html: str) -> str:
    t = re.sub(r"<br\s*/?>|</li>|</p>", "\n", html or "")
    t = re.sub(r"<[^>]+>", " ", t)
    t = re.sub(r"[ \t]+", " ", t)
    return re.sub(r"\n\s*\n+", "\n", t).strip()


# ------------------------------------------------------------------ AADAPT
def from_aadapt(doc: dict, raw_text: str, fetched_at: str | None = None) -> list[Item]:
    m = doc["matrices"][0]
    tactics = {t["id"]: t["name"] for t in m.get("tactics", [])}
    version = doc.get("version")
    items = []
    for t in m["techniques"]:
        tid = t["id"]
        desc = _clean(t.get("description", ""))
        refs = [r.get("url") for r in t.get("references") or [] if isinstance(r, dict) and r.get("url")]
        items.append(
            Item(
                id=tid,
                kind="technique",
                title=t["name"],
                summary=desc[:1400],
                provenance=Provenance(
                    source_kind="feed",
                    publisher=f"MITRE AADAPT v{version}",
                    url=f"https://aadapt.mitre.org/techniques/{tid.split('.')[0]}/",
                    fetched_at=fetched_at or now_iso(),
                    content_sha256=sha256_text(raw_text),
                ),
                techniques=[tactics.get(x, x) for x in t.get("tactics") or []],
                related=refs[:5],
            )
        )
    return items


# --------------------------------------------------------------- DeFiLlama
def from_defillama(rows: list[dict], raw_text: str, resolve_names, fetched_at: str | None = None,
                   since_years: float = 3.0) -> tuple[list[Item], list[Item]]:
    """Returns (incident classes, individual incidents worth drawing).

    An incident class groups incidents by technique, which is the level at
    which a failure pattern can be matched to a user's component.
    """
    fetched = fetched_at or now_iso()
    h = sha256_text(raw_text)
    cutoff = time.time() - since_years * 365 * 86400
    by_tech: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        by_tech[r.get("technique") or "Unknown"].append(r)
    classes = []
    for tech, rs in by_tech.items():
        if tech == "Unknown":
            continue
        recent = [r for r in rs if (r.get("date") or 0) >= cutoff]
        total = sum(r.get("amount") or 0 for r in rs)
        recent_total = sum(r.get("amount") or 0 for r in recent)
        top = sorted(rs, key=lambda r: -(r.get("amount") or 0))[:4]
        cls = sorted({r.get("classification") for r in rs if r.get("classification")})
        slug = re.sub(r"[^a-z0-9]+", "-", tech.lower()).strip("-")
        classes.append(
            Item(
                id=f"INC:{slug}",
                kind="incident-class",
                title=tech,
                summary=(
                    f"{len(rs)} recorded incidents ({len(recent)} in the last {since_years:g} years), "
                    f"${total/1e6:,.1f}M total. Class: {', '.join(cls)}. Largest: "
                    + "; ".join(f"{r['name']} ({_d(r.get('date'))}, ${(r.get('amount') or 0)/1e6:,.1f}M)" for r in top)
                ),
                provenance=Provenance("feed", "DeFiLlama hacks dataset", "https://defillama.com/hacks", fetched, h),
                loss_usd=total,
                stats={"count": len(rs), "recent": len(recent), "recentLoss": recent_total, "classification": cls},
            )
        )
    # individual incidents: recent, large, or naming an entity on the globe
    incidents = []
    for r in rows:
        date = r.get("date") or 0
        amount = r.get("amount") or 0
        targets = resolve_names(r.get("name") or "")
        # an incident at a known entity in the last 30 days is drawn whatever its size: it may be happening at
        # something an organization depends on (the fast path matches it at once)
        notable = ((date >= cutoff and amount >= 20e6) or (targets and date >= cutoff and amount >= 1e6) or amount >= 150e6
                   or (targets and date >= time.time() - 30 * 86400))
        if not notable:
            continue
        slug = re.sub(r"[^a-z0-9]+", "-", (r.get("name") or "").lower()).strip("-")
        incidents.append(
            Item(
                id=f"HACK:{slug}-{_d(date)}",
                kind="incident",
                title=f"{r.get('name')} — {r.get('technique') or r.get('classification')}",
                summary=f"{r.get('classification')} / {r.get('technique')} on {', '.join(r.get('chain') or [])}; target type {r.get('targetType')}; loss ${amount/1e6:,.1f}M"
                + (" (bridge)" if r.get("bridgeHack") else ""),
                provenance=Provenance(
                    "feed", "DeFiLlama hacks dataset",
                    f"https://defillama.com/protocol/{r['defillamaId']}" if r.get("defillamaId") else "https://defillama.com/hacks",
                    fetched, h, published_at=_d(date),
                ),
                targets=targets,
                date=_d(date),
                loss_usd=amount,
                related=[f"INC:{re.sub(r'[^a-z0-9]+', '-', (r.get('technique') or '').lower()).strip('-')}"],
                stats={"chain": r.get("chain"), "targetType": r.get("targetType"), "bridge": r.get("bridgeHack"),
                       "classification": r.get("classification"), "technique": r.get("technique")},
            )
        )
    return classes, incidents


def _d(ts) -> str:
    try:
        return datetime.fromtimestamp(int(ts), timezone.utc).strftime("%Y-%m-%d")
    except Exception:
        return "?"


# ------------------------------------------------------------ address lists
ADDRESS = re.compile(r"0x[0-9a-fA-F]{40}")


def from_address_list(text: str, fetched_at: str | None = None, *, item: str, title: str, publisher: str, url: str,
                      summary: str = "", severity: str | None = None, targets=(), actors=(),
                      published: str | None = None) -> Item:
    """A text or a page whose Ethereum addresses form one indicator list (a sanctions list, an agency's notice).
    ``title`` may say ``{count}``: how many addresses it lists."""
    addrs = sorted({a.lower() for a in ADDRESS.findall(text or "")})
    return Item(
        id=item, kind="ioc", title=title.format(count=len(addrs)), summary=summary,
        provenance=Provenance("feed", publisher, url, fetched_at or now_iso(), sha256_text(text), published_at=published),
        severity=severity, addresses=addrs, targets=list(targets), actors=list(actors),
    )


# --------------------------------------------------------------------- OSV
SEV = {"CRITICAL": "critical", "HIGH": "high", "MODERATE": "medium", "MEDIUM": "medium", "LOW": "low"}
_IDENT = re.compile(r"`([A-Za-z_][\w.]*)(?:\(\))?`")


CAMEL_STOP = {"OpenZeppelin", "JavaScript", "TypeScript", "GitHub", "NodeJS", "PyPI", "WebSocket", "PostgreSQL", "MongoDB", "GraphQL"}


def advisory_modules(text: str, title: str = "") -> list[str]:
    """Identifiers an advisory names in code spans (e.g. `ECDSA.recover`) or as
    CamelCase type names in its title (e.g. TransparentUpgradeableProxy)."""
    out: list[str] = []
    for tok in re.findall(r"\b[A-Z][a-z0-9]+(?:[A-Z][a-z0-9]*){2,}\b", title or ""):
        if tok not in CAMEL_STOP and tok not in out:
            out.append(tok)
    for m in _IDENT.finditer(text or ""):
        tok = m.group(1)
        if len(tok) < 4 or tok.lower() in {"true", "false", "null", "bytes", "address", "uint256", "abi.decode"}:
            continue
        if re.fullmatch(r"[a-z]+", tok) and "(" not in m.group(0):
            continue  # plain lowercase words are usually package names, not API surface
        if tok not in out:
            out.append(tok)
    return out[:12]


def from_osv(v: dict, fetched_at: str | None = None) -> Item:
    sev = (v.get("database_specific") or {}).get("severity")
    if v["id"].startswith("MAL-"):
        sev = "CRITICAL"
    pkgs = []
    for a in v.get("affected") or []:
        p = a.get("package") or {}
        pkgs.append({"ecosystem": p.get("ecosystem"), "name": p.get("name"), "ranges": a.get("ranges") or [], "versions": a.get("versions") or []})
    details = v.get("details") or ""
    refs = [r.get("url") for r in v.get("references") or []]
    remedy = ""
    m = re.search(r"#+\s*Patches\s*\n+(.+?)(?:\n#+|\Z)", details, re.S)
    if m:
        remedy = re.sub(r"\s+", " ", m.group(1)).strip()[:400]
    return Item(
        id=v["id"],
        kind="advisory",
        title=v.get("summary") or v["id"],
        summary=re.sub(r"\s+", " ", details)[:1600],
        provenance=Provenance(
            "advisory-db", "OSV.dev (" + ", ".join(sorted({p["ecosystem"] or "?" for p in pkgs})) + ")",
            f"https://osv.dev/vulnerability/{v['id']}", fetched_at or now_iso(), sha256_text(str(v)),
            published_at=(v.get("published") or "")[:10],
        ),
        severity=SEV.get(str(sev).upper(), None),
        packages=pkgs,
        modules=advisory_modules(v.get("summary", "") + "\n" + details, v.get("summary", "")),
        remedy=remedy,
        related=[a for a in v.get("aliases") or []] + refs[:4],
        date=(v.get("published") or "")[:10],
        # when OSV last changed it (to the second), and the references it types as evidence of exploitation (OSV's
        # EVIDENCE: "a proof of concept or exploit"), which set an act-by (``deadline``)
        stats={"cwe": (v.get("database_specific") or {}).get("cwe_ids") or [], "aliases": v.get("aliases") or [],
               "modified": v.get("modified"),
               "exploit_refs": [r.get("url") for r in v.get("references") or [] if r.get("type") == "EVIDENCE" and r.get("url")][:5]},
    )


# ------------------------------------------------- GitHub security advisories (webhook)
GH_ECOSYSTEMS = {"npm": "npm", "pip": "PyPI", "go": "Go", "rust": "crates.io", "maven": "Maven", "nuget": "NuGet",
                 "rubygems": "RubyGems", "composer": "Packagist", "pub": "Pub", "swift": "SwiftURL", "erlang": "Hex",
                 "actions": "GitHub Actions"}


def github_range(spec: str) -> tuple[list[dict], list[str]]:
    """A GitHub ``vulnerable_version_range`` (``>= 1.0.0, < 1.2.3``, ``<= 2.0``, ``= 1.4.2``) as OSV events and
    exact versions."""
    events, versions, lower = [], [], None
    for part in [x.strip() for x in str(spec or "").split(",") if x.strip()]:
        m = re.match(r"(>=|<=|>|<|=)?\s*v?(\S+)", part)
        if not m:
            continue
        op, v = m.group(1) or "=", m.group(2)
        if op in (">=", ">"):
            lower = v
        elif op == "<":
            events += [{"introduced": lower or "0"}, {"fixed": v}]
            lower = "done"
        elif op == "<=":
            events += [{"introduced": lower or "0"}, {"last_affected": v}]
            lower = "done"
        else:
            versions.append(v)
    if lower not in (None, "done"):
        events.append({"introduced": lower})
    return events, versions


def from_github_advisory(adv: dict, fetched_at: str | None = None) -> Item:
    """A GitHub security advisory (the ``security_advisory`` or ``repository_advisory`` object of a webhook
    delivery) as an advisory item in OSV's terms: affected packages with their ranges, aliases, severity."""
    gid = adv.get("ghsa_id") or next((i.get("value") for i in adv.get("identifiers") or [] if i.get("type") == "GHSA"), None)
    if not gid:
        raise ValueError("the advisory has no GHSA id")
    aliases = sorted({i.get("value") for i in adv.get("identifiers") or [] if i.get("value") and i.get("value") != gid}
                     | ({adv["cve_id"]} if adv.get("cve_id") else set()))
    pkgs = []
    for v in adv.get("vulnerabilities") or []:
        p = v.get("package") or {}
        events, versions = github_range(v.get("vulnerable_version_range") or "")
        fixed = (v.get("first_patched_version") or {}).get("identifier") or v.get("patched_versions")
        if fixed and not any("fixed" in e for e in events):
            events = (events or [{"introduced": "0"}]) + [{"fixed": str(fixed).split(",")[0].strip()}]
        pkgs.append({"ecosystem": GH_ECOSYSTEMS.get(str(p.get("ecosystem")).lower(), p.get("ecosystem")),
                     "name": p.get("name"), "ranges": [{"type": "ECOSYSTEM", "events": events}] if events else [],
                     "versions": versions})
    details = adv.get("description") or ""
    refs = [r.get("url") if isinstance(r, dict) else str(r) for r in adv.get("references") or []]
    published = adv.get("published_at") or ""
    return Item(
        id=gid, kind="advisory", title=adv.get("summary") or gid, summary=re.sub(r"\s+", " ", details)[:1600],
        provenance=Provenance("advisory-db", "GitHub Security Advisories (webhook)", adv.get("html_url")
                              or f"https://github.com/advisories/{gid}", fetched_at or now_iso(), sha256_text(str(adv)),
                              published_at=published[:10] or None),
        severity=SEV.get(str(adv.get("severity") or "").upper()), packages=pkgs,
        modules=advisory_modules((adv.get("summary") or "") + " " + details, adv.get("summary") or ""),
        related=aliases + [r for r in refs if r][:4], date=published[:10] or None,
        stats={"cwe": [c.get("cwe_id") for c in adv.get("cwes") or [] if isinstance(c, dict)], "aliases": aliases,
               "modified": adv.get("updated_at"), "withdrawn": adv.get("withdrawn_at")},
    )


# ------------------------------------------------- supplier statements (VEX)
VEX_STATUS = {
    # CSAF product_status keys
    "known_not_affected": "not_affected", "known_affected": "affected", "fixed": "fixed",
    "under_investigation": "under_investigation", "first_fixed": "fixed", "recommended": "fixed",
    # CycloneDX analysis.state values
    "not_affected": "not_affected", "false_positive": "not_affected", "exploitable": "affected",
    "resolved": "fixed", "resolved_with_pedigree": "fixed", "in_triage": "under_investigation",
}


def _purl_parts(purl: str | None) -> dict:
    """pkg:npm/%40scope/name@1.2.3 -> {ecosystem, name, version}."""
    m = re.match(r"pkg:([^/]+)/(.+?)(?:@([^?#]+))?(?:[?#].*)?$", purl or "")
    if not m:
        return {}
    eco = {"npm": "npm", "pypi": "PyPI", "golang": "Go", "cargo": "crates.io", "maven": "Maven"}.get(m.group(1), m.group(1))
    name = m.group(2).replace("%40", "@")
    return {"ecosystem": eco, "name": name, "version": m.group(3)}


# a document without a TLP of its own is shared with the community's members, not beyond (TLP:GREEN), as an
# uploaded STIX bundle without a marking is
DEFAULT_DOCUMENT_TLP = "GREEN"
# TLP 1.0 labels (CSAF 2.0) and CycloneDX's spelling, as TLP 2.0 labels
_TLP_NAMES = {"WHITE": "CLEAR", "CLEAR": "CLEAR", "GREEN": "GREEN", "AMBER": "AMBER", "AMBER+STRICT": "AMBER+STRICT",
              "AMBER_AND_STRICT": "AMBER+STRICT", "RED": "RED"}


def document_tlp(label: str | None) -> str:
    """A document's own TLP label as a TLP 2.0 label; without one (or with one that is not a TLP label), GREEN."""
    return _TLP_NAMES.get(str(label or "").upper().removeprefix("TLP:").strip(), DEFAULT_DOCUMENT_TLP)


def from_csaf_vex(doc: dict, raw_text: str, fetched_at: str | None = None) -> list[Item]:
    """CSAF 2.0 (csaf_vex profile, or an advisory's product status) -> one item per vulnerability with its product
    statements, under the document's own TLP (``/document/distribution/tlp/label``)."""
    names: dict[str, dict] = {}

    def walk(branches):
        for b in branches or []:
            fpn = b.get("product")
            if fpn:
                helper = fpn.get("product_identification_helper") or {}
                names[fpn["product_id"]] = {"name": fpn.get("name"), **_purl_parts(helper.get("purl"))}
            walk(b.get("branches"))

    tree = doc.get("product_tree") or {}
    for fpn in tree.get("full_product_names") or []:
        helper = fpn.get("product_identification_helper") or {}
        names[fpn["product_id"]] = {"name": fpn.get("name"), **_purl_parts(helper.get("purl"))}
    walk(tree.get("branches"))
    meta = doc.get("document") or {}
    publisher = (meta.get("publisher") or {}).get("name") or "unknown publisher"
    tracking = (meta.get("tracking") or {}).get("id") or ""
    tlp = document_tlp(((meta.get("distribution") or {}).get("tlp") or {}).get("label"))
    items = []
    for v in doc.get("vulnerabilities") or []:
        vid = v.get("cve") or next((i.get("text") for i in v.get("ids") or []), None) or "unknown"
        flags = {pid: f.get("label") for f in v.get("flags") or [] for pid in f.get("product_ids") or []}
        threats = {pid: t.get("details") for t in v.get("threats") or [] for pid in t.get("product_ids") or []}
        statements = []
        for key, pids in (v.get("product_status") or {}).items():
            st = VEX_STATUS.get(key)
            if not st:
                continue
            for pid in pids:
                statements.append({"product": names.get(pid, {}).get("name") or pid, **names.get(pid, {}),
                                   "status": st, "justification": flags.get(pid) or threats.get(pid) or ""})
        items.append(_vex_item(vid, statements, publisher, tracking, "CSAF 2.0 VEX", raw_text, fetched_at, meta.get("title"), tlp))
    return items


def from_cyclonedx_vex(doc: dict, raw_text: str, fetched_at: str | None = None) -> list[Item]:
    refs = {}
    for c in doc.get("components") or []:
        refs[c.get("bom-ref")] = {"name": c.get("name"), "version": c.get("version"), **_purl_parts(c.get("purl"))}
    publisher = ((doc.get("metadata") or {}).get("supplier") or (doc.get("metadata") or {}).get("manufacturer") or {}).get("name") \
        or "unknown publisher"
    # CycloneDX 1.6: metadata.distributionConstraints.tlp
    tlp = document_tlp(((doc.get("metadata") or {}).get("distributionConstraints") or {}).get("tlp"))
    items = []
    for v in doc.get("vulnerabilities") or []:
        a = v.get("analysis") or {}
        st = VEX_STATUS.get(a.get("state", ""), "under_investigation")
        statements = []
        for af in v.get("affects") or []:
            ref = af.get("ref", "")
            info = refs.get(ref) or _purl_parts(ref) or {"name": ref}
            statements.append({"product": info.get("name") or ref, **info, "status": st,
                               "justification": a.get("justification") or a.get("detail") or ""})
        items.append(_vex_item(v.get("id") or "unknown", statements, publisher, doc.get("serialNumber") or "",
                               "CycloneDX VEX", raw_text, fetched_at, None, tlp))
    return items


def from_openvex(doc: dict, raw_text: str, fetched_at: str | None = None) -> list[Item]:
    """OpenVEX -> one item per vulnerability with its product statements (OpenVEX has no TLP: GREEN)."""
    by_vuln: dict[str, list[dict]] = defaultdict(list)
    for st in doc.get("statements") or []:
        v = st.get("vulnerability") or {}
        vid = (v.get("name") or v.get("@id") or "unknown") if isinstance(v, dict) else str(v)
        status = VEX_STATUS.get(st.get("status", ""), st.get("status") or "under_investigation")
        for prod in st.get("products") or []:
            ref = prod.get("@id") if isinstance(prod, dict) else str(prod)
            info = _purl_parts(ref) or {"name": ref}
            by_vuln[vid].append({"product": info.get("name") or ref, **info, "status": status,
                                 "justification": st.get("justification") or st.get("impact_statement") or ""})
    publisher = doc.get("author") or "unknown publisher"
    return [_vex_item(vid, sts, publisher, doc.get("@id") or "", "OpenVEX", raw_text, fetched_at, None, DEFAULT_DOCUMENT_TLP)
            for vid, sts in by_vuln.items()]


def _vex_item(vid, statements, publisher, tracking, fmt, raw_text, fetched_at, title, tlp=DEFAULT_DOCUMENT_TLP) -> Item:
    states = sorted({s["status"] for s in statements})
    return Item(
        id=f"VEX:{vid}:{sha256_text(raw_text + vid)[:8]}",
        kind="vex",
        title=f"{publisher}: {vid} — {', '.join(states) or 'no status'}",
        summary=title or f"{fmt} statement by {publisher} for {vid}",
        provenance=Provenance("supplier-statement", publisher, None, fetched_at or now_iso(), sha256_text(raw_text), tlp=tlp,
                              extraction={"method": "parsed", "format": fmt, "tracking": tracking}),
        packages=[{"ecosystem": s.get("ecosystem"), "name": s.get("name"), "version": s.get("version")} for s in statements if s.get("name")],
        related=[vid],
        stats={"vuln": vid, "statements": statements, "format": fmt},
    )


# ---------------------------------------------------------------- STIX 2.1
_TLP_IDS = {
    "marking-definition--613f2e26-407d-48c7-9eca-b8e91df99dc9": "CLEAR",
    "marking-definition--34098fce-860f-48ae-8e50-ebd3cc5e41da": "GREEN",
    "marking-definition--f88d31f6-486f-44da-b317-01333bde0b82": "AMBER",
    "marking-definition--939a9414-2ddd-4d32-a0cd-375ea402b003": "AMBER+STRICT",
    "marking-definition--e828b379-4e03-4974-9ac4-e53a884c97c1": "RED",
}


def from_stix_bundle(bundle: dict, raw_text: str, fetched_at: str | None = None) -> Item:
    """A STIX 2.1 bundle -> one report item: IoC addresses, vulnerabilities, techniques, actors."""
    objs = bundle.get("objects") or []
    by_type: dict[str, list[dict]] = defaultdict(list)
    for o in objs:
        by_type[o.get("type", "")].append(o)
    addrs = sorted({a.lower() for o in by_type["indicator"] for a in re.findall(r"0x[0-9a-fA-F]{40}", o.get("pattern", ""))})
    vulns = [o.get("name") for o in by_type["vulnerability"] if o.get("name")]
    techniques = []
    for o in by_type["attack-pattern"]:
        ext = next((r.get("external_id") for r in o.get("external_references") or [] if r.get("external_id")), None)
        techniques.append(f"{ext} {o.get('name', '')}".strip() if ext else o.get("name", ""))
    actors = [o.get("name") for t in ("threat-actor", "intrusion-set") for o in by_type[t] if o.get("name")]
    head = (by_type["report"] or by_type["grouping"] or by_type["note"] or objs or [{}])[0]
    ident = {o["id"]: o.get("name") for o in by_type["identity"] if o.get("id")}
    publisher = ident.get(head.get("created_by_ref", ""), None) or next(iter(ident.values()), None) or "STIX producer"
    tlp = next((_TLP_IDS[m] for o in objs for m in o.get("object_marking_refs") or [] if m in _TLP_IDS), "GREEN")
    title = head.get("name") or head.get("abstract") or f"STIX bundle ({len(objs)} objects)"
    desc = head.get("description") or head.get("content") or ""
    summary = (desc + " " + "; ".join(f"{t}: {len(v)}" for t, v in sorted(by_type.items()) if t not in ("identity", "marking-definition"))).strip()
    return Item(
        id=f"STIX:{bundle.get('id', sha256_text(raw_text)[:12])}",
        kind="report",
        title=title,
        summary=summary[:1200],
        provenance=Provenance("feed", publisher, None, fetched_at or now_iso(), sha256_text(raw_text), tlp=tlp,
                              published_at=(head.get("published") or head.get("created") or "")[:10] or None,
                              extraction={"method": "parsed", "format": "STIX 2.1", "objects": len(objs)}),
        severity="high" if addrs or vulns else "medium",
        addresses=addrs,
        techniques=techniques,
        actors=actors,
        related=vulns,
        date=(head.get("published") or head.get("created") or "")[:10] or None,
        stats={"stix_types": {t: len(v) for t, v in by_type.items()}},
    )


# ----------------------------------------------------------------- actors
def from_actor(a: dict, fetched_at: str | None = None) -> Item:
    return Item(
        id=f"ACTOR:{a['id']}",
        kind="actor",
        title=a["name"],
        summary=a.get("summary", ""),
        provenance=Provenance("feed", a.get("publisher", "public attribution"), a.get("url"), fetched_at or now_iso(),
                              sha256_text(str(a)), published_at=a.get("published")),
        severity="high",
        targets=a.get("targets", []),
        techniques=a.get("techniques", []),
        related=a.get("incidents", []),
        stats={"attributions": a.get("attributions", [])},
    )


# --------------------------------------------------------------------- RSS
_NS = {"rss1": "http://purl.org/rss/1.0/", "rdf": "http://www.w3.org/1999/02/22-rdf-syntax-ns#",
       "dc": "http://purl.org/dc/elements/1.1/", "dcterms": "http://purl.org/dc/terms/",
       "atom": "http://www.w3.org/2005/Atom", "sec": "http://jvn.jp/rss/mod_sec/"}
CVE = re.compile(r"\bCVE-\d{4}-\d{4,}\b")
_CVSS_SEVERITY = {"critical": "critical", "high": "high", "medium": "medium", "moderate": "medium", "low": "low"}


def _xml(text: str):
    """A feed's XML, parsed; one that declares entities is refused (nothing a feed needs, and a way to blow it up)."""
    import xml.etree.ElementTree as ET

    if re.search(r"<!ENTITY", text[:20000], re.I):
        raise ValueError("the feed declares XML entities; it is not read")
    return ET.fromstring(text.encode("utf-8"))


def _t(el, path: str) -> str:
    found = el.find(path, _NS)
    return (found.text or "").strip() if found is not None and found.text else ""


def from_rss(text: str, fetched_at: str | None = None, *, url: str = "", publisher: str | None = None) -> list[Item]:
    """An RSS 2.0, RSS 1.0 (RDF) or Atom feed: one advisory per entry, with the CVEs it names. The security fields of
    JVN's RSS (mod_sec: its identifier, the CVE and other references, CVSS scores and the products' CPE) are kept when
    present: JVN iPedia's identifier is the item's id, and the highest CVSS severity its severity."""
    import xml.etree.ElementTree as ET

    root = _xml(text)
    fetched = fetched_at or now_iso()
    tag = root.tag.rsplit("}", 1)[-1]
    if tag == "rss":
        channel = root.find("channel")
        entries = channel.findall("item") if channel is not None else []
        feed_title = _t(channel, "title") if channel is not None else ""
    elif tag == "RDF":
        entries = root.findall("rss1:item", _NS)
        feed_title = _t(root, "rss1:channel/rss1:title")
    elif tag == "feed":
        entries = root.findall("atom:entry", _NS)
        feed_title = _t(root, "atom:title")
    else:
        raise ValueError(f"not an RSS or Atom feed (its root is {tag})")
    who = publisher or feed_title or "feed"
    out = []
    for e in entries:
        title = _t(e, "title") or _t(e, "rss1:title") or _t(e, "atom:title")
        link = _t(e, "link") or _t(e, "rss1:link")
        if not link:
            a = e.find("atom:link", _NS)
            link = a.get("href", "") if a is not None else ""
        body = _t(e, "description") or _t(e, "rss1:description") or _t(e, "atom:summary") or _t(e, "atom:content")
        published = (_t(e, "dcterms:issued") or _t(e, "pubDate") or _t(e, "atom:published") or _t(e, "dc:date")
                     or _t(e, "atom:updated"))
        modified = _t(e, "dcterms:modified") or _t(e, "atom:updated") or published
        if published and not re.match(r"\d{4}-\d{2}-\d{2}", published):  # an RFC 822 date (RSS 2.0)
            try:
                from email.utils import parsedate_to_datetime

                published = parsedate_to_datetime(published).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
                modified = modified if re.match(r"\d{4}-", modified or "") else published
            except (TypeError, ValueError):
                published = ""
        ident = _t(e, "sec:identifier")
        refs = [{"source": r.get("source") or "", "id": r.get("id") or "", "title": r.get("title") or "",
                 "url": (r.text or "").strip()} for r in e.findall("sec:references", _NS)]
        cves = sorted({r["id"] for r in refs if r["source"] == "CVE" and CVE.fullmatch(r["id"])} | set(CVE.findall(
            f"{title} {body}")))
        cvss = [{k: c.get(k) for k in ("version", "score", "severity", "vector")} for c in e.findall("sec:cvss", _NS)]
        sev = [_CVSS_SEVERITY.get(str(c.get("severity") or "").lower()) for c in cvss]
        sev = [s for s in sev if s]
        cpe = [{"vendor": c.get("vendor"), "product": c.get("product"), "cpe": (c.text or "").strip()}
               for c in e.findall("sec:cpe", _NS)]
        guid = ident or _t(e, "guid") or _t(e, "atom:id") or link or title
        raw = ET.tostring(e, encoding="unicode")
        out.append(Item(
            id=ident or f"RSS:{sha256_text(f'{url}|{guid}')[:16]}", kind="advisory", title=title or ident or link,
            summary=_clean(body)[:1600],
            provenance=Provenance("feed", who, link or url or None, fetched, sha256_text(raw),
                                  published_at=published[:10] or None),
            severity=min(sev, key=["critical", "high", "medium", "low"].index) if sev else None,
            related=[*cves, *([link] if link else [])][:12], date=published[:10] or None,
            stats={"aliases": cves, "identifier": ident or None, "modified": modified or None, "cvss": cvss, "cpe": cpe,
                   "references": [r for r in refs if r["source"] != "CVE"][:8]},
        ))
    return out


# ---------------------------------------------------------- MITRE ATT&CK (STIX)
def from_attack(bundle: dict, raw_text: str, fetched_at: str | None = None, platforms=None) -> list[Item]:
    """MITRE ATT&CK's STIX bundle -> one technique item per attack-pattern that is neither revoked nor deprecated (of
    one of ``platforms``, when given), with its tactics and platforms, under ATT&CK's own id (T1195.002)."""
    objs = bundle.get("objects") or []
    coll = next((o for o in objs if o.get("type") == "x-mitre-collection"), {})
    domain = coll.get("name") or "ATT&CK"
    publisher = f"MITRE {domain} v{coll.get('x_mitre_version')}" if coll.get("x_mitre_version") else f"MITRE {domain}"
    tactics = {o.get("x_mitre_shortname"): o.get("name") for o in objs if o.get("type") == "x-mitre-tactic"}
    keep = {p.lower() for p in platforms or []}
    h = sha256_text(raw_text)
    fetched = fetched_at or now_iso()
    out = []
    for o in objs:
        if o.get("type") != "attack-pattern" or o.get("revoked") or o.get("x_mitre_deprecated"):
            continue
        plats = list(o.get("x_mitre_platforms") or [])
        if keep and not keep & {p.lower() for p in plats}:
            continue
        ref = next((r for r in o.get("external_references") or [] if r.get("source_name") == "mitre-attack"), None)
        if not ref or not ref.get("external_id"):
            continue
        tid = ref["external_id"]
        desc = re.sub(r"\s*\(Citation:[^)]*\)", "", o.get("description") or "")
        others = [r.get("url") for r in o.get("external_references") or [] if r is not ref and r.get("url")]
        out.append(Item(
            id=tid, kind="technique", title=o.get("name") or tid, summary=_clean(desc)[:1400],
            provenance=Provenance("feed", publisher, "https://attack.mitre.org/techniques/enterprise/", fetched, h,
                                  published_at=(o.get("modified") or "")[:10] or None),
            techniques=[tactics.get(p.get("phase_name"), p.get("phase_name")) for p in o.get("kill_chain_phases") or []],
            related=[x for x in [ref.get("url"), *others[:4]] if x],
            stats={"platforms": plats, "subtechnique_of": tid.split(".")[0] if "." in tid else None,
                   "modified": o.get("modified"), "attack_spec": o.get("x_mitre_attack_spec_version")},
        ))
    return out
