"""A person withdraws their organization's result or disclosed need, preserving the original and the history."""
from __future__ import annotations

import asyncio

from fastapi import APIRouter, Depends, HTTPException, Request

from risk_triage.sources import now_iso

from .. import access, history, result_changes, viewer
from ..state import S

router = APIRouter()


@router.post("/api/verifiers/{vid}/findings/{fid}/withdraw")
async def withdraw_result(vid: str, fid: str, payload: dict, request: Request, by: dict = Depends(access.signer)):
    access.check_provider(S, request, vid)
    return await asyncio.to_thread(result_changes.withdraw, vid, fid, payload.get("reason"), by)


@router.post("/api/verifiers/{vid}/findings/{fid}/withdrawal-notice")
async def retry_result_notice(vid: str, fid: str, request: Request):
    access.check_provider(S, request, vid)
    f = next((f for f in S.community.read()["findings"] if f["id"] == fid and f.get("verifier_id") == vid), None)
    if not f or not f.get("withdrawal"):
        raise HTTPException(404, "no such withdrawn result")
    return await asyncio.to_thread(result_changes.notify, fid)


@router.post("/api/orgs/{oid}/needs/{nid}/withdraw")
def withdraw_need(oid: str, nid: str, payload: dict, by: dict = Depends(access.signer)):
    why = result_changes.reason(payload.get("reason"))
    if viewer.Viewer(S, {"org": oid}).need(S.community.read(), nid) is None:  # one it may not see, as one not there
        raise HTTPException(404, "unknown need")

    def change(d):
        n = next((n for n in d["needs"] if n["id"] == nid), None)
        if n is None:
            raise HTTPException(404, "unknown need")
        signal = next((s for s in n.get("requesters") or [] if s.get("from") == oid), None)
        if signal is None:
            raise HTTPException(409, "your organization has no active disclosure on this need")
        n.setdefault("withdrawn_requesters", []).append({**signal, "withdrawn_at": now_iso()})
        n["requesters"] = [s for s in n["requesters"] if s.get("from") != oid]
        if not n["requesters"]:
            n["status"] = "withdrawn"
        return n

    n = S.community.update(change)
    history.append(oid, "need", nid, "disclosure withdrawn", by, reason=why)
    S.request_sync()
    S.emit({"type": "community", "need": n})
    return {"withdrawn": True, "need": viewer.redact_need(n, oid)}
