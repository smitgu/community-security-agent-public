"""Publish an organization's systems as a provenance graph the organization owns.

After each analysis, the organization's components and the services they depend on are written to the graph
``orrery-org-<alias>``, which the organization owns (its administrators hold the owner's rights) and every member
acting for it reads and writes (an ``editor`` binding to the organization); no one else:

* nodes: the organization, each component, each dependency target;
* edges: component ``COMPONENT_OF`` organization; component ``USED`` target, labelled with the relation (calls,
  bridges-via, ...) and how it is known (parsed, supported, inferred), with the evidence (``path:line``) in the edge
  metadata.

New nodes and edges go in one provenance batch (``prov_batch``). The first batch creates the graph. Later batches
update what changed and the backend keeps earlier versions. The state is kept with the organization
(``graph.json``). When Orrery's data was loaded afresh while the backend kept the
graph, the state is read back from the graph first (``held``), so loading the demo again adds no second copy.
"""
from __future__ import annotations

import hashlib
import json
import logging
from urllib.parse import quote


from .backend import BackendError

log = logging.getLogger("orrery.org_graph")


def graph_id(oid: str) -> str:
    return f"orrery-org-{oid}"


def _path(oid: str, kind: str, ident: str = "") -> str:
    return f"artifact://orrery/org/{quote(oid, safe='')}" + (f"/{kind}/{quote(ident, safe='')}" if kind else "")


def _h(obj) -> str:
    return "sha256:" + hashlib.sha256(json.dumps(obj, sort_keys=True, default=str).encode()).hexdigest()


def publish(sys, actor, oid: str, name: str, org: dict, state: dict, name_of=lambda t: t,
            controls: list[dict] | None = None) -> dict:
    """Bring the organization's graph in line with its analysis, as ``actor`` (a member acting for it); returns the
    new state."""
    gid = graph_id(oid)
    st = {"graph": gid, "nodes": dict(state.get("nodes") or {}), "edges": list(state.get("edges") or [])}
    g = sys.prov_graph(actor, gid)
    exists = g["exists"]
    platform = getattr(sys, "platform_name", None) or "the platform"
    if exists and not g["may_read"]:  # nothing is written into a graph that is not the organization's
        raise BackendError(403, f"the graph {gid} exists in {platform} and is not one {actor.label} may read (another "
                                  "owner's); Orrery writes nothing into it")
    if exists and not g["may_write"]:
        raise BackendError(403, f"{actor.label} may read the graph {gid} in {platform} but not write it: an "
                                  "administrator of the organization grants editor on it")
    if st["nodes"] and not exists:  # recreate the removed graph
        st = {"graph": gid, "nodes": {}, "edges": []}
    elif exists and not st["nodes"]:  # restore Orrery's graph state from the backend
        st = held(sys, actor, gid)
    nodes = st["nodes"]
    batch_nodes: list[dict] = []
    batch_links: list[dict] = []
    keys: list[str] = []  # the edge keys of batch_links, in order

    def ref(path: str) -> str:
        return "n" + hashlib.sha256(path.encode()).hexdigest()[:24]

    def ensure(path: str, nm: str, content, labels: list[str], meta: dict, category: str = "ENTITY") -> str:
        """The node's id, or ``ref:<ref>`` for one in this batch."""
        body = {"name": nm[:200], "category": category, "content_path": path, "content_hash": _h(content),
                "labels": labels, "metadata": meta}
        have = nodes.get(path)
        if have and have["hash"] == body["content_hash"]:
            return have["id"]
        if have:
            res = sys.prov_update_node(actor, gid, have["id"], body)
            new = res.get("node_id") or have["id"]
            st["edges"] = [e for e in st["edges"] if have["id"] not in e.split("|")[:2]]
            have.update(id=new, hash=body["content_hash"])
            return new
        r = ref(path)
        if not any(n["ref"] == r for n in batch_nodes):
            batch_nodes.append({"ref": r, **body})
        return "ref:" + r

    def link(parent: str, child: str, category: str, labels: list[str], meta: dict) -> None:
        key = f"{parent}|{child}|{category}|{','.join(labels)}|{_h(meta)[7:19]}"
        if key in st["edges"] or key in keys:
            return
        ends = {}
        for end, ident in (("source", parent), ("target", child)):
            if ident.startswith("ref:"):
                ends[end] = ident[4:]
            else:
                ends[f"{end}_id"] = ident
        batch_links.append({**ends, "category": category, "labels": labels, "metadata": meta})
        keys.append(key)

    org_node = ensure(_path(oid, ""), name, {"name": name, "components": [c["id"] for c in org.get("components", [])]},
                      ["organization"], {"org": oid}, category="AGENT")
    comp = {}
    for c in org.get("components", []):
        info = {k: c.get(k) for k in ("id", "name", "kind", "description", "exposure", "owner", "paths")}
        comp[c["id"]] = ensure(_path(oid, "component", c["id"]), c.get("name") or c["id"], info,
                               ["component", c.get("kind") or "component"], {"org": oid, **info})
        link(comp[c["id"]], org_node, "COMPONENT_OF", ["component_of"], {})
    for d in org.get("dependencies", []):
        if d["component"] not in comp:
            continue
        t = d["target"]
        tnode = ensure(_path(oid, "target", t), name_of(t), {"target": t}, ["dependency"], {"org": oid, "entity": t})
        refs = [e.get("ref") for e in d.get("evidence") or [] if e.get("ref")][:6]
        link(comp[d["component"]], tnode, "USED", [d.get("relation") or "uses", d.get("support") or d.get("origin") or "unknown"],
             {"relation": d.get("relation"), "support": d.get("support"), "evidence": refs})
    # response controls: what can be executed, where, as whom, on which component (the organization's, like the rest)
    for c in controls or []:
        cnode = ensure(_path(oid, "control", c["id"]), c.get("name") or c["id"],
                       {k: c.get(k) for k in ("name", "kind", "steps", "approval", "time_to_effect", "reversible", "undo")},
                       ["control", c.get("kind") or "other"],
                       {"org": oid, "control": c["id"], "approval": c.get("approval"), "time_to_effect": c.get("time_to_effect"),
                        "reversible": c.get("reversible"), "missing": c.get("missing") or []}, category="ACTIVITY")
        for cid in c.get("components") or []:
            if cid in comp:
                link(cnode, comp[cid], "SUPERVISE", ["controls", c.get("kind") or "other"], {"evidence": (c.get("evidence") or [])[:4]})
        for step in c.get("steps") or []:
            if step.get("as"):
                who = ensure(_path(oid, "account", step["as"]), step["as"], {"account": step["as"]}, ["account"],
                             {"org": oid, "account": step["as"]}, category="AGENT")
                link(who, cnode, "DELEGATE", ["executes"], {"do": str(step.get("do") or "")[:300]})
            if step.get("where"):
                where = ensure(_path(oid, "system", step["where"]), step["where"], {"system": step["where"]}, ["system"],
                               {"org": oid, "system": step["where"]})
                link(cnode, where, "USED", ["runs_on"], {"do": str(step.get("do") or "")[:300], "check": step.get("check")})
    if batch_nodes or batch_links:
        res = sys.prov_batch(actor, gid, batch_nodes, batch_links, organization=not exists)
        ids = res.get("node_ids") or {}
        for n in batch_nodes:
            nodes[n["content_path"]] = {"id": ids[n["ref"]], "hash": n["content_hash"]}
        for key in keys:  # recorded by node id, as later analyses look them up
            parts = key.split("|")
            parts[:2] = [ids.get(p[4:], p) if p.startswith("ref:") else p for p in parts[:2]]
            st["edges"].append("|".join(parts))
    return st


def held(sys, actor, gid: str) -> dict:
    """The backend graph as state ``publish`` keeps: each content path's current node (one no
    ``REVISED_BY`` edge leads away from) with its content hash, and the edges between current nodes by the same keys
    ``publish`` gives them."""
    found = sys.prov_nodes(actor, gid)
    edges: dict[str, dict] = {}
    for n in found:
        for e in sys.prov_edges(actor, gid, n["id"]):
            edges[e.get("id") or f"{e['source_id']}|{e['target_id']}|{e.get('category')}"] = e
    superseded = {e["source_id"] for e in edges.values() if e.get("category") == "REVISED_BY"}
    current = {n["content_path"]: n for n in found if n.get("content_path") and n["id"] not in superseded}
    ids = {n["id"] for n in current.values()}
    return {"graph": gid,
            "nodes": {path: {"id": n["id"], "hash": (n.get("node_integrity") or {}).get("content_hash")}
                      for path, n in current.items()},
            "edges": [f"{e['source_id']}|{e['target_id']}|{e.get('category')}|{','.join(e.get('labels') or [])}|"
                      f"{_h(e.get('metadata') or {})[7:19]}" for e in edges.values()
                      if e.get("category") != "REVISED_BY" and e["source_id"] in ids and e["target_id"] in ids]}


def relations(sys, actor, oid: str, cid: str) -> dict:
    """Relations of one component in the organization's graph, read as ``actor``."""
    gid = graph_id(oid)
    try:
        node = sys.prov_node_by_path(actor, gid, _path(oid, "component", cid))
    except BackendError as e:
        return {"in_graph": False, "error": str(e)[:200]}
    if not node:
        return {"in_graph": False, "relations": []}
    nid = sys.prov_latest(actor, gid, node.get("id"))
    out = []
    for e in sys.prov_edges(actor, gid, nid):
        if e.get("category") == "REVISED_BY":
            continue
        other = e["target_id"] if e["source_id"] == nid else e["source_id"]
        try:
            on = sys.prov_node(actor, gid, other) or {}
        except BackendError:
            on = {}
        meta = on.get("metadata") or {}
        # what the other end is, for the screen to open: a dependency (entity), a response control, or the organization
        out.append({"direction": "out" if e["source_id"] == nid else "in", "category": e.get("category"),
                    "labels": e.get("labels") or [], "name": on.get("name"), "entity": meta.get("entity"),
                    "control": meta.get("control"), "evidence": (e.get("metadata") or {}).get("evidence") or []})
    return {"in_graph": True, "graph": gid, "node": nid, "relations": out}
