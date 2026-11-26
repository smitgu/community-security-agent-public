"""The first line on the screen: an organization's incidents and response controls, drills, an incident the
team reports, a plan's step approved once its approver confirmed the sign-off the control's files state (Orrery
prepares what would run and executes nothing), an incident resolved, reopened or decided again (each recorded in the
history under the signed-in person), and the controls or one plan as a CACAO playbook."""
from __future__ import annotations


from fastapi import APIRouter, Depends, HTTPException

from risk_triage.sources import now_iso

from .. import access, history
from ..analysis import _extract_controls, _publish_org_graph
from ..first_line import _incidents, _open_incident, _operators_of, _respond, _start_share, failed
from ..identity import spawn
from ..state import S
from ..trial_results import hides_reply, incident_view, visible_reply

router = APIRouter()


@router.get("/api/orgs/{oid}/incidents")
def org_incidents(oid: str, groups: list[str] | None = Depends(access.groups_of)):
    if not S.orgs.exists(oid):
        raise HTTPException(404, "unknown organization")
    from .. import respond

    ctl = visible_reply(S, S.orgs.doc(oid, "controls").read()) or None
    if ctl:  # each with the sign-off its files state, as the approval shows it (``respond.signoff``), and whether
        # the groups of the person looking are named in it
        ctl = {**ctl, "controls": [{**respond.normalize_control(c),
                                    "signoff": {**respond.signoff(c), "you": respond.runner_check(c, groups)}}
                                   for c in ctl.get("controls") or []]}

    def interrupted(d):
        # a plan no one is deciding any more (the server stopped meanwhile): say so; it is decided again by itself
        for x in d.get("items") or []:
            if x.get("status") == "analyzing" and x["id"] not in S.responding and not hides_reply(S, x):
                x.update(status="error", stage=None, **failed(x, None, "interrupted before its plan was decided "
                                                                       "(the server stopped)"))

    doc = _incidents(oid)
    if any(x.get("status") == "analyzing" and x["id"] not in S.responding and not hides_reply(S, x)
           for x in (doc.read() or {}).get("items", [])):
        doc.update(interrupted)
    return {"items": [incident_view(S, x) for x in (doc.read() or {}).get("items", [])], "controls": ctl,
            "drills": {k: {**d, "name": DRILL_NAMES.get(k) or k.replace("-", " ").capitalize()} for k, d in respond.DRILLS.items()}}


DRILL_NAMES = {"bridge-drain": "Bridge drained", "hot-wallet": "Hot-wallet transfer", "npm-malware": "Malicious npm release"}


@router.post("/api/orgs/{oid}/controls")
async def org_controls(oid: str):
    if not S.orgs.doc(oid, "org").read():
        raise HTTPException(400, "analyze the organization first")
    spawn(lambda: (_extract_controls(oid), _publish_org_graph(oid)))
    return {"started": True}


@router.post("/api/orgs/{oid}/drill")
async def org_drill(oid: str, payload: dict, by: dict = Depends(access.signer)):
    """A drill: an event shaped like the live detector's, labelled as a drill everywhere, started by ``by``."""
    from .. import respond

    d = respond.DRILLS.get(str(payload.get("scenario") or ""))
    if not d:
        raise HTTPException(400, "unknown drill")
    if not S.orgs.doc(oid, "org").read():
        raise HTTPException(400, "analyze the organization first")
    ev = {**d, "drill": True, "source": "drill", "severity": "high", "title": f"DRILL — {d['title']}"}
    spawn(_open_incident, oid, ev, access.recorded(by))
    if d.get("kind") == "dependency-outflow" and d.get("target"):
        for op in _operators_of(d["target"]):
            _start_share(op, {"kind": "alert", "target": d["target"], "title": ev["title"], "detail": d.get("detail"),
                              "drill": True})
    return {"started": True}


@router.post("/api/orgs/{oid}/incidents")
async def report_incident(oid: str, payload: dict, by: dict = Depends(access.signer)):
    """The team reports an incident it sees: the first line takes over (plan, then what to share). Who reported it
    is kept with the incident and in the history, not in the event its agent reads."""
    title = str(payload.get("title") or "").strip()[:200]
    if not title:
        raise HTTPException(400, "say what is happening")
    if not S.orgs.doc(oid, "org").read():
        raise HTTPException(400, "analyze the organization first")
    ev = {"kind": "team-report", "source": "team", "severity": "high", "title": title,
          "detail": str(payload.get("detail") or "")[:4000], "target": payload.get("target") or None}
    spawn(_open_incident, oid, ev, access.recorded(by))
    return {"started": True}


@router.post("/api/orgs/{oid}/incidents/{iid}/execute")
async def incident_execute(oid: str, iid: str, payload: dict, by: dict = Depends(access.signer),
                           groups: list[str] | None = Depends(access.groups_of)):
    """Approve a step of the plan that runs one of the organization's controls, as the signed-in person (``by``, in
    their ``groups`` of the organization), once they confirmed the sign-off its files state (``confirm``:
    ``{"digest"}`` of ``respond.signoff`` as the approval showed it): Orrery prepares what would run and executes
    nothing (``respond.execute``). The record keeps the approver, what they confirmed and whether their groups are named
    in it; a step is approved once."""
    from .. import respond

    by = access.recorded(by)
    inc = next((x for x in (_incidents(oid).read() or {}).get("items", []) if x["id"] == iid), None)
    controls = visible_reply(S, S.orgs.doc(oid, "controls").read()) or {}
    ctl = next((c for c in controls.get("controls", []) if c["id"] == payload.get("control")), None)
    if not inc or not ctl:
        raise HTTPException(404, "unknown incident or control")
    if hides_reply(S, inc):
        raise HTTPException(409, "a plan from the connected agent is required")
    if not any(a.get("control") == ctl["id"] for a in (inc.get("plan") or {}).get("actions") or []):
        raise HTTPException(409, "that control is not a step of this incident's plan")
    try:
        signed = respond.confirmed(ctl, payload.get("confirm"), by, groups)
    except ValueError as e:
        raise HTTPException(409, str(e)) from e
    run = {**respond.execute(ctl, S.orgs.read_files(oid)), "approved_by": by, "signoff": signed}

    def upd(d):
        x = next((x for x in d.setdefault("items", []) if x["id"] == iid), None)
        if x is None:
            raise HTTPException(404, "unknown incident")
        if any(e.get("control") == ctl["id"] for e in x.get("executions") or []):
            raise HTTPException(409, "already approved for this incident (prepared, not executed)")
        x.setdefault("executions", []).append(run)
        return x

    inc = _incidents(oid).update(upd)
    history.append(oid, "incident", iid, "executed", by, control=ctl["id"], name=ctl.get("name"),
                   drill=bool(inc["event"].get("drill")), status=run["status"],
                   signoff={k: signed.get(k) for k in ("who", "approval", "people", "people_words", "runs_as", "alone",
                                                         "limits", "you")})
    S.emit({"type": "incident", "org": oid, "incident": inc})
    return run


@router.get("/api/orgs/{oid}/cacao")
def org_cacao(oid: str, incident: str | None = None):
    """The organization's response controls, or one incident's plan, as a CACAO 2.0 playbook."""
    from .. import respond

    meta = S.orgs.meta(oid).read()
    controls = (visible_reply(S, S.orgs.doc(oid, "controls").read()) or {}).get("controls") or []
    if incident:
        inc = next((x for x in (_incidents(oid).read() or {}).get("items", []) if x["id"] == incident), None)
        if not inc or hides_reply(S, inc) or not inc.get("plan"):
            raise HTTPException(404, "unknown incident or no plan yet")
        order = [a["control"] for a in inc["plan"].get("actions") or []]
        return respond.cacao(meta["name"], inc["plan"].get("headline") or inc["event"]["title"], controls, order)
    return respond.cacao(meta["name"], f"{meta['name']} response controls", controls)


@router.post("/api/orgs/{oid}/incidents/{iid}/resolve")
async def incident_resolve(oid: str, iid: str, by: dict = Depends(access.signer)):
    """Close an incident, whatever its state (also one whose plan failed or never came), as the signed-in person."""
    by = access.recorded(by)

    def upd(d):
        inc = next((x for x in d.setdefault("items", []) if x["id"] == iid), None)
        if not inc:
            raise HTTPException(404, "unknown incident")
        inc["status"] = "resolved"
        inc["resolved_at"] = now_iso()
        inc["resolved_by"] = by
        return inc

    inc = _incidents(oid).update(upd)
    history.append(oid, "incident", iid, "resolved", by)
    inc = incident_view(S, inc)
    S.emit({"type": "incident", "org": oid, "incident": inc})
    return inc


@router.post("/api/orgs/{oid}/incidents/{iid}/reopen")
async def incident_reopen(oid: str, iid: str, by: dict = Depends(access.signer)):
    """Open a resolved incident again, as the signed-in person: as it stood, its plan (one that came after it was
    resolved included) and the steps approved, or why it has no plan. Its plan is being decided still when it is
    (``analyzing``); one no one is deciding any more, and that never came, says so and is decided again by itself
    (``first_line.failed``). The history keeps who resolved it and who reopened it."""
    by = access.recorded(by)

    def upd(d):
        inc = next((x for x in d.setdefault("items", []) if x["id"] == iid), None)
        if not inc:
            raise HTTPException(404, "unknown incident")
        if inc.get("status") != "resolved":
            raise HTTPException(409, f"the incident is {inc.get('status')}: only a resolved one is reopened")
        inc.pop("resolved_at", None)
        inc.pop("resolved_by", None)
        if iid in S.responding:
            inc.update(status="analyzing", stage="deciding")
        elif inc.get("plan"):
            inc.update(status="ready", stage=None)
        elif inc.get("error"):
            inc.update(status="error", stage=None)
        else:  # resolved while its plan was being decided, and no one decides it now (the server stopped)
            inc.update(status="error", stage=None, **failed(inc, None, "interrupted before its plan was decided "
                                                                       "(the server stopped)"))
        return inc

    inc = _incidents(oid).update(upd)
    history.append(oid, "incident", iid, "reopened", by)
    inc = incident_view(S, inc)
    S.emit({"type": "incident", "org": oid, "incident": inc})
    return inc


@router.post("/api/orgs/{oid}/incidents/{iid}/retry")
async def incident_retry(oid: str, iid: str, by: dict = Depends(access.signer)):
    """Decide the plan of an incident again, after its first attempt failed or was interrupted (asked by ``by``)."""
    by = access.recorded(by)
    if iid in S.responding:
        raise HTTPException(409, "its plan is being decided now")

    def upd(d):
        inc = next((x for x in d.setdefault("items", []) if x["id"] == iid), None)
        if not inc:
            raise HTTPException(404, "unknown incident")
        if incident_view(S, inc).get("status") not in ("error", "analyzing"):
            raise HTTPException(409, f"the incident is {inc.get('status')}")
        # asked by the team: a new series of attempts, each again with its automatic retries
        inc.update(status="analyzing", stage="deciding", error=None, retry=None, attempts=0)
        S.responding.add(iid)  # before it is written: a concurrent read does not take it for interrupted
        return inc

    inc = _incidents(oid).update(upd)
    history.append(oid, "incident", iid, "decide again", by)
    inc = incident_view(S, inc)
    S.emit({"type": "incident", "org": oid, "incident": inc})
    spawn(_respond, oid, iid)
    return inc
