"""De-identified figures across a set of organizations: how many depend on each service, carry an unbounded
chokepoint on it, have a finding that applies on the same record, had an incident or published a report in a month.

Every figure is a count of organizations, never of one organization's items, and none below the threshold is shown
(``threshold``: ``ORRERY_AGGREGATE_MIN``, 3 unless the deployment sets more; a value below 3 stops the server with
why). Nor is a count whose complement is below it: the reader knows which organizations the set holds (a supervisor
its institutions by name, the operator the community), so a count of all of them, or of all but one or two, would say
what each of them has. A count is shown only when at least the threshold have it and at least the threshold do not, so
a set of fewer than twice the threshold gives no figure at all. What a cell left out would have said is not shown
either: only how many cells were left out. A record is named only when every member may read it (or it is a public
advisory); a service by its public name.

Who reads which set: the deployment's operator, the whole community (``routes/roles.py``, under ``/api/admin``); a
supervisor, the institutions on its links of a relationship in force that grants it ``aggregates`` (``supervision.py``).
"""
from __future__ import annotations

import os

from .trial_results import visible_reply, workspace_analysis

FLOOR = 3  # no deployment shows a count below this


def threshold() -> int:
    """The least count shown (``ORRERY_AGGREGATE_MIN``); ValueError for one below ``FLOOR`` or not a number."""
    raw = os.environ.get("ORRERY_AGGREGATE_MIN", str(FLOOR)).strip()
    try:
        k = int(raw)
    except ValueError:
        raise ValueError(f"ORRERY_AGGREGATE_MIN={raw!r} is not a whole number (the least count of organizations shown "
                         f"in a de-identified figure, {FLOOR} or more)") from None
    if k < FLOOR:
        raise ValueError(f"ORRERY_AGGREGATE_MIN={k}: no de-identified figure shows a count below {FLOOR}")
    return k


def _incident_kind(x: dict) -> str:
    e = x.get("event") or {}
    if e.get("source") == "chain":
        return "chain alert"
    if x.get("reported_by") or e.get("source") == "team":
        return "reported by the team"
    if e.get("kind") == "shared-record":
        return "a member's report"
    return "a new record matched"


def _orgs_by(S, orgs: list[str]) -> dict[str, dict[str, set[str]]]:
    """For each figure, key -> the organizations it counts."""
    from . import history
    from .viewer import shared_openly

    out: dict[str, dict[str, set[str]]] = {k: {} for k in ("dependencies", "chokepoints", "findings", "incidents",
                                                           "reports")}

    def add(table, key, oid):
        out[table].setdefault(key, set()).add(oid)

    for oid in orgs:
        org, tri = workspace_analysis(S, oid)
        org, tri = org or {}, tri or {}
        for c in org.get("components") or []:
            for d in c.get("depends_on") or []:
                add("dependencies", d, oid)
        for c in tri.get("chokepoints") or []:
            if c.get("target") and not any(v.get("verified") for v in c.get("verified_by") or []):
                add("chokepoints", c["target"], oid)
        for a in tri.get("assessments") or []:
            it = S.intel.items.get(a.get("item_id"))
            if (a.get("applicability") in ("confirmed", "assumed") and a.get("priority") in ("P1", "P2") and it is not None
                    and (it.provenance.source_kind == "advisory-db" or shared_openly(S, it))):
                add("findings", it.id, oid)
        for x in (S.orgs.doc(oid, "incidents").read() or {}).get("items") or []:
            if not (x.get("event") or {}).get("drill") and x.get("at"):
                add("incidents", f"{x['at'][:7]} · {_incident_kind(x)}", oid)
        for e in history.entries(oid, "share"):
            if e.get("event") == "published" and e.get("at"):
                add("reports", e["at"][:7], oid)
    return out


TABLES = (
    ("dependencies", "Depend on it", "organizations whose components depend on the service"),
    ("chokepoints", "Unbounded chokepoint on it", "organizations with a chokepoint on the service that no verified "
                                                  "result bounds"),
    ("findings", "A finding that applies, P1 or P2", "organizations with a confirmed or assumed P1 or P2 finding on the "
                                                     "record"),
    ("incidents", "Incidents by month and how they started", "organizations with at least one incident that month, "
                                                              "drills left out"),
    ("reports", "Reports published by month", "organizations that published at least one report, advisory or answer "
                                               "that month"),
)


def shown(count: int, population: int, k: int) -> bool:
    """Whether a count of organizations out of ``population`` may be shown: at least ``k`` have it and at least ``k``
    do not (a count of all, or of all but a few, would say what each of a known set has)."""
    return k <= count <= population - k


def figures(S, orgs, k: int | None = None) -> dict:
    """The de-identified figures across organizations ``orgs`` (aliases): each table's rows with their counts, each
    with at least the threshold ``k`` counted and at least ``k`` not (``shown``); nothing when the organizations are
    fewer than twice ``k``."""
    k = threshold() if k is None else k
    orgs = sorted(set(orgs))
    if len(orgs) < 2 * k:
        return {"threshold": k, "population": None, "tables": [],
                # the screens say the rule (at least k have it and at least k do not) next to it
                "note": f"Fewer than {2 * k} organizations: no figure is shown, since none could have at least {k} "
                        f"organizations with it and {k} without"}
    R = S.resolver()
    by = _orgs_by(S, orgs)
    analysed = sum(1 for o in orgs if (visible_reply(S, S.orgs.doc(o, "triage").read()) or {}).get("at"))
    tables = []
    for tid, title, unit in TABLES:
        rows, left_out = [], 0
        for key, who in by[tid].items():
            if not shown(len(who), len(orgs), k):
                left_out += 1
                continue
            label = (R.name(key) if tid in ("dependencies", "chokepoints") else
                     getattr(S.intel.items.get(key), "title", key) if tid == "findings" else key)
            rows.append({"key": key, "label": label, "count": len(who)})
        rows.sort(key=lambda r: (-r["count"], r["key"]) if tid not in ("incidents", "reports") else r["key"])
        tables.append({"id": tid, "title": title, "unit": unit, "rows": rows, "left_out": left_out})
    return {"threshold": k, "population": len(orgs), "analysed": analysed if shown(analysed, len(orgs), k) else None,
            "tables": tables}
