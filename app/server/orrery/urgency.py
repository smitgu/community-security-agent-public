"""Each finding's "act by", with its basis, and how fast it was detected: added to an organization's analysis when
it is read (``annotate``), from the signals Orrery keeps (``signals.py``: CISA KEV, FIRST EPSS), what the record's
source states (a public exploit, a recent incident, related incidents), the organization's open incidents and its
profile's remediation targets (``risk_triage.deadline``). The model never sets a deadline. An act-by that changed
since it was last read is added to the organization's history (``history.act_by``).

Findings are ordered by it: "Now" first, then by the time to act by, then those with no deadline signal by
priority. The priorities (P1-P3) and the checking budget stay as the agent set them.
"""
from __future__ import annotations

import time
from datetime import datetime, timezone

from risk_triage import deadline
from risk_triage.agent_triage import PRIORITY_ORDER
from risk_triage.model import Item

from .fast_path import cited_cves, cves_of  # noqa: F401 - cited_cves: what EPSS is asked for
from .state import S
from .timing import epoch


def _recent(it: Item, now: float) -> dict | None:
    if it.kind != "incident" or not it.date:
        return None
    try:
        day = datetime.strptime(it.date[:10], "%Y-%m-%d").replace(tzinfo=timezone.utc).timestamp()
    except ValueError:
        return None
    if now - day > (deadline.RECENT_INCIDENT_DAYS + 1) * 86400:
        return None
    return {"id": it.id, "title": it.title, "date": it.date, "publisher": it.provenance.publisher}


def _related(it: Item) -> dict | None:
    cls = it if it.kind == "incident-class" else next(
        (S.intel.items[r] for r in it.related if str(r).startswith("INC:") and r in S.intel.items), None)
    if cls is None or not (cls.stats or {}).get("recent"):
        return None
    return {"count": int(cls.stats["recent"]), "years": 3, "title": cls.title, "publisher": cls.provenance.publisher}


def _exposure(it: Item) -> str | None:
    if it.id.startswith("MAL-"):
        return f"a malicious package release is installed ({it.id})"
    if it.kind == "ioc":
        return f"your files reference an address listed in {it.title}"
    return None


def _open_incident(it: Item | None, a: dict, incidents: list[dict]) -> dict | None:
    for x in incidents:
        e = x.get("event") or {}
        if x.get("status") == "resolved" or e.get("drill"):
            continue
        if it is not None and (e.get("record") == it.id or (e.get("target") and e["target"] in it.targets)):
            return {"id": x["id"], "title": (x.get("plan") or {}).get("headline") or e.get("title")}
        if any(m.get("component") == a.get("component_id") and m.get("ref") == a.get("id") for m in e.get("matches") or []):
            return {"id": x["id"], "title": e.get("title")}
    return None


def act_by(a: dict, tri: dict, incidents: list[dict], targets: dict, now: float | None = None) -> dict:
    now = time.time() if now is None else now
    it = S.intel.items.get(a.get("item_id") or "")
    ids = [x for x in [a.get("item_id"), *(a.get("merged") or [])] if x]
    items = [S.intel.items[i] for i in ids if i in S.intel.items]
    cves = sorted({c for x in items for c in cves_of(x)})
    seen = epoch(a.get("seen_at")) or epoch(tri.get("at")) or now
    return deadline.derive(
        applicability=a.get("applicability") or "insufficient", seen_at=seen, now=now,
        severity=it.severity if it is not None else None, kev=S.signals.kev_for(cves), epss=S.signals.epss_for(cves),
        exploit=sorted({u for x in items for u in (x.stats or {}).get("exploit_refs") or []}),
        incident=_open_incident(it, a, incidents), exposure=_exposure(it) if it is not None else None,
        recent_incident=_recent(it, now) if it is not None else None, related=_related(it) if it is not None else None,
        targets=targets)


def annotate(oid: str, tri: dict | None, now: float | None = None) -> dict | None:
    """The analysis as the screen shows it: each finding with the team's review now (derived from the history), its
    act-by and its detection timings, in the order of urgency ("Now", then by act-by, then by priority)."""
    if not tri:
        return tri
    from . import history
    from .analysis import _apply_reviews

    _apply_reviews(tri, history.reviews(oid))
    incidents = (S.orgs.doc(oid, "incidents", {"items": []}).read() or {}).get("items") or []
    targets = deadline.remediation_targets((S.orgs.doc(oid, "profile").read() or {}).get("remediation_targets"))
    for a in tri.get("assessments") or []:
        a["act_by"] = act_by(a, tri, incidents, targets, now)
        t = S.timings.row(a.get("item_id") or "", oid)
        if t.get("matched") or t.get("triaged") or t.get("fetched"):
            a["timing"] = t
    tri["assessments"] = sorted(tri.get("assessments") or [], key=lambda a: (
        a["act_by"]["rank"], PRIORITY_ORDER.get(a.get("priority"), 5), -float(a.get("user_need") or 0)))
    tri["actByRules"] = {"epss": [{"atLeast": p, "hours": h} for p, h in deadline.EPSS_TIERS],
                         "exploitHours": deadline.EXPLOIT_HOURS, "recentIncidentDays": deadline.RECENT_INCIDENT_DAYS,
                         "frequentDays": deadline.FREQUENT_DAYS, "targets": targets}
    history.act_by(oid, tri)  # an act-by that changed since it was last read (a signal came, a review) is recorded
    return tri
