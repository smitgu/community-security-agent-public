"""A provider's side: what it is asked and what it covers, whether its answers count as verified (the trusted verifier
list) and what they would be recorded as for the verification fund (its rule provisional), its agent's ranking, plan
and draft result, and its published results with what their delivery says (their recipients told again by a member
when it did not tell them all)."""
from __future__ import annotations

import asyncio

from fastapi import APIRouter, Depends, HTTPException, Request

from .. import access, delivery, fund_rule, trusted, verifier
from .. import tlp as TLP
from ..member_agent import _verifier_tasks
from ..state import S
from ..viewer import Viewer, item_view, public_members, visible_needs

router = APIRouter()


@router.get("/api/verifiers/{vid}")
def verifier_view(vid: str, request: Request):
    d = S.community.read()
    v = next((x for x in d["verifiers"] if x["id"] == vid), None)
    if not v:
        raise HTTPException(404, "unknown verifier")
    R = S.resolver()
    see = Viewer(S, access.who(request))
    d = visible_needs(d, see, check_share=False)  # who is named as depending on what: only in needs it may see
    activity = S.monitor.cluster_activity()
    tasks = _verifier_tasks(v)
    members = public_members(d, v.get("org"))  # an anonymous asker is not one of them
    usage = []
    for mod in v.get("modules", []):
        t = mod["target"]
        # only what members disclosed under their name: an organization's own analysis stays in its workspace
        dependents = [{"id": m["id"], "name": m["name"], "sample": m.get("sample"), "tlp": m.get("tlp")} for m in members
                      if t in (m.get("depends_on") or [])]
        incidents = [item_view(S.intel.brief(i)) for i in S.intel.all() if i.kind in ("incident", "finding", "report")
                     and t in i.targets and see.may_see(i.id, i.provenance.tlp)][:8]
        usage.append({"module": mod, "targetName": R.name(t), "category": R.category(t), "dependents": dependents,
                      "flowUsd": activity.get(t, 0), "incidents": incidents})
    rec = (d.get("recommendations") or {}).get(vid)
    # its own results, each with what its delivery says (never whom it told); what each task's answer would be recorded
    # as for the verification fund, under its rule (provisional)
    return {"verifier": v, "tasks": tasks, "usage": usage, "findings": delivery.own_results(vid),
            "fund_rule": fund_rule.described(),
            # what the community's trusted verifier list says of this provider: the targets its results count for, since
            # when (an entry that ended is not among them)
            "trusted": trusted.listing([e for e in S.registry.verifiers.all() if e["id"] == vid],
                                       lambda alias: S.org_name(alias) or alias, R.name),
            "recommendation": {k: rec.get(k) for k in ("at", "summary", "llm", "steps")} if rec else None}


def _verifier(vid: str) -> dict:
    v = next((x for x in S.community.read()["verifiers"] if x["id"] == vid), None)
    if not v:
        raise HTTPException(404, "unknown verifier")
    return v


@router.post("/api/verifiers/{vid}/draft")
async def verifier_draft(vid: str, payload: dict):
    """The provider's draft result, and what it would publish (``outgoing``): its text with what is internal to the
    organization replaced as its TLP requires, and what was replaced. Submitting replaces the same again."""
    from ..first_line import finding_outgoing

    v = _verifier(vid)
    nid = str(payload.get("need_id") or "")
    r = await asyncio.to_thread(verifier.draft_finding, S, v, _verifier_tasks(v), nid)
    d = r.get("draft") or {}
    # one its organization may not see, as one not there: its target decides nothing of what stays as written
    need = Viewer(S, {"org": v.get("org")}).need(S.community.read(), nid, check_share=False) or {}
    f = {**d, "evidence": [], "disclosure": {"share": d.get("share") or [], "commitments": r.get("commitments") or []}}
    try:
        f["tlp"] = TLP.parse(d.get("tlp"), "GREEN")
    except ValueError:
        f["tlp"] = "GREEN"  # the form asks again before anything is submitted
    r["outgoing"] = await asyncio.to_thread(finding_outgoing, v, f, need.get("target") or "")
    return r


@router.post("/api/verifiers/{vid}/recommend")
async def verifier_recommend(vid: str):
    """The Orrery agent ranks the open needs for this verifier and recommends methods."""
    v = next((x for x in S.community.read()["verifiers"] if x["id"] == vid), None)
    if not v:
        raise HTTPException(404, "unknown verifier")
    try:
        rec = await asyncio.to_thread(verifier.recommend, S, v, _verifier_tasks(v))
    except RuntimeError as e:
        raise HTTPException(503, str(e)) from e

    def upd(d):
        d.setdefault("recommendations", {})[vid] = rec
        return rec

    S.community.update(upd)
    return rec


@router.post("/api/verifiers/{vid}/plan")
async def verification_plan(vid: str, payload: dict):
    v = next((x for x in S.community.read()["verifiers"] if x["id"] == vid), None)
    if not v:
        raise HTTPException(404, "unknown verifier")
    tasks = _verifier_tasks(v)
    need_id = payload.get("need_id") or payload.get("request_id")
    task = next((t for t in tasks if t["need"]["id"] == need_id), None)
    if not task:
        raise HTTPException(404, "unknown need")
    try:
        p = await asyncio.to_thread(verifier.plan, S, v, tasks, need_id)
    except RuntimeError as e:
        raise HTTPException(503, str(e)) from e
    return {"task": task, "plan": p, "llm": S.sys.model_name(S.actor(v["org"])) if v.get("org") else None}


@router.post("/api/verifiers/{vid}/findings/{fid:path}/deliver")
async def deliver_finding(vid: str, fid: str, by: dict = Depends(access.signer)):
    """Tell the recipients of one of this provider's results what its publication did not tell them all (its
    ``delivery.undelivered``), as the signed-in person: the result as it was published, posted directly or through a
    share draft, nothing published again (``delivery.finding_now``)."""
    return await asyncio.to_thread(delivery.finding_now, vid, fid, access.recorded(by))
