"""The community: what each account may see of it (with who can answer what, the trusted verifier list), a provider
claiming an open need it covers or no longer working on one it claimed, and a provider's result for one
(``first_line.submit_finding``: verified or not, as the list says when it is published); each claim, unclaim and result
is recorded in the provider's organization's history under the signed-in person."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request

from .. import access, fund, fund_rule, history, trusted
from ..first_line import submit_finding
from ..need_policy import _open_need_for, provider_sees
from ..state import S
from ..viewer import Viewer, community_view, redact_need

router = APIRouter()


@router.get("/api/community")
def community_route(request: Request):
    """The community as this account may see it (``viewer.community_view``): restricted results and
    reports only for their audience, reach as counts, who asked only for the asker, what a record is recorded as for
    the verification fund only for the organization that made it, with the fund's rule (provisional); and who can
    answer what, as the trusted verifier list says (``trusted.listing``: who approved each entry stays with the
    operator)."""
    R = S.resolver()
    d, oid = S.community.read(), access.who(request).get("org")
    withdrawn = [{"id": n["id"], "title": n.get("title") or n["id"], "at": signals[-1]["withdrawn_at"]}
                 for n in d.get("needs") or []
                 if oid and not any(s.get("from") == oid for s in n.get("requesters") or [])
                 and (signals := [s for s in n.get("withdrawn_requesters") or [] if s.get("from") == oid])]
    return {**community_view(d, Viewer(S, access.who(request))), "fund_rule": fund_rule.described(),
            "withdrawn_needs": withdrawn,
            "trusted": trusted.listing(S.registry.verifiers.all(), lambda alias: S.org_name(alias) or alias, R.name)}


@router.post("/api/community/needs/{nid}/claim")
def claim(nid: str, payload: dict, request: Request):
    access.check_provider(S, request, payload.get("verifier"))
    return claim_need(nid, payload.get("verifier"), access.signer(request))


def claim_need(nid: str, vid: str, by: dict) -> dict:
    """A provider tells the community it works on an open need it covers, as the signed-in person ``by`` (kept in its
    organization's history; the community sees the provider). An answered need stays answered. The answer is the
    need as the provider's organization sees it: who asked, only when it did (``viewer.redact_need``). A need its
    organization may not see is answered as one that does not exist."""
    by = access.recorded(by)
    if provider_sees(S.community.read(), nid, vid) is None:
        raise HTTPException(404, "unknown need")

    def upd(d):
        n, _ = _open_need_for(d, nid, vid)  # checked under the community's lock: a concurrent answer wins
        n["status"] = "in-progress"
        if not n.get("claimed_by"):
            n["claimed_by"] = vid
        if vid not in (n.get("claims") or []):
            n["claims"] = [*(n.get("claims") or []), vid]
        return n

    n = S.community.update(upd)
    if vid.startswith("org-") and S.orgs.exists(vid[4:]):
        history.append(vid[4:], "need", nid, "claimed", by)
    S.request_sync()
    S.emit({"type": "community", "need": n})
    return redact_need(n, vid.removeprefix("org-"))


@router.post("/api/community/needs/{nid}/unclaim")
def unclaim(nid: str, payload: dict, request: Request):
    access.check_provider(S, request, payload.get("verifier"))
    return unclaim_need(nid, payload.get("verifier"), access.signer(request))


def unclaim_need(nid: str, vid: str, by: dict) -> dict:
    """A provider tells the community it no longer works on a need it claimed, as the signed-in person ``by`` (kept in
    its organization's history after the claim, which stays there). A need no other provider works on is open again;
    an answered one stays answered, with who worked on it as it was. Its own claim it can always take back, also from a
    need that no longer reaches it; any other need its organization may not see is answered as one that does not exist."""
    by = access.recorded(by)
    known = S.community.read()
    if vid not in next((n.get("claims") or [] for n in known.get("needs") or [] if n.get("id") == nid), []) \
            and provider_sees(known, nid, vid) is None:
        raise HTTPException(404, "unknown need")

    def upd(d):
        n = next((x for x in d.get("needs") or [] if x["id"] == nid), None)
        if n is None:
            raise HTTPException(404, "unknown need")
        if vid not in (n.get("claims") or []):
            raise HTTPException(409, f"you have not claimed need {nid}")
        if n.get("status") == "answered":
            raise HTTPException(409, f"need {nid} is answered: who worked on it stays as it was")
        n["claims"] = [x for x in n["claims"] if x != vid]
        if n.get("claimed_by") == vid:
            n["claimed_by"] = n["claims"][0] if n["claims"] else None
        if not n["claims"]:  # no provider works on it any more
            n.pop("claims")
            n.pop("claimed_by", None)
            n["status"] = "open"
        return n

    n = S.community.update(upd)
    if vid.startswith("org-") and S.orgs.exists(vid[4:]):
        history.append(vid[4:], "need", nid, "unclaimed", by)
    S.request_sync()
    S.emit({"type": "community", "need": n})
    return redact_need(n, vid.removeprefix("org-"))


@router.post("/api/community/findings")
async def submit_finding_route(payload: dict, request: Request, by: dict = Depends(access.signer)):
    access.check_provider(S, request, payload.get("verifier_id"))
    return await submit_finding(payload, by=by)
