"""Operator routes for organizations, registries, head-to-head runs and deployment history.

The routes check the operator's current sign-in (``access.py``). A valid change records the person and the previous
value in history (``registry.py``). Granting or withdrawing a relationship updates its shares. Changing a source
rechecks it, and changing a trusted verifier republishes the directory.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

from risk_triage.sources import now_iso

from .. import access, feeds, history, relationships, trusted
from .. import tlp as TLP
from ..registry import Conflict
from ..samples import role_of
from ..state import S

router = APIRouter()
SUBJECTS = ("relationship", "source", "trusted verifier", "race", "report", "document", "standards input", "fund")


def _done(fn):
    """Run a registry change; what it refuses is answered with why (400 for a record that is not valid, 404 for one
    that is not there, 409 for one the registry keeps as it is)."""
    try:
        return fn()
    except (relationships.Invalid, feeds.Invalid, trusted.Invalid) as e:
        raise HTTPException(400, str(e)) from None
    except LookupError as e:
        raise HTTPException(404, str(e)) from None
    except Conflict as e:
        raise HTTPException(409, str(e)) from None


def _links(payload: dict, by: dict, before: dict | None = None) -> dict:
    """The record's links, each with who granted it and when: a link kept from ``before`` keeps its own."""
    if not isinstance(payload, dict) or "links" not in payload or not isinstance(payload["links"], list):
        return payload
    kept = {(lk["from"], lk["to"]): lk for lk in (before or {}).get("links") or []}
    out = []
    for lk in payload["links"]:
        if not isinstance(lk, dict):
            out.append(lk)
            continue
        old = kept.get((str(lk.get("from") or "").strip(), str(lk.get("to") or "").strip()))
        out.append({"from": lk.get("from"), "to": lk.get("to"),
                    **({"granted_by": old.get("granted_by"), "at": old.get("at")} if old else
                       {"granted_by": by, "at": now_iso()})})
    return {**payload, "links": out}


def _members() -> list[dict]:
    return [{"id": m["id"], "name": m.get("name") or m["id"]} for m in S.orgs.list()]


# ------------------------------------------------------------------ who operates, and the organizations
@router.get("/api/admin/organizations")
def admin_organizations():
    """The organizations in the community, each with its roles (its profile's, the main one first), the role it plays
    in the demo when it is a sample, what it declares it operates, maintains or can verify, its entry on the trusted
    verifier list, how many results it published, its files and last analysis, and whether its work no person starts
    acts (the service identity, its status, the time of the last check, and any reason the check reported). The
    operator view preserves anonymous disclosures. The platform supplies organizations and their members."""
    R = S.resolver()
    d = S.community.read()
    entries = {e["id"]: e for e in S.registry.verifiers.all()}
    providers = {v["id"]: v for v in d.get("verifiers") or []}
    out = []
    for m in S.orgs.list():
        oid = m["id"]
        p = S.orgs.doc(oid, "profile").read() or {}
        tri = S.orgs.doc(oid, "triage").read() or {}
        bg = S.background_of(oid)
        vid = trusted.verifier_id(oid)
        out.append({"id": oid, "name": m.get("name") or oid, "created": m.get("created"), "kind": p.get("kind") or None,
                    "roles": list(p.get("roles") or []), "demoRole": (role_of(oid).get("role") or {}).get("label"),
                    "provides": [{"id": x["target"], "name": R.name(x["target"])}
                                 for x in (providers.get(vid) or {}).get("modules") or []],
                    "trusted": entries.get(vid), "results": sum(1 for f in d.get("findings") or [] if f.get("verifier_id") == vid),
                    "files": len(m.get("files") or []), "analysed": tri.get("at"),
                    "background": bg if S.trial else {k: bg.get(k) for k in (
                        "service", "state", "reason", "message", "since", "checked", "unanswered")}})
    return {"organizations": out, "operators": {"platformAdministrators": True, "group": S.operator_group}}


# ------------------------------------------------------------------ relationships
@router.get("/api/admin/relationships")
def admin_relationships():
    """The relationships registry, with what a record may say: the derived kinds, who may create links, what a
    relationship may grant its to-party, the directions and TLP levels, and the members a link may name."""
    return {"records": S.registry.relationships.all(), "derived": relationships.DERIVED,
            "derivedEditable": list(relationships.DERIVED_EDITABLE), "creators": list(relationships.CREATORS),
            "grants": relationships.GRANTS,
            "directions": list(relationships.DIRECTIONS), "levels": list(TLP.LEVELS), "members": _members()}


@router.post("/api/admin/relationships")
def admin_add_relationship(payload: dict, by: dict = Depends(access.signer)):
    by = access.recorded(by)
    return _done(lambda: S.registry.relationships.add(_links(payload, by), by))


@router.put("/api/admin/relationships/{rid}")
def admin_change_relationship(rid: str, payload: dict, by: dict = Depends(access.signer)):
    by = access.recorded(by)
    return _done(lambda: S.registry.relationships.update(rid, lambda before: _links(payload, by, before), by))


@router.delete("/api/admin/relationships/{rid}")
def admin_remove_relationship(rid: str, by: dict = Depends(access.signer)):
    by = access.recorded(by)
    return _done(lambda: S.registry.relationships.remove(rid, by))


@router.get("/api/admin/relationships/uses")
def admin_relationship_uses(record: str | None = None, member: str | None = None, limit: int = 200):
    """Every use of the relationships, newest first: each record reaching a member along them (and along which),
    no longer reaching it, and each receipt acknowledged."""
    return {"uses": S.uses.entries(record, member, max(1, min(limit, 2000)))}


# ------------------------------------------------------------------ sources
@router.get("/api/admin/sources")
def admin_sources():
    """The sources registry, with the formats Orrery reads (what each reads and becomes, and the options it takes)
    and the members a source may concern."""
    return {"records": S.registry.sources.all(), "members": _members(), "levels": list(TLP.LEVELS),
            "formats": {k: {"title": f.title, "reads": f.reads, "kind": f.kind, "unique": f.unique,
                            "options": list(f.options)} for k, f in feeds.FORMATS.items()}}


@router.post("/api/admin/sources")
def admin_add_source(payload: dict, by: dict = Depends(access.signer)):
    by = access.recorded(by)
    return _done(lambda: S.registry.sources.add(payload, by))


@router.put("/api/admin/sources/{sid}")
def admin_change_source(sid: str, payload: dict, by: dict = Depends(access.signer)):
    by = access.recorded(by)
    return _done(lambda: S.registry.sources.change(sid, payload, by))


@router.delete("/api/admin/sources/{sid}")
def admin_remove_source(sid: str, by: dict = Depends(access.signer)):
    by = access.recorded(by)
    return _done(lambda: S.registry.sources.remove(sid, by))


# ------------------------------------------------------------------ trusted verifiers
@router.get("/api/admin/verifiers")
def admin_verifiers():
    """The trusted verifier list, with the providers of the community directory (what each declares it operates,
    maintains or can verify, which an entry's targets are usually chosen from) and the member organizations an entry
    may name."""
    R = S.resolver()
    providers = [{"id": v["id"], "name": v["name"], "organization": v.get("org"), "sample": bool(v.get("sample")),
                  "targets": [{"id": m["target"], "name": R.name(m["target"])} for m in v.get("modules") or []]}
                 for v in S.community.read().get("verifiers") or []]
    records = S.registry.verifiers.all()
    return {"records": records, "providers": providers, "members": _members(),
            "names": {**{t: R.name(t) for e in records for t in e["targets"]},
                      **{t["id"]: t["name"] for p in providers for t in p["targets"]}}}


@router.post("/api/admin/verifiers")
def admin_add_verifier(payload: dict, by: dict = Depends(access.signer)):
    """Put a provider on the trusted verifier list, approved by the signed-in operator (who approved it, and when, are
    the server's to set)."""
    by = access.recorded(by)
    return _done(lambda: S.registry.verifiers.add(trusted.approved(payload, by), by))


@router.put("/api/admin/verifiers/{vid}")
def admin_change_verifier(vid: str, payload: dict, by: dict = Depends(access.signer)):
    """Change an entry (its targets, since, until, what the approval rests on): the signed-in operator approves it as it
    stands now; what it was stays in the platform's history, and results published before keep their verdict."""
    by = access.recorded(by)
    return _done(lambda: S.registry.verifiers.change(vid, trusted.approved(payload, by), by))


@router.delete("/api/admin/verifiers/{vid}")
def admin_remove_verifier(vid: str, by: dict = Depends(access.signer)):
    """Take a provider off the list: its results from now on are not counted; those published before keep their
    verdict."""
    by = access.recorded(by)
    return _done(lambda: S.registry.verifiers.remove(vid, by))


# ------------------------------------------------------------------ head-to-head runs
@router.get("/api/admin/race")
def admin_race():
    """Before starting a head-to-head run: the model it would use (the operator's own, else the pinned one), what each
    scenario's recorded runs took (tokens and minutes), the ceiling of a run, the daily quota and the run in progress."""
    return S.race_view()


@router.post("/api/admin/race/runs")
async def admin_start_run(payload: dict, by: dict = Depends(access.signer)):
    """Start a live run of ``scenario`` on ``model``, the model the screen showed (refused when a run would now use
    another); one at a time, within the daily quota (``access.py``); recorded in the platform's history."""
    by = access.recorded(by)
    return await S.race_start(str(payload.get("scenario") or ""), payload.get("model"), by)


# ------------------------------------------------------------------ who changed what
@router.get("/api/admin/history")
def admin_history(subject: str | None = None, id: str | None = None, limit: int = 200):
    """The platform's history, newest first: each registry change (``subject`` relationship, source or trusted
    verifier), each head-to-head run started, each shared report or document the operator published, and each review
    of a contribution to the verification fund and closing of its quarter (``fund``)."""
    if subject is not None and subject not in SUBJECTS:
        raise HTTPException(400, f"subject: one of {', '.join(SUBJECTS)}")
    return {"entries": history.platform_entries(subject, id)[: max(1, min(limit, 2000))]}
