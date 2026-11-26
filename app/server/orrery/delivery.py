"""What follows a record's publication in the community, a report or advisory (``reports``) or a result that answers a
need (``findings``), and that done again when it did not all happen.

Orrery updates the shared records index before it delivers a record. It notifies each organization that still
depends on the subject and belongs to the record's audience (``recipients``), creates an incident for an observed
issue, and asks the organization's agent to triage the record. Orrery logs organizations left out of the delivery.
It records each notification locally (``delivery.told``) so a retry can finish the delivery without sending it twice.
The public view omits that list. A completed delivery is marked ``delivered``.

A delivery that fails is logged and said where the record's publisher sees it (``shown``): on the share draft that
published it, on the result in the provider's own results, and in a ``delivery`` live event to the publisher's
sessions. It is tried again by itself while the server runs, after each wait of ``AGAIN_AFTER`` in turn
(``retry_due``, from ``retries``): each attempt, and when the next comes, is said with it; after the last one it is
not tried again by itself, and says so. A member tells its recipients at any time (**Tell its recipients now**:
``POST /api/orgs/<alias>/shares/<id>/deliver`` for a share draft's record, ``POST /api/verifiers/org-<alias>/findings/
<id>/deliver`` for a result, posted directly or through a draft), and a restart tries each once more at once
(``after_restart``). One attempt at a time: another meanwhile is refused (409), and so is one when nothing is left.
Nothing is published again.

A record without ``delivery`` (the community's seed) is not Orrery's to deliver."""
from __future__ import annotations

import logging
import threading
import time

from fastapi import HTTPException

from risk_triage.sources import now_iso

from .commons import finding_item, report_shared_item
from .identity import spawn
from .state import S
from .backend import org_principal
from .timing import iso
from .viewer import audience_of, without_bookkeeping

log = logging.getLogger("orrery.delivery")
KINDS = {"report": "reports", "finding": "findings"}  # a record's kind -> where the community keeps it
AGAIN_AFTER = (60, 300, 900, 3600)  # seconds before each next attempt, by itself, after a failed one
TRIES = len(AGAIN_AFTER) + 1
SYNC_WAIT = 1800  # seconds a delivery waits for the shared records to be published to the record store's index
RETRY = {"code": "automatic retry"}  # who tries again by itself (``retry_due``)
RESTART = {"code": "restart"}  # who tries again after a restart (``after_restart``)
# what its publisher sees of a record's delivery; never whom it told
PUBLIC = ("undelivered", "attempts", "retry", "delivering", "delivered_by", "reached")
NOTHING_LEFT = "nothing of its publication is left to do: its recipients were told"
BUSY = "its recipients are being told now"
INTERRUPTED = ("It reached the community, but the server stopped before what follows was done: its recipients may "
               "not all have been told")


def shown(rec: dict | None) -> dict:
    """What its publisher sees of a record's delivery: why its recipients may not all have been told
    (``undelivered``), how many attempts failed, when it is tried again by itself (``retry``: none after the last),
    who tells them now (``delivering``), who told them after an attempt had failed (``delivered_by``), and how many
    organizations it reached (``reached``: a report, those told; a result, those whose agents look again)."""
    d = (rec or {}).get("delivery") or {}
    return {k: d.get(k) for k in PUBLIC}


def public(rec: dict) -> dict:
    """A record as it is shown and published: without Orrery's own bookkeeping of its delivery (``delivery``, which
    holds whom it told, and ``delivered``) and of the verification fund (``contribution``, its organization's own:
    ``viewer.own_contribution``)."""
    return without_bookkeeping(rec)


def begun(by: dict) -> dict:
    """The delivery of a record put in the community now: its first attempt, by ``by``, runs."""
    at = now_iso()
    return {"since": at, "told": {}, "attempts": 0, "delivering": {"by": by, "at": at}}


def record(kind: str, rid: str) -> dict | None:
    return next((x for x in S.community.read().get(KINDS[kind]) or [] if x.get("id") == rid), None)


def _change(kind: str, rid: str, fn) -> dict | None:
    """The record after ``fn(record, its delivery)`` changed it, under the community's lock."""
    def upd(d):
        rec = next((x for x in d.get(KINDS[kind]) or [] if x.get("id") == rid), None)
        if rec is not None:
            fn(rec, rec.setdefault("delivery", {}))
        return rec

    return S.community.update(upd)


def publisher(kind: str, rec: dict) -> str | None:
    """The organization that published a record, the one that sees its delivery."""
    oid = rec.get("org") if kind == "report" else str(rec.get("verifier_id") or "").removeprefix("org-")
    return oid if oid and S.orgs.exists(oid) else None


# ------------------------------------------------------------------ one attempt
def run(kind: str, rid: str, by: dict) -> dict:
    """One attempt at delivering record ``rid``, as ``by``, claimed already (``delivering``): what its publisher sees
    of it after (``shown``). What fails is logged and said on the record, with when it is tried again by itself
    (``undelivered``, ``retry``), and never raised."""
    try:
        rec = record(kind, rid)
        if rec is None:
            raise RuntimeError(f"{rid} is not in the community")
        before = rec.get("delivery") or {}
        again = bool(before.get("undelivered") or before.get("attempts"))
        reached = (_report if kind == "report" else _finding)(rec)
    except Exception as e:  # noqa: BLE001 - logged, and said on the record where its publisher sees it
        return failed(kind, rid, e)

    def done(r, d):
        r["delivered"] = now_iso()
        d.update(undelivered=None, retry=None, delivering=None, reached=reached,
                 delivered_by={"by": by, "at": r["delivered"]} if again else None)

    rec = _change(kind, rid, done)
    _show(kind, rec, told_by=by if again else None)
    return shown(rec)


def failed(kind: str, rid: str, e: BaseException) -> dict:
    """An attempt failed by ``e`` (called inside its ``except``): said on the record, with when it is tried again by
    itself (none after the last of ``AGAIN_AFTER``), and logged. What its publisher sees of it now."""
    from .analysis import failure_text, log_failure

    why = (f"It reached the community, but what follows failed ({failure_text(e)}): its recipients may not all have "
           "been told")[:400]

    def upd(rec, d):
        n = int(d.get("attempts") or 0) + 1
        at = time.time() + AGAIN_AFTER[n - 1] if n <= len(AGAIN_AFTER) else None
        d.update(undelivered=why, attempts=n, delivering=None,
                 retry={"at": iso(at), "ts": at, "attempt": n + 1, "of": TRIES} if at else None)

    rec = _change(kind, rid, upd)
    d = (rec or {}).get("delivery") or {}
    log_failure(f"telling the recipients of {rid} (attempt {d.get('attempts')})", e)
    if rec is None:
        return {**shown(None), "undelivered": why}
    if d.get("retry"):
        log.warning("%s: its recipients are told again by itself at %s (attempt %s of %s)", rid, d["retry"]["at"],
                    d["retry"]["attempt"], TRIES)
    else:
        log.warning("%s: its recipients may not all have been told after %s attempts, and it is not tried again by "
                    "itself: a member of its publisher tells them (Tell its recipients now)", rid, d.get("attempts"))
    _show(kind, rec)
    return shown(rec)


def _indexed_for_delivery(item) -> None:
    """Wait for the record store to publish ``item`` before delivering it. A failed publication raises
    ``NotPublished`` and leaves the delivery pending for a retry (``failed``)."""
    from .state import NotPublished

    store = S.platform_name or "the record store"
    S.intel.add(item)
    S.request_sync()
    if not S._sync_done.wait(timeout=SYNC_WAIT):
        raise TimeoutError(f"the shared records were still being published to {store} after {SYNC_WAIT // 60} minutes. "
                           "Delivery is pending.")
    rep = S.provisioner.last
    if rep is not None and rep.errors:
        raise NotPublished(f"the shared records could not be published to {store}. Delivery is pending. "
                           + "; ".join(rep.errors)[:300])


def recipients(rec: dict, depending: list[str]) -> list[str]:
    """Of the organizations that depend on what record ``rec`` is about now (``depending``), those it goes to now: the
    ones its audience includes at this attempt (``viewer.audience_of``, as the relationships registry decides; a
    need-to-know report's named recipients are those of its publication). The others are logged as left out, by
    their aliases, never told."""
    allowed = audience_of(S, rec["id"], rec.get("tlp"))
    out = [oid for oid in depending if allowed is None or org_principal(oid) in allowed]
    left = sorted(set(depending) - set(out) - set((rec.get("delivery") or {}).get("told") or {}))
    if left:
        log.info("%s: %s not told: its audience does not include them now", rec["id"], ", ".join(left))
    return out


def _told(kind: str, rid: str, oid: str, looks: bool) -> None:
    """``oid`` was told of the record; ``looks``: its agent looks again."""
    def upd(rec, d):
        d.setdefault("told", {})[oid] = looks
        if rec.get("withdrawal"):
            notice = rec.setdefault("withdrawal_delivery", {})
            if oid not in (notice.get("told") or []):
                notice["pending"] = list(dict.fromkeys([*(notice.get("pending") or []), oid]))
                notice.update(indexed=False, retry_at=0)

    _change(kind, rid, upd)


def _report(rec: dict) -> int:
    """A report: those that depend on its target are told at once (an incident at each when it reports an issue
    observed or found: ``severity`` high), and their agents triage this one report; its live event names those told
    at this attempt only. How many it reached, at every attempt so far."""
    from . import first_line as F

    rid, oid = rec["id"], rec.get("org")
    target = (rec.get("targets") or [""])[0]
    name = rec.get("publisher") or oid
    _indexed_for_delivery(report_shared_item(public(rec)))
    deps = recipients(rec, F._dependents(target, exclude=oid) if target else [])
    S.timings.seen(rid, "shared", published=rec.get("at"), fetched=now_iso())
    told = dict((rec.get("delivery") or {}).get("told") or {})
    now_told = []
    for dep in deps:
        if dep in told:
            continue
        row = S.timings.matched(rid, dep)
        if rec.get("severity") == "high":  # an issue observed or found (``share.report_item``)
            threading.Thread(target=F._open_incident, args=(dep, {
                "kind": "shared-record", "source": "shared", "target": target, "record": rid,
                "title": f"{name} reports: {rec['title']}", "detail": rec["summary"][:800], "severity": "high",
                "timing": row}), daemon=True).start()
        F._reassess_item(dep, rid, f"{name} published a report about {target}: {rec['title']}.")
        _told("report", rid, dep, True)
        told[dep] = True
        now_told.append(dep)
    # each session its own part (viewer.event_view); one told at an earlier attempt is not told again
    S.emit({"type": "report", "report": public(rec), "reached": now_told})
    return len(told)


def _finding(rec: dict) -> int:
    """A result: the organizations that depend on its target and may read it are told (an incident at each when it
    found an issue) and their agents look again; its live event names those whose agents look at this attempt only.
    How many look again, at every attempt so far."""
    from . import first_line as F

    rid, target = rec["id"], rec["target"]
    current = record("finding", rid) or rec
    if current.get("withdrawal"):
        from .result_changes import notify

        notify(rid)
        return 0
    _indexed_for_delivery(finding_item(public(rec)))
    if (record("finding", rid) or {}).get("withdrawal"):
        from .result_changes import notify

        notify(rid)  # an in-flight old publication cannot overwrite the revised shared record
        return 0
    # a restricted result reaches only its audience (the provider and those who asked), so only theirs look again:
    # the others' agents could not read it
    depending = [m["id"] for m in S.orgs.list()
                 if any(target in c.get("depends_on", []) for c in (S.orgs.doc(m["id"], "org").read() or {}).get("components", []))]
    deps = recipients(rec, depending)
    S.timings.seen(rid, "shared", published=rec.get("at"), fetched=now_iso())
    told = dict((rec.get("delivery") or {}).get("told") or {})
    now_told = []
    for dep in deps:
        if dep in told:
            continue
        if (record("finding", rid) or {}).get("withdrawal"):
            from .result_changes import notify

            notify(rid)
            return sum(bool(x) for x in told.values())
        row = S.timings.matched(rid, dep)
        if rec["result"] == "issue-found":
            threading.Thread(target=F._open_incident, args=(dep, {
                "kind": "shared-record", "source": "shared", "target": target, "record": rid,
                "title": f"{rec['verifier_name']} reports an issue in {S.resolver().name(target)}",
                "detail": rec.get("summary", "")[:800], "severity": "high", "timing": row}), daemon=True).start()
        looks = F._reassess_item(dep, rid, f"A verifier published a new result about {target}: {rec['title']}. "
                                          "Check whether it answers an open question of this organization.")
        told[dep] = bool(looks)
        _told("finding", rid, dep, bool(looks))
        if looks:
            now_told.append(dep)
    # one whose agent looked at an earlier attempt is not told of it again
    S.emit({"type": "finding", "finding": public(rec), "reassessed": now_told})
    return sum(1 for looks in told.values() if looks)


def _show(kind: str, rec: dict | None, told_by: dict | None = None) -> None:
    """The record's delivery, where its publisher sees it: on the share draft that published it (its ``published``;
    one being published says it when it is, ``first_line._publish_share``), and on its screens (a ``delivery`` event,
    which reloads its results). ``told_by``: who told its recipients after an attempt had failed, kept in the
    publisher's history with how many it reached."""
    from . import first_line as F
    from . import history

    if rec is None:
        return
    oid = publisher(kind, rec)
    if oid is None:
        return
    sid = None
    if rec.get("publication"):
        x = next((i for i in (F._shares(oid).read() or {}).get("items", [])
                  if i.get("publication") == rec["publication"]), None)
        if x is not None:
            sid = x["id"]
            if x.get("status") == "published":
                F._published_update(oid, sid, **shown(rec))
    S.emit({"type": "delivery", "org": oid, "kind": kind, "record": rec["id"], "delivery": shown(rec)})
    if told_by:
        reached = (rec.get("delivery") or {}).get("reached")
        if sid:
            history.append(oid, "share", sid, "recipients told", told_by, record=rec["id"], reached=reached)
        elif kind == "finding":
            history.append(oid, "need", rec.get("request_id") or "", "recipients told", told_by, finding=rec["id"],
                           reached=reached)


# ------------------------------------------------------------------ who starts an attempt
def _claim(kind: str, rid: str, by: dict) -> dict:
    """The record, claimed for an attempt by ``by``; refused (409) when its recipients were told, or while another
    attempt runs."""
    def upd(d):
        rec = next((x for x in d.get(KINDS[kind]) or [] if x.get("id") == rid), None)
        if rec is None:
            raise HTTPException(404, f"{rid} is not in the community")
        dl = rec.get("delivery")
        if not dl or rec.get("delivered"):
            raise HTTPException(409, NOTHING_LEFT)
        if dl.get("delivering"):
            raise HTTPException(409, BUSY)
        if not dl.get("undelivered"):
            raise HTTPException(409, NOTHING_LEFT)
        dl.update(delivering={"by": by, "at": now_iso()}, retry=None)
        return rec

    rec = S.community.update(upd)
    _show(kind, rec)
    return rec


def now(kind: str, rid: str, by: dict) -> dict:
    """A member tells the recipients of record ``rid`` now (**Tell its recipients now**), as ``by``: its record as it
    was published, nothing published again. When it fails again, refused (503) with why and when it is tried again
    by itself; it can be asked again."""
    _claim(kind, rid, by)
    out = run(kind, rid, by)
    if out.get("undelivered"):
        r = out.get("retry")
        raise HTTPException(503, f"{out['undelivered']}. " + (
            f"It is tried again by itself at {r['at']} (attempt {r['attempt']} of {r['of']})." if r else
            "It is not tried again by itself: tell its recipients again once what failed is fixed."))
    return {"record": rid, "reached": out["reached"]}


def again(kind: str, rec: dict, by: dict) -> dict:
    """A record published before under the same publication key: published once. When its recipients were not all
    told yet, and no attempt runs now, they are told now. What its publisher sees of its delivery."""
    if rec.get("delivered") or not rec.get("delivery"):
        return shown(rec)
    try:
        _claim(kind, rec["id"], by)
    except HTTPException:  # another attempt runs now, or nothing is left: as it is
        return shown(record(kind, rec["id"]))
    return run(kind, rec["id"], by)


def not_run(kind: str, rid: str, e: BaseException) -> None:
    """The first attempt claimed at publication (``begun``) never ran, because ``e`` came first (called inside its
    ``except``): said on the record as a failed attempt, tried again by itself."""
    rec = record(kind, rid)
    d = (rec or {}).get("delivery") or {}
    if rec is not None and not rec.get("delivered") and d.get("delivering") and not d.get("attempts"):
        failed(kind, rid, e)


def retry_due(now_ts: float | None = None) -> list[str]:
    """Try again, each in a thread of its own, the deliveries whose wait is over (``retry``). The records started."""
    t = time.time() if now_ts is None else now_ts

    def due(rec: dict) -> bool:
        dl = rec.get("delivery") or {}
        r = dl.get("retry") or {}
        return (not rec.get("delivered") and bool(dl.get("undelivered")) and not dl.get("delivering")
                and r.get("ts") is not None and r["ts"] <= t)

    d = S.community.read()
    if not any(due(x) for many in KINDS.values() for x in d.get(many) or []):
        return []

    def take(d):
        out = []
        for kind, many in KINDS.items():
            for rec in d.get(many) or []:
                if due(rec):
                    who = RESTART if rec["delivery"]["retry"].get("after") == "restart" else RETRY
                    rec["delivery"].update(delivering={"by": who, "at": now_iso()}, retry=None)
                    out.append((kind, rec["id"], who))
        return out

    started = S.community.update(take)
    for kind, rid, who in started:
        _show(kind, record(kind, rid))
        spawn(run, kind, rid, who)
    return [rid for _, rid, _ in started]


def after_restart() -> list[str]:
    """At a start: a record whose delivery the stop interrupted (an attempt was running) says so, and each record whose
    recipients were not all told is tried again at once (by ``retry_due``), once more even after its last automatic
    attempt. The records concerned."""
    t = time.time()

    def pending(rec: dict) -> bool:
        return bool(rec.get("delivery")) and not rec.get("delivered")

    d = S.community.read()
    if not any(pending(x) for many in KINDS.values() for x in d.get(many) or []):
        return []

    def mark(d):
        out = []
        for kind, many in KINDS.items():
            for rec in d.get(many) or []:
                if not pending(rec):
                    continue
                dl = rec["delivery"]
                if dl.get("delivering") or not dl.get("undelivered"):
                    dl.update(undelivered=INTERRUPTED, delivering=None)
                n = int(dl.get("attempts") or 0) + 1
                dl["retry"] = {"at": iso(t), "ts": t, "attempt": n, "of": max(TRIES, n), "after": "restart"}
                out.append((kind, rec["id"]))
        return out

    marked = S.community.update(mark)
    for kind, rid in marked:
        log.warning("%s: its recipients may not all have been told before the restart: told again now", rid)
        _show(kind, record(kind, rid))
    return [rid for _, rid in marked]


# ------------------------------------------------------------------ the routes' part
def share_now(oid: str, sid: str, by: dict) -> dict:
    """A member tells the recipients of a published share draft's record (``now``)."""
    from .first_line import _published_record, visible_share

    x = visible_share(oid, sid)
    if x is None:
        raise HTTPException(404, "unknown draft")
    if x.get("status") != "published":
        raise HTTPException(409, f"the draft is {x.get('status')}: there is no published record to tell its "
                                 "recipients of")
    found = _published_record(x.get("publication") or "")
    if found is None:
        raise HTTPException(409, f"its record {(x.get('published') or {}).get('record')} is not in the community")
    kind, rec = found
    if rec.get("delivered") and (x.get("published") or {}).get("undelivered"):
        _show(kind, rec)  # the draft said what was done already
    return now(kind, rec["id"], by)


def finding_now(vid: str, fid: str, by: dict) -> dict:
    """A member of a provider tells the recipients of one of its results (``now``), posted directly or through a
    share draft."""
    rec = record("finding", fid)
    if rec is None or rec.get("verifier_id") != vid:
        raise HTTPException(404, "unknown result")
    return now("finding", fid, by)


def own_results(vid: str) -> list[dict]:
    """A provider's results as its own members see them: each with what its publisher sees of its delivery
    (``delivery``: ``shown``), never whom it told."""
    from .result_changes import shown as changes_shown

    return [{**public(f), "delivery": shown(f) if f.get("delivery") else None, "changes": changes_shown(f),
             **({"withdrawal_reason": f["withdrawal_private"].get("reason")} if f.get("withdrawal_private") else {})}
            for f in S.community.read().get("findings") or [] if f.get("verifier_id") == vid]
