"""What carried each decision in the head-to-head: which information a condition retrieved, which
of it the judge found behind each criterion it met, and what kind of information that was.

Nothing here weighs or scores. A source is classified by an explicit table (its kind and
publisher), and decisions are counted as they were judged, each with the fact it rests on.
"""
from __future__ import annotations

import json
import re
from urllib.parse import unquote

from risk_triage.agent import PREFIX

WEB_TOOLS = {"google_search", "duckduckgo_search", "perplexity_search", "web_content_reader"}
SHARED_RECORD_TOOLS = {"universal_search", "prov_light_query", "prov_browser", "prov_read_content", "analyze_prov_graph"}

# information type -> (what it is, the standard it is published in, how it fits that standard)
TYPES = {
    "advisory": ("Vulnerability advisories", "CVE / GHSA / OSV", "standard"),
    "vex": ("Supplier VEX statements", "CSAF VEX / CycloneDX VEX", "standard"),
    "technique": ("Attack techniques", "MITRE AADAPT / ATT&CK", "standard"),
    "ioc": ("Indicator lists (addresses)", "STIX 2.1 indicators / sanctions lists", "partly standard"),
    "actor": ("Threat actor profiles", "STIX 2.1 threat-actor", "partly standard"),
    "incident-dataset": ("Past incidents (public dataset)", "none (community dataset)", "no standard"),
    "member-report": ("Reports from other members", "STIX 2.1 incident / sighting", "partly standard"),
    "verifier-result": ("Verifiers' results (answers to needs, bounds)", "none (Orrery's need-and-answer layer)", "no standard"),
    "need": ("Disclosed information needs", "none (Orrery's need-and-answer layer)", "no standard"),
    "shared-other": ("Other shared records", "", ""),
    "own-files": ("The organization's own files", "its own documents, code and configuration", "own data"),
    "own-analysis": ("Its stored analysis (findings, chokepoints)", "exportable as CSAF VEX", "own data"),
    "capability": ("Its response capabilities (controls)", "CACAO 2.0 playbooks (OASIS)", "own data, standard format"),
    "chain": ("Live chain data (transactions, blocks)", "Ethereum blocks and transactions", "public"),
    "web": ("Public web pages", "", "public"),
    "none": ("No source (the agent's own reasoning)", "", ""),
}


def classify(src: dict) -> str:
    """The information type of one source, from its kind, id and publisher."""
    t = src.get("type")
    if t == "file":
        return "own-files"
    if t == "web":
        return "web"
    if t != "shared":
        return "none"
    kind = str(src.get("kind") or "").lower()
    iid = str(src.get("id") or "")
    pub = str(src.get("publisher") or "").lower()
    if kind == "advisory" or re.match(r"^(GHSA|CVE|MAL|PYSEC|GO|RUSTSEC|OSV)-", iid):
        return "advisory"
    if kind == "vex":
        return "vex"
    if kind == "technique":
        return "technique"
    if kind == "ioc":
        return "ioc"
    if kind == "actor":
        return "actor"
    if kind == "finding" or iid.startswith(("FND:", "finding:")):
        return "verifier-result"
    if kind in ("need", "verifier"):
        return "need"
    if kind in ("incident", "incident-class"):
        if "defillama" in pub or iid.startswith(("HACK:", "INC:")):
            return "incident-dataset"
        return "member-report"
    return "shared-other"


def parse_output(out):
    """Read a tool's output as data. When the agent platform wraps an Orrery MCP result
    ({"content": [{"type": "text", "text": ...}], "trust_label": ...}), its text contains the tool's JSON."""
    if isinstance(out, str):
        try:
            out = json.loads(out)
        except ValueError:
            return out
    if isinstance(out, dict) and isinstance(out.get("content"), list) and "trust_label" in out:
        texts = [x.get("text") for x in out["content"] if isinstance(x, dict) and isinstance(x.get("text"), str)]
        return parse_output("\n".join(texts)) if texts else out
    return out


def _records(node, found: list[dict]) -> None:
    """Shared records in the result of an Orrery tool: objects with an id (or record) and their provenance."""
    if isinstance(node, list):
        for x in node:
            _records(x, found)
    elif isinstance(node, dict):
        iid = node.get("id") or node.get("record")
        prov = node.get("provenance") if isinstance(node.get("provenance"), dict) else None
        if isinstance(iid, str) and (prov is not None or node.get("verifier")):
            kind = node.get("kind") or ("finding" if node.get("verifier") else "")  # a provider's published result
            found.append({"type": "shared", "id": iid, "title": str(node.get("title") or ""), "kind": str(kind),
                          "publisher": str((prov or {}).get("publisher") or node.get("verifier") or ""),
                          "tlp": str((prov or {}).get("tlp") or "")})
        for v in node.values():
            if isinstance(v, (list, dict)):
                _records(v, found)


def retrieved(progress, *, harness: str | None = None) -> list[dict]:
    """The sources a completed tool's typed progress returned: shared items or web pages."""
    acp = harness == "acp" or (harness is None and progress.kind == "tool")
    if harness == "none" or (
        progress.kind != "tool_end" and not (acp and progress.kind == "tool" and progress.ok is True)
    ):
        return []
    tool = progress.tool or ""
    if acp and (not tool.startswith(PREFIX) or progress.ok is False):
        return []
    inp = progress.input if isinstance(progress.input, dict) else {}
    out = parse_output(progress.output)
    found: list[dict] = []
    if tool.startswith(PREFIX):
        _records(out, found)
        if acp and not found:  # ACP can carry the result as MCP text blocks instead of raw JSON.
            blocks = out.get("content") if isinstance(out, dict) else out
            for block in blocks if isinstance(blocks, list) else []:
                if isinstance(block, dict) and block.get("type") == "content":
                    block = block.get("content")
                if isinstance(block, dict) and block.get("type") == "text":
                    _records(parse_output(block.get("text")), found)
    elif tool in SHARED_RECORD_TOOLS:
        rows = []
        if isinstance(out, dict):
            rows = [r for k in ("results", "citations") for r in out.get(k) or [] if isinstance(r, dict)]
        for r in rows:
            md = r.get("metadata") if isinstance(r.get("metadata"), dict) else {}
            content = str(r.get("content") or r.get("quote") or "")
            m = re.match(r"\[([^\]]+)\]\s*([^\n]*)\n\(([^;,)]*)[^;]*;\s*([^,]*),\s*TLP:([A-Z+]+)", content)
            iid = md.get("item") or (m.group(1) if m else None)
            if not iid:
                continue
            found.append({"type": "shared", "id": iid, "title": md.get("title") or (m.group(2) if m else ""),
                          "kind": md.get("kind") or (m.group(3).strip() if m else ""),
                          "publisher": md.get("publisher") or (m.group(4).strip() if m else ""),
                          "tlp": md.get("tlp") or (m.group(5) if m else ""), "record": md.get("record")})
        if not rows:  # provenance tools: item nodes by their content path
            for iid in re.findall(r"artifact://orrery/items/([^\"'\s,}]+)", json.dumps(out, ensure_ascii=False, default=str)):
                found.append({"type": "shared", "id": unquote(iid), "title": "", "kind": "", "publisher": "", "tlp": ""})
    elif tool in WEB_TOOLS:
        if tool == "web_content_reader" and inp.get("url"):
            title = out.get("title") if isinstance(out, dict) else ""
            found.append({"type": "web", "id": str(inp["url"]), "title": str(title or "")})
        elif isinstance(out, dict):
            for r in out.get("results") or []:
                if isinstance(r, dict) and (r.get("url") or r.get("link")):
                    found.append({"type": "web", "id": str(r.get("url") or r.get("link")), "title": str(r.get("title") or "")})
    seen, uniq = set(), []
    for f in found:
        if f["id"] not in seen:
            seen.add(f["id"])
            uniq.append(f)
    return uniq


def web_provenance_note(harness: str | None, sources: list[dict]) -> str | None:
    """Report missing capture separately, without inventing a retrieved source."""
    if harness == "acp" and not any(s.get("type") == "web" for s in sources):
        return "Not captured on this harness."
    return None


def attribute(llm, answer: str, met: list[dict], files: list[str], sources: list[dict]) -> dict:
    """Which sources the met criteria rest on. Unknown references become "none": nothing is guessed."""
    if not met:
        return {"items": []}
    shared = [s for s in sources if s.get("type") == "shared"]
    web = [s for s in sources if s.get("type") == "web"]
    data = {"criteria": [{"id": m["id"], "title": m.get("title"), "why_met": m.get("reason")} for m in met],
            "files": list(files), "shared_records": shared, "web_pages": web, "answer": answer[:30000]}
    out = llm.run("orrery.attribute", "Identify the supplied sources of the met criteria.", data=data).answer_json
    by_id = {s["id"]: s for s in sources}
    fileset = set(files)
    items = []
    for it in out.get("items") or []:
        if not isinstance(it, dict):
            continue
        srcs = []
        for s in it.get("sources") or []:
            if not isinstance(s, dict):
                continue
            t, ref = s.get("type"), str(s.get("ref") or "").strip()
            if t == "file" and ref.split(":")[0] in fileset:
                srcs.append({"type": "file", "ref": ref.split(":")[0], "fact": str(s.get("fact") or "")[:300]})
            elif t in ("shared", "web") and ref in by_id and by_id[ref]["type"] == t:
                srcs.append({**by_id[ref], "type": t, "ref": ref, "fact": str(s.get("fact") or "")[:300]})
            else:
                srcs.append({"type": "none", "ref": "", "fact": str(s.get("fact") or "")[:300]})
        for s in srcs:
            s["info"] = classify(s)
        items.append({"id": str(it.get("id")), "sources": srcs, "reason": str(it.get("reason") or "")[:600]})
    return {"items": items}


def pool(runs: list[dict], scenarios: dict[str, dict]) -> dict:
    """Over judged runs: for each information type, the decisions it carried for each condition,
    with the criteria and facts as examples."""
    rows: dict[str, dict] = {}
    for r in runs:
        sc = scenarios.get(r["scenario"]) or {}
        titles = {c["id"]: c.get("title") for c in sc.get("criteria") or []}
        needs = {c["id"]: c.get("needs") for c in sc.get("criteria") or []}
        for arm in ("plain", "orrery"):
            att = (((r.get("judge") or {}).get("arms") or {}).get(arm) or {}).get("attribution") or {}
            for it in att.get("items") or []:
                for info in {s.get("info") or "none" for s in it.get("sources") or []} or {"none"}:
                    row = rows.setdefault(info, {"info": info, "label": TYPES.get(info, (info, "", ""))[0],
                                                 "standard": TYPES.get(info, ("", "", ""))[1],
                                                 "position": TYPES.get(info, ("", "", ""))[2],
                                                 "plain": 0, "orrery": 0, "scenarios": set(), "examples": []})
                    row[arm] += 1
                    row["scenarios"].add(r["scenario"])
                    if len(row["examples"]) < 12:
                        src = next((s for s in it.get("sources") or [] if (s.get("info") or "none") == info), {})
                        row["examples"].append({"scenario": r["scenario"], "run": r["id"], "arm": arm, "criterion": it["id"],
                                                "title": titles.get(it["id"]), "needs": needs.get(it["id"]),
                                                "ref": src.get("ref"), "source_title": src.get("title"), "fact": src.get("fact")})
    out = sorted(rows.values(), key=lambda x: -(x["plain"] + x["orrery"]))
    for x in out:
        x["scenarios"] = sorted(x["scenarios"])
    return {"rows": out, "runs": len(runs)}
