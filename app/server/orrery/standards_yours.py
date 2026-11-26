"""Your own organization's records behind each row of the standards map, so the Standards view leads from a
standard to what it means for you.

This module fills the rows whose records only the server holds: which shared item an assessment rests on
(advisory, supplier VEX, report, technique), the community's requirements and results, the profile. The
screen adds the rows it can fill from what it already has (files, controls, incidents, chokepoints, share
drafts). Each link is ``{kind, id, title, ref}``; ``kind`` says where the screen opens it (an assessment,
a chokepoint, a component, a shared item, a file, a target, a tab, a view, a URL) and ``ref`` what it opens.
The community document given here is already the viewer's own view of it (``viewer.community_view``).
"""
from __future__ import annotations

from risk_triage.model import Item, org_from_dict
from .ladder import vex_for, vex_status

LIMIT = 12  # links per row


def _link(kind: str, id: str, title: str, ref: str | None = None) -> dict:
    return {"kind": kind, "id": id, "title": title, "ref": ref or id}


def _add(out: dict[str, list[dict]], row: str, link: dict) -> None:
    lst = out.setdefault(row, [])
    if len(lst) < LIMIT and not any(x["kind"] == link["kind"] and x["id"] == link["id"] for x in lst):
        lst.append(link)


def _disclosed(d: dict | None) -> str:
    d = d or {}
    if not d:
        return "no per-fact disclosure recorded"
    return (f"{len(d.get('share') or [])} fact(s) disclosed, {d.get('kept_private') or 0} kept private, "
            f"{len(d.get('commitments') or [])} commitment(s)")


def _org(org: dict | None):
    try:
        return org_from_dict(org) if org else None
    except (TypeError, KeyError):  # an incomplete organization document: no supplier statements to match against
        return None


def yours(oid: str, org: dict | None, triage: dict | None, items: dict[str, Item], community: dict,
          profile: dict | None) -> dict[str, list[dict]]:
    """Row id -> links to this organization's own records for that row."""
    out: dict[str, list[dict]] = {}
    oc = _org(org)
    name = {c["id"]: c.get("name") or c["id"] for c in (org or {}).get("components") or [] if c.get("id")}
    tri = triage or {}
    chokes = tri.get("chokepoints") or []
    for a in tri.get("assessments") or []:
        it = items.get(a["item_id"])
        comp = name.get(a["component_id"], a["component_id"])
        kind = it.kind if it else None
        if kind == "advisory":
            _add(out, "cve", _link("assessment", a["id"], f"{it.id} · {comp} · {a['applicability']}"))
            for e in a.get("evidence") or []:
                if e.get("kind") == "file" and e.get("origin") == "mechanical":
                    _add(out, "cve", _link("file", e["ref"], f"{e['ref']} · lockfile or manifest"))
            _add(out, "vex", _link("assessment", a["id"], f"your VEX: {it.id} is {vex_status(a['applicability'])} in {comp}"))
            for v in vex_for(it, oc.component(a["component_id"]) if oc else None, items):
                _add(out, "vex", _link("item", v["item"], f"{v['by']}: {v.get('product') or v.get('name')} is {v.get('status')}"))
            for cwe in it.stats.get("cwe") or []:
                n = str(cwe).upper().removeprefix("CWE-")
                if n.isdigit():
                    _add(out, "techniques", _link("url", f"CWE-{n}", f"CWE-{n} · {it.id}",
                                                  f"https://cwe.mitre.org/data/definitions/{n}.html"))
        elif it is not None:
            # no CVE: the applicability statement is Orrery's own (candidate), keyed to the pattern or technique
            _add(out, "applicability", _link("assessment", a["id"], f"{it.id}: {a['applicability']} · {comp}"))
            if kind == "technique":
                _add(out, "techniques", _link("assessment", a["id"], f"{it.id} {it.title} · {comp}"))
            if kind in ("report", "ioc", "actor"):
                _add(out, "stix", _link("item", it.id, f"{it.title} · {comp}"))
    for cp in chokes:
        for iid in cp.get("pressure") or []:
            it = items.get(iid)
            if it is not None and it.kind in ("report", "ioc", "actor"):
                _add(out, "stix", _link("item", it.id, f"{it.title} · pressure on {cp.get('title', cp['id']).split(' — ')[0]}"))
    _community(out, oid, chokes, community)
    _register(out, oid, community, profile)
    return out


def _community(out: dict[str, list[dict]], oid: str, chokes: list[dict], community: dict) -> None:
    """The requirements this organization disclosed, the answers it shared or received, and who its reports reached."""
    findings = {f["id"]: f for f in community.get("findings") or []}
    by_target = {cp.get("target"): cp for cp in chokes}
    for n in community.get("needs") or []:
        dem = n.get("requesters") or []
        if not any(d.get("from") == oid for d in dem):
            continue
        inst = sum(1 for d in dem if d.get("role") == "institution")
        sup = sum(1 for d in dem if d.get("role") == "supervisor")
        title = f"{n.get('title') or n['id']} · held by {inst} institution(s), {sup} supervisor(s) · {n.get('status', 'open')}"
        cp = by_target.get(n.get("target"))
        _add(out, "requirements", _link("chokepoint", cp["id"], title) if cp else _link("item", f"NEED:{n['id']}", title))
        f = findings.get(n.get("finding") or "")
        if f:
            _add(out, "answers", _link("item", f["id"], f"answer to your requirement: {f['title']} · {_disclosed(f.get('disclosure'))}"))
    for f in findings.values():
        if f.get("verifier_id") == f"org-{oid}":
            _add(out, "answers", _link("item", f["id"], f"your result: {f['title']} · {_disclosed(f.get('disclosure'))}"))
            if str(f.get("tlp") or "").upper() in ("AMBER+STRICT", "RED"):
                _add(out, "distribution", _link("item", f["id"], f"{f['title']} · TLP:{f['tlp']} · to its verifier and those who asked"))
    for r in community.get("reports") or []:
        if r.get("org") != oid:
            continue
        _add(out, "answers", _link("item", r["id"], f"your {r.get('report_kind') or 'report'}: {r['title']} · {_disclosed(r.get('disclosure'))}"))
        count = r.get("audience_count", len(r.get("audience_ids") or []))
        if count:
            # the publisher learns how many it reached (itself excluded), never who
            reached = max(0, count - 1)
            target = ", ".join(r.get("targets") or []) or "the target"
            _add(out, "distribution", _link("item", r["id"], f"{r['title']} · TLP:{r.get('tlp')} · reached {reached} "
                                                             f"organization(s) that depend on {target}"))


def _register(out: dict[str, list[dict]], oid: str, community: dict, profile: dict | None) -> None:
    """This organization's entry in the capability register: its profile, and the targets it covers."""
    p = profile or {}
    if p:
        _add(out, "register", _link("tab", "profile", f"your profile: operates {len(p.get('operates') or [])}, maintains "
                                                      f"{len(p.get('maintains') or [])}, can verify {len(p.get('can_verify') or [])}"))
    ent = next((v for v in community.get("verifiers") or [] if v.get("id") == f"org-{oid}"), None)
    if ent:
        methods = ", ".join((ent.get("methods") or [])[:3]) or "methods not stated"
        _add(out, "register", _link("mode", "share", f"your register entry: {len(ent.get('modules') or [])} target(s) · {methods}"))
    for k in ("operates", "maintains"):
        for x in p.get(k) or []:
            if x.get("target") and x.get("known"):
                _add(out, "register", _link("cluster", x["target"], f"{k} {x.get('name') or x['target']}"))
