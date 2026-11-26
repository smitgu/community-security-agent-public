"""The first line, in the background for each organization: an incident (from an alert, a shared record, a
drill or the team) gets its response plan; what others need now is drafted on the sharing side and, once
approved, published as a report or as the result that answers a need; and a provider's result answers a
need once. They start one another (a plan starts a share, a published report or result opens incidents at
the dependents), so they are kept together."""
from __future__ import annotations

import asyncio
import secrets
import time

from fastapi import HTTPException

from risk_triage.sources import now_iso

from . import delivery, fund, fund_rule
from . import tlp as TLP
from .analysis import _extract_controls
from .backend import background_work_wait
from .trial_results import hides_reply, incident_view, visible_reply, workspace_analysis
from .delivery import RESTART
from .identity import spawn
from .member_agent import _event, _member, is_first_party
from .named_agents import sharing_wait
from .need_policy import OPEN_NEED, _open_need_for, _unverified_again, provider_sees
from .state import STATE_DIR, S, log
from .store import JsonFile
from .timing import iso
from .viewer import Viewer


def _incidents(oid: str):
    return S.orgs.doc(oid, "incidents", {"items": []})


def _open_incident(oid: str, event: dict, reported_by: dict | None = None, *, waiting: str | None = None) -> dict | None:
    """An incident for ``event`` (the open one about the same thing, when there is one), and its plan. ``reported_by``:
    the signed-in person who reported it, kept with the incident (not with the event, which its agent reads) and
    in the history."""
    from . import respond

    if not S.orgs.doc(oid, "org").read():
        return None
    now = time.time()
    waiting = waiting or background_work_wait(S, oid)

    def add(d):
        items = d.get("items") or []
        for x in items:  # one incident per thing, not one per block
            e = x["event"]
            if x["status"] != "resolved" and e.get("kind") == event.get("kind") and e.get("target") == event.get("target") \
                    and e.get("title") == event.get("title") and now - x.get("ts", 0) < 1800:
                return x, False
        inc = respond.new_incident(event)
        if reported_by:
            inc["reported_by"] = reported_by
        if waiting:
            inc.update(status="waiting", waiting=waiting)
        else:
            S.responding.add(inc["id"])
        d["items"] = [inc] + items[:49]
        return inc, True

    inc, new = _incidents(oid).update(add)
    if not new:
        return inc
    if reported_by:
        from . import history

        history.append(oid, "incident", inc["id"], "reported", reported_by, title=event.get("title"))
    S.emit({"type": "incident", "org": oid, "incident": inc})
    if not waiting:
        _respond(oid, inc["id"])
    return inc


def _known_refs(oid: str, event: dict) -> dict[str, str]:
    """What a response plan may cite besides the organization's files: shared records, its findings and
    chokepoints, its incidents, and the event's own transactions and block."""
    tri = visible_reply(S, S.orgs.doc(oid, "triage").read()) or {}
    out = {i: "record" for i in S.intel.items}
    out.update({a["id"]: "finding" for a in tri.get("assessments") or []})
    out.update({c["id"]: "chokepoint" for c in tri.get("chokepoints") or []})
    out.update({x["id"]: "incident" for x in (_incidents(oid).read() or {}).get("items", [])})
    for f in [event.get("flow") or {}, *(event.get("flows") or [])]:
        if f.get("tx"):
            out[f["tx"]] = "tx"
    if event.get("block"):
        out[f"block {event['block']}"] = "block"
    out["event"] = "event"
    return out


def _respond(oid: str, iid: str) -> None:
    from . import respond

    t0 = time.time()
    doc = _incidents(oid)
    S.responding.add(iid)

    def update(**kw):
        def upd(d):
            x = next((x for x in d.setdefault("items", []) if x["id"] == iid), None)
            if x is not None:
                # resolved by the team meanwhile: it stays resolved, and keeps the plan that came
                x.update({k: v for k, v in kw.items() if not (x.get("status") == "resolved" and k in ("status", "stage"))})
            return x

        x = doc.update(upd)
        if x is not None:
            S.emit({"type": "incident", "org": oid, "incident": incident_view(S, x)})
        return x

    try:
        if waiting := background_work_wait(S, oid):
            update(status="waiting", stage=None, waiting=waiting)
            return
        controls = (visible_reply(S, S.orgs.doc(oid, "controls").read()) or {}).get("controls")
        if controls is None:
            update(status="analyzing", stage="reading your response controls")
            controls = _extract_controls(oid)
        update(status="analyzing", stage="deciding")
        member = _member("org", oid)[0]
        inc = next(x for x in (doc.read() or {})["items"] if x["id"] == iid)
        say = lambda kind, d: S.emit({"type": "incident-step", "org": oid, "incident": iid, "kind": kind, **_event(kind, d)})
        p = respond.plan(member, controls, S.orgs.meta(oid).read()["name"], inc["event"], on_event=say,
                         refs=_known_refs(oid, inc["event"]))
        update(status="ready", stage=None, plan=p, seconds=round(time.time() - t0, 1), llm=member.model, error=None,
               retry=None, code=None, session=None, resolveInPlatform=None)  # what an earlier attempt met is past
        if p.get("severity") in ("act-now", "watch") and inc["event"].get("source") != "shared":
            # what this organization saw may be what others need now: the sharing side starts at once
            _start_share(oid, {"kind": "incident", "incident": iid, "title": p.get("headline") or inc["event"].get("title"),
                               "detail": inc["event"].get("detail"), "drill": bool(inc["event"].get("drill")),
                               "target": inc["event"].get("target"),
                               "plan": {k: p.get(k) for k in ("situation", "affects", "actions", "watch")}})
    except Exception as e:  # noqa: BLE001 - shown on the incident, and decided again by itself when the reason passes
        from .analysis import log_failure

        log_failure(f"plan of incident {iid} of {oid}", e)
        x = next((x for x in (doc.read() or {}).get("items", []) if x["id"] == iid), None) or {}
        update(status="error", stage=None, **failed(x, e))
    finally:
        S.responding.discard(iid)


# A plan that failed for a passing reason is decided again by itself after these waits (seconds), each shown on the
# incident with when it comes; a refusal the platform gave (a model the organization does not allow, a pause for an
# approval...) or a fault in Orrery is not: the incident says what it is, and the team decides it again or resolves it.
RETRY_AFTER = (60, 120, 300, 600, 900)


def failed(x: dict, e: Exception | None, error: str | None = None) -> dict:
    """What an incident whose plan failed (``x``, by ``e``, or ``error`` when nothing raised) records: the reason in
    words, how many attempts failed, and when it is decided again by itself (``retry``: none when the reason does not
    pass by itself, or after the last of ``RETRY_AFTER``)."""
    from .analysis import failure_text, not_completed_fields, passing

    attempts = int(x.get("attempts") or 0) + 1
    again = (e is None or passing(e)) and attempts <= len(RETRY_AFTER)
    at = time.time() + RETRY_AFTER[attempts - 1] if again else None
    return {"error": error or failure_text(e), "attempts": attempts, **(not_completed_fields(e) if e else {}),
            "retry": {"at": iso(at), "ts": at, "attempt": attempts + 1, "of": len(RETRY_AFTER) + 1} if again else None}


def retry_due(now: float | None = None) -> list[str]:
    """Decide again, as each organization's background work, the plans whose automatic retry is due; and give an
    incident whose plan was being decided when the server stopped (``analyzing``, no one deciding it) its reason and
    its retry. Returns the incidents started again."""
    now = time.time() if now is None else now
    started = []
    for m in S.orgs.list():
        oid = m["id"]
        if S.work_stopped(oid):  # its screen says why; its plans are decided again once its service identity acts
            continue

        def take(d):
            out = []
            for x in d.get("items") or []:
                if x["id"] in S.responding:
                    continue
                if x.get("status") == "analyzing":  # the server stopped while its plan was being decided
                    x.update(status="error", stage=None, **failed(x, None, "interrupted before its plan was decided "
                                                                           "(the server stopped)"))
                elif x.get("status") == "error" and (x.get("retry") or {}).get("ts", now + 1) <= now:
                    x.update(status="analyzing", stage="deciding again", retry=None)
                    S.responding.add(x["id"])
                    out.append(x["id"])
            return out

        doc = _incidents(oid)
        if not any(x.get("status") in ("analyzing", "error") for x in (doc.read() or {}).get("items") or []):
            continue
        for iid in doc.update(take):
            S.emit({"type": "incident", "org": oid,
                    "incident": next(x for x in doc.read()["items"] if x["id"] == iid)})
            spawn(_respond, oid, iid)
            started.append(iid)
    return started


def retry_now(oid: str) -> None:
    """``oid``'s service identity acts again: its plans that wait for an automatic retry are decided at the next look,
    not after the wait."""
    now = time.time()

    def due(d):
        for x in d.get("items") or []:
            if x.get("status") == "error" and x.get("retry"):
                x["retry"].update(ts=now, at=iso(now))

    doc = _incidents(oid)
    if any(x.get("status") == "error" and x.get("retry") for x in (doc.read() or {}).get("items") or []):
        doc.update(due)


def _reassess_item(oid: str, item_id: str, note: str) -> bool:
    """A shared record reached an organization that depends on what it is about: its agent triages that one record
    (``targeted.triage_item``), not its whole analysis again."""
    return S.triage_item(oid, item_id, note)


def _profile(oid: str):
    return S.orgs.doc(oid, "profile")


def _sync_provider(oid: str, p: dict) -> None:
    """What the organization operates or maintains makes it a provider for those things in the
    community directory, so needs about them reach it. It stays one organization."""
    from . import profile as prof

    entry = prof.provider_entry(oid, S.orgs.meta(oid).read()["name"], p)
    before = {m["target"] for v in S.community.read()["verifiers"] if v.get("id") == f"org-{oid}" for m in v.get("modules", [])}

    def upd(d):
        d["verifiers"] = [v for v in d["verifiers"] if v.get("id") != f"org-{oid}"] + ([entry] if entry else [])

    S.community.update(upd)
    S.request_sync()
    # what it newly operates or maintains: the needs already waiting for an answer reach it now
    new = prof.targets(p) - before
    for n in S.community.read()["needs"]:
        if n["target"] in new and n.get("status") != "answered" and any(x.get("from") != oid for x in n.get("requesters", [])):
            _offer_need(oid, n)


def _operators_of(target: str) -> list[str]:
    from . import profile as prof

    return [m["id"] for m in S.orgs.list() if target in prof.targets(_profile(m["id"]).read() or None)]


def _dependents(target: str, exclude: str | None = None) -> list[str]:
    out = []
    for m in S.orgs.list():
        org = S.orgs.doc(m["id"], "org").read()
        if m["id"] != exclude and org and any(target in c.get("depends_on", []) for c in org.get("components", [])):
            out.append(m["id"])
    return out


def _on_need(n: dict, requester: str | None = None) -> None:
    """A disclosed need reaches the organizations that operate or maintain what it is about."""
    for oid in _operators_of(n["target"]):
        if oid != requester:
            _offer_need(oid, n)


# The publication round is asynchronous. Save only the IDs in private server state.
_NEED_OFFERS = JsonFile(STATE_DIR / "need-offers.json", [])


def _offer_need(oid: str, need: dict) -> None:
    viewer = Viewer(S, {"org": oid})
    if not viewer.may_see_need(need, check_share=False):
        return
    if not S.work_stopped(oid) and _start_share(oid, {"kind": "need", "need": need["id"]}) is not None:
        return
    offer = [oid, need["id"]]
    def keep(offers):
        if offer not in offers:
            offers.append(offer)

    _NEED_OFFERS.update(keep)


def retry_need_offers() -> None:
    from . import profile as prof

    offers = _NEED_OFFERS.read()
    if not offers:
        return
    needs = {n["id"]: n for n in S.community.read()["needs"]}
    settled = []
    for oid, nid in offers:
        n = needs.get(nid)
        viewer = Viewer(S, {"org": oid})
        if (n and n.get("status") in OPEN_NEED and n["target"] in prof.targets(_profile(oid).read())
                and viewer.may_see_need(n, check_share=False)):
            if S.work_stopped(oid) or _start_share(oid, {"kind": "need", "need": nid}) is None:
                continue
        settled.append([oid, nid])
    if settled:
        def discard(current):
            current[:] = [offer for offer in current if offer not in settled]

        _NEED_OFFERS.update(discard)


def _shares(oid: str):
    return S.orgs.doc(oid, "shares", {"items": []})


def share_visible(oid: str, item: dict, *, viewer: Viewer | None = None, community: dict | None = None) -> bool:
    """A draft must be current for this trial; a need draft follows the need's access rules."""
    if hides_reply(S, item):
        return False
    trigger = item.get("trigger") or {}
    if trigger.get("kind") != "need":
        return True
    if not trigger.get("need"):
        return False
    viewer = viewer if viewer is not None else Viewer(S, {"org": oid})
    return viewer.need(S.community.read() if community is None else community, trigger["need"]) is not None


def visible_shares(oid: str) -> dict:
    doc = _shares(oid).read() or {}
    viewer, community = Viewer(S, {"org": oid}), S.community.read()
    return {**doc, "items": [item for item in doc.get("items") or []
                             if share_visible(oid, item, viewer=viewer, community=community)]}


def visible_share(oid: str, sid: str) -> dict | None:
    item = next((x for x in (_shares(oid).read() or {}).get("items", []) if x["id"] == sid), None)
    return item if item and share_visible(oid, item) else None


def _share_update(oid: str, sid: str, *, unless_dismissed: bool = False, **kw) -> dict | None:
    """Change a draft. ``unless_dismissed``: the drafting thread's own update, which leaves a draft the team set aside
    meanwhile as it is (set aside, never revived)."""
    def upd(d):
        x = next((x for x in d.setdefault("items", []) if x["id"] == sid), None)
        if x is not None and not (unless_dismissed and x.get("status") == "dismissed"):
            x.update(kw)
        return x

    x = _shares(oid).update(upd)
    if x is not None and not hides_reply(S, x):
        S.emit({"type": "share", "org": oid, "item": x})
    return x


def _resume_shares(oid: str) -> None:
    """Restore drafts after restart. The publication key identifies any published record and its delivery.
    An unfinished publication returns to ready with its reason; interrupted drafting waits for an eligible retry.
    ``delivery.after_restart`` follows up with recipients after all organizations' drafts are settled."""
    from . import history

    for x in [x for x in (_shares(oid).read() or {}).get("items", []) if x.get("status") == "publishing"]:
        claim = x.get("publishing") or {}
        found = _published_record(x.get("publication") or "")
        if found:
            kind, rec = found
            why = None if rec.get("delivered") else ((rec.get("delivery") or {}).get("undelivered")
                                                     or delivery.INTERRUPTED)
            _share_update(oid, x["id"], status="published", publishing=None,
                          published={kind: rec["id"], "record": rec["id"], "at": now_iso(),
                                     "approved_by": claim.get("by"), "settled": "found published after a restart",
                                     **delivery.shown(rec)})
            history.append(oid, "share", x["id"], "published", claim.get("by") or RESTART, record=rec["id"],
                           settled="found published after a restart", **({"undelivered": why} if why else {}))
        else:
            why = "a restart interrupted its publication before anything reached others: approve it again"
            _share_update(oid, x["id"], status="ready", publishing=None, interrupted=why)
            history.append(oid, "share", x["id"], "publication interrupted", RESTART, why=why)
    doc = _shares(oid)
    if not any(x.get("status") == "drafting" for x in (doc.read() or {}).get("items", [])):
        return

    def interrupted(d):
        for x in d.get("items") or []:
            if x.get("status") == "drafting":
                x.update(status="waiting", waiting="drafting was interrupted by a restart")

    doc.update(interrupted)


def _waits_for_platform(oid: str, *, force=False) -> str | None:
    """Why this organization's sharing agent cannot draft yet."""
    return None if S.trial else sharing_wait(S, oid, force=force)


def _start_share(oid: str, trigger: dict, *, waiting: str | None = None) -> dict | None:
    """The sharing side of the first line: the organization's agent drafts what others need now. While the platform does
    not answer, the draft is kept as waiting, with why, and drafted once it answers (``retry_waiting``): never dropped.
    Returns None for an unknown organization or a need the organization cannot see."""
    from . import share

    if not S.orgs.exists(oid):
        return None
    if trigger.get("kind") == "need":
        need = Viewer(S, {"org": oid}).need(S.community.read(), trigger.get("need"))
        if need is None:
            return None
        trigger = {"kind": "need", "need": need["id"], "target": need["target"],
                   "question": need.get("question"), "evidence_needed": need.get("evidence_needed")}
    waits = waiting or background_work_wait(S, oid) or _waits_for_platform(oid)
    # A drill has its own key: its draft can never be published, so it must not absorb a real alert's share.
    key = (("drill:" if trigger.get("drill") else "")
           + f"{trigger.get('kind')}:{trigger.get('need') or trigger.get('incident') or trigger.get('target')}")

    def add(d):
        items = d.get("items") or []
        for x in items:  # one draft per thing, not one per block or per re-disclosure
            if x.get("key") == key and not hides_reply(S, x) and (
                    x["status"] in ("waiting", "drafting", "ready", "publishing")
                    or time.time() - x.get("ts", 0) < 1800):
                return x, False
        it = {**share.new_item(trigger), "key": key,
              **({"status": "waiting", "waiting": waits} if waits else {})}
        d["items"] = [it] + items[:49]
        return it, True

    it, new = _shares(oid).update(add)
    if not new:
        return it
    S.emit({"type": "share", "org": oid, "item": it})
    if waits:
        log.warning("share draft %s of %s waits: %s", it["id"], oid, waits)
        return it
    _draft_share(oid, it)
    return it


def retry_waiting() -> list[str]:
    """The drafts that wait for the platform (``_start_share``), drafted now that it answers, as each organization's
    background work (an organization whose work no person starts is stopped keeps them waiting: its screen says why).
    Returns the drafts started."""
    started: list[str] = []
    for m in S.orgs.list():
        oid = m["id"]
        if S.work_stopped(oid):
            continue
        waiting = {x["id"] for x in visible_shares(oid)["items"] if x.get("status") == "waiting"}
        if not waiting or _waits_for_platform(oid, force=True):
            continue

        def take(d):
            out = []
            for x in d.get("items") or []:
                if x.get("status") == "waiting" and x["id"] in waiting:
                    x["status"] = "drafting"
                    x.pop("waiting", None)
                    out.append(dict(x))
            return out

        for it in _shares(oid).update(take):
            S.emit({"type": "share", "org": oid, "item": it})
            _draft_share(oid, it)
            started.append(it["id"])
    return started


def _draft_share(oid: str, it: dict) -> None:
    """The organization's agent drafts ``it`` (a draft in ``drafting``) from its trigger, in the background."""
    from . import profile as prof
    from . import share

    trigger = it["trigger"]

    def work():
        if not share_visible(oid, it):
            _share_update(oid, it["id"], unless_dismissed=True, status="waiting")
            return
        t0 = time.time()
        try:
            member = _member("org", oid)[0]
            meta = S.orgs.meta(oid).read()
            p = _profile(oid).read() or None
            say = lambda kind, d: S.emit({"type": "share-step", "org": oid, "share": it["id"], "kind": kind,
                                          **_event(kind, d)})
            from .relationships import reach_text

            reach = reach_text(S.registry.relationships.all(), oid, share.reach_kind(trigger),
                               lambda alias: S.org_name(alias) or alias)
            d = share.draft(member, meta["name"], trigger, prof.text(p, meta["name"]), on_event=say,
                            check=share_checker(oid), reach=reach)
            status = "ready" if d.get("worth_sharing", True) else "nothing"
            sh = (p or {}).get("sharing", {})
            unfound = int(d.get("unfound") or 0)
            ruled = (status == "ready" and sh.get("auto_publish_green") and d.get("tlp") in ("CLEAR", "GREEN")
                     and not trigger.get("drill"))
            # the team's rule publishes a draft only when every one of its sources was found; otherwise a member sees
            # which were not, and decides
            waits = (f"waits for your approval: {unfound} of its sources could not be found in your files or the shared "
                     "records, so the rule that publishes GREEN items without approval does not publish it"
                     if ruled and unfound else None)
            x = _share_update(oid, it["id"], unless_dismissed=True, status=status, draft=d,
                              seconds=round(time.time() - t0, 1), llm=member.model,
                              **({"waits": waits} if waits else {}))
            from . import history

            history.append(oid, "share", it["id"], "drafted", {"agent": "orrery-sharing", "model": member.model},
                           status=status, tlp=d.get("tlp"), unfound=unfound)
            if (x or {}).get("status") == "dismissed":
                return  # set aside while it was drafted: it stays aside
            if waits:
                history.append(oid, "share", it["id"], "not published by the rule", {"code": "auto_publish_green"},
                               unfound=unfound, why=waits)
            elif ruled:
                # the team's rule publishes it, under the name of who set the rule
                rule = {"rule": "auto_publish_green", "set_by": (sh.get("auto_publish_set") or {}).get("by"),
                        "set_at": (sh.get("auto_publish_set") or {}).get("at")}
                try:
                    _publish_share(oid, it["id"], approved_by=rule)
                except Exception as e:  # noqa: BLE001 - the draft was settled by _publish_share; said here
                    _rule_did_not_publish(oid, it["id"], e)
        except Exception as e:  # noqa: BLE001 - shown on the draft
            from .analysis import failure_text, log_failure

            log_failure(f"share draft {it['id']} of {oid}", e)

            _share_update(oid, it["id"], unless_dismissed=True, status="error", error=failure_text(e))

    spawn(work)  # as the person whose request it is, if any; else as the organization's service identity


def _rule_did_not_publish(oid: str, sid: str, e: Exception) -> None:
    """The team's rule could not publish a draft (``_publish_share`` raised ``e``). That publication settled the draft
    already, and it stays as it was settled: published, when its record reached the community (what failed after it
    is on the draft, and a member tells the recipients again); ready with why, when nothing did, for a member to
    approve; or another approval's, publishing it now. The history says why the rule did not publish it, unless it
    was published."""
    from . import history
    from .analysis import log_failure

    if isinstance(e, HTTPException) and e.status_code < 500:  # refused: another approval publishes it, say
        why = str(e.detail)
    else:
        log_failure(f"the team's rule publishing share {sid} of {oid}", e)
        why = f"{type(e).__name__}: {e}"
    x = next((i for i in (_shares(oid).read() or {}).get("items", []) if i["id"] == sid), None) or {}
    if x.get("status") != "published":
        history.append(oid, "share", sid, "not published by the rule", {"code": "auto_publish_green"}, why=why[:400])


def share_checker(oid: str):
    """The source checker of a share draft (``respond.source_checker``): the organization's files, and the shared
    records, findings, chokepoints and incidents it may cite."""
    from . import respond

    tri = visible_reply(S, S.orgs.doc(oid, "triage").read()) or {}
    known = {i: "record" for i in S.intel.items}
    known.update({a["id"]: "finding" for a in tri.get("assessments") or []})
    known.update({c["id"]: "chokepoint" for c in tri.get("chokepoints") or []})
    known.update({x["id"]: "incident" for x in (_incidents(oid).read() or {}).get("items", [])})
    return respond.source_checker(S.orgs.read_files(oid), known)


def org_terms(oid: str | None, keep=()) -> list:
    """What is internal to an organization (``pseudonymize.org_terms``): from its analysis (components and their
    addresses), files, response controls and profile. What its directory entry already publishes, and ``keep``,
    stay as they are."""
    from risk_triage import extract_org

    from . import profile as prof
    from . import pseudonymize as ps
    from .chain import TOKEN_BY_ADDR

    if not oid or not S.orgs.exists(oid):
        return []
    files = S.orgs.read_files(oid)
    org, _ = workspace_analysis(S, oid)
    org = org or {}
    controls = visible_reply(S, S.orgs.doc(oid, "controls").read()) or {}
    p = _profile(oid).read() or {}
    entry = prof.provider_entry(oid, S.orgs.meta(oid).read()["name"], p) if p else None
    public = [x for m in (entry or {}).get("modules") or [] for x in (m.get("target"), m.get("name"))]
    own = {a.lower() for c in org.get("components") or [] for a in c.get("addresses") or []
           if a.lower() not in S.labels.by_address and a.lower() not in TOKEN_BY_ADDR}  # its own, as the watch rules
    R = S.resolver()
    return ps.org_terms(components=org.get("components") or [], facts=extract_org.extract(files), paths=list(files),
                        controls=controls.get("controls") or [],
                        confidential=(p.get("sharing") or {}).get("confidential_terms") or [], own_addresses=own,
                        known_host=lambda h: R.host(h) is not None, keep=[*public, *keep])


def held_under(oid: str, x: dict, now: float | None = None) -> dict | None:
    """The embargo a coordinated disclosure's draft is published under, when it is: its trigger names an embargo with
    this organization a sending side (a link's from-party), the draft is AMBER+STRICT (the only level an embargo holds)
    and the embargo is in force now. ``held``: published under it (marked with its id), its parties first and every
    member as GREEN at ``release_at``; otherwise ``why`` it is not (published at its TLP to its named recipients only,
    and never released)."""
    from .relationships import Invalid, when

    trig = x.get("trigger") or {}
    if trig.get("kind") != "disclosure":
        return None
    rid = trig.get("relationship") or ""
    r = S.registry.relationships.get(rid)
    out = {"relationship": rid, "name": (r or {}).get("name") or trig.get("name") or rid, "held": False,
           "release_at": (r or {}).get("release_at")}
    now = time.time() if now is None else now
    try:
        start, release = (when((r or {}).get(k)) for k in ("valid_from", "release_at"))
    except Invalid:
        start = release = None
    if r is None or release is None or not any(lk["from"] == oid for lk in r.get("links") or []):
        return {**out, "why": "the embargo is no longer in the community's relationships with you as its sending side"}
    if TLP.level(x["draft"].get("tlp") or "AMBER") != "AMBER+STRICT":
        return {**out, "why": "an embargo holds only TLP:AMBER+STRICT: at another TLP it is not published under it"}
    if start is not None and now < start:
        return {**out, "why": f"the embargo starts on {r['valid_from']}"}
    if now >= release:
        return {**out, "why": f"the embargo was released on {r['release_at']}: what is published now is not held "
                              "under it"}
    return {**out, "held": True, "parties": [S.org_name(lk["to"]) or lk["to"] for lk in r.get("links") or []
                                             if lk["from"] == oid]}


def share_outgoing(oid: str, x: dict) -> dict:
    """What a share draft will publish, under its TLP, with what is internal replaced (``pseudonymize.outgoing``):
    the preview the team approves, and what ``_publish_share`` publishes. An advisory held under an embargo
    (``held_under``) is prepared as every member will read it at the release (GREEN's replacements), while it reaches
    only the embargo's parties until then: the one text the team approves is the one released."""
    from . import pseudonymize as ps
    from . import share

    d = x["draft"]
    target = d.get("target") or ""
    keep = [target, S.resolver().name(target) if target else "", *(d.get("keep") or [])]
    commits = share.commitments(lambda path: S.orgs.raw(oid, path), d)
    embargo = held_under(oid, x)
    o = ps.outgoing(ps.share_view(d, commits), org_terms(oid, keep), TLP.parse(d.get("tlp"), "AMBER"),
                    engine=share_engine(oid), keep=keep, prepare_as="GREEN" if (embargo or {}).get("held") else None)
    if embargo is not None:
        o["embargo"] = embargo
    return o


def share_engine(oid: str | None):
    from .pseudonymize import engine_for

    who = (lambda: S.actor(oid)) if oid and S.orgs.exists(oid) else None
    return engine_for(S.sys, who)


def finding_outgoing(verifier: dict, f: dict, target: str = "") -> dict:
    """What a provider's result will publish (``submit_finding``), with what is internal to its organization
    replaced as its TLP requires."""
    from . import pseudonymize as ps

    keep = [target, S.resolver().name(target) if target else ""]
    return ps.outgoing(ps.finding_view(f), org_terms(verifier.get("org"), keep), TLP.parse(f.get("tlp"), "GREEN"),
                       engine=share_engine(verifier.get("org")), keep=keep)


def _published_record(key: str) -> tuple[str, dict] | None:
    """The community's record published under a share draft's publication key, if there is one, and what it is:
    ``report`` (a report or advisory) or ``finding`` (a result that answers a need)."""
    if not key:
        return None
    d = S.community.read()
    return next(((kind, x) for kind, many in (("report", "reports"), ("finding", "findings"))
                 for x in d.get(many) or [] if x.get("publication") == key), None)


def _publish_report(oid: str, d: dict, commits: list[dict] | None = None, embargo: str | None = None,
                    publication: str | None = None, *, by: dict, contribution: dict | None = None) -> dict:
    """An incident report or advisory, to the members that need it, published by ``by`` (who approved it); their
    agents look again at once (``delivery``). ``embargo``: the embargo it is published under (``held_under``), kept
    with it: the one record that embargo releases. ``publication``: the share draft's publication key, kept with the
    report; a report with that key already in the community is the one publication, and no second is made
    (``again``): its recipients are told then if they were not all told yet. ``contribution``: what it is recorded as
    for the verification fund, as its approval chose (``fund.contribution``), else sharing from its own risk analysis.
    The report as it is shown, and what its publisher sees of its delivery (``delivery``; ``reached``: how many it
    reached, never who)."""
    from . import share

    meta = S.orgs.meta(oid).read()
    if commits is None:
        commits = share.commitments(lambda path: S.orgs.raw(oid, path), d)
    rep = share.report_item(oid, meta["name"], d, commits)
    target = d.get("target") or ""
    deps = _dependents(target, exclude=oid) if target else []
    rep["audience_ids"] = [oid] + deps if (d.get("audience") == "dependents" or rep["tlp"] in ("AMBER+STRICT", "RED")) else []
    if rep["audience_ids"] and rep["tlp"] not in ("AMBER+STRICT", "RED"):
        rep["tlp"] = "AMBER+STRICT"  # named recipients only: the TLP that says so
    if embargo:
        rep["embargo"] = embargo
    if publication:
        rep["publication"] = publication
    rep["contribution"] = contribution or fund.contribution("own-analysis")
    rep["delivery"] = delivery.begun(by)

    def upd(dd):
        reports = dd.setdefault("reports", [])
        prior = next((r for r in reports if publication and r.get("publication") == publication), None)
        if prior is None:
            reports.append(rep)
        return prior

    prior = S.community.update(upd)
    if prior is not None:  # published before under this key: once; its recipients are told if they were not yet
        out = delivery.again("report", prior, by)
        return {"report": delivery.public(prior), "reached": out["reached"], "delivery": out, "again": True}
    out = delivery.run("report", rep["id"], by)
    return {"report": delivery.public(rep), "reached": out["reached"], "delivery": out}


def _publish_share(oid: str, sid: str, approved_by: dict, seen: str | None = None,
                   contribution: dict | None = None) -> dict:
    """Publish the preview approved by a member or the draft approved by the team's GREEN rule.

    The member's digest identifies the reviewed preview. The draft and history record the approval. The fund records
    the chosen contribution or the team's own-analysis rule and refuses verification credit for self-reports.
    ``submit_finding`` records answers to needs according to their publication.

    Under the drafts lock, a ready draft becomes publishing with its persistent key. Concurrent or repeated approval
    returns 409. The community uses that key for one record. A failure before publication leaves the draft ready with
    its reason; a confirmed record leaves it published with delivery status. ``delivery.share_now`` retries delivery,
    and ``_resume_shares`` settles interrupted publication using the same key."""
    from . import history
    from .access import recorded

    approved_by = recorded(approved_by)
    if not approved_by.get("rule") and not (isinstance(seen, str) and seen):
        raise HTTPException(400, "review the preview first: an approval publishes exactly what it showed (its digest)")

    if visible_share(oid, sid) is None:
        raise HTTPException(400, "nothing ready to share")

    def claim(d):
        x = next((i for i in d.get("items") or [] if i["id"] == sid), None)
        if not x or not x.get("draft"):
            raise HTTPException(400, "nothing ready to share")
        if x["status"] == "publishing":
            raise HTTPException(409, "another approval is publishing this draft now: it is published once")
        if x["status"] == "published":
            raise HTTPException(409, "this draft was published already: it is published once")
        if x["status"] != "ready":
            raise HTTPException(400, "nothing ready to share")
        if (x.get("trigger") or {}).get("drill"):
            raise HTTPException(400, "a drill is rehearsed, not published")
        TLP.require(x["draft"].get("tlp"), "AMBER")
        x["publication"] = x.get("publication") or secrets.token_hex(12)
        x.update(status="publishing", publishing={"by": approved_by, "at": now_iso()}, interrupted=None)
        return dict(x)

    x = _shares(oid).update(claim)
    S.emit({"type": "share", "org": oid, "item": x})
    key = x["publication"]
    try:
        out, o = _publish_claimed(oid, x, approved_by, seen, key, contribution)
    except BaseException as e:
        found = _published_record(key)
        if found is None:  # nothing reached others: ready again, saying why when it was not a refusal
            why = None if isinstance(e, HTTPException) and e.status_code < 500 else \
                f"the publication failed, nothing reached others: {type(e).__name__}: {e}"[:400]
            _share_update(oid, sid, status="ready", publishing=None, publish_error=why)
            raise
        # it reached others: published, with what its delivery says; what failed is logged and kept in the history
        from .analysis import failure_text, log_failure

        log_failure(f"after publishing share {sid} of {oid}", e)
        kind, rec = found
        delivery.not_run(kind, rec["id"], e)
        rec = delivery.record(kind, rec["id"]) or rec
        _share_update(oid, sid, status="published", publishing=None,
                      published={kind: rec["id"], "record": rec["id"], "at": now_iso(), "approved_by": approved_by,
                                 **delivery.shown(rec)})
        history.append(oid, "share", sid, "published", approved_by, record=rec["id"], failed=failure_text(e))
        raise
    # what was replaced stays here, with the organization: the published record carries only the placeholders
    _share_update(oid, sid, status="published", publishing=None, publish_error=None,
                  published={**out, "at": now_iso(), "approved_by": approved_by, "replaced": o["replacements"],
                             "digest": o["digest"]})
    history.append(oid, "share", sid, "published", approved_by, tlp=o["tlp"], digest=o["digest"],
                   record=out.get("finding") or out.get("report"), replaced=len(o["replacements"]),
                   **({"embargo": out["embargo"]["relationship"]} if out.get("embargo") else {}),
                   **({"undelivered": out["undelivered"]} if out.get("undelivered") else {}))
    return out


def _published_update(oid: str, sid: str, **kw) -> dict | None:
    """Change what a published draft says of its publication (``published``)."""
    def upd(d):
        x = next((x for x in d.setdefault("items", []) if x["id"] == sid), None)
        if x is not None:
            x["published"] = {**(x.get("published") or {}), **kw}
        return x

    x = _shares(oid).update(upd)
    if x is not None:
        S.emit({"type": "share", "org": oid, "item": x})
    return x


def _publish_claimed(oid: str, x: dict, approved_by: dict, seen: str | None, key: str,
                     contribution: dict | None = None) -> tuple[dict, dict]:
    """The publication of a draft this approval claimed (``_publish_share``), under its publication ``key``: what
    was published, and the preview it was (``share_outgoing``)."""
    o = share_outgoing(oid, x)
    if seen is not None and seen != o["digest"]:
        raise HTTPException(409, "what would be shared has changed since you reviewed it: review it again")
    v = o["view"]  # what is published: the draft's public parts with what is internal replaced
    d = {**x["draft"], **{k: v[k] for k in ("title", "summary", "scope", "impact", "what_stopped_it", "remedy",
                                            "indicators", "share")}, "tlp": o["tlp"]}
    if x["trigger"].get("kind") == "need":
        from . import share

        # the files it rests on are published as commitments (SHA-256) only, never as path:line references
        payload = {"verifier_id": f"org-{oid}", "need_id": x["trigger"]["need"], "result": d.get("result") or "partial",
                   "title": d.get("title"), "summary": d.get("summary"), "scope": d.get("scope"), "impact": d.get("impact"),
                   "remedy": d.get("remedy"), "evidence": share.public_evidence(d.get("evidence")), "tlp": d["tlp"],
                   "addresses": share.chain_addresses(d.get("indicators")),
                   # every indicator, typed (a domain, an IP, a hash, an account), not only chain addresses
                   "indicators": share.typed_indicators(d.get("indicators")),
                   "disclosure": {"share": d.get("share") or [], "keep_private": d.get("keep_private") or [],
                                  "commitments": v["commitments"]}}
        if not share_visible(oid, x):
            raise HTTPException(404, "unknown draft")
        res = asyncio.run_coroutine_threadsafe(submit_finding(payload, outgoing=o, by=approved_by, publication=key),
                                               S.loop).result(timeout=3600)
        return {"finding": res.get("finding", {}).get("id"), **res["delivery"],
                "verification": res.get("verification")}, o
    if (contribution or {}).get("type") == "verification" and d.get("target"):
        from . import profile as prof

        if prof.first_party(_profile(oid).read(), d["target"]):  # its own declaration, not another's risk verified
            raise HTTPException(400, "contribution: a report or advisory about what your organization operates or "
                                     "maintains is its own declaration (first party), not verifying another "
                                     "organization's risk: record it as sharing from your own risk analysis, or as "
                                     "sharing an obligation or agreement requires")
    held = o.get("embargo") or {}
    r = _publish_report(oid, d, v["commitments"], embargo=held.get("relationship") if held.get("held") else None,
                        publication=key, by=approved_by, contribution=contribution)
    out = {"report": r["report"]["id"], **r["delivery"]}
    if held.get("held"):
        out["embargo"] = {k: held[k] for k in ("relationship", "name", "release_at")}
    return out, o


async def submit_finding(payload: dict, outgoing: dict | None = None, *, by: dict, publication: str | None = None):
    """A provider's result for a need it covers (open, or answered while it may still verify it), published by ``by``
    (the signed-in person, or the approval of a share draft that answers the need; kept in the provider's organization's
    history). Whether it counts as verification is the trusted verifier list's, at the moment it is published
    (``trusted.verdict``); whether it is its provider's own declaration about what it operates or maintains is its
    profile's then (``first_party``): both are kept with the result. A result that counts answers the need: a partial
    one only the part it covers, the need staying open for the rest (``partly``); a complete one closes it. A need
    already answered takes one more counted result from each other provider on the list (``verifies_answered``), and
    stays answered by the first. A counted result for a need another organization asked is recorded as a contribution of
    verifying another organization's risk, once per provider and need (``fund.not_verifying`` says why another is not);
    the answer says which, with the fund's rule (provisional). One that does not count is published all the same, as not
    on the list: it is no contribution, the need stays open for a provider on the list, and its provider publishes no
    second one while it is not listed. What is internal to the provider's organization is replaced before it is stored
    (``finding_outgoing``); ``outgoing``: the preview a team already approved for it (a share draft), published as it
    is; ``publication``: that draft's publication key (``_publish_share``), kept with the result: a result with that key
    already in the community is the one publication, and no second is made (``again``): those it concerns are told then
    if they were not all told yet. Those it concerns are told once it is in the community (``delivery``); when that
    fails, the result is published all the same and says so (``delivery``: why, and when it is tried again by itself)."""
    from . import history, share, trusted
    from .access import recorded
    from .commons import need_tlp

    by = recorded(by)

    tlp = TLP.require(payload.get("tlp"), "GREEN")  # checked before anything is stored
    result = str(payload.get("result") or "partial")
    if result not in ("partial", "issue-found", "no-issue-found"):
        raise HTTPException(400, "result must be partial, issue-found or no-issue-found")
    d = S.community.read()
    nid, vid = str(payload.get("need_id") or payload.get("request_id") or ""), str(payload.get("verifier_id") or "")
    if provider_sees(d, nid, vid) is None:
        raise HTTPException(404, "unknown need")
    supersedes = str(payload.get("supersedes") or "")
    if supersedes:
        from . import result_changes

        result_changes.reason(payload.get("reason"))
        d = result_changes.replacement_view(d, supersedes, vid, nid)
    at = now_iso()
    req, ver = _open_need_for(d, nid, vid, at)
    # whether it counts is the list's; whether it is its provider's own declaration, its profile's now
    verdict = {**trusted.verdict(S.registry.verifiers.all(), ver["id"], req["target"], at, ver["name"],
                                 S.resolver().name(req["target"])),
               "first_party": is_first_party(ver, req["target"])}
    _unverified_again(req, ver["id"], verdict)
    refs = payload.get("evidence") or []
    f = {
        # one need may have several results (ones not on the list, partial ones, then a complete one that counts):
        # each has an id of its own
        "id": f"FND:{req['id']}:{int(time.time())}-{secrets.token_hex(3)}", "request_id": req["id"], "target": req["target"],
        "verifier_id": ver["id"], "verifier_name": ver["name"], "result": result,
        "title": payload.get("title") or f"{req['title']} — verification result",
        "summary": payload.get("summary") or "", "scope": payload.get("scope") or "", "impact": payload.get("impact") or "",
        "remedy": payload.get("remedy") or "", "methods": payload.get("methods") or [],
        # public links only: a reference to the provider's own files is published as a commitment (below)
        "evidence": share.public_evidence(refs),
        # a result is at least as restricted as the need it answers (its title and question travel with it)
        "addresses": payload.get("addresses") or [], "tlp": TLP.strictest([tlp, need_tlp(req)]), "at": at,
        "verification": verdict,
        **({"publication": publication} if publication else {}),
    }
    if outgoing is not None and payload.get("indicators"):
        # typed indicators come with a preview the team approved (a share draft), where what is internal was
        # replaced; a result submitted without one carries addresses only
        f["indicators"] = share.typed_indicators(payload["indicators"])
    disc = payload.get("disclosure") or {}
    private = share.private_refs(refs)
    if disc or private:
        # what the result discloses, and commitments (hashes) to the private files it rests on; what the
        # verifier kept private stays in its workspace (only the count is published), and so do the files and
        # lines it cites
        raw = (lambda path: S.orgs.raw(ver["org"], path)) if ver.get("org") and S.orgs.exists(ver["org"]) else (lambda _p: None)
        commits = {str(c.get("path"))[:200]: str(c.get("sha256"))[:64] for c in disc.get("commitments") or [] if isinstance(c, dict)}
        for c in share.commitments(raw, {"evidence": private}):
            commits.setdefault(c["path"], c["sha256"])
        f["disclosure"] = {"share": [{k: str(x.get(k) or "")[:400] for k in ("what", "answers")}
                                     for x in disc.get("share") or [] if isinstance(x, dict)][:20],
                           "commitments": [{"path": p, "sha256": h} for p, h in commits.items()][:20],
                           "kept_private": len(disc.get("keep_private") or []), "private_references": len(private)}
    b = payload.get("bound") or {}
    if b.get("value"):
        # a loss bound shared by the verifier, with how it was computed
        f["bound"] = {"value": str(b["value"])[:120], "method": str(b.get("method") or "")[:600],
                      "inputs": str(b.get("inputs") or "")[:600], "valid_until": b.get("valid_until")}
    if outgoing is None:  # what is internal to the provider's organization is replaced, as the result's TLP requires
        from . import pseudonymize as ps

        outgoing = finding_outgoing(ver, f, req["target"])
        f = ps.apply_to_finding(f, outgoing)
    f["pseudonymized"] = len(outgoing["replacements"])  # how many values were replaced; what they were stays private
    counts = trusted.verified(f)
    f["delivery"] = delivery.begun(by)  # its first attempt runs once it is in the community
    if supersedes:
        f["supersedes"] = supersedes
    why_not = {}

    def upd(dd):
        prior = next((x for x in dd["findings"] if publication and x.get("publication") == publication), None)
        if prior is not None:
            return prior, None
        checked = result_changes.replacement_view(dd, supersedes, vid, nid) if supersedes else dd
        r, _ = _open_need_for(checked, nid, vid, at)  # again under the lock: of two results at once, one answers it
        _unverified_again(r, vid, verdict)
        if supersedes:
            result_changes.mark(dd, supersedes, vid, payload["reason"], by, f["id"])
            r = next(n for n in dd["needs"] if n["id"] == nid)
        why_not["why"] = fund.not_verifying(dd, r, ver, counts)
        if why_not["why"] is None:  # verifying another organization's risk, once per provider and need
            f["contribution"] = fund.contribution("verification")
        dd["findings"].append(f)
        if not counts:  # published as not on the list: the need stays open for a provider on it
            r["unverified"] = [*(r.get("unverified") or []), f["id"]]
            r["unverified_by"] = sorted({*(r.get("unverified_by") or []), vid})
        elif r.get("status") != "answered":  # answered already: it stays answered by the first counted result
            if f["result"] == "partial":  # it answers the part it covers: the need stays open for the rest
                r["partly"] = [*(r.get("partly") or []), f["id"]]
            else:
                r["status"] = "answered"
                r["finding"] = f["id"]
        if supersedes:
            result_changes.recompute(dd, nid)
        return None, len(r.get("requesters") or [])

    prior, answered = S.community.update(upd)
    if answered is None:  # published before under this publication key: once; told if they were not all told yet
        out = await asyncio.to_thread(delivery.again, "finding", prior, by)
        return {"finding": delivery.public(prior), "reassessed": out["reached"] or 0, "delivery": out,
                "verification": prior.get("verification"), "again": True, "replaced": outgoing["replacements"],
                **_recorded_as(prior, "published before under this approval, and not recorded as one then")}
    try:
        if ver.get("org") and S.orgs.exists(ver["org"]):
            history.append(ver["org"], "need", req["id"], "result published", by, finding=f["id"], result=f["result"],
                           tlp=f["tlp"], verification=verdict["status"], **({"why": verdict["why"]} if not counts else {}))
    except BaseException as e:  # published: its delivery is tried again by itself, and says why
        delivery.not_run("finding", f["id"], e)
        raise
    out = await asyncio.to_thread(delivery.run, "finding", f["id"], by)
    if supersedes:
        history.append(ver["org"], "need", nid, "result superseded", by, finding=supersedes, replacement=f["id"],
                       reason=payload["reason"])
        await asyncio.to_thread(result_changes.notify, supersedes)
    # who was re-assessed, and who asked, are counts: the provider does not learn who depends on it; what was
    # replaced goes back to the provider only
    return {"finding": delivery.public(f), "reassessed": out["reached"] or 0, "delivery": out, "answers": answered,
            "verification": verdict, "replaced": outgoing["replacements"], **_recorded_as(f, why_not["why"])}


def _recorded_as(f: dict, why_not: str | None) -> dict:
    """What a published result is recorded as for the verification fund (its provider's own to see), or why it is no
    contribution, with the fund's rule (provisional)."""
    c = f.get("contribution")
    return {"contribution": fund.own(c) if c else None, **({} if c else {"why_not_a_contribution": why_not}),
            "fund_rule": fund_rule.described()}
