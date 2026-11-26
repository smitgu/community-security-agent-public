"""What an organization decided, who decided it and when, kept append-only in ``orgs/<alias>/history.jsonl``: an
entry is added and never rewritten, and each finding's review now is derived from it.

* **Findings.** A finding is followed by its record and component (``key``): its id (A3) changes from one analysis
  to the next, these do not. An entry is added when an analysis or a targeted triage gives it a state and a priority
  other than its last ones (``assessed``: by the agent, with its model), when the team reviews it or clears its
  review (``review``: the signed-in person, or the agent at that person's request in the conversation), when its
  act-by changes (``act_by``: by Orrery's act-by rules, which compute it when the analysis is read), and when a full
  analysis no longer reports it (``gone``).
* **Approvals.** An entry is added for each step of a plan executed (with the sign-off its approver confirmed), each
  incident reported, decided again, resolved or reopened by the team, each share drafted, changed, published, set aside
  or brought back, each need disclosed, claimed or unclaimed, each result published, each file of the organization a
  member removed (``file``, by its path), each action the agent prepared and the team approved or
  declined, and each change of the team's rule that publishes GREEN items without a click: each with the signed-in
  person who gave it, or the rule and who set it. What the deployment's operator publishes for everyone (a shared
  report or document), each change of its registries (a relationship, a link of one, a source, a trusted verifier),
  each head-to-head run it starts (with the model and the estimate it was shown), and each contribution to the
  verification fund it reviews and each quarter it closes go to the platform's own history (``platform``); a receipt
  acknowledged goes to the organization's.
* ``reviews`` is each finding's review now (its last review entry, unless that cleared it); the stored analysis
  applies it (``analysis._apply_reviews``), so the state shown is the agent's last one with the team's review over it.
"""
from __future__ import annotations

import threading
import time

from risk_triage.sources import now_iso

from .access import recorded
from .state import S

_LOCK = threading.Lock()  # entries that depend on the last one (``assessed``, ``act_by``) are added one at a time
AGENT_RUNS = ("analysis", "targeted")


def key(a: dict) -> str:
    """A finding's key in the history: its record and its component."""
    return f"{a.get('item_id') or ''}|{a.get('component_id') or ''}"


def _by(by) -> dict:
    """Who an entry is by: a person or a rule (``access.recorded``), the agent (``{"agent": <task>, "model"}``) or
    Orrery's own rules (``{"code": <which>}``)."""
    if isinstance(by, dict) and (by.get("agent") or by.get("code")):
        return dict(by)
    return recorded(by)


def append(oid: str, subject: str, ident: str, event: str, by, **details) -> dict:
    """Add one entry: what (``subject``, its ``ident``), what happened (``event``), who (``by``) and when."""
    return S.orgs.log(oid, "history").append({"at": now_iso(), "ts": time.time(), "subject": subject, "id": ident,
                                              "event": event, "by": _by(by), **details})


def _platform_log():
    from .store import JsonLines

    return JsonLines(S.orgs.root.parent / "history.jsonl")


def platform(subject: str, ident: str, event: str, by, **details) -> dict:
    """Add one entry to the platform's own history (``ORRERY_DATA_DIR/history.jsonl``): what the deployment's operator
    publishes for everyone (a shared report or document), changes in a registry (a relationship, a link of one, a
    source, a trusted verifier), starts (a head-to-head run) or decides for the verification fund (a contribution
    reviewed, a quarter closed), acting for no organization."""
    return _platform_log().append({"at": now_iso(), "ts": time.time(), "subject": subject, "id": ident, "event": event,
                                   "by": _by(by), **details})


def platform_entries(subject: str | None = None, ident: str | None = None) -> list[dict]:
    """The platform's history, newest first (of one ``subject``, one ``ident``)."""
    rows = [e for e in reversed(_platform_log().read())
            if (subject is None or e.get("subject") == subject) and (ident is None or e.get("id") == ident)]
    for row in rows:
        if row.get("subject") == "race" and "model" in row:
            row["model"] = S.recorded_model_key(row["model"])
    return rows


def entries(oid: str, subject: str | None = None, ident: str | None = None) -> list[dict]:
    """The entries, oldest first; of one ``subject`` and ``ident`` when given."""
    return [e for e in S.orgs.log(oid, "history").read()
            if (subject is None or e.get("subject") == subject) and (ident is None or e.get("id") == ident)]


def reviews(oid: str) -> dict[str, dict]:
    """Each finding's review now, by its key: its last review entry, unless that one cleared it."""
    out: dict[str, dict] = {}
    for e in entries(oid, "finding"):
        if e.get("event") != "review":
            continue
        if (e.get("review") or {}).get("status") == "clear":
            out.pop(e["id"], None)
        else:
            out[e["id"]] = e
    return out


def review_view(e: dict | None) -> dict | None:
    """A review entry as it shows on its finding."""
    if not e:
        return None
    r = e.get("review") or {}
    return {"status": r.get("status"), "reason_code": r.get("reason_code") or "", "note": r.get("note") or "",
            "by": e.get("by"), "at": e.get("at")}


def review(oid: str, a: dict, status: str, by, reason_code: str = "", note: str = "") -> dict:
    """The team's decision on finding ``a`` (``clear`` withdraws its review)."""
    return append(oid, "finding", key(a), "review", by, finding=a.get("id"), title=a.get("title"),
                  item_id=a.get("item_id"), component=a.get("component_id"),
                  review={"status": status, "reason_code": reason_code or "", "note": note or ""})


def assessed(oid: str, tri: dict, by: dict, run: str) -> int:
    """Record the state and priority the agent gave each finding of ``tri`` (``assessed``: its own, before the team's
    review), where they differ from its last ones; after a full analysis (``run`` "analysis"), the findings it no
    longer reports as gone. Returns how many entries were added."""
    if run not in AGENT_RUNS:
        raise ValueError(f"an agent's run is one of {AGENT_RUNS}")
    with _LOCK:
        last: dict[str, dict] = {}
        for e in entries(oid, "finding"):
            if e.get("event") in ("assessed", "gone"):
                last[e["id"]] = e
        added, seen = 0, set()
        for a in tri.get("assessments") or []:
            k = key(a)
            seen.add(k)
            own = a.get("assessed") or a
            state, priority = own.get("applicability"), own.get("priority")
            prev = last.get(k)
            if prev and prev["event"] == "assessed" and (prev.get("state"), prev.get("priority")) == (state, priority):
                continue
            append(oid, "finding", k, "assessed", by, run=run, finding=a.get("id"), title=a.get("title"),
                   item_id=a.get("item_id"), component=a.get("component_id"), state=state, priority=priority)
            added += 1
        if run == "analysis":
            for k, prev in last.items():
                if k not in seen and prev["event"] == "assessed":
                    append(oid, "finding", k, "gone", by, run=run, finding=prev.get("finding"), title=prev.get("title"),
                           item_id=prev.get("item_id"), component=prev.get("component"))
                    added += 1
        return added


def _act_by_of(ab: dict) -> tuple:
    """What an act-by is, for telling a change: when (``now``, a time or none) and the signal that set it."""
    now = [b.get("signal") for b in ab.get("basis") or [] if b.get("deadline") == "now"]
    signal = ab.get("set_by") or (now[0] if now else None)
    return ab.get("when"), signal


def act_by(oid: str, tri: dict) -> int:
    """Record each finding's act-by (computed by ``urgency.annotate``) where it differs from its last recorded one,
    by Orrery's act-by rules. Returns how many entries were added."""
    with _LOCK:
        last = {e["id"]: e for e in entries(oid, "finding") if e.get("event") == "act-by"}
        added = 0
        for a in tri.get("assessments") or []:
            ab = a.get("act_by")
            if not isinstance(ab, dict):
                continue
            when, signal = _act_by_of(ab)
            prev = last.get(key(a))
            if prev and (prev.get("when"), prev.get("signal")) == (when, signal):
                continue
            append(oid, "finding", key(a), "act-by", {"code": "act-by rules"}, finding=a.get("id"), title=a.get("title"),
                   item_id=a.get("item_id"), component=a.get("component_id"), when=when, signal=signal,
                   label=str(ab.get("label") or "").replace(" (overdue)", ""),
                   basis=[b.get("text") for b in ab.get("basis") or [] if b.get("text")][:4])
            added += 1
        return added


def of_finding(oid: str, aid: str) -> list[dict]:
    """The history of the analysis's finding ``aid`` (by its key), newest first."""
    tri = S.orgs.doc(oid, "triage").read() or {}
    a = next((x for x in tri.get("assessments") or [] if x.get("id") == aid), None)
    if a is None:
        return []
    return list(reversed(entries(oid, "finding", key(a))))
