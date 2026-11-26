"""The sharing side on the screen: an organization's share drafts, one started by hand, changed, published with a
member's approval, set aside or brought back, and a published one's recipients told again when its publication did not
tell them all, each recorded in the history under the signed-in person."""
from __future__ import annotations

import asyncio

from fastapi import APIRouter, Depends, HTTPException

from risk_triage.sources import now_iso

from .. import access, delivery, fund, fund_rule, history
from .. import tlp as TLP
from ..first_line import (_incidents, _publish_share, _shares, _start_share, share_outgoing,
                          visible_share, visible_shares)
from ..state import S
from ..trial_results import incident_view
from ..viewer import Viewer

router = APIRouter()


@router.get("/api/orgs/{oid}/shares")
def org_shares(oid: str):
    if not S.orgs.exists(oid):
        raise HTTPException(404, "unknown organization")
    return visible_shares(oid)


@router.post("/api/orgs/{oid}/shares")
def start_share(oid: str, payload: dict):
    """Start a draft by hand (the same as the automatic triggers): from an incident or a need this organization may
    see (one it may not is answered as one that does not exist)."""
    inc = next((x for x in (_incidents(oid).read() or {}).get("items", []) if x["id"] == payload.get("incident")), None)
    if inc:
        p = incident_view(S, inc).get("plan") or {}
        trig = {"kind": "incident", "incident": inc["id"], "title": p.get("headline") or inc["event"].get("title"),
                "detail": inc["event"].get("detail"), "drill": bool(inc["event"].get("drill")), "target": inc["event"].get("target"),
                "plan": {k: p.get(k) for k in ("situation", "affects", "actions", "watch")}}
    else:
        n = Viewer(S, {"org": oid}).need(S.community.read(), payload.get("need"))
        if not n:
            raise HTTPException(400, "give an incident or a need")
        trig = {"kind": "need", "need": n["id"], "target": n["target"], "question": n.get("question"),
                "evidence_needed": n.get("evidence_needed")}
    it = _start_share(oid, trig)
    if it is None:
        raise HTTPException(503, "Orrery could not start the draft: the workspace or the information need was not found.")
    return it


@router.put("/api/orgs/{oid}/shares/{sid}")
def change_share(oid: str, sid: str, payload: dict, by: dict = Depends(access.signer)):
    """The team changes a ready draft before approving it: its TLP (one of TLP 2.0's five labels), which
    decides whom it reaches and what is replaced before it leaves; and which replaced values it shares on
    purpose (``keep``: values of the preview, not secrets and not the team's confidential terms)."""
    tlp = TLP.require(payload.get("tlp")) if "tlp" in payload else None
    keep = payload.get("keep")
    if keep is not None and (not isinstance(keep, list) or not all(isinstance(k, str) for k in keep) or len(keep) > 200):
        raise HTTPException(400, "keep must be a list of values")
    if tlp is None and keep is None:
        raise HTTPException(400, "give a tlp or the values to keep")
    by = access.recorded(by)

    if visible_share(oid, sid) is None:
        raise HTTPException(404, "unknown draft")

    def upd(d):
        x = next((x for x in d.setdefault("items", []) if x["id"] == sid), None)
        if x is None:
            raise HTTPException(404, "unknown draft")
        if x.get("status") != "ready" or not x.get("draft"):
            raise HTTPException(409, f"the draft is {x.get('status')}: only a ready draft can be changed")
        if tlp is not None:
            x["draft"]["tlp"] = tlp
            x["draft"]["tlp_set"] = {"by": by, "at": now_iso()}
        if keep is not None:
            x["draft"]["keep"] = sorted({k.strip() for k in keep if k.strip()})[:200]
        return x

    x = _shares(oid).update(upd)
    if tlp is not None:
        history.append(oid, "share", sid, "tlp", by, tlp=tlp)
    if keep is not None:
        history.append(oid, "share", sid, "kept as written", by, values=len(x["draft"]["keep"]))
    S.emit({"type": "share", "org": oid, "item": x})
    return x


@router.get("/api/orgs/{oid}/shares/{sid}/outgoing")
def share_preview(oid: str, sid: str):
    """What will actually be shared once the team approves: the draft as it leaves the organization under its
    TLP, what was replaced and why, whom it reaches, and the digest the approval sends back."""
    x = visible_share(oid, sid)
    if not x or not x.get("draft"):
        raise HTTPException(404, "unknown draft")
    return share_outgoing(oid, x)


@router.post("/api/orgs/{oid}/shares/{sid}/publish")
async def publish_share(oid: str, sid: str, payload: dict | None = None, by: dict = Depends(access.signer)):
    """Publish the draft as the preview showed it, approved by the signed-in person (``by``), with the preview's
    ``digest``: nothing is published without it, or when what would be shared changed since (a profile edit, the
    TLP). A report or advisory is recorded for the verification fund as the approver chose (``contribution``: its
    ``type`` and, for one an obligation or agreement requires, which: ``basis``), sharing from the organization's own
    risk analysis unless chosen otherwise; a choice that is not valid publishes nothing. The answer says what it is
    recorded as, with the fund's rule (provisional)."""
    payload = payload if isinstance(payload, dict) else {}
    seen = payload.get("digest")
    if not isinstance(seen, str) or not seen:
        raise HTTPException(400, "review the preview first: an approval publishes exactly what it showed (its digest)")
    chosen = payload.get("contribution") or {}
    if not isinstance(chosen, dict):
        raise HTTPException(400, "contribution: its type and, for a required one, which obligation or agreement (basis)")
    try:
        kind = fund.contribution(str(chosen.get("type") or "own-analysis"), chosen.get("basis"))
    except ValueError as e:
        raise HTTPException(400, str(e)) from None
    out = await asyncio.to_thread(_publish_share, oid, sid, access.recorded(by), seen, kind)
    rid = out.get("report") or out.get("finding")
    rec = next((x for many in ("reports", "findings") for x in S.community.read().get(many) or [] if x["id"] == rid), {})
    return {**out, "contribution": fund.own(rec["contribution"]) if rec.get("contribution") else None,
            "fund_rule": fund_rule.described()}


@router.post("/api/orgs/{oid}/shares/{sid}/deliver")
async def deliver_share(oid: str, sid: str, by: dict = Depends(access.signer)):
    """Tell a published draft's recipients what its publication did not tell them all (``published.undelivered``), as
    the signed-in person: its record as it was published, nothing published again (``delivery.share_now``)."""
    return await asyncio.to_thread(delivery.share_now, oid, sid, access.recorded(by))


SET_ASIDE = ("drafting", "ready", "nothing", "error")  # what a draft may be when it is set aside


@router.post("/api/orgs/{oid}/shares/{sid}/dismiss")
def dismiss_share(oid: str, sid: str, by: dict = Depends(access.signer)):
    """Set a draft aside: one still being drafted (its drafting ends set aside), ready, with nothing worth sharing or
    failed; never one that was published (what reached others is not taken back by setting it aside)."""
    by = access.recorded(by)

    if visible_share(oid, sid) is None:
        raise HTTPException(404, "unknown draft")

    def upd(d):
        x = next((x for x in d.setdefault("items", []) if x["id"] == sid), None)
        if x is None:
            raise HTTPException(404, "unknown draft")
        if x.get("status") not in SET_ASIDE:
            raise HTTPException(409, f"the draft is {x.get('status')}: " + {
                "published": "what was published reached its recipients and is not set aside",
                "publishing": "it is being published now: once published, it has reached its recipients and is not "
                              "set aside",
            }.get(x.get("status"), "it was set aside already"))
        # what it was is kept, so that it can be brought back as it was
        x.update(status="dismissed", dismissed={"by": by, "at": now_iso(), "was": x.get("status")})
        return x

    x = _shares(oid).update(upd)
    history.append(oid, "share", sid, "set aside", by)
    S.emit({"type": "share", "org": oid, "item": x})
    return x


BROUGHT_BACK = ("ready", "nothing", "error")  # what a draft set aside was, for it to be brought back as it was
IN_SHARE = ("waiting", "drafting", "ready", "publishing")  # a draft about the same thing that is in Share now


@router.post("/api/orgs/{oid}/shares/{sid}/restore")
def restore_share(oid: str, sid: str, by: dict = Depends(access.signer)):
    """Bring back a draft set aside, as the signed-in person: as it was when it was set aside (ready, with nothing worth
    sharing, or failed), with what it held; a ready one is reviewed and approved again like any other. One set aside
    while it was being drafted kept no draft, and a draft about the same thing that is in Share now is the one to
    review: either is said, and nothing changes. The history keeps who set it aside and who brought it back."""
    by = access.recorded(by)

    if visible_share(oid, sid) is None:
        raise HTTPException(404, "unknown draft")

    def upd(d):
        items = d.setdefault("items", [])
        x = next((x for x in items if x["id"] == sid), None)
        if x is None:
            raise HTTPException(404, "unknown draft")
        if x.get("status") != "dismissed":
            raise HTTPException(409, f"the draft is {x.get('status')}: only a draft set aside is brought back")
        was = x["dismissed"]["was"]
        if was not in BROUGHT_BACK:
            raise HTTPException(409, "it was set aside while your agent was drafting it, so no draft was kept: there is "
                                     "nothing to bring back")
        newer = next((o for o in items if o is not x and x.get("key") and o.get("key") == x["key"]
                      and o.get("status") in IN_SHARE), None)
        if newer:
            raise HTTPException(409, f"a draft about the same thing is in Share now ({newer['id']}): review that one")
        x["status"] = was
        x.pop("dismissed")
        return x

    x = _shares(oid).update(upd)
    history.append(oid, "share", sid, "brought back", by, status=x["status"])
    S.emit({"type": "share", "org": oid, "item": x})
    return x
