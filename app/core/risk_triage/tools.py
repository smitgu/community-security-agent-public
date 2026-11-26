"""Orrery's tools on an organization's files and the shared records it may read.

Every tool only fetches or checks information; none of them decides anything. Two
groups:

* the organization's own files: list, read, search, and an inventory of what can be
  parsed from them (versions, lockfiles, addresses, hosts, containers);
* shared records: advisories with a version check, threat intelligence, IoCs, known
  entities, and results published by verifiers, plus a way to ask for missing
  information.

They work on a task's context (``context``). The agent backend provides web tools.
"""
from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from types import SimpleNamespace

from . import limits
from . import extract_org as ex
from . import versions
from .agent import Tool
from .model import Item

ECO = {"npm": "npm", "pypi": "PyPI", "go": "Go", "crates.io": "crates.io"}


@dataclass
class Workspace:
    """The organization's files and what can be parsed from them."""

    files: dict[str, str]
    resolve_address: Callable[[str], str | None]
    resolve_host: Callable[[str], str | None]
    resolve_text: Callable[[str], list[str]]
    category_of: Callable[[str], str | None]
    name_of: Callable[[str], str]
    index: ex.CodeIndex = field(init=False)
    facts: ex.MechanicalFacts = field(init=False)

    def __post_init__(self) -> None:
        self.index = ex.CodeIndex(self.files)
        self.facts = ex.extract(self.files)


@dataclass
class Shared:
    """Shared records available to the organization."""

    items: list[Item]
    advisories_for: Callable[[list[tuple[str, str, str | None]]], list[Item]]
    needs_for: Callable[[str], list[dict]] = lambda _t: []
    verifiers_for: Callable[[str], list[dict]] = lambda _t: []
    # semantic search over the shared records: (query, k) -> [{item, record, kind, title, text, score, ...}]
    search: Callable[[str, int], list[dict]] | None = None
    # relations of a record in the shared provenance graph: item id -> {"relations": [...]}
    related: Callable[[str], dict] | None = None

    def by_id(self) -> dict[str, Item]:
        return {i.id: i for i in self.items}


def glob_match(path: str, glob: str) -> bool:
    """Glob over relative paths: `**/` spans directories, `*` stays within one; a plain
    directory or file name matches what is under it or ends with it."""
    g = glob.strip().lstrip("./")
    if not any(ch in g for ch in "*?["):
        g = g.rstrip("/")
        return path == g or path.startswith(g + "/") or path.endswith("/" + g)
    rx, i = "", 0
    while i < len(g):
        if g.startswith("**/", i):
            rx, i = rx + "(?:.*/)?", i + 3
        elif g.startswith("**", i):
            rx, i = rx + ".*", i + 2
        elif g[i] == "*":
            rx, i = rx + "[^/]*", i + 1
        elif g[i] == "?":
            rx, i = rx + "[^/]", i + 1
        else:
            rx, i = rx + re.escape(g[i]), i + 1
    return re.fullmatch(rx, path) is not None


def _entity(ws: Workspace, cid: str | None) -> dict | None:
    if not cid:
        return None
    return {"id": cid, "name": ws.name_of(cid), "category": ws.category_of(cid)}


def _prov(it: Item) -> dict:
    p = it.provenance
    return {"publisher": p.publisher, "url": p.url, "published": p.published_at, "fetched": p.fetched_at, "tlp": p.tlp}


def _fixed(ap: dict) -> list[str]:
    return sorted({ev["fixed"] for r in ap.get("ranges") or [] for ev in r.get("events", []) if "fixed" in ev})


def context(ws: Workspace, sh: Shared, requests: list[dict] | None = None, **more) -> SimpleNamespace:
    """What a task's tools work on. ``seen`` collects what the agent looked at, for the checks on its
    answer: {"lines": {path: set(lines)}, "searches": [pattern], "records": set(ids)}; ``requests``
    collects the requests for information it drafted. ``more`` adds what other tools work on."""
    return SimpleNamespace(ws=ws, sh=sh, items=sh.by_id(), requests=[] if requests is None else requests,
                           seen={"lines": {}, "searches": [], "records": set()}, **more)


def _saw(c, path: str, lines) -> None:
    c.seen["lines"].setdefault(path, set()).update(lines)


# ------------------------------------------------------------ own files
def list_files(c) -> dict:
    return {"files": [{"path": p, "lines": t.count("\n") + 1} for p, t in sorted(c.ws.files.items())]}


def read_file(c, path: str, start: int = 1, end: int | None = None) -> dict:
    text = c.ws.files.get(path)
    if text is None:
        close = [p for p in c.ws.files if p.endswith(path.split("/")[-1])][:5]
        return {"error": f"no such file: {path}", "did_you_mean": close}
    lines = text.splitlines()
    start = max(1, int(start or 1))
    end = min(len(lines), int(end) if end else start + limits.READ_LINES - 1)
    body = "\n".join(f"{i:>4}  {lines[i - 1]}" for i in range(start, end + 1))
    _saw(c, path, range(start, end + 1))
    return {"path": path, "from": start, "to": end, "of": len(lines), "text": body}


def search_code(c, pattern: str, path_glob: str | None = None, max_hits: int = limits.SEARCH_HITS) -> dict:
    try:
        rx = re.compile(pattern)
    except re.error as e:
        return {"error": f"invalid regular expression: {e}"}
    hits, total, searched = [], 0, 0
    for p, t in sorted(c.ws.index.files.items()):
        if path_glob and not glob_match(p, path_glob):
            continue
        searched += 1
        for i, line in enumerate(t.splitlines(), 1):
            if rx.search(line):
                total += 1
                if len(hits) < int(max_hits):
                    hits.append({"ref": f"{p}:{i}", "text": line.strip()[:2000]})
    if path_glob and not searched:
        return {"error": f"no file matches path_glob {path_glob!r}; nothing was searched", "files": sorted(c.ws.index.files)}
    c.seen["searches"].append(pattern)
    for h in hits:
        p, ln = h["ref"].rsplit(":", 1)
        _saw(c, p, range(max(1, int(ln) - 2), int(ln) + 3))
    return {"pattern": pattern, "files_searched": searched, "total": total, "hits": hits}


def inventory(c) -> dict:
    ws, f = c.ws, c.ws.facts
    envs = {}
    for var, h in f.env_vars.items():
        readers = [x.file + ":" + str(x.line) for x in ws.index.search(rf"\b{re.escape(var)}\b", None, limit=8)
                   if not x.file.split("/")[-1].startswith(".env") and x.file != h.file][:4]
        envs[var] = {"set_in": f"{h.file}:{h.line}", "value": h.text.split("=", 1)[-1].strip()[:2000], "read_by": readers}
    return {
        "packages": [{"ecosystem": p.ecosystem, "name": p.name, "version": p.version, "declared": p.spec,
                      "locked": p.locked, "file": p.file} for p in f.packages],
        "addresses": [{"address": a, "refs": [f"{h.file}:{h.line}" for h in hs][:4],
                       "known_as": _entity(ws, ws.resolve_address(a))} for a, hs in f.addresses.items()],
        "hosts": [{"host": h, "refs": [f"{x.file}:{x.line}" for x in hs][:3], "known_as": _entity(ws, ws.resolve_host(h))}
                  for h, hs in f.hosts.items()],
        "env_vars": envs,
        "containers": [{"name": n, "ports": s.get("ports"), "networks": s.get("networks"),
                        "internal_only": s.get("internal_only"), "ref": f"{s['file']}:{s['line']}",
                        "command": s.get("command") or ""} for n, s in f.services.items()],
        "builds": [{"ref": f"{b['file']}:{b['line']}", "step": b["text"], "uses_lockfile": b.get("reproducible")}
                   for b in f.install_practices],
        "sbom_unknown_parts": f.sbom_unknown,
        # SBOM components no advisory can be matched to mechanically, and why (no purl, no version, another ecosystem)
        "sbom_not_matched": f.sbom_unmatched,
        # packages whose version or declared range cannot be read under their ecosystem's rules: not matched either
        "versions_not_read": versions_not_read(f.packages),
        # manifests, lockfiles and Compose files that could not be parsed, and why: what they hold is not listed above
        "files_not_parsed": f.unparsed,
        "solidity_imports": sorted(f.sol_imports),
    }


# ------------------------------------------------------------ shared records
def _version_check(p: ex.PackageRef, ap: dict) -> dict:
    """Whether the installed version is in an advisory's affected range, or the declared range admits one, compared
    as the package's ecosystem orders versions (``versions``). What cannot be compared says so (``not_compared``),
    and range bounds that could not be read are named (``range_not_read``: taken as unbounded on their side)."""
    scheme = versions.scheme_for(p.ecosystem)
    if p.version:
        source = "SBOM" if ex.is_sbom(p.file) else "lockfile" if p.locked else "exact pin"
        head = {"installed": p.version, "source": source}
    else:
        head = {"installed": None, "declared": p.spec, "source": "declared range, no lockfile"}
    if scheme is None:
        return {**head, "not_compared": f"Orrery has no version rules for {p.ecosystem}: not compared"}
    ivs, unread = scheme.osv(ap.get("ranges") or [], ap.get("versions"))
    head |= {"range_not_read": unread} if unread else {}
    if p.version:
        v = scheme.parse(p.version)
        if v is None:
            return {**head, "not_compared": f"{p.version} is not a version under {scheme.name}: not compared with "
                                            "the affected range"}
        hit = [iv for iv in ivs if iv.contains(v)]
        return {**head, "in_affected_range": bool(hit), "range": str(hit[0]) if hit else None}
    declared = scheme.spec(p.spec or "")
    if declared is None:
        return {**head, "not_compared": f"the declared range {p.spec!r} cannot be read under {scheme.name}: not "
                                        "compared with the affected range"}
    over = [iv for iv in ivs if any(d.intersects(iv) for d in declared)]
    return {**head, "range_admits_affected": bool(over), "range": str(over[0]) if over else None}


def versions_not_read(packages: list[ex.PackageRef]) -> list[dict]:
    """The packages whose installed version or declared range their ecosystem's rules cannot read, with why: no
    advisory is matched to them mechanically, so a person or the agent reads them."""
    out = []
    for p in packages:
        scheme = versions.scheme_for(p.ecosystem)
        if scheme is None:
            why = f"Orrery has no version rules for {p.ecosystem}"
        elif p.version:
            why = None if scheme.parse(p.version) is not None else f"{p.version} is not a version under {scheme.name}"
        else:
            why = None if scheme.spec(p.spec or "") is not None else f"{p.spec!r} is not a range under {scheme.name}"
        if why:
            out.append({"ecosystem": p.ecosystem, "name": p.name, "file": p.file, "why": why})
    return out


def advisories(c, package: str | None = None) -> dict:
    pk = [p for p in c.ws.facts.packages if not package or p.name == package]
    found = c.sh.advisories_for(sorted({(p.ecosystem, p.name, p.version) for p in pk}, key=lambda x: (x[0], x[1], x[2] or "")))
    for it in found:  # newly fetched advisories can be read in full afterwards
        c.items[it.id] = it
    out = []
    for p in pk:
        for it in found:
            for ap in it.packages:
                if ECO.get(str(ap.get("ecosystem")).lower(), ap.get("ecosystem")) != p.ecosystem or ap.get("name") != p.name:
                    continue
                chk = _version_check(p, ap)
                if not (chk.get("in_affected_range") or chk.get("range_admits_affected") or chk.get("not_compared")):
                    continue
                out.append({"id": it.id, "aliases": (it.stats.get("aliases") or [])[:4], "severity": it.severity,
                            "title": it.title, "package": p.name, "manifest": p.file, **chk,
                            "fixed_in": _fixed(ap), "named_api": it.modules[:8]})
    vex = [{"advisory": i.stats.get("vuln"), "statements": (i.stats.get("statements") or [])[:6], "publisher": i.provenance.publisher}
           for i in c.items.values() if i.kind == "vex"]
    return {"advisories": out, "supplier_vex": vex,
            "note": "a version in the affected range is a precondition; read each advisory's conditions"}


def advisory(c, id: str) -> dict:
    it = c.items.get(id) or next((i for i in c.items.values() if id in (i.stats.get("aliases") or [])), None)
    if not it:
        return {"error": f"unknown record {id}"}
    c.seen["records"].add(it.id)
    names = {it.id.upper(), *[str(a).upper() for a in it.stats.get("aliases", [])]}
    vex = [{"statements": (i.stats.get("statements") or [])[:6], "publisher": i.provenance.publisher}
           for i in c.items.values() if i.kind == "vex" and str(i.stats.get("vuln", "")).upper() in names]
    return {"id": it.id, "kind": it.kind, "title": it.title, "severity": it.severity, "details": it.summary,
            "affected": [{"package": ap.get("name"), "fixed_in": _fixed(ap)} for ap in it.packages],
            "named_api": it.modules, "cwe": it.stats.get("cwe"), "references": it.related[:8], "provenance": _prov(it),
            "supplier_vex": vex}


def threat_intel(c, query: str, kind: str | None = None, limit: int = 8) -> dict:
    if c.sh.search is not None:
        hits = [h for h in c.sh.search(query, max(int(limit) * 2, 8)) if not kind or h.get("kind") == kind][: int(limit)]
        out = []
        for h in hits:
            it = c.items.get(h.get("item") or "")
            out.append({"id": h.get("item"), "kind": h.get("kind"), "title": h.get("title"), "score": h.get("score"),
                        "excerpt": h.get("text"), "record": h.get("record"),
                        **({"loss_usd": it.loss_usd, "date": it.date, "targets": it.targets[:5], "provenance": _prov(it)}
                           if it else {"publisher": h.get("publisher"), "tlp": h.get("tlp")})})
        return {"results": out, "search": "semantic search over the shared records you may read"}
    words = [w for w in re.findall(r"[a-z0-9]+", query.lower()) if len(w) > 2]
    kinds = {kind} if kind else {"technique", "incident-class", "incident", "actor"}
    scored = []
    for it in c.items.values():
        if it.kind not in kinds:
            continue
        hay = (it.title + " " + it.summary[:600] + " " + " ".join(it.targets)).lower()
        s = sum(hay.count(w) for w in words)
        if s:
            scored.append((s, it))
    scored.sort(key=lambda x: -x[0])
    return {"results": [{"id": it.id, "kind": it.kind, "title": it.title, "summary": it.summary[:4000],
                         "loss_usd": it.loss_usd, "date": it.date, "targets": it.targets[:5],
                         "stats": {k: v for k, v in it.stats.items() if k in ("count", "recentLoss", "recentCount", "techniques")},
                         "provenance": _prov(it)} for _, it in scored[: int(limit)]]}


def check_addresses(c, addresses: list[str]) -> dict:
    out = []
    for a in addresses[:500]:
        al = str(a).lower()
        lists = [{"record": it.id, "title": it.title, "kind": it.kind, "provenance": _prov(it)}
                 for it in c.items.values() if al in (x.lower() for x in it.addresses)]
        out.append({"address": a, "known_as": _entity(c.ws, c.ws.resolve_address(al)), "listed_in": lists})
    return {"matches": out}


def resolve(c, names: list[str]) -> dict:
    ws, out = c.ws, []
    for n in names[:200]:
        s = str(n)
        ids = []
        if re.fullmatch(r"0x[0-9a-fA-F]{40}", s):
            ids = [x for x in [ws.resolve_address(s.lower())] if x]
        elif "." in s and " " not in s:
            ids = [x for x in [ws.resolve_host(s.lower())] if x]
        ids = ids or ws.resolve_text(s) or []
        out.append({"query": s, "entities": [_entity(ws, i) for i in ids[:3]]})
    return {"entities": out}


def shared_records(c, target: str | None = None, query: str | None = None) -> dict:
    ids = [target] if target else []
    if query and not ids:
        ids = c.ws.resolve_text(query) or []
    recs = []
    for it in c.items.values():
        if it.kind != "finding":
            continue
        if ids and not set(ids) & set(it.targets):
            if not (query and query.lower() in (it.title + it.summary).lower()):
                continue
        v = it.stats.get("verification") or {}
        recs.append({"id": it.id, "title": it.title, "target": it.targets, "verifier": it.provenance.publisher,
                     "verified": bool(it.stats.get("verified")),
                     **({} if it.stats.get("verified") else {"unverified_because": v.get("why")}),
                     # whether it is its provider's own declaration about what it operates or maintains (first party)
                     "first_party": v.get("first_party"),
                     "result": it.stats.get("result"), "scope": it.conditions, "summary": it.summary, "impact": it.impact,
                     "remedy": it.remedy, "bound": it.stats.get("bound"),
                     "methods": (it.provenance.extraction or {}).get("methods"), "published": it.provenance.published_at})
    t = ids[0] if ids else None
    return {"target": _entity(c.ws, t) if t else None, "records": recs,
            "others_need": c.sh.needs_for(t) if t else [], "verifiers_covering": c.sh.verifiers_for(t) if t else [],
            "note": "a loss bound counts only when a record here publishes one with its method and is counted (its "
                    "verifier on the community's trusted verifier list for the target); a result not on the list is "
                    "its provider's own result, not counted as verification; first_party: the result is its "
                    "provider's own declaration about what it operates or maintains, counted or not, and never called "
                    "verified (null: not recorded)"}


def relations(c, id: str) -> dict:
    it = c.items.get(id)
    res = c.sh.related(id) if c.sh.related else {"relations": []}
    rels = [{"how": "/".join(r.get("labels") or []) or r.get("category"), "direction": r.get("direction"),
             "id": r.get("item") or r.get("record"), "name": r.get("name"), "kind": r.get("kind")}
            for r in res.get("relations", [])]
    return {"id": id, "title": it.title if it else res.get("name"), "in_graph": res.get("in_graph", False), "relations": rels}


def request_information(c, target: str, question: str, evidence_needed: list[str], why: str,
                        public_question: str | None = None) -> dict:
    rid = f"R{len(c.requests) + 1}"
    c.requests.append({"id": rid, "target": target, "question": question, "public_question": public_question or question,
                       "evidence_needed": evidence_needed, "why": why})
    return {"recorded": rid, "note": "drafted for the organization; nothing leaves the workspace without approval"}


TOOLS = [
    Tool("inventory", "What can be parsed from the files: packages and versions (lockfile or pin), addresses and hosts with "
         "the known entity they resolve to, environment variables and where they are read, containers and published ports, "
         "build steps, SBOM unknowns, packages whose version cannot be read, and the manifests, lockfiles and Compose files "
         "that could not be parsed (what they hold is not listed).", inventory),
    Tool("list_files", "All files of the organization with their line counts.", list_files),
    Tool("read_file", f"Read a file with line numbers ({limits.READ_LINES} lines per call).", read_file,
         {"path": "file path", "start": "first line", "end": "last line"}),
    Tool("search_code", "Search all files with a Python regular expression; returns matching lines with path:line. Read "
         "what matched before drawing conclusions.", search_code,
         {"pattern": "regex", "path_glob": "limit to files matching a glob", "max_hits": "most matches returned"}),
    Tool("advisories", "Shared advisories (OSV: CVE/GHSA/MAL) whose affected range contains an installed or declared version, "
         "with a mechanical version check (as the ecosystem orders versions: SemVer 2.0.0, PEP 440 for PyPI), fixed "
         "versions and supplier VEX statements; a version that could not be compared is listed with why.", advisories,
         {"package": "only this package"}),
    Tool("advisory", "Full text of one record (advisory, technique, incident) with its conditions, references and "
         "provenance.", advisory, {"id": "record id"}),
    Tool("threat_intel", "Search shared threat intelligence: techniques (MITRE AADAPT), incident classes and incidents "
         "(DeFiLlama), threat actors.", threat_intel,
         {"query": "words", "kind": "technique | incident-class | incident | actor", "limit": "most results"}),
    Tool("relations", "How a shared record is linked to others in the shared provenance graph: the source document it was "
         "drawn from, the actor it is attributed to, related incidents, the need a result answers.", relations,
         {"id": "record id"}),
    Tool("check_addresses", "Check addresses against shared IoC lists (OFAC, FBI, uploaded STIX) and known entities.",
         check_addresses, {"addresses": "0x addresses"}),
    Tool("resolve", "Which known entity (protocol, service, operator) a name, host or address refers to.", resolve,
         {"names": "names, hosts or addresses"}),
    Tool("shared_records", "Results that community verifiers published about a dependency (including loss bounds with their "
         "method, each marked verified or not by the community's trusted verifier list), who else needs information "
         "about it, and which verifiers cover it.", shared_records,
         {"target": "entity id from resolve", "query": "free text"}),
    Tool("request_information", "Record a request for information this organization needs to judge a risk. "
         "public_question must not reveal component names, amounts or file contents.", request_information,
         {"target": "entity id", "question": "the question in this organization's terms",
          "evidence_needed": "evidence that would settle it", "why": "what decision depends on it",
          "public_question": "the same question without private details"}),
]
