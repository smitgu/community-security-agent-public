"""The verification fund (``fund.py``, its rule provisional: ``fund_rule.py``): what an organization sees of its own
contributions and of the quarter, and the deployment's operator's review of each contribution and closing of each
quarter. ``/api/admin/…`` is the operator's only (``access.py``), never an agent's tool; each review and closing is
recorded under the signed-in operator, in the platform's history."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

from .. import access, fund
from ..registry import Conflict
from ..state import S
from ..viewer import Viewer, need_id

router = APIRouter()


def _done(fn):
    """Run a review or a closing; what it refuses is answered with why (400 not valid, 404 not there, 409 closed or not
    yet to close)."""
    try:
        return fn()
    except ValueError as e:
        raise HTTPException(400, str(e)) from None
    except LookupError as e:
        raise HTTPException(404, str(e)) from None
    except Conflict as e:
        raise HTTPException(409, str(e)) from None


@router.get("/api/orgs/{oid}/fund")
def org_fund(oid: str):
    """The organization's own contributions, the quarter's kinds and its share of it so far, its ledger rows."""
    if not S.orgs.exists(oid):
        raise HTTPException(404, "unknown organization")
    return fund.org_view(S.community.read(), oid)


@router.get("/api/admin/fund")
def admin_fund(quarter: str | None = None):
    """The contributions of one quarter (this one unless ``quarter`` says), with what the operator reviews: of a record
    the operator is not an audience of, as an account acting for no organization (``Viewer.may_see``), only its kind,
    id and TLP."""
    see = Viewer(S, None)
    readable = lambda rec: see.may_see(need_id(rec) if rec["kind"] == "need" else rec["id"],  # noqa: E731
                                       rec["tlp"], check_share=False)
    return _done(lambda: fund.admin_view(S.community.read(), quarter, readable=readable))


@router.put("/api/admin/fund/contributions/{cid}")
def admin_review(cid: str, payload: dict, by: dict = Depends(access.signer)):
    """Confirm a contribution's kind (``status`` confirmed, ``type`` the kind it counts as), change it or refuse it
    (``status`` refused), saying why for either (``why``); confirmed as required, which obligation or agreement requires
    it (``basis``), when the contribution names none."""
    by = access.recorded(by)
    return _done(lambda: fund.review(cid, str(payload.get("status") or ""), payload.get("type"), payload.get("why"), by,
                                     payload.get("basis")))


@router.post("/api/admin/fund/quarters/{quarter}/close")
def admin_close(quarter: str, by: dict = Depends(access.signer)):
    """Close a quarter that is over, once each of its contributions is reviewed: its ledger is written."""
    by = access.recorded(by)
    return _done(lambda: fund.close(quarter, by))
