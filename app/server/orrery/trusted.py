"""The trusted verifier list: which providers' results the community counts as verified, for which targets, since
when and on whose approval. The deployment's operator keeps it in the administration screen (``routes/admin.py``,
through ``registry.py``; never an agent's tool); every member sees who can answer what (``listing``).

A provider declares what it operates, maintains or can verify in its profile; that makes needs about those targets
reach it and lets it answer them. Whether its answer counts as verification is the list's: a result is **verified**
when, at the moment it is published, its provider has an entry here for the need's target in effect (``since``
reached, ``until`` not); otherwise it is **unverified** (``verdict``). Whether the result is its provider's own
declaration about what it operates or maintains is not the list's: the provider's profile says it when the result is
published (``first_line.submit_finding``, ``first_party``). The verdict is kept with the result, so a later
change of the list does not rewrite what was published under it. An unverified result is published to whom its TLP
allows and shown as not on the list everywhere; it is not a contribution to the verification fund (``fund_rule``), it
does not close the need (a provider on the list can still answer it), and its loss bound is never taken as a verified
bound (``risk_triage.agent_triage``).

An entry, one per provider (its id is the provider's, ``org-<alias>``):

* ``organization``: the member organization whose provider side it is;
* ``targets``: what it may answer for (the ids of the dependencies needs are about, such as ``across``);
* ``since`` and, when given, ``until``: when its results count;
* ``basis``: what the approval rests on: its kind (the community's own review of the member, or an external
  accreditation or certificate with its register and number) and its scope (requirement or standard, object, method,
  level);
* ``approved_by`` and ``approved_at``: the signed-in operator who approved the entry as it stands, and when (set by
  the server; every earlier version stays in the platform's history).
"""
from __future__ import annotations

import time

from risk_triage.sources import now_iso

from .relationships import iso, when

FIELDS = ("id", "organization", "targets", "since", "until", "basis", "approved_by", "approved_at")
MAX_TARGETS = 100
MAX_BASIS = 1000


class Invalid(ValueError):
    """A trusted verifier entry that is not kept, with what is wrong."""


def verifier_id(alias: str) -> str:
    """The provider id of an organization's provider side (its directory entry, and its entry here)."""
    return f"org-{alias}"


def _time(value, field: str) -> str | None:
    try:
        t = when(value)
    except ValueError as e:
        raise Invalid(f"{field}: {e}") from None
    return iso(t) if t is not None else None


def check(rec, *, known=lambda alias: True, known_target=lambda target: True, before: dict | None = None) -> dict:
    """``rec`` as the list keeps it, or Invalid with what is wrong. ``known(alias)``: whether an organization is a
    member; ``known_target(id)``: whether Orrery knows a target (a dependency on the globe, one a provider covers or a
    need is about). ``before``: the entry it changes (its organization stays)."""
    if not isinstance(rec, dict):
        raise Invalid("an entry is an object")
    extra = sorted(set(rec) - set(FIELDS))
    if extra:
        raise Invalid(f"not fields of an entry: {', '.join(extra)}")
    alias = str(rec.get("organization") or "").strip()
    if not alias or not known(alias):
        raise Invalid(f"organization: {rec.get('organization')!r} is not a member of this community")
    vid = verifier_id(alias)
    if rec.get("id") not in (None, "", vid):
        raise Invalid(f"id: an entry's id is its provider's, {vid}")
    if before is not None and before.get("organization") != alias:
        raise Invalid("organization: an entry stays with its organization; remove it and add one for the other")
    targets = rec.get("targets")
    if not isinstance(targets, list) or not targets or not all(isinstance(t, str) and t.strip() for t in targets):
        raise Invalid("targets: what its results count for, at least one (e.g. across)")
    kept = sorted({t.strip() for t in targets})
    if len(kept) > MAX_TARGETS:
        raise Invalid(f"targets: at most {MAX_TARGETS}")
    unknown = [t for t in kept if not known_target(t)]
    if unknown:
        raise Invalid(f"targets: not targets Orrery knows: {', '.join(unknown)}")
    basis = rec.get("basis")
    if not isinstance(basis, str) or not basis.strip():
        raise Invalid("basis: what the approval rests on: its kind (the community's own review of the member, or an "
                      "external accreditation or certificate with its register and number) and its scope (requirement "
                      "or standard, object, method, level)")
    if len(basis) > MAX_BASIS:
        raise Invalid(f"basis: at most {MAX_BASIS} characters")
    by = rec.get("approved_by")
    if not isinstance(by, dict) or not by.get("sub"):
        raise Invalid("approved_by: the signed-in operator who approves it (set by the server)")
    approved_at = _time(rec.get("approved_at"), "approved_at")
    if approved_at is None:
        raise Invalid("approved_at: when it was approved (set by the server)")
    since = _time(rec.get("since"), "since") or approved_at
    until = _time(rec.get("until"), "until")
    if until is not None and when(until) <= when(since):
        raise Invalid("until: after since")
    return {"id": vid, "organization": alias, "targets": kept, "since": since, **({"until": until} if until else {}),
            "basis": basis.strip(), "approved_by": {k: by[k] for k in ("sub", "name") if by.get(k)},
            "approved_at": approved_at}


def approved(payload: dict, by: dict) -> dict:
    """An entry as the operator ``by`` approves it now: what the request carries, with the approval set by the server
    (a client's own ``approved_by`` or ``approved_at`` is never kept)."""
    if not isinstance(payload, dict):
        return payload
    return {**{k: v for k, v in payload.items() if k not in ("approved_by", "approved_at")},
            "approved_by": by, "approved_at": now_iso()}


def in_effect(e: dict, at: float) -> bool:
    return when(e["since"]) <= at and (not e.get("until") or at < when(e["until"]))


def verdict(entries: list[dict], vid: str, target: str, at: str | None = None, name: str | None = None,
            target_name: str | None = None) -> dict:
    """Whether a result of provider ``vid`` (named ``name``) about ``target`` (named ``target_name``), published at
    ``at`` (now when None), counts as verified, with the entry it rests on, or why not."""
    t = when(at) if at else time.time()
    who, what = name or vid, target_name or target
    e = next((x for x in entries if x.get("id") == vid), None)
    if e is None:
        return {"status": "unverified",
                "why": f"{who} is not on the community's trusted verifier list"}
    if target not in (e.get("targets") or []):
        return {"status": "unverified",
                "why": f"{who} is on the community's trusted verifier list, not for {what}"}
    if not in_effect(e, t):
        return {"status": "unverified", "why": f"{who} is on the community's trusted verifier list for {what} "
                + (f"from {e['since']}" if when(e["since"]) > t else f"until {e['until']}")}
    return {"status": "verified", "entry": e["id"], "since": e["since"], **({"until": e["until"]} if e.get("until") else {}),
            "basis": e.get("basis"), "approved_at": e.get("approved_at")}


def verified(f: dict | None) -> bool:
    """Whether a published result was verified when it was published (its kept verdict)."""
    return not (f or {}).get("withdrawal") and ((f or {}).get("verification") or {}).get("status") == "verified"


def for_verifier(entries: list[dict], vid: str) -> list[dict]:
    """What the community's verifier directory says of one provider: the targets its results count for, since when."""
    return [{"targets": e["targets"], "since": e["since"], **({"until": e["until"]} if e.get("until") else {})}
            for e in entries if e.get("id") == vid]


def trusted_for(entries: list[dict], target: str, now: float | None = None) -> list[str]:
    """The providers whose results about ``target`` count now."""
    t = time.time() if now is None else now
    return [e["id"] for e in entries if target in (e.get("targets") or []) and in_effect(e, t)]


def listing(entries: list[dict], name_of=lambda alias: alias, target_name=lambda t: t, now: float | None = None) -> list[dict]:
    """The list as every member sees it, who can answer what: each provider in effect or starting later, with its
    targets (by name), since when, until when, and what its approval rests on. Who approved it stays with the operator;
    an entry that ended is no longer listed (its results keep their verdict)."""
    t = time.time() if now is None else now
    out = []
    for e in entries:
        if e.get("until") and when(e["until"]) <= t:
            continue
        out.append({"verifier": e["id"], "organization": e["organization"], "name": name_of(e["organization"]),
                    "targets": [{"id": x, "name": target_name(x)} for x in e["targets"]], "since": e["since"],
                    **({"until": e["until"]} if e.get("until") else {}), "basis": e.get("basis"),
                    "inEffect": in_effect(e, t)})
    return sorted(out, key=lambda x: str(x["name"]).lower())
