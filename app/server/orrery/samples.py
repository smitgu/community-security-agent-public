"""The sample organizations the demo ships (``samples/organizations/samples.yaml``), the role each one plays, and the demo's
relationships between them.

Each sample has its own organization, with the sample's ID as its alias. The demo setup creates them
and makes the demo account a member of each (the demo
person, or for the deployment operator's own organization the operator: ``account``), so entering another role is
acting for another organization, never another sign-in. A sample's ``role`` says which role it shows, the screen that
role looks at first (``screen``: ``use``, ``share``, or ``admin`` for the deployment's operator) and where on it
(``section``), and its first step; the main demo (``main``) is shown large, the others as small buttons beside it.

A sample's ``relationships`` are the demo's records in the relationships registry (an audit engagement, a supervisor's,
an embargo), with times relative to when they are taken up (``starts_days_ago``, ``valid_for_days``,
``release_after_days``), and its ``trusted`` entry, when it has one, is its provider side's entry on the trusted
verifier list (the targets its results count for, and what the approval rests on), so that the demo's verified answers
are verified without a step of the operator's. They are added only where the demo setup ran
(``app/launcher/scripts/setup_identity.py``, the operator's step that makes the sample organizations in a local Keycloak,
records so in Orrery's sign-in configuration, with the demo's operator account: ``demo_set_up``), never on another
deployment whatever organizations its members have. There they are added to the registries once each (``seed``,
``seed_verifiers``), when every party is an organization Orrery knows, recorded in the platform's history as the
demo's, with whose sign-in listed the sample organizations; a trusted verifier entry is approved by the demo's operator
account and shown as such. The deployment's operator changes or removes them from then on like any other, and one
removed is not added again.
"""
from __future__ import annotations

import time

import yaml

from .paths import SAMPLES as SAMPLES_ROOT

ROOT = SAMPLES_ROOT  # samples/organizations
# the screens a role may open first, and the sections of each (the first is where the screen opens by default)
SCREENS = {"use": ("analysis", "audit", "supervision", "detectors"), "share": ("needs", "drafts"),
           "admin": ("aggregates", "organizations", "relationships", "sources", "verifiers", "runs", "history")}
ACCOUNTS = {"demo": "demo@orrery.test", "operator": "operator@orrery.test"}  # the demo accounts a sample's members are
SEEDED_BY = {"code": "the demo's samples (samples.yaml)"}
DAY = 86400.0


def listed() -> list[dict]:
    """The samples whose folder exists, in the order samples.yaml gives."""
    entries = yaml.safe_load((ROOT / "samples.yaml").read_text(encoding="utf-8")) or []
    return [s for s in entries if (ROOT / s["id"]).is_dir()]


def sample(alias: str) -> dict | None:
    return next((s for s in listed() if s["id"] == alias), None)


def account(s: dict) -> str:
    """The demo account that is a member (and the first administrator) of sample ``s``."""
    return ACCOUNTS[s.get("account") or "demo"]


def role_of(alias: str) -> dict:
    """What the sample organization ``alias`` shows in the demo (empty for an organization that is no sample)."""
    s = sample(alias)
    if not s:
        return {}
    role = s.get("role") or {}
    screen = role.get("screen") if role.get("screen") in SCREENS else "use"
    section = role.get("section") if role.get("section") in SCREENS[screen] else SCREENS[screen][0]
    return {"sample": s["id"], "main": bool(s.get("main")), "role": {
        "label": role.get("label"), "screen": screen, "section": section,
        "looks_at": role.get("looks_at"), "first_step": role.get("first_step")}}


def public(s: dict) -> dict:
    """A sample as the screen lists it: what it is, the role it plays and which demo account acts for it; not its
    profile or its relationships."""
    out = {k: v for k, v in s.items() if k not in ("profile", "relationships", "trusted")}
    out["account"] = account(s)
    return out


def _iso(ts: float) -> str:
    from .relationships import iso

    return iso(ts)


def relationships(now: float | None = None) -> list[dict]:
    """The demo's relationships, from every sample, with their times taken from ``now``: as the registry would keep
    them (``relationships.check``), each link granted by the demo's samples."""
    now = time.time() if now is None else now
    out = []
    for s in listed():
        for r in s.get("relationships") or []:
            rec = {k: v for k, v in r.items() if k not in ("starts_days_ago", "valid_for_days", "release_after_days")}
            rec["valid_from"] = _iso(now - float(r.get("starts_days_ago") or 0) * DAY)
            if r.get("valid_for_days"):
                rec["valid_until"] = _iso(now + float(r["valid_for_days"]) * DAY)
            if r.get("release_after_days"):
                rec["release_at"] = _iso(now + float(r["release_after_days"]) * DAY)
            rec["links"] = [{"from": lk["from"], "to": lk["to"], "granted_by": SEEDED_BY, "at": _iso(now)}
                            for lk in r.get("links") or []]
            out.append(rec)
    return out


class NotTheDemo(Exception):
    """The demo's relationships are not added on this deployment: the demo setup did not run for it."""


def demo_set_up() -> dict | None:
    """What the demo setup recorded in Orrery's sign-in configuration (``demo_samples``: by which script, when, and
    the demo's operator account, ``operator``: its subject and username), or None: this deployment is not the demo,
    and the demo's relationships and trusted verifiers are never added on it."""
    from .identity import load_config

    return (load_config() or {}).get("demo_samples") or None


def seed(S, now: float | None = None, listed_for: dict | None = None) -> list[str]:
    """Add each of the demo's relationships to the registry once, when all its parties are organizations Orrery knows;
    one already there (or removed since) is left as it is. ``listed_for``: the signed-in person whose organizations
    listed the samples, kept in the platform's history with each one added. Returns the ids added."""
    from .store import JsonFile

    done = JsonFile(S.registry.relationships.file.path.with_name("samples-seeded.json"), {"seeded": {}})
    seeded = done.read().get("seeded") or {}
    added = []
    by = {**SEEDED_BY, **({"listed_for": listed_for} if listed_for else {})}
    for rec in relationships(now):
        if rec["id"] in seeded or not all(S.orgs.exists(lk[p]) for lk in rec["links"] for p in ("from", "to")):
            continue
        if S.registry.relationships.get(rec["id"]) is None:
            S.registry.relationships.add(rec, by)
            added.append(rec["id"])
        seeded[rec["id"]] = _iso(time.time() if now is None else now)
        done.update(lambda d, rid=rec["id"]: d.setdefault("seeded", {}).update({rid: seeded[rid]}))
    return added


def seed_verifiers(S, operator: dict | None, now: float | None = None, listed_for: dict | None = None) -> list[str]:
    """Put each sample's ``trusted`` entry on the trusted verifier list once, when its organization is one Orrery
    knows, approved by the demo's operator account (``operator``, as the demo setup recorded it: its ``sub`` and
    ``username``) and named so; one already there (or removed since) is left as it is. Returns the entries added;
    ``NotTheDemo`` when the setup recorded no operator account (then it is not added, and the first screen says so)."""
    from .store import JsonFile
    from .trusted import approved, verifier_id

    done = JsonFile(S.registry.relationships.file.path.with_name("samples-seeded.json"), {"seeded": {}})
    seeded = done.read().get("verifiers") or {}
    added = []
    for s in listed():
        entry, vid = s.get("trusted"), verifier_id(s["id"])
        if not entry or vid in seeded or not S.orgs.exists(s["id"]):
            continue
        if not (operator or {}).get("sub"):
            raise NotTheDemo("the demo's trusted verifier list was not filled: the demo setup recorded no operator "
                             "account to approve it; run app/launcher/scripts/setup_identity.py again")
        if S.registry.verifiers.get(vid) is None:
            by = {"sub": operator["sub"], "name": f"{operator.get('username') or 'the operator'}, the demo's operator "
                                                  "account"}
            rec = approved({"organization": s["id"], "targets": list(entry["targets"]), "basis": entry["basis"]}, by)
            S.registry.verifiers.add(rec, {**SEEDED_BY, "approved_as": by,
                                           **({"listed_for": listed_for} if listed_for else {})})
            added.append(vid)
        seeded[vid] = _iso(time.time() if now is None else now)
        done.update(lambda d, v=vid: d.setdefault("verifiers", {}).update({v: seeded[v]}))
    return added


def take_up(S, organizations: list[dict], person: dict | None = None) -> list[str]:
    """The sample organizations the platform lists for a signed-in person (``person``): their workspaces, made as a
    member's first sign-in for one makes it, and, where the demo setup ran (``demo_set_up``), the demo's relationships
    between them (``seed``) and its trusted verifiers (``seed_verifiers``). Returns the relationships added;
    ``NotTheDemo`` when sample organizations are listed on a deployment where the demo setup did not run (none is
    added, and the first screen says so)."""
    listed = [o for o in organizations if o.get("alias") and sample(o["alias"])]
    for o in listed:
        S.orgs.ensure(o["alias"], o.get("name"))
    if not listed:
        return []
    set_up = demo_set_up()
    if not set_up:
        raise NotTheDemo("the demo's relationships between the sample organizations (an audit engagement, a "
                         "supervisor's, an embargo) are added only where the demo setup ran "
                         "(app/launcher/scripts/setup_identity.py); on this deployment the operator records relationships in "
                         "Administration")
    added = seed(S, listed_for=person)
    seed_verifiers(S, set_up.get("operator"), listed_for=person)
    return added
