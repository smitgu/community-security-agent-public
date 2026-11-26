"""Published results stay in history when withdrawn or replaced. Only active results answer a need.

Withdrawal notices are durable work: failed indexing/notification is visible to the publisher and retried, including
after a restart. Private explanations and the recipients of a notice never enter the shared record.
"""
from __future__ import annotations

import copy
import logging
import threading
import time

from fastapi import HTTPException

from risk_triage.sources import now_iso

from . import history, trusted
from .state import S

log = logging.getLogger("orrery.result_changes")
_locks: dict[str, threading.RLock] = {}
_guard = threading.Lock()


def reason(value) -> str:
    text = str(value or "").strip()
    if not text or len(text) > 2000:
        raise HTTPException(400, "give a reason, in at most 2000 characters; it stays in your organization's history")
    return text


def own_active(d: dict, fid: str, vid: str, nid: str | None = None) -> dict:
    f = next((f for f in d.get("findings") or [] if f["id"] == fid and f.get("verifier_id") == vid), None)
    if not f or (nid is not None and f.get("request_id") != nid):
        raise HTTPException(404, "no such result of your organization for this need")
    if f.get("withdrawal"):
        raise HTTPException(409, "this result was withdrawn or superseded already")
    return f


def recompute(d: dict, nid: str) -> dict:
    n = next((n for n in d.get("needs") or [] if n["id"] == nid), None)
    if n is None:
        raise HTTPException(404, "unknown need")
    active = [f for f in d.get("findings") or [] if f.get("request_id") == nid and not f.get("withdrawal")]
    complete = [f for f in active if trusted.verified(f) and f.get("result") != "partial"]
    n.pop("finding", None)
    if complete:
        n["finding"] = complete[0]["id"]
    for field, rows in (("partly", [f for f in active if trusted.verified(f) and f.get("result") == "partial"]),
                        ("unverified", [f for f in active if not trusted.verified(f)])):
        if rows:
            n[field] = [f["id"] for f in rows]
        else:
            n.pop(field, None)
    n["unverified_by"] = sorted({f["verifier_id"] for f in active if not trusted.verified(f)})
    if n.get("status") != "withdrawn":
        n["status"] = "answered" if complete else "in-progress" if n.get("claims") else "open"
    return n


def mark(d: dict, fid: str, vid: str, why: str, by: dict, replacement: str | None = None) -> dict:
    f = own_active(d, fid, vid)
    f["withdrawal"] = {"at": now_iso(), **({"superseded_by": replacement} if replacement else {})}
    f["withdrawal_private"] = {"reason": reason(why), "by": dict(by)}
    f["withdrawal_delivery"] = {"pending": list((f.get("delivery") or {}).get("told") or {}),
                                "told": [], "retry_at": 0, "error": None}
    if f.get("delivery"):
        f["delivery"].update(retry=None, undelivered=None)
    recompute(d, f["request_id"])
    return f


def replacement_view(d: dict, fid: str, vid: str, nid: str) -> dict:
    """Validate the old result, then apply the proposed withdrawal to a copy for the normal publication checks.
    The actual old/new change happens in one community update, after source/disclosure checks succeed."""
    own_active(d, fid, vid, nid)
    view = copy.deepcopy(d)
    f = own_active(view, fid, vid, nid)
    f["withdrawal"] = {"at": now_iso()}
    recompute(view, nid)
    return view


def withdraw(vid: str, fid: str, why: str, by: dict) -> dict:
    why = reason(why)
    f = S.community.update(lambda d: mark(d, fid, vid, why, by))
    history.append(vid.removeprefix("org-"), "need", f["request_id"], "result withdrawn", by,
                   finding=fid, reason=why)
    out = notify(fid)
    return {"withdrawn": True, "finding": fid, "notice": out}


def _changes(fid: str, fn):
    def update(d):
        f = next(f for f in d["findings"] if f["id"] == fid)
        fn(f.setdefault("withdrawal_delivery", {}))
    S.community.update(update)


def shown(f: dict) -> dict | None:
    d = f.get("withdrawal_delivery")
    if d is None:
        return None
    return {"pending": len(d.get("pending") or []), "told": len(d.get("told") or []), "error": d.get("error"),
            "retry_at": d.get("retry_at")}


def notify(fid: str) -> dict:
    from . import delivery, first_line
    from .commons import finding_item

    with _guard:
        lock = _locks.setdefault(fid, threading.RLock())
    with lock:
        f = next((f for f in S.community.read().get("findings") or [] if f["id"] == fid), None)
        if not f or not f.get("withdrawal"):
            raise HTTPException(404, "no such withdrawn result")
        try:
            delivery._indexed_for_delivery(finding_item(delivery.public(f)))
            for oid in list((f.get("withdrawal_delivery") or {}).get("pending") or []):
                if S.orgs.exists(oid):
                    # Reopen the answered part immediately, even when no model is available to reassess yet.
                    def reopen(tri):
                        for c in tri.get("chokepoints") or []:
                            previous = c.get("verified_by") or []
                            current = [v for v in previous if (v.get("id") if isinstance(v, dict) else v) != fid]
                            if len(previous) != len(current):
                                c["verified_by"] = current
                                if (c.get("loss_bound") or {}).get("item") == fid or not any(
                                        isinstance(v, dict) and v.get("verified") for v in current):
                                    c["loss_bound"] = {"status": "missing", "note": "The result was withdrawn; check the open question again"}
                    S.orgs.doc(oid, "triage", {}).update(reopen)
                    history.append(oid, "result", fid, "withdrawal received", {"rule": "published result withdrawal"},
                                   **f["withdrawal"])
                    first_line._reassess_item(oid, fid, "This published result was withdrawn or superseded. Its answered part is open again.")
                    S.emit({"type": "triage", "org": oid})

                def told(d):
                    d["pending"] = [x for x in d.get("pending") or [] if x != oid]
                    d["told"] = list(dict.fromkeys([*(d.get("told") or []), oid]))
                _changes(fid, told)
            _changes(fid, lambda d: d.update(error=None, retry_at=0 if d.get("pending") else None, indexed=not d.get("pending")))
        except Exception as e:  # persisted for the publisher, retried by retries.once and after restart
            why = f"Withdrawal recorded; telling its recipients is incomplete: {type(e).__name__}: {e}"[:500]
            _changes(fid, lambda d: d.update(error=why, retry_at=time.time() + 60))
            log.warning("%s: %s", fid, why)
        current = next(f for f in S.community.read()["findings"] if f["id"] == fid)
        S.emit({"type": "finding", "finding": delivery.public(current), "reassessed": []})
        S.emit({"type": "delivery", "org": f["verifier_id"].removeprefix("org-"), "kind": "finding", "record": fid,
                "changes": shown(current)})
        return shown(current) or {}


def retry_due() -> None:
    for f in S.community.read().get("findings") or []:
        d = f.get("withdrawal_delivery")
        if d is not None and not d.get("indexed") and float(d.get("retry_at") or 0) <= time.time():
            notify(f["id"])
