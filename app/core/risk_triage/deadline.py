"""When a finding must be acted on, and why: derived from cited signals and the organization's own targets,
never written by a model.

* **Now**: the weakness is exploited in the wild (CISA KEV lists one of its CVEs); something is happening now (an
  incident open for this organization about it, or an incident at a dependency reported in the last three days);
  or the exposure is confirmed in this organization (a malicious package installed, contact with a listed address).
* **Before exploitation becomes likely**: FIRST EPSS, the probability of exploitation activity in the next 30
  days (``EPSS_TIERS``: at least 50 % gives 24 hours, at least 10 % gives 72 hours, at least 1 % gives the 30 days
  the score covers; below 1 % gives no deadline); a public exploit or proof of concept the source names (72 hours,
  the tier of a 10 % score); related incidents recurring at least monthly across DeFi (DeFiLlama), their mean
  interval.
* **The organization's own remediation targets**, from its profile: hours per severity (critical 72, say).

The earliest deadline wins, and every signal is listed with its source, including those that set none. With no
signal at all the answer is "no deadline signal", not a guess. Deadlines run from when the finding was first seen,
so they do not move while nothing changes; "now" stays now.
"""
from __future__ import annotations

import math
from datetime import datetime, timezone

EPSS_TIERS = ((0.5, 24), (0.1, 72), (0.01, 30 * 24))  # (probability at least, hours)
EXPLOIT_HOURS = 72
RECENT_INCIDENT_DAYS = 3
FREQUENT_DAYS = 30
SEVERITIES = ("critical", "high", "medium", "low")
NEVER = 1e13  # the rank of a finding with no deadline: after every dated one


def fmt(ts: float) -> str:
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%d %H:%M UTC")


def _iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _pct(p: float) -> str:
    return f"{p * 100:.1f} %" if p < 0.995 else "over 99 %"


def remediation_targets(v) -> dict[str, float]:
    """A profile's remediation targets: hours per severity, positive and finite, the known severities only."""
    out = {}
    for k, h in (v or {}).items() if isinstance(v, dict) else []:
        k = str(k).strip().lower()
        try:
            h = float(h)
        except (TypeError, ValueError):
            continue
        if k in SEVERITIES and math.isfinite(h) and 0 < h <= 24 * 366:
            out[k] = h
    return out


def derive(*, applicability: str, seen_at: float, now: float, severity: str | None = None, kev: dict | None = None,
           epss: dict | None = None, exploit: list[str] | None = None, incident: dict | None = None,
           exposure: str | None = None, recent_incident: dict | None = None, related: dict | None = None,
           targets: dict | None = None) -> dict:
    """The act-by of one finding: ``{"when": "now" | ISO time | None, "at", "label", "basis": [...], "rank"}``.
    ``basis``: each signal considered, ``{"signal", "text", "deadline": "now" | ISO | None, "source"}``."""
    if applicability == "ruled_out":
        return {"when": None, "at": None, "label": "Ruled out: no deadline", "basis": [], "rank": 2 * NEVER}
    basis: list[dict] = []

    def add(signal: str, text: str, deadline, source: str | None = None) -> None:
        basis.append({"signal": signal, "text": text, "source": source,
                      "deadline": deadline if deadline in ("now", None) else _iso(deadline)})

    if kev:  # ``source``: the catalog that lists it (CISA's, or another in its schema)
        add("kev", f"{kev['source']} lists {kev.get('cve')} as exploited in the wild (added {kev.get('added') or '?'}"
                   + (f"; US federal agencies must remediate by {kev['due']}" if kev.get("due") else "") + ")",
            "now", kev["source"])
    if incident:
        add("incident", f"incident open now: {incident.get('title') or incident.get('id')}", "now", "your incidents")
    if exposure and applicability == "confirmed":
        add("exposure", f"confirmed in your systems: {exposure}", "now", "your files")
    if recent_incident:
        add("incident", f"{recent_incident.get('title')} reported {recent_incident.get('date')} "
                        f"({recent_incident.get('publisher') or 'source'}): it is happening now", "now",
            recent_incident.get("publisher"))
    if epss and epss.get("epss") is not None:
        p = float(epss["epss"])
        hours = next((h for floor, h in EPSS_TIERS if p >= floor), None)
        text = (f"EPSS {_pct(p)} for {epss.get('cve')} (FIRST, {epss.get('date') or 'latest'}): probability of "
                f"exploitation activity in the next 30 days")
        add("epss", text + (f"; at or above {_pct(next(f for f, h in EPSS_TIERS if h == hours))} → within {hours} h"
                            if hours else "; below 1 %, no deadline from it"),
            seen_at + hours * 3600 if hours else None, "FIRST EPSS")
    for url in (exploit or [])[:3]:
        add("exploit", f"a public exploit or proof of concept is named by the source ({url}) → within {EXPLOIT_HOURS} h",
            seen_at + EXPLOIT_HOURS * 3600, url)
    if related and related.get("count", 0) >= 2 and related.get("years"):
        days = related["years"] * 365 / related["count"]
        if days <= FREQUENT_DAYS:
            add("incidents", f"{related['count']} related incidents in the last {related['years']:g} years "
                             f"({related.get('title')}, {related.get('publisher') or 'DeFiLlama'}): one every "
                             f"{days:.0f} days on average", seen_at + days * 86400, related.get("publisher"))
    hours = (targets or {}).get(str(severity or "").lower())
    if hours:
        add("profile", f"your remediation target for {severity} findings: {hours:g} h (profile)", seen_at + hours * 3600,
            "your profile")
    if any(b["deadline"] == "now" for b in basis):
        return {"when": "now", "at": now, "label": "Now", "basis": basis, "rank": 0}
    dated = [b for b in basis if b["deadline"]]
    if not dated:
        return {"when": None, "at": None, "label": "No deadline signal", "basis": basis, "rank": NEVER}
    first = min(dated, key=lambda b: b["deadline"])
    at = datetime.fromisoformat(first["deadline"].replace("Z", "+00:00")).timestamp()
    over = " (overdue)" if at < now else ""
    return {"when": first["deadline"], "at": at, "label": f"Act by {fmt(at)}{over}", "basis": basis, "rank": at,
            "set_by": first["signal"]}
