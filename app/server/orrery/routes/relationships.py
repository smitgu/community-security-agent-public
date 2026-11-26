"""An organization's relationships as its members see them (``relationships.py``): whom each TLP reaches for what it
publishes (a report or an advisory, an answer, a need), the relationships it is a party to (with the other party, never
anyone else's links), what reached it along a relationship that asks for a receipt and waits for its acknowledgement,
and how many acknowledged what it published along one (counts: the publisher does not learn who received it).

A relationship whose links the parties create (``created_by: parties``, always forward) takes a link from an
administrator of the organization on its sending side; either party's administrator may withdraw it. The connected
backend checks the signed-in person's current role on each request and records each change under that person's
name.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request

from risk_triage.sources import now_iso

from .. import access, history, relationships
from ..analysis import log_failure
from ..state import S
from ..backend import org_principal
from .admin import _done

router = APIRouter()


def _name(alias: str) -> str:
    return S.org_name(alias) or alias


def _view(r: dict, oid: str) -> dict | None:
    """A relationship as organization ``oid`` sees it: a derived one whole, one with links only when it is a party,
    with only its own links (the other party named)."""
    base = {k: v for k, v in r.items() if k != "links"}
    if r.get("derived"):
        return {**base, "connects": relationships.DERIVED[r["derived"]]}
    mine = [lk for lk in r.get("links") or [] if oid in (lk["from"], lk["to"])]
    if not mine:
        return None
    out = {**base, "links": [{"from": lk["from"], "fromName": _name(lk["from"]), "to": lk["to"], "toName": _name(lk["to"]),
                              "at": lk.get("at")} for lk in mine]}
    if "evidence" in (r.get("grants") or []) and any(lk["from"] == oid for lk in mine):
        from ..audit import reads_of  # the organization whose evidence it grants sees how often it was read

        out["reads"] = reads_of(S, oid).get(r["id"], {"reads": 0, "last": None})
    return out


@router.get("/api/orgs/{oid}/relationships")
def org_relationships(oid: str):
    if not S.orgs.exists(oid):
        raise HTTPException(404, "unknown organization")
    recs = S.registry.relationships.all()
    me = org_principal(oid)
    return {"reach": relationships.reach(recs, oid, _name), "relationships": [v for r in recs if (v := _view(r, oid))],
            "receipts": S.uses.receipts(me), "sent": list(S.uses.sent(me).values())}


@router.post("/api/orgs/{oid}/receipts/acknowledge")
def acknowledge_receipt(oid: str, payload: dict, by: dict = Depends(access.signer)):
    """Acknowledge receipt of a record that reached this organization along a relationship that asks for it, by the
    signed-in person; recorded with the use of the relationship and in the organization's history."""
    by = access.recorded(by)
    record = payload.get("record") if isinstance(payload, dict) else None
    if not isinstance(record, str) or not record:
        raise HTTPException(400, "record: the shared record whose receipt is acknowledged")
    try:
        e = S.uses.acknowledge(org_principal(oid), record, by)
    except LookupError as err:
        raise HTTPException(409, str(err)) from None
    history.append(oid, "receipt", record, "acknowledged", by)
    S.emit({"type": "receipts", "org": oid})
    return e


def _party_admin(request: Request, oid: str) -> None:
    """Check the signed-in person's current role through ``GET /v1/organization`` on each request."""
    try:
        info = S.sys.organization(S.person_of(access.who(request))) or {}
    except Exception as e:  # noqa: BLE001 - changing a link requires a confirmed role
        log_failure("confirming who administers a relationship party", e)
        raise HTTPException(503, f"Orrery could not confirm whether you administer {_name(oid)}.") from None
    if not info.get("administrator") or info.get("organization") != oid:
        raise HTTPException(403, f"Only an administrator of {_name(oid)} can create or withdraw its links. "
                                 "Your current role does not include that permission.")


@router.post("/api/orgs/{oid}/relationships/{rid}/links")
def add_party_link(oid: str, rid: str, payload: dict, request: Request, by: dict = Depends(access.signer)):
    """A link of a relationship whose links the parties create, from this organization (its sending side) to another
    member, by an administrator of this organization."""
    _party_admin(request, oid)
    by = access.recorded(by)
    to = payload.get("to") if isinstance(payload, dict) else None

    def add(r):
        if r.get("derived") or r.get("created_by") != "parties":
            creator = "Orrery" if r.get("derived") else "an administrator"
            raise HTTPException(403, f"the links of {r['name']} are created by {creator}")
        links = [*(r.get("links") or []), {"from": oid, "to": to, "granted_by": by, "at": now_iso()}]
        return {**r, "links": links}

    return _view(_done(lambda: S.registry.relationships.update(rid, add, by)), oid)


@router.delete("/api/orgs/{oid}/relationships/{rid}/links")
def withdraw_party_link(oid: str, rid: str, other: str, request: Request, by: dict = Depends(access.signer)):
    """Withdraw this organization's link with ``other`` (either way round) from a relationship whose links the parties
    create, by an administrator of this organization."""
    _party_admin(request, oid)
    by = access.recorded(by)

    def withdraw(r):
        if r.get("derived") or r.get("created_by") != "parties":
            raise HTTPException(404, f"no relationship {rid} whose links the parties create")
        links = r.get("links") or []
        keep = [lk for lk in links if {lk["from"], lk["to"]} != {oid, other}]
        if len(keep) == len(links):
            raise HTTPException(404, f"no link between {_name(oid)} and {_name(other)}")
        return {**r, "links": keep}

    _done(lambda: S.registry.relationships.update(rid, withdraw, by))
    return {"withdrawn": {"relationship": rid, "between": [oid, other]}}
