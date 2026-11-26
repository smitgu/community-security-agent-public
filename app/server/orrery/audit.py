"""An audit's view of an institution: its evidence on record against a criteria catalogue (``criteria.py``), as a gap
view, and the evidence requests the auditor's agent drafts for the gaps.

Who reads it: the institution itself (what its auditor sees), and an organization that holds an audit engagement with
it, a relationship in force that grants ``evidence`` from the institution to it (``relationships.granted``), for as
long as the engagement lasts. Nothing else gives access: an organization's role (its profile says auditor) does not.
Each read by an auditor is recorded in the institution's history (who, for which engagement, when; at most once an
hour per person and engagement), so the institution sees who looked.

What the view holds is the evidence Orrery keeps for the institution, as kinds (``EVIDENCE``), each with how much is on
record and since when: counts and dates, never the content (its files, its findings' text, its controls' steps); an
auditor asks for that, and the institution answers. A control is "on record" when every kind of evidence bearing on
it is, "partly" when some is, "none on record" when none is, and "outside" when no evidence Orrery keeps bears on it
(for the on-site audit). That is not an opinion on the control: the auditor judges.
"""
from __future__ import annotations

import json
import re
import time

from risk_triage.sources import now_iso

from . import criteria, relationships
from .trial_results import hides_reply, visible_reply, workspace_analysis

# the kinds of evidence Orrery keeps for an organization, in the words the gap view shows
EVIDENCE = {
    "inventory": "components and packages found in its files",
    "suppliers": "the services and components it depends on",
    "supplier-risk": "dependencies where a failure would be large, with their loss bounds",
    "vulnerabilities": "findings on advisories, each with its state",
    "threats": "findings on attack techniques, incident classes and reports",
    "intel": "shared records and public sources its findings rest on",
    "reviews": "decisions a person recorded on findings",
    "controls": "response controls on record, with who may run them and their sign-off",
    "incidents": "incidents opened, each with its plan",
    "executions": "steps approved with the sign-off confirmed (prepared, not executed: Orrery is not connected)",
    "sharing": "reports, advisories and answers it published",
    "needs": "information needs it disclosed about what it depends on",
    "receipts": "receipts acknowledged for what reached it along a relationship",
    "history": "the append-only record of who decided what",
}
STATUSES = ("on record", "partly", "none on record", "outside")
ADVISORY = re.compile(r"^(CVE|GHSA|MAL|OSV|PYSEC|RUSTSEC|GO|JVNDB|GSD)-", re.I)
READ_EVERY = 3600  # an auditor's reads, recorded at most once an hour per person and engagement


class Refused(PermissionError):
    """No access to an institution's evidence now, with why."""


def _latest(*times) -> str | None:
    got = [t for t in times if t]
    return max(got) if got else None


def evidence_on_record(S, oid: str) -> dict[str, dict]:
    """Each kind of evidence (``EVIDENCE``) Orrery keeps for organization ``oid``: how much is on record (``count``),
    the latest time it changed (``latest``) and a line of counts (``detail``)."""
    from . import history

    org, tri = workspace_analysis(S, oid)
    org, tri = org or {}, tri or {}
    ctl = visible_reply(S, S.orgs.doc(oid, "controls").read()) or {}
    incidents = (S.orgs.doc(oid, "incidents").read() or {}).get("items") or []
    hist = [event for event in history.entries(oid) if not (
        (actor := event.get("by") or {}).get("agent") and hides_reply(S, {"llm": actor.get("model")})
    )]
    at = tri.get("at")
    out: dict[str, dict] = {}

    def put(kind, count, detail, latest=None):
        out[kind] = {"count": int(count), "latest": latest if count else None, "detail": detail}

    comps = org.get("components") or []
    put("inventory", len(comps), f"{len(comps)} components found in its files", at)
    deps = {d for c in comps for d in c.get("depends_on") or []} | {
        d.get("target") for d in org.get("dependencies") or [] if isinstance(d, dict) and d.get("target")}
    deps.discard(None)
    put("suppliers", len(deps), f"{len(deps)} services and components it depends on", at)
    chokes = tri.get("chokepoints") or []
    bounded = sum(1 for c in chokes if any(v.get("verified") for v in c.get("verified_by") or []))
    put("supplier-risk", len(chokes), f"{len(chokes)} chokepoints, {bounded} with a counted result", at)
    advisories = [a for a in tri.get("assessments") or [] if ADVISORY.match(str(a.get("item_id") or ""))
                  or getattr(S.intel.items.get(a.get("item_id")), "kind", None) == "advisory"]
    others = [a for a in tri.get("assessments") or [] if a not in advisories]
    for kind, rows, what in (("vulnerabilities", advisories, "findings on advisories"),
                             ("threats", others, "findings on techniques, incident classes and reports")):
        states = {}
        for a in rows:
            states[a.get("applicability") or "?"] = states.get(a.get("applicability") or "?", 0) + 1
        put(kind, len(rows), f"{len(rows)} {what}" + (" (" + ", ".join(f"{n} {s.replace('_', ' ')}" for s, n
                                                                         in sorted(states.items())) + ")" if rows else ""), at)
    records = {a.get("item_id") for a in tri.get("assessments") or [] if a.get("item_id")}
    put("intel", len(records), f"{len(records)} shared records and public sources its findings rest on", at)

    def events(subject, event):
        rows = [e for e in hist if e.get("subject") == subject and e.get("event") == event]
        return len(rows), _latest(*(e.get("at") for e in rows))

    n, last = events("finding", "review")
    put("reviews", n, f"{n} decisions recorded on findings", last)
    controls = ctl.get("controls") or []
    stated = sum(1 for c in controls if str(c.get("approval") or "").strip().lower() not in ("", "unknown"))
    put("controls", len(controls), f"{len(controls)} response controls, {stated} with a stated sign-off", ctl.get("at"))
    real = [x for x in incidents if not (x.get("event") or {}).get("drill")]
    planned = sum(1 for x in real if x.get("plan") and not hides_reply(S, x))
    drills = len(incidents) - len(real)
    put("incidents", len(real), f"{len(real)} incidents, {planned} with a plan" + (f"; {drills} drills" if drills else ""),
        _latest(*(x.get("at") for x in real)))
    for kind, subject, event, what in (("executions", "incident", "executed", "steps approved with the sign-off confirmed "
                                        "(prepared, not executed: Orrery is not connected)"),
                                       ("sharing", "share", "published", "reports, advisories and answers published"),
                                       ("needs", "need", "disclosed", "information needs disclosed"),
                                       ("receipts", "receipt", "acknowledged", "receipts acknowledged")):
        n, last = events(subject, event)
        put(kind, n, f"{n} {what}", last)
    put("history", len(hist), f"{len(hist)} entries" + (f", the first on {hist[0]['at'][:10]}" if hist else ""),
        hist[-1]["at"] if hist else None)
    return out


def gap_view(S, oid: str, catalogue: str) -> dict:
    """Organization ``oid``'s evidence on record against the criteria of ``catalogue``: each control with the kinds of
    evidence bearing on it, which are on record and which are missing, and its status (``STATUSES``)."""
    c = criteria.get(catalogue)
    ev = evidence_on_record(S, oid)
    rows, counts = [], {s: 0 for s in STATUSES}
    for x in c["items"]:
        have = [k for k in x["evidence"] if ev[k]["count"]]
        missing = [k for k in x["evidence"] if not ev[k]["count"]]
        status = ("outside" if not x["evidence"] else "on record" if not missing else "none on record" if not have
                  else "partly")
        counts[status] += 1
        rows.append({**x, "on_record": have, "missing": missing, "status": status})
    meta = S.orgs.meta(oid).read() or {}
    tri = visible_reply(S, S.orgs.doc(oid, "triage").read()) or {}
    return {"institution": {"id": oid, "name": meta.get("name") or oid,
                            "analysed": tri.get("at")},
            "catalogue": {k: v for k, v in c.items() if k != "items"}, "criteria": rows, "counts": counts,
            "evidence": {k: {**v, "what": EVIDENCE[k]} for k, v in ev.items()}}


# ------------------------------------------------------------------ who may read an institution's evidence
def _state(r: dict, now: float) -> str:
    start, end = relationships.when(r.get("valid_from")), relationships.when(r.get("valid_until"))
    if start is not None and now < start:
        return "not started"
    if end is not None and now >= end:
        return "ended"
    return "in force"


def engagements(S, oid: str, now: float | None = None) -> list[dict]:
    """The audit engagements organization ``oid`` holds (relationships that grant it ``evidence``), in force or not:
    whom each is with, and from when until when."""
    now = time.time() if now is None else now
    out = []
    for r in S.registry.relationships.all():
        if "evidence" not in (r.get("grants") or []):
            continue
        for lk in r.get("links") or []:
            if lk["to"] == oid:
                out.append({"relationship": r["id"], "name": r["name"], "institution": lk["from"],
                            "institutionName": S.org_name(lk["from"]) or lk["from"], "valid_from": r.get("valid_from"),
                            "valid_until": r.get("valid_until"), "state": _state(r, now)})
    return out


def may_read(S, reader: str, institution: str, now: float | None = None) -> dict | None:
    """The engagement under which organization ``reader`` reads ``institution``'s evidence now (None: its own), or
    Refused with why."""
    if reader == institution:
        return None
    now = time.time() if now is None else now
    for r, party in relationships.granted(S.registry.relationships.all(), reader, "evidence", now):
        if party == institution:
            return r
    name = S.org_name(institution) or institution
    held = [e for e in engagements(S, reader, now) if e["institution"] == institution]
    if held:
        e = held[0]
        when = (f"it starts on {e['valid_from']}" if e["state"] == "not started" else f"it ended on {e['valid_until']}")
        raise Refused(f"the audit engagement with {name} ({e['name']}) is not in force: {when}")
    raise Refused(f"no audit engagement with {name} grants you its evidence: the deployment's operator records one "
                  f"(Administration, Relationships), or an administrator of {name} grants it")


def record_read(S, institution: str, r: dict, by: dict, reader: str, now: float | None = None) -> bool:
    """Record in ``institution``'s history that ``by``, acting for ``reader``, read its evidence under engagement ``r``
    (once an hour per person and engagement), and tell the institution's screen (``evidence-read``). Returns whether an
    entry was added."""
    from . import history

    now = time.time() if now is None else now
    for e in reversed(history.entries(institution, "audit", r["id"])):
        if e.get("event") == "evidence read" and (e.get("by") or {}).get("sub") == by.get("sub") \
                and now - float(e.get("ts") or 0) < READ_EVERY:
            return False
    history.append(institution, "audit", r["id"], "evidence read", {**by, "for": reader},
                   relationship=r["name"], reader=reader)
    # the institution's open screen counts it at once (Whom your records reach, its roles' work)
    S.emit({"type": "evidence-read", "org": institution, "relationship": r["id"]})
    return True


def reads_of(S, institution: str) -> dict[str, dict]:
    """Per engagement over ``institution``: how many reads its history records, and the last one."""
    from . import history

    out: dict[str, dict] = {}
    for e in history.entries(institution, "audit"):
        if e.get("event") == "evidence read":
            row = out.setdefault(e["id"], {"reads": 0, "last": None})
            row["reads"] += 1
            row["last"] = e.get("at")
    return out


# ------------------------------------------------------------------ the auditor's agent: evidence requests
REQUESTS_SHAPE = """Final answer, one JSON object:
{"first": "<which controls to examine first, and why, in two sentences>",
 "requests": [{"criterion": "<a control id from the list, with nothing or part on record>",
               "ask": "<the evidence to request from the institution, concretely>",
               "why": "<what is missing on record>"}]}
Only controls of the list; never quote a standard's text beyond its id and the title given."""


def requests_task(auditor: str, view: dict, engagement: dict | None) -> str:
    gaps = [{k: x[k] for k in ("id", "title", "status", "missing", "on_record")} for x in view["criteria"]
            if x["status"] in ("partly", "none on record")]
    ev = {k: v["detail"] for k, v in view["evidence"].items()}
    # the institution is not named: what leaves for the model provider is what the requests need
    under = (f"an institution under the audit engagement {engagement['name']}, in force until "
             f"{engagement.get('valid_until')}" if engagement else "itself, as its own preparation for an audit")
    return (f"{auditor} audits {under}. Criteria: {view['catalogue']['name']}.\n"
            f"What Orrery keeps on record for the institution, by kind (counts and dates; you do not see its files or "
            f"its findings' text):\n{json.dumps(ev, ensure_ascii=False, indent=1)}\n"
            f"The controls with nothing or only part on record:\n{json.dumps(gaps, ensure_ascii=False, indent=1)}\n"
            f"Draft the evidence requests for these gaps, the ones to examine first first.\n\n{REQUESTS_SHAPE}")


def check_requests(final, view: dict) -> list[str]:
    """What is wrong with the agent's requests (sent back to it once): controls that are not gaps of the list."""
    gaps = {x["id"] for x in view["criteria"] if x["status"] in ("partly", "none on record")}
    problems = []
    for i, r in enumerate((final or {}).get("requests") or [] if isinstance(final, dict) else []):
        cid = str((r or {}).get("criterion") or "") if isinstance(r, dict) else ""
        if cid not in gaps:
            problems.append(f"requests[{i}]: {cid or 'no control'} is not one of the controls with nothing or part on "
                            f"record: {', '.join(sorted(gaps)) or 'there are none'}")
        elif not str(r.get("ask") or "").strip():
            problems.append(f"requests[{i}]: say what evidence to request")
    return problems


def draft_requests(member, auditor: str, view: dict, engagement: dict | None, on_event=None) -> dict:
    """The evidence requests for ``view``'s gaps, by the auditor's agent (``orrery-audit``), checked: a request about a
    control that is not a gap goes back to the agent once, and one still wrong is listed as dropped, with why."""
    t0 = time.time()
    out = member.run("orrery.audit", requests_task(auditor, view, engagement), purpose="audit", on_event=on_event,
                     review=lambda final: check_requests(final, view))
    final = out["final"] if isinstance(out["final"], dict) else {"first": str(out["final"]), "requests": []}
    gaps = {x["id"]: x for x in view["criteria"] if x["status"] in ("partly", "none on record")}
    kept, dropped = [], []
    for r in final.get("requests") or []:
        cid = str((r or {}).get("criterion") or "") if isinstance(r, dict) else ""
        if cid in gaps and str(r.get("ask") or "").strip():
            kept.append({"criterion": cid, "title": gaps[cid]["title"], "ask": str(r["ask"]).strip()[:600],
                         "why": str(r.get("why") or "").strip()[:400]})
        else:
            dropped.append({"criterion": cid or None, "why": "not a control with nothing or part on record"
                            if cid not in gaps else "no evidence to request named"})
    return {"first": str(final.get("first") or "")[:800], "requests": kept, "dropped": dropped, "at": now_iso(),
            "seconds": round(time.time() - t0, 1), "llm": member.model}
