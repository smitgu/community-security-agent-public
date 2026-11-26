"""What each role looks at first, beyond an organization's own analysis and sharing: an auditor's gap view of the
institutions it audits (``audit.py``), a supervisor's consolidation of what its institutions report (``supervision.py``),
a researcher's coordinated disclosure under an embargo (``share.py``'s ``disclosure`` trigger) and the detectors it
scores (``detectors.py``), and, for the deployment's operator, de-identified figures across the community
(``aggregates.py``) and the standards input report (``standards_input.py``). Members write the notes on
candidate standards that report carries.

What an organization reads of another is a relationship's grant in force (``relationships.granted``), never its role.
An organization's routes are its own members' (``access.py``); the operator's are under ``/api/admin``. The agent's
work these routes start (evidence requests, a consolidation, an advisory) runs in the background as the person who
asked, says each step it takes, and keeps what it gave, or why it failed, with the organization.
"""
from __future__ import annotations

import json
import threading
import time

from fastapi import APIRouter, Depends, HTTPException, Request, Response

from risk_triage.sources import now_iso

from .. import access, aggregates, audit, criteria, detectors, history, relationships, standards_input, supervision
from ..identity import spawn
from ..state import S
from ..trial_results import visible_reply

router = APIRouter()
_RUNNING: set[tuple[str, str]] = set()  # (organization, what) the agent is working on now
_LOCK = threading.Lock()


def _org(oid: str) -> dict:
    if not S.orgs.exists(oid):
        raise HTTPException(404, "unknown organization")
    return S.orgs.meta(oid).read()


def _job(oid: str, what: str, doc: str, key: str, work, by: dict) -> dict:
    """Start ``work(on_event)`` (an agent's task) for organization ``oid`` in the background; its state is kept in the
    organization's document ``doc`` under ``key`` (drafting, then ready with what it gave, or error with why), and said
    on the live stream (``role-work``, and each step as ``role-work-step``)."""
    from ..analysis import failure_text, log_failure
    from ..member_agent import _event

    with _LOCK:
        if (oid, f"{what}:{key}") in _RUNNING:
            raise HTTPException(409, "your agent is at it already: its answer shows here when it is done")
        _RUNNING.add((oid, f"{what}:{key}"))
    started = {"status": "drafting", "at": now_iso(), "by": by}

    def put(state):
        S.orgs.doc(oid, doc).update(lambda d: d.setdefault(what, {}).update({key: state}))
        S.emit({"type": "role-work", "org": oid, "what": what, "key": key, "state": state})

    put(started)

    def run():
        try:
            say = lambda kind, d: S.emit({"type": "role-work-step", "org": oid, "what": what, "key": key, "kind": kind,  # noqa: E731
                                          **_event(kind, d)})
            put({**work(say), "status": "ready", "by": by})
        except Exception as e:  # noqa: BLE001 - kept with the organization and shown
            log_failure(f"{what} of {oid}", e)
            put({**started, "status": "error", "error": failure_text(e), "failed_at": now_iso()})
        finally:
            with _LOCK:
                _RUNNING.discard((oid, f"{what}:{key}"))

    spawn(run)
    return started


def _agent(oid: str):
    from ..member_agent import _member

    return _member("org", oid)[0]


# ------------------------------------------------------------------ what this organization's roles hold
@router.get("/api/orgs/{oid}/work")
def role_work(oid: str):
    """The audit engagements it holds and who holds one over it, the institutions it supervises, the embargoes it
    discloses under, and the criteria catalogues."""
    _org(oid)
    over = [{"relationship": r["id"], "name": r["name"], "auditor": to, "auditorName": S.org_name(to) or to,
             "valid_until": r.get("valid_until"), **audit.reads_of(S, oid).get(r["id"], {"reads": 0, "last": None})}
            for r, to in relationships.grants_over(S.registry.relationships.all(), oid, "evidence")]
    return {"audit": {"engagements": audit.engagements(S, oid), "over": over},
            "supervision": {"institutions": supervision.institutions(S, oid)},
            "disclosures": _embargoes(oid), "criteria": criteria.listing(), "threshold": aggregates.threshold()}


# ------------------------------------------------------------------ audit
def _reader(oid: str, institution: str) -> dict | None:
    _org(oid)
    if not S.orgs.exists(institution):
        raise HTTPException(404, "unknown organization")
    try:
        return audit.may_read(S, oid, institution)
    except audit.Refused as e:
        raise HTTPException(403, str(e)) from None


def _catalogue(catalogue: str) -> str:
    try:
        return criteria.get(catalogue)["id"]
    except LookupError as e:
        raise HTTPException(400, str(e)) from None


@router.get("/api/orgs/{oid}/audit/{institution}")
def audit_view(oid: str, institution: str, catalogue: str = "nist-csf-2.0", by: dict = Depends(access.signer)):
    """``institution``'s evidence on record against ``catalogue``: its own, or under an audit engagement in force
    (the read is recorded in the institution's history), with the evidence requests drafted for it."""
    r = _reader(oid, institution)
    cid = _catalogue(catalogue)
    if r is not None:
        audit.record_read(S, institution, r, access.recorded(by), oid)
    view = audit.gap_view(S, institution, cid)
    key = f"{institution}|{cid}"
    requests = (S.orgs.doc(oid, "audit").read().get("requests") or {}).get(key)
    return {**view, "engagement": None if r is None else {k: r.get(k) for k in ("id", "name", "valid_from", "valid_until")},
            "own": r is None, "requests": visible_reply(S, requests)}


@router.post("/api/orgs/{oid}/audit/{institution}/requests")
def audit_requests(oid: str, institution: str, payload: dict, by: dict = Depends(access.signer)):
    """The auditor's agent drafts the evidence requests for the gaps of ``institution``'s gap view."""
    r = _reader(oid, institution)
    cid = _catalogue((payload or {}).get("catalogue") or "nist-csf-2.0")
    by = access.recorded(by)
    view = audit.gap_view(S, institution, cid)
    if not any(x["status"] in ("partly", "none on record") for x in view["criteria"]):
        raise HTTPException(409, "every control of this catalogue that Orrery's evidence speaks to has its evidence on "
                                 "record: there is no gap to request evidence for")
    name = _org(oid).get("name") or oid
    if r is not None:
        audit.record_read(S, institution, r, by, oid)

    def work(say):
        return audit.draft_requests(_agent(oid), name, view, r, on_event=say)

    return _job(oid, "requests", "audit", f"{institution}|{cid}", work, by)


# ------------------------------------------------------------------ supervision
@router.get("/api/orgs/{oid}/supervision")
def supervision_view(oid: str):
    _org(oid)
    return supervision.view(S, oid)


@router.post("/api/orgs/{oid}/supervision/consolidate")
def supervision_consolidate(oid: str, by: dict = Depends(access.signer)):
    """The supervisor's agent consolidates the reports that reached it from the institutions it supervises."""
    name = _org(oid).get("name") or oid
    sup = supervision.institutions(S, oid)
    if not sup:
        raise HTTPException(409, "you supervise no institution here: a relationship in force that grants you their "
                                 "figures (Supervisor of) is the deployment's operator's to record")
    rows, _ = supervision.reports(S, oid, sup)
    groups = supervision.consolidated(rows)
    if not groups:
        raise HTTPException(409, "no report or advisory from the institutions you supervise has reached you yet")
    return _job(oid, "consolidation", "supervision", "all",
                lambda say: supervision.consolidate(_agent(oid), name, sup, groups, on_event=say), access.recorded(by))


# ------------------------------------------------------------------ coordinated disclosure (research)
def _embargoes(oid: str, now: float | None = None) -> list[dict]:
    """The embargoes ``oid`` discloses under (it is a link's sending side), with their parties and the advisory drafted
    for each."""
    from ..first_line import share_visible

    now = time.time() if now is None else now
    drafts = (S.orgs.doc(oid, "shares").read() or {}).get("items") or []
    out = []
    for r in S.registry.relationships.all():
        if not r.get("release_at"):
            continue
        parties = [lk["to"] for lk in r.get("links") or [] if lk["from"] == oid]
        if not parties:
            continue
        start, release = relationships.when(r.get("valid_from")), relationships.when(r.get("release_at"))
        state = "not started" if start and now < start else "released" if release <= now else "in force"
        mine = [x for x in drafts if (x.get("trigger") or {}).get("kind") == "disclosure"
                and (x.get("trigger") or {}).get("relationship") == r["id"] and share_visible(oid, x)]
        out.append({"relationship": r["id"], "name": r["name"], "about": r.get("about") or [],
                    "aboutNames": [S.resolver().name(t) for t in r.get("about") or []],
                    "parties": [{"id": p, "name": S.org_name(p) or p} for p in parties], "valid_from": r.get("valid_from"),
                    "release_at": r.get("release_at"), "acknowledge": r.get("acknowledge"), "state": state,
                    "drafts": [{k: x.get(k) for k in ("id", "status", "at", "error")} for x in mine][:5]})
    return out


@router.get("/api/orgs/{oid}/disclosures")
def disclosures(oid: str):
    _org(oid)
    return {"embargoes": _embargoes(oid)}


@router.post("/api/orgs/{oid}/disclosures")
def start_disclosure(oid: str, payload: dict, by: dict = Depends(access.signer)):
    """The organization's agent drafts the advisory to release under embargo ``relationship`` (it must be in force,
    with this organization its sending side); the team reviews and approves it in Share like any draft."""
    from ..first_line import _start_share

    _org(oid)
    rid = (payload or {}).get("relationship")
    e = next((x for x in _embargoes(oid) if x["relationship"] == rid), None)
    if e is None:
        raise HTTPException(404, f"no embargo {rid!r} with your organization as its sending side")
    if e["state"] != "in force":
        raise HTTPException(409, f"the embargo {e['name']} is {e['state']}: an advisory is held under it only between "
                                 f"{e['valid_from']} and {e['release_at']}")
    if not e["about"]:
        raise HTTPException(409, f"the embargo {e['name']} names no target it is about: the deployment's operator adds it")
    if not (S.orgs.meta(oid).read() or {}).get("files"):
        raise HTTPException(409, "your agent drafts the advisory from your own files, and none is stored: load them "
                                 "first (Use, Dive in)")
    if not S.sys.health().get("ok"):
        raise HTTPException(503, "Your agent could not draft the advisory because it did not answer.")
    by = access.recorded(by)
    it = _start_share(oid, {"kind": "disclosure", "relationship": rid, "name": e["name"], "target": e["about"][0],
                            "parties": [p["name"] for p in e["parties"]], "release_at": e["release_at"]})
    if it is None:
        raise HTTPException(503, "Orrery could not start the advisory: the workspace was not found.")
    history.append(oid, "share", it["id"], "asked for", by, relationship=rid)
    return it


# ------------------------------------------------------------------ detectors (research)
@router.get("/api/orgs/{oid}/detectors")
def detectors_view(oid: str):
    """The detectors and benches in the organization's files (and those refused, with why), Orrery's live rule, and
    the scores so far."""
    _org(oid)
    found, benches, refused = detectors.found(S.orgs.read_files(oid))
    return {"detectors": found, "benches": benches, "refused": refused, "live": detectors.LIVE,
            "scores": (S.orgs.doc(oid, "detectors").read() or {}).get("scores") or []}


@router.post("/api/orgs/{oid}/detectors/score")
def score_detector(oid: str, payload: dict, by: dict = Depends(access.signer)):
    """Score the detector at ``detector`` (a path in the organization's files) on the bench at ``bench``, next to
    Orrery's live rule on the same bench. Code only: no model."""
    _org(oid)
    by = access.recorded(by)
    files = S.orgs.read_files(oid)
    try:
        det = detectors.detector_of(files, str((payload or {}).get("detector") or ""))
        bench = detectors.bench_of(files, str((payload or {}).get("bench") or ""))
    except LookupError as e:
        raise HTTPException(404, str(e)) from None
    except detectors.Invalid as e:
        raise HTTPException(400, str(e)) from None
    res = {"id": f"{det['id']}@{bench['id']}:{int(time.time())}", "at": now_iso(), "by": by,
           "detector_path": payload["detector"], "bench_path": payload["bench"],
           "bench": {"id": bench["id"], "name": bench["name"], "about": bench["about"],
                     "sha256": detectors.digest(json.loads(files[payload["bench"]]))},
           "score": detectors.score(det, bench), "live": detectors.score(detectors.LIVE, bench)}
    S.orgs.doc(oid, "detectors").update(lambda d: d.update(scores=[res, *(d.get("scores") or [])][:20]))
    history.append(oid, "detector", det["id"], "scored", by, bench=bench["id"], detected=res["score"]["detected"],
                   false_alarms=res["score"]["false_alarms"])
    return res


@router.get("/api/orgs/{oid}/detectors/scores/{sid}/export")
def export_detector(oid: str, sid: str):
    """A scored detector as a rule others can run: its parameters, what it was scored on and the score, next to the
    live rule's on the same bench."""
    _org(oid)
    res = next((x for x in (S.orgs.doc(oid, "detectors").read() or {}).get("scores") or [] if x["id"] == sid), None)
    if res is None:
        raise HTTPException(404, f"no score {sid}")
    files = S.orgs.read_files(oid)
    try:
        det = detectors.detector_of(files, res["detector_path"])
    except (LookupError, detectors.Invalid) as e:
        raise HTTPException(409, f"the detector scored is no longer in your files as it was: {e}") from None
    doc = {"orrery_detector_export": 1, "detector": {k: det[k] for k in ("id", "name", "kind", "params", "about")},
           "rule": {"fires_when": f"one block's outflow from a service is over ${det['params']['min_usd']:,.0f}, over "
                                  f"{det['params']['over_baseline']:g}x its recent per-block rate and over "
                                  f"{det['params']['over_peak']:g}x its recent peak, after "
                                  f"{det['params']['warmup_blocks']} blocks",
                    "recent_rate": f"each block: {detectors.BASELINE_KEEP:g} x the rate before + "
                                   f"{1 - detectors.BASELINE_KEEP:.2g} x the block's outflow",
                    "recent_peak": f"each block: the larger of {detectors.PEAK_KEEP:g} x the peak before and the block's "
                                   "outflow"},
           "scored": {k: res[k] for k in ("at", "bench")}, "score": {k: v for k, v in res["score"].items() if k != "episodes"},
           "live": {k: v for k, v in res["live"].items() if k != "episodes"}}
    return Response(json.dumps(doc, indent=2), media_type="application/json",
                    headers={"content-disposition": f'attachment; filename="{det["id"]}.detector.json"'})


# ------------------------------------------------------------------ members' notes on candidate standards
@router.get("/api/orgs/{oid}/standards/notes")
def standards_notes(oid: str):
    _org(oid)
    return {"notes": [{k: n.get(k) for k in ("id", "row", "text", "written", "at", "by")}
                      for n in standards_input.notes_of(S, oid)]}


def _note(fn):
    try:
        return fn()
    except LookupError as e:
        raise HTTPException(404, str(e)) from None
    except PermissionError as e:
        raise HTTPException(409, str(e)) from None
    except ValueError as e:
        raise HTTPException(400, str(e)) from None


@router.post("/api/orgs/{oid}/standards/notes/preview")
def preview_note(oid: str, payload: dict):
    """The note as it would pass on to the deployment's operator: prepared for TLP:GREEN, without the
    organization's name. Nothing is kept."""
    _org(oid)
    p = payload or {}
    return _note(lambda: standards_input.prepare(S, oid, str(p.get("row") or ""), p.get("note") or ""))


@router.post("/api/orgs/{oid}/standards/notes")
def save_note(oid: str, payload: dict, by: dict = Depends(access.signer)):
    _org(oid)
    p = payload or {}
    by = access.recorded(by)
    return _note(lambda: standards_input.save(S, oid, str(p.get("row") or ""), p.get("note") or "",
                                              str(p.get("seen") or ""), by))


@router.delete("/api/orgs/{oid}/standards/notes/{nid}")
def withdraw_note(oid: str, nid: str, by: dict = Depends(access.signer)):
    _org(oid)
    by = access.recorded(by)
    return _note(lambda: standards_input.withdraw(S, oid, nid, by))


# ------------------------------------------------------------------ the deployment's operator
@router.get("/api/admin/aggregates")
def admin_aggregates():
    """De-identified figures across every organization of the community, none below the threshold."""
    return aggregates.figures(S, [m["id"] for m in S.orgs.list()])


@router.get("/api/admin/standards-input")
def admin_standards_input(request: Request, format: str = "json", by: dict = Depends(access.signer)):
    """A Standards Input Report (JSON, draft 0.1) or Markdown. ``download=1`` exports
    it. Orrery records the export in Administration → History under the operator's identity."""
    rep = standards_input.report(S)
    if request.query_params.get("download") != "1":
        return rep
    if format not in ("json", "md"):
        raise HTTPException(400, "format: json or md")
    history.platform("standards input", "report", "exported", access.recorded(by), format=format,
                     digest=standards_input.digest(rep), notes=len(rep["notes"]), examples=len(rep["examples"]))
    body, media = ((json.dumps(rep, indent=2, ensure_ascii=False), "application/json") if format == "json"
                   else (standards_input.markdown(rep), "text/markdown; charset=utf-8"))
    return Response(body, media_type=media,
                    headers={"content-disposition": f'attachment; filename="orrery-standards-input.{format}"'})
