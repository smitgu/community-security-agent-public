"""The deep path for new records: the agent's triage of those records for one organization, not a full
re-analysis, merged into its stored analysis so both stay consistent.

* ``triage_item`` queues a record for an organization whose analysis exists; records that arrive while its
  triage runs, while its full analysis runs, while the backend does not answer, or while its work no person starts
  is stopped (its service identity is not enabled, say) wait and go together in the next run (``resume``: after a
  full analysis ends, on the scheduler's next pass, and once its service identity acts again); after a failed run
  they wait five minutes. The triage is work no person starts: it acts as the organization's service identity.
* ``merge`` puts the findings into the analysis: a finding about the same record and component replaces the
  earlier one and keeps its id and when it was first seen; a new one gets the next id. The reviewers' decisions
  (kept by record and component, ``history``) are applied again, the order and the counts recomputed, the run is
  logged in ``updates``, and the state and priority it gave each finding are added to the history.
* ``stamp`` keeps, in a full analysis that ends, when each finding was first seen, and the findings of targeted
  runs that started after it (the full analysis may not have seen their records).

The full re-analysis stays for what changes the organization itself: its files or its profile.
"""
from __future__ import annotations

import threading
import time

from risk_triage.agent_triage import PRIORITY_ORDER
from risk_triage.model import to_dict
from risk_triage.sources import now_iso

from .state import S
from .timing import epoch, iso

_PENDING: dict[str, dict[str, dict]] = {}  # org -> record id -> {"notes": [...], "matches": [...]}
_RUNNING: set[str] = set()
_RETRY: dict[str, float] = {}  # org -> when a failed triage is tried again
RETRY_SECONDS = 300
_LOCK = threading.Lock()


def triage_item(oid: str, item_id: str, note: str = "", matches: list[dict] | None = None) -> bool:
    """Ask for the targeted triage of ``item_id`` for ``oid``. False when the organization has no analysis yet (its
    first analysis will read the record); True when it started or waits."""
    if not S.orgs.doc(oid, "org").read():
        return False
    with _LOCK:
        p = _PENDING.setdefault(oid, {}).setdefault(item_id, {"notes": [], "matches": [], "since": time.time()})
        if note and note not in p["notes"]:
            p["notes"].append(note)
        for m in matches or []:
            if m not in p["matches"]:
                p["matches"].append(m)
    S.emit({"type": "targeted", "org": oid, "phase": "queued", "items": [item_id], "ts": time.time()})
    if not S.acp_trial:
        resume(oid)
    return True


def pending(oid: str) -> list[str]:
    with _LOCK:
        return sorted(_PENDING.get(oid) or {})


def resume(oid: str | None = None) -> None:
    """Start the waiting triage of ``oid`` (or of every organization) when nothing stands in its way: its full analysis
    is idle, any retry delay has passed, the backend is healthy, and background work is enabled. If background work
    is stopped, the screen gives the reason and the records wait for the service identity to act again
    (``resume_after_stop``).
    """
    for o in ([oid] if oid else list(_PENDING)):
        with _LOCK:
            ready = (_PENDING.get(o) and o not in _RUNNING and S.jobs.get(o) != "running"
                     and time.time() >= _RETRY.get(o, 0) and not S.work_stopped(o) and S.sys.health().get("ok"))
            if ready:
                _RUNNING.add(o)
        if ready:
            threading.Thread(target=_work, args=(o,), daemon=True).start()


def resume_after_stop(oid: str) -> None:
    """``oid``'s service identity acts again: the records that waited are triaged now, not after a failed run's
    wait."""
    with _LOCK:
        _RETRY.pop(oid, None)
    resume(oid)


def _work(oid: str) -> None:
    try:
        while True:
            with _LOCK:
                if isinstance(S.work_stopped(oid), str):  # ACP: leave queued records in place, without a failed attempt
                    return
                batch = _PENDING.pop(oid, None)
                if not batch:
                    return
                if S.jobs.get(oid) == "running":  # a full analysis started meanwhile: after it
                    _PENDING[oid] = {**batch, **_PENDING.get(oid, {})}
                    return
            if not _run(oid, batch):  # failed: the records wait, and are tried again in a few minutes
                with _LOCK:
                    _PENDING[oid] = {**batch, **_PENDING.get(oid, {})}
                    _RETRY[oid] = time.time() + RETRY_SECONDS
                return
            _RETRY.pop(oid, None)
    finally:
        with _LOCK:
            _RUNNING.discard(oid)


def _run(oid: str, batch: dict[str, dict]) -> bool:
    from . import agent_runner

    t0 = time.time()
    ids = sorted(batch)
    say = lambda kind, d: S.emit({"type": "targeted", "org": oid, "phase": "agent", "kind": kind,  # noqa: E731
                                  **agent_runner.event_text(kind, d), "ts": time.time()})
    S.emit({"type": "targeted", "org": oid, "phase": "start", "items": ids, "ts": t0})
    try:
        meta = S.orgs.meta(oid).read()
        org = S.orgs.doc(oid, "org").read() or {}
        files = S.orgs.read_files(oid)
        notes = "\n".join(n for x in batch.values() for n in x["notes"])
        matches = [m for x in batch.values() for m in x["matches"]]
        res = agent_runner.run_targeted(S, oid, org, meta["name"], files, ids, notes=notes, matches=matches,
                                        on_event=say)
        seconds = time.time() - t0
        tri = S.orgs.doc(oid, "triage").update(lambda d: _merge_into(d, res, ids, seconds, oid))
        for iid in ids:
            S.timings.triaged(iid, oid, seconds)
        S.emit({"type": "targeted", "org": oid, "phase": "done", "items": ids, "seconds": round(seconds, 1),
                "assessments": len(res.assessments), "ts": time.time()})
        S.emit({"type": "triage", "org": oid, "targeted": ids})
        return bool(tri is not None)
    except Exception as e:  # noqa: BLE001 - shown; the records wait and are tried again
        from .analysis import failure_text, log_failure

        log_failure(f"targeted triage of {', '.join(ids)} for {oid}", e)

        S.emit({"type": "targeted", "org": oid, "phase": "error", "items": ids, "error": failure_text(e), "ts": time.time()})
        return False


def _merge_into(d: dict, res, ids: list[str], seconds: float, oid: str) -> dict:
    from . import history
    from .analysis import _apply_reviews

    merge(d, [to_dict(a) for a in res.assessments], ids, seconds=seconds, answer=res.answer)
    _apply_reviews(d, history.reviews(oid))
    # what this run gave the findings it wrote, by the agent and its model
    calls = getattr(res, "llm_calls", None) or []
    model = next((c.get("model") for c in reversed(calls) if isinstance(c, dict) and c.get("model")), None)
    written = set(d["updates"][0]["assessments"])
    history.assessed(oid, {"assessments": [a for a in d.get("assessments") or [] if a["id"] in written]},
                     {"agent": "orrery-triage", "model": model}, "targeted")
    return d


def merge(tri: dict, new: list[dict], item_ids: list[str], *, seconds: float | None = None, answer: str = "",
          at: str | None = None) -> dict:
    """``tri`` (an organization's stored analysis) with the targeted findings ``new`` merged in, in place."""
    at = at or now_iso()
    old = tri.setdefault("assessments", [])
    by_key = {(a.get("item_id"), a.get("component_id")): a for a in old}
    used = [int(a["id"][1:]) for a in old if str(a.get("id", "")).startswith("A") and str(a["id"][1:]).isdigit()]
    nxt = max(used, default=0) + 1
    touched = []
    for a in new:
        key = (a.get("item_id"), a.get("component_id"))
        prev = by_key.get(key)
        a = {**a, "targeted": {"at": at, "records": list(item_ids)}}
        if prev is not None:
            a["id"], a["seen_at"] = prev["id"], prev.get("seen_at") or at
            old[old.index(prev)] = a
        else:
            a["id"], a["seen_at"] = f"A{nxt}", at
            nxt += 1
            old.append(a)
        by_key[key] = a
        touched.append(a["id"])
    old.sort(key=lambda a: (PRIORITY_ORDER.get(a.get("priority"), 5), -float(a.get("user_need") or 0)))
    states = [a.get("applicability") for a in old]
    prios = [a.get("priority") for a in old]
    tri["stats"] = {**(tri.get("stats") or {}), "byState": {k: states.count(k) for k in set(states)},
                    "byPriority": {k: prios.count(k) for k in set(prios)}}
    tri["updatedAt"] = at
    tri["updates"] = ([{"at": at, "records": list(item_ids), "assessments": touched,
                        "seconds": None if seconds is None else round(seconds, 1), "answer": answer[:4000]}]
                      + (tri.get("updates") or []))[:20]
    return tri


def stamp(previous: dict | None, tri: dict, started: float) -> dict:
    """A full analysis that ends (``tri``) keeps when each finding was first seen (from ``previous``), and the
    findings of targeted runs that started after it began, whose records it may not have read."""
    previous = previous or {}
    now = now_iso()
    before = {(a.get("item_id"), a.get("component_id")): a for a in previous.get("assessments") or []}
    have = set()
    for a in tri.get("assessments") or []:
        key = (a.get("item_id"), a.get("component_id"))
        have.add(key)
        a["seen_at"] = (before.get(key) or {}).get("seen_at") or previous.get("at") if key in before else now
    later = [a for k, a in before.items() if k not in have and (epoch((a.get("targeted") or {}).get("at")) or 0) > started]
    if later:
        merge(tri, later, sorted({r for a in later for r in (a.get("targeted") or {}).get("records") or []}),
              answer="kept from a targeted triage that ran while the full analysis did", at=iso(started))
        for a in tri["assessments"]:  # merge stamped them with the time the full analysis started; keep their own
            src = before.get((a.get("item_id"), a.get("component_id")))
            if src is not None and src in later:
                a["seen_at"], a["targeted"] = src.get("seen_at"), src.get("targeted")
    return tri
