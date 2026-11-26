"""Who receives what: the relationships Orrery's shared records flow along, kept as records a platform administrator
edits (``registry.py``, through the administrator API in ``routes/admin.py``; never an agent's tool), and the decision
they make for each record (``Policy``). ``commons.audience_policy`` gives every caller the rules for who receives
each shared record and who sees it in routes and live events (``viewer.py``).

A relationship record says:

* ``name``, ``from_role`` and ``to_role`` (what the parties are to each other) and a ``note`` (what it is for);
* ``created_by``: who may create its links: the ``parties`` (an administrator of the organization on its sending
  side, so such a relationship carries records forward only: a party sends its own records, never draws another's),
  an ``administrator`` (a platform administrator) or the ``analysis`` (Orrery's data, for a derived one);
* whom it connects: ``derived`` (computed from Orrery's data: every member; the organizations whose own analysis says
  they depend on what a record is about; those that asked for the need a result answers; the providers whose profile
  covers what a need is about; the recipients a publisher names), or ``links`` (pairs of members, each with who
  granted it and when);
* ``tlp``: the TLP 2.0 levels that flow along it, and its ``direction`` (``forward``: what the from-party publishes
  reaches the to-party; ``backward``: the other way; ``both``); ``about``, when given: only records about these targets;
* validity: ``valid_from`` and ``valid_until`` (it carries records only meanwhile), or a ``release_at``: an embargo
  (forward, about the targets it names), along which the advisory its from-party publishes under it (marked with the
  embargo's id when it is published: ``first_line._publish_share``, prepared for every member to read) reaches its
  parties first at AMBER+STRICT, and every member as TLP:GREEN from ``release_at``;
* ``acknowledge``: whether each organization a record reaches along it must acknowledge receipt;
* ``grants``, for one that lists its parties: what its to-party may read of its from-party while it is in force, beyond
  the records that flow along it: ``evidence`` (the from-party's evidence on record, as a gap view against criteria
  catalogues: an audit engagement; always time-bound, so it needs ``valid_until``) and ``aggregates`` (de-identified
  figures across the from-parties of its links, with no count below the community's threshold: a supervisor's).
  Who holds what is never an organization's own role (its profile); only these records grant it.

Every change of a record (each link granted or withdrawn) goes to the platform's history (``registry.py``); every use
(a record reaching a member along relationships, no longer reaching it, a receipt acknowledged) to ``uses.jsonl``
(``Uses``).

Code, whatever the records say (``check`` refuses a record that would break one): the member that published a record
always reads it; AMBER and above never reach every member; AMBER+STRICT and RED reach only parties a record or a
relationship names (the askers, the providers a need is addressed to, named recipients, listed links), never every
member or every organization that depends on something; an embargo releases only AMBER+STRICT, only to GREEN, only
a report its from-party published under it (marked with its id) while it was in force, never another record of the
same publisher or a result answering another's need; a relationship whose links the parties create carries records
forward only; a party that is not a member receives nothing; a source that
concerns some members only reaches them alone; a grant goes only from a listed party to the party it names, forward,
while the relationship is in force, and access to an organization's evidence always ends (``valid_until``).
"""
from __future__ import annotations

import re
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone

from risk_triage.sources import now_iso

from . import tlp as TLP

DERIVED = {
    "members": "every member of the community",
    "dependents": "the organizations whose own analysis says they depend on what it is about",
    "askers": "the organizations that asked for the need a result answers",
    "providers": "the providers whose profile covers what a need is about",
    "named": "the recipients its publisher names",
}
CREATORS = ("parties", "administrator", "analysis")
# what a relationship's to-party may read of its from-party while it is in force (``granted``)
GRANTS = {
    "evidence": "the evidence on record of each organization it audits, as a gap view against criteria catalogues",
    "aggregates": "de-identified figures across the organizations on its links, with no count below the threshold",
}
DIRECTIONS = ("forward", "backward", "both")
# what an administrator may change in a derived relationship (whom it connects and how stay as Orrery derives them)
DERIVED_EDITABLE = ("name", "note", "from_role", "to_role", "tlp", "valid_from", "valid_until", "acknowledge")
PUBLISHED = "published"  # why a publisher reads its own record: not a relationship, a guarantee
ID = re.compile(r"^[a-z0-9][a-z0-9-]{1,62}$")


class Invalid(ValueError):
    """A relationship record that is not kept, with what is wrong."""


def when(value) -> float | None:
    """An ISO 8601 time with its zone, as seconds since the epoch (None for none); Invalid otherwise."""
    if value in (None, ""):
        return None
    try:
        d = datetime.fromisoformat(str(value).strip().replace("Z", "+00:00"))
    except ValueError:
        raise Invalid(f"not a time: {value!r} (ISO 8601, e.g. 2026-11-01T09:00:00Z)") from None
    if d.tzinfo is None:
        raise Invalid(f"a time needs its zone: {value!r} (e.g. 2026-11-01T09:00:00Z)")
    return d.timestamp()


def iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _levels(value) -> list[str]:
    if not isinstance(value, list) or not value:
        raise Invalid("tlp: the TLP 2.0 levels that flow along it, at least one")
    try:
        got = {TLP.parse(v) for v in value}
    except ValueError as e:
        raise Invalid(f"tlp: {e}") from None
    return [lv for lv in TLP.LEVELS if lv in got]


def _party(value, known) -> str:
    p = str(value or "").strip()
    if not p or not known(p):
        raise Invalid(f"links: {value!r} is not a member of this community")
    return p


def check(rec, *, known=lambda party: True, before: dict | None = None) -> dict:
    """``rec`` as the registry keeps it, or Invalid with what is wrong: its fields, and the guarantees above.
    ``known(party)``: whether a party is a member. ``before``: the record it changes; a derived one keeps whom it
    connects and how (``DERIVED_EDITABLE`` only)."""
    if not isinstance(rec, dict):
        raise Invalid("a relationship is an object")
    if before is not None and before.get("derived"):
        changed = sorted(k for k in rec if k not in DERIVED_EDITABLE and k != "id" and rec.get(k) != before.get(k))
        if changed:
            raise Invalid(f"a derived relationship keeps whom it connects and how; not changed: {', '.join(changed)}")
    rid = str(rec.get("id") or "").strip()
    if not ID.match(rid):
        raise Invalid("id: lower-case letters, digits and '-', 2 to 63 characters")
    out: dict = {"id": rid}
    for k, what in (("name", "what the parties are to each other (e.g. Supervisor of)"),
                    ("from_role", "the role on its sending side (e.g. institution)"),
                    ("to_role", "the role on its receiving side (e.g. supervisor)")):
        v = rec.get(k)
        if not isinstance(v, str) or not v.strip():
            raise Invalid(f"{k}: {what}")
        out[k] = v.strip()
    derived = rec.get("derived")
    if derived is not None and derived not in DERIVED:
        raise Invalid(f"derived: one of {', '.join(DERIVED)}")
    by = rec.get("created_by")
    if by not in CREATORS:
        raise Invalid(f"created_by: who may create its links, one of {', '.join(CREATORS)}")
    if derived is None and by == "analysis":
        raise Invalid("created_by: the analysis creates only derived relationships")
    out.update(created_by=by, derived=derived, tlp=_levels(rec.get("tlp")))
    direction = rec.get("direction") or "forward"
    if direction not in DIRECTIONS or (derived and direction != "forward"):
        raise Invalid(f"direction: one of {', '.join(DIRECTIONS)} ({'forward for a derived one' if derived else ''})")
    if by == "parties" and direction != "forward":
        raise Invalid("direction: a relationship whose links the parties create is forward: the organization that "
                      "creates a link sends its own records along it, and never draws another's")
    out["direction"] = direction
    named_only = [lv for lv in out["tlp"] if TLP.named_only(lv)]
    if derived == "members" and any(TLP.need_to_know(lv) for lv in out["tlp"]):
        raise Invalid("tlp: AMBER and above never reach every member")
    if derived == "dependents" and named_only:
        raise Invalid("tlp: AMBER+STRICT and RED reach only named parties, never every organization that depends on it")
    about = rec.get("about") or []
    if not isinstance(about, list) or not all(isinstance(t, str) and t.strip() for t in about):
        raise Invalid("about: a list of the targets it is about")
    if about:
        out["about"] = sorted({t.strip() for t in about})
    for k in ("valid_from", "valid_until", "release_at"):
        if rec.get(k) not in (None, ""):
            out[k] = iso(when(rec[k]))
    start, end, release = (when(out.get(k)) for k in ("valid_from", "valid_until", "release_at"))
    if start is not None and end is not None and end <= start:
        raise Invalid("valid_until: after valid_from")
    if release is not None:
        if derived:
            raise Invalid("release_at: an embargo lists its parties; a derived relationship has none")
        if out["tlp"] != ["AMBER+STRICT"]:
            raise Invalid("tlp: an embargo carries AMBER+STRICT, which it releases as GREEN at release_at")
        if direction != "forward":
            raise Invalid("direction: an embargo is forward: it holds what its from-party discloses, and never releases "
                          "what its other parties publish")
        if not about:
            raise Invalid("about: an embargo names the targets its disclosure is about")
        if start is None or release <= start:
            raise Invalid("valid_from: an embargo holds what its from-party publishes from valid_from until release_at")
        if end is not None and end < release:
            raise Invalid("valid_until: not before release_at")
    ack = rec.get("acknowledge", False)
    if not isinstance(ack, bool):
        raise Invalid("acknowledge: true or false")
    out["acknowledge"] = ack
    note = rec.get("note") or ""
    if not isinstance(note, str):
        raise Invalid("note: a text")
    if note.strip():
        out["note"] = note.strip()
    grants = rec.get("grants") or []
    if not isinstance(grants, list) or any(g not in GRANTS for g in grants):
        raise Invalid(f"grants: a list of what its to-party may read, of {', '.join(GRANTS)}")
    if grants:
        if derived or release is not None:
            raise Invalid("grants: only a relationship that lists its parties, and no embargo, grants what its to-party "
                          "may read")
        if direction != "forward":
            raise Invalid("direction: a grant goes from its from-party to its to-party (forward)")
        if "evidence" in grants and end is None:
            raise Invalid("valid_until: access to an organization's evidence is time-bound: give when it ends")
        out["grants"] = [g for g in GRANTS if g in grants]
    links = rec.get("links") or []
    if derived and links:
        raise Invalid("links: a derived relationship's parties are computed, not listed")
    if not isinstance(links, list):
        raise Invalid("links: a list of {from, to}")
    seen, kept = set(), []
    for lk in links:
        if not isinstance(lk, dict):
            raise Invalid("links: a list of {from, to}")
        a, b = _party(lk.get("from"), known), _party(lk.get("to"), known)
        if a == b:
            raise Invalid("links: a party is not linked to itself")
        if (a, b) in seen:
            continue
        seen.add((a, b))
        kept.append({"from": a, "to": b, **{k: lk[k] for k in ("granted_by", "at") if lk.get(k)}})
    if not derived:
        out["links"] = kept
    return out


def shipped() -> list[dict]:
    """The relationships Orrery ships (``app/data/relationships.yaml``), checked: the registry's first records."""
    from .paths import APP_DATA

    import yaml

    raw = yaml.safe_load((APP_DATA / "relationships.yaml").read_text(encoding="utf-8"))
    return [check(r) for r in raw["relationships"]]


def from_members(it) -> bool:
    """Published by a member of the community at run time: a result, an incident report or an advisory."""
    return it.kind == "finding" or bool((it.stats or {}).get("publisher_org"))


@dataclass
class Decision:
    """What the relationships decide for one record."""

    tlp: str  # the TLP in effect: its own, or GREEN once an embargo released it
    audience: list[str] | None  # the principals that read it; None: every member
    via: dict[str, list[str]] = field(default_factory=dict)  # principal -> the relationships (or "published") carrying it
    everyone: str | None = None  # the relationship that carries it to every member, when one does
    restricted: bool = False  # shared on a need-to-know basis: a TLP above GREEN in effect, or a source for some members
    acknowledge: dict[str, list[str]] = field(default_factory=dict)  # principal -> relationships asking for a receipt

    def reasons(self, principal: str) -> list[str]:
        """Why ``principal`` reads the record: the relationships that carry it there."""
        out = set(self.via.get(principal) or [])
        if self.everyone and (self.audience is None or principal in self.audience):
            out.add(self.everyone)
        return sorted(out)


class Policy:
    """The relationship records (checked) applied to the community's records. ``members``: everyone who reads shared
    records, as principals; ``member_of``: community ids (organizations, and the providers that are an organization's
    side) -> principals; ``community_members``: the principals of this community (what members publish goes to them,
    not to the head-to-head scenarios' members); ``dependents(target)``: the organizations whose components depend on
    it; ``concerns``: source id -> the members a source is for; ``now``: the time the decision is made for."""

    def __init__(self, records, community: dict, members, member_of: dict[str, str], *, community_members=None,
                 dependents=None, concerns=None, now: float | None = None):
        self.records = list(records)
        self.by_id = {r["id"]: r for r in self.records}
        self.members = set(members)
        self.member_of = dict(member_of)
        self.community_members = None if community_members is None else set(community_members)
        self.depending = dependents or (lambda _target: ())
        self.concerns = dict(concerns or {})
        self.now = time.time() if now is None else now
        self.needs = {n["id"]: n for n in community.get("needs", [])}
        self.providers: dict[str, set[str]] = {}
        for v in community.get("verifiers", []):
            for m in v.get("modules") or []:
                if m.get("target"):
                    self.providers.setdefault(m["target"], set()).add(v["id"])

    # ------------------------------------------------------------------ the record's parties
    def _principals(self, ids) -> set[str]:
        return {self.member_of[c] for c in ids if c in self.member_of} & self.members

    def _askers(self, need_id, signed_only: bool = False) -> set[str]:
        return {d["from"] for d in (self.needs.get(need_id or "") or {}).get("requesters", [])
                if d.get("from") and not (signed_only and d.get("anonymous"))}

    def publishers(self, rec, signed_only: bool = False) -> set[str]:
        """Who published a record (community ids): a report's member, a result's provider, a need's askers (only
        those that signed it, for ``signed_only``: an anonymous asker is never a relationship's sending side)."""
        out: set[str] = set()
        for it in rec.items:
            st = it.stats or {}
            if st.get("publisher_org"):
                out.add(st["publisher_org"])
            if it.kind == "finding" and st.get("verifier"):
                out.add(st["verifier"])
            if it.kind == "need":
                out |= self._askers(st.get("need"), signed_only)
        return out

    @staticmethod
    def _targets(rec) -> set[str]:
        return {t for it in rec.items for t in it.targets}

    @staticmethod
    def _published_at(rec) -> float | None:
        """When a record was published: the earliest time its items were submitted (a member's) or fetched."""
        times = []
        for it in rec.items:
            try:
                times.append(when(it.provenance.fetched_at))
            except Invalid:
                continue
        return min((t for t in times if t is not None), default=None)

    def _about(self, r: dict, rec) -> bool:
        return not r.get("about") or bool(set(r["about"]) & self._targets(rec))

    def active(self, r: dict) -> bool:
        """Whether ``r`` carries records now: within its validity (an embargo, until its release)."""
        start, end, release = (when(r.get(k)) for k in ("valid_from", "valid_until", "release_at"))
        end = min((t for t in (end, release) if t is not None), default=None)
        return (start is None or start <= self.now) and (end is None or self.now < end)

    def _held(self, r: dict, rec) -> bool:
        """For an embargo: whether ``rec`` was published under it (marked with its id) while it was in force (from
        valid_from until release_at). An embargo carries nothing else, before its release or after."""
        if not r.get("release_at"):
            return True
        at = self._published_at(rec)
        return (self.embargo_of(rec) == r["id"] and at is not None
                and when(r["valid_from"]) <= at < when(r["release_at"]))

    def _linked(self, r: dict, senders: set[str]) -> set[str]:
        """The parties ``r``'s links carry a record to, from the principals that sent it."""
        out = set()
        d = r.get("direction") or "forward"
        for lk in r.get("links") or []:
            a, b = self.member_of.get(lk["from"]), self.member_of.get(lk["to"])
            if d in ("forward", "both") and a in senders:
                out.add(lk["to"])
            if d in ("backward", "both") and b in senders:
                out.add(lk["from"])
        return out

    def _reached(self, r: dict, rec, senders: set[str]) -> set[str]:
        """The parties (community ids) ``r`` carries ``rec`` to."""
        kind = r.get("derived")
        out: set[str] = set()
        if kind == "dependents":
            for t in self._targets(rec):
                out |= set(self.depending(t))
        elif kind in ("askers", "providers", "named"):
            for it in rec.items:
                st = it.stats or {}
                if kind == "askers" and it.kind == "finding":
                    out |= self._askers(st.get("request"))
                if kind == "providers" and it.kind == "need":
                    out |= self.providers.get((self.needs.get(st.get("need") or "") or {}).get("target") or "", set())
                if kind == "named":
                    out |= set(st.get("audience_ids") or [])
        elif kind is None and self._held(r, rec):
            out = self._linked(r, senders)
        return out

    # ------------------------------------------------------------------ the decision
    @staticmethod
    def embargo_of(rec) -> str | None:
        """The embargo a record was published under: the id every one of its items carries (a member's report marked
        when it was published, ``first_line._publish_share``), or None. A result, a need or a feed's record is never."""
        marks = {(it.stats or {}).get("embargo") if it.kind != "finding" and (it.stats or {}).get("publisher_org")
                 else None for it in rec.items}
        return marks.pop() if len(marks) == 1 and None not in marks else None

    def in_effect(self, rec) -> str:
        """The record's TLP now: its own, or GREEN once the embargo it was published under is released. Only a record
        marked with that embargo's id, published by the embargo's from-party (signed) while it was in force and about
        what the embargo is about, is ever released: never another record of the same publisher, nor one another
        party published."""
        level = TLP.level(rec.tlp)
        rid = self.embargo_of(rec)
        r = self.by_id.get(rid or "")
        if level != "AMBER+STRICT" or r is None or not r.get("release_at") or when(r["release_at"]) > self.now:
            return level
        senders = self._principals(self.publishers(rec, signed_only=True))
        from_party = any(self.member_of.get(lk["from"]) in senders for lk in r.get("links") or [])
        if from_party and r.get("about") and self._about(r, rec) and self._held(r, rec):
            return "GREEN"
        return level

    def _scope(self, rec) -> set[str] | None:
        """The principals a record's source is for, when it comes from a source that concerns some members only."""
        ids = [self.concerns[s] for it in rec.items
               for s in [(it.provenance.extraction or {}).get("source")] if s in self.concerns]
        if not ids:
            return None
        out = set(ids[0])
        for x in ids[1:]:
            out &= set(x)
        return self._principals(out)

    def decide(self, rec) -> Decision:
        level = self.in_effect(rec)
        senders = self._principals(self.publishers(rec, signed_only=True))
        via: dict[str, set[str]] = {}
        everyone = None
        for r in self.records:
            if level not in r["tlp"] or not self.active(r) or not self._about(r, rec):
                continue
            if r.get("derived") == "members":
                everyone = everyone or r["id"]
                continue
            for p in self._principals(self._reached(r, rec, senders)):
                via.setdefault(p, set()).add(r["id"])
        for p in self._principals(self.publishers(rec)):
            via.setdefault(p, set()).add(PUBLISHED)
        scope = self._scope(rec)
        if scope is not None:  # a source for some members: they are its recipients, and no one else
            via = {p: v for p, v in via.items() if p in scope}
            for p in scope:
                via.setdefault(p, set()).add(f"source:{self._source_of(rec)}")
            audience: list[str] | None = sorted(scope)
            everyone = None
        elif everyone:
            if self.community_members is not None and any(from_members(it) for it in rec.items):
                audience = sorted((self.community_members & self.members) | set(via))
            else:
                audience = None
        else:
            audience = sorted(via)
        restricted = audience is not None and (TLP.need_to_know(level) or scope is not None)
        d = Decision(level, audience, {p: sorted(v) for p, v in via.items()}, everyone, restricted)
        for p in (self.members if audience is None else audience):
            asks = [rid for rid in d.reasons(p) if self.by_id.get(rid, {}).get("acknowledge")]
            if asks:
                d.acknowledge[p] = asks
        return d

    def _source_of(self, rec) -> str:
        return next(((it.provenance.extraction or {}).get("source") for it in rec.items
                     if (it.provenance.extraction or {}).get("source") in self.concerns), "")

    def __call__(self, rec) -> list[str] | None:
        """The principals that read ``rec`` (None: every member)."""
        return self.decide(rec).audience


def granted(records, to: str, grant: str, now: float | None = None) -> list[tuple[dict, str]]:
    """What organization ``to`` may read now under ``grant``: (relationship, from-party) for each link to it of a
    relationship in force that grants it."""
    pol = Policy([], {}, [], {}, now=now)
    return [(r, lk["from"]) for r in records if grant in (r.get("grants") or []) and pol.active(r)
            for lk in r.get("links") or [] if lk["to"] == to]


def grants_over(records, party: str, grant: str, now: float | None = None) -> list[tuple[dict, str]]:
    """Who may read ``party`` now under ``grant``: (relationship, to-party) for each of its links that grants it."""
    pol = Policy([], {}, [], {}, now=now)
    return [(r, lk["to"]) for r in records if grant in (r.get("grants") or []) and pol.active(r)
            for lk in r.get("links") or [] if lk["from"] == party]


def boundaries(records) -> list[float]:
    """The times at which what the relationships carry changes by itself: each start, end and release."""
    out = []
    for r in records:
        for k in ("valid_from", "valid_until", "release_at"):
            t = when(r.get(k))
            if t is not None:
                out.append(t)
    return sorted(out)


# ------------------------------------------------------------------ whom a TLP reaches, in words
# what each derived relationship means for a record this organization publishes, by its kind
SAYS = {
    "report": {"members": "every member", "dependents": "the organizations that depend on what it is about",
               "named": "the recipients it names"},
    "answer": {"members": "every member", "dependents": "the organizations that depend on what it is about",
               "askers": "those who asked"},
    "need": {"members": "every member", "dependents": "the organizations that depend on what it is about",
             "providers": "the providers that cover what it is about"},
}
YOU = {"report": "you", "answer": "you", "need": "you and the others who asked"}
KINDS = tuple(SAYS)


def reach(records, oid: str, name_of=lambda alias: alias, now: float | None = None) -> dict[str, dict[str, list[str]]]:
    """Whom each TLP reaches, for a record organization ``oid`` publishes, by kind (``report``, ``answer``, ``need``),
    as the relationships active now say: what the screens and the agent's task say."""
    now = time.time() if now is None else now
    pol = Policy(records, {}, [], {}, now=now)
    out: dict[str, dict[str, list[str]]] = {}
    for kind in KINDS:
        out[kind] = {}
        for level in TLP.LEVELS:
            parts: list[str] = []
            for r in records:
                if level not in r["tlp"] or not pol.active(r):
                    continue
                derived = r.get("derived")
                if derived == "named" and kind == "report" and TLP.named_only(level):
                    # a report at AMBER+STRICT or RED is published to those that depend on it, by name
                    text = "the organizations that depend on what it is about, named as its recipients"
                elif derived:
                    text = SAYS[kind].get(derived)
                elif r.get("release_at") and kind != "report":
                    text = None  # an embargo carries the advisory published under it, never an answer or a need
                else:
                    d = r.get("direction") or "forward"
                    names = sorted({name_of(lk["to"]) for lk in r.get("links") or [] if lk["from"] == oid and d != "backward"}
                                   | {name_of(lk["from"]) for lk in r.get("links") or [] if lk["to"] == oid and d != "forward"})
                    text = None
                    if names:
                        notes = [r["name"]]
                        if r.get("release_at"):
                            notes.append("only the advisory you publish under it")
                        if r.get("about"):
                            notes.append(f"about {', '.join(r['about'])}")
                        if kind == "need":  # an anonymous asker is never a relationship's sending side
                            notes.append("when you sign it")
                        if r.get("release_at"):
                            notes.append(f"every member from {r['release_at']}, when the embargo is released")
                        text = f"{', '.join(names)} ({'; '.join(notes)})"
                if text and text not in parts:
                    parts.append(text)
            if "every member" in parts:
                parts = ["every member"]
            else:
                parts.append(YOU[kind])
            out[kind][level] = parts
    return out


def reach_text(records, oid: str, kind: str, name_of=lambda alias: alias) -> str:
    """``reach`` for the agent's task: whom each TLP reaches for this kind of record, one line per level."""
    r = reach(records, oid, name_of)[kind]
    lines = [f"- {level}: {'; '.join(r[level])}." for level in TLP.LEVELS]
    return ("Whom each TLP reaches in this community, as its relationships say now (where another text says otherwise, "
            "this is what applies):\n" + "\n".join(lines))


# ------------------------------------------------------------------ uses and receipts
class Uses:
    """Every use of the relationships, appended to ``uses.jsonl`` and never rewritten: a record reaching a member along
    relationships (``shared``, with the relationships that carry it and those that ask for a receipt), no longer
    reaching it (``withdrawn``), and each receipt acknowledged (``acknowledged``, by the signed-in person)."""

    def __init__(self, path):
        from .store import JsonLines

        self.log = JsonLines(path)
        self._lock = threading.Lock()
        self._last: dict[tuple[str, str], dict] | None = None  # (record, member) -> its last shared/withdrawn entry

    def _index(self) -> dict[tuple[str, str], dict]:
        if self._last is None:
            self._last = {}
            for e in self.log.read():
                if e.get("event") in ("shared", "withdrawn"):
                    self._last[(e["record"], e["member"])] = e
        return self._last

    def follow(self, records, members) -> int:
        """Log what changed since the last time: each (record, member) newly reached or reached along other
        relationships, and each no longer reached. ``records``: the published records with their decisions;
        ``members``: everyone a record for every member reaches. Returns how many entries were added."""
        members = sorted(set(members))
        added = 0
        with self._lock:
            last = self._index()
            now: set[tuple[str, str]] = set()
            for rec in records:
                d = getattr(rec, "decision", None)
                if d is None:
                    continue
                for m in (members if d.audience is None else d.audience):
                    key = (rec.key, m)
                    now.add(key)
                    via = d.reasons(m)
                    prev = last.get(key)
                    if prev and prev["event"] == "shared" and prev.get("via") == via:
                        continue
                    last[key] = self.log.append({
                        "at": now_iso(), "ts": time.time(), "event": "shared", "record": rec.key, "title": rec.title,
                        "items": [it.id for it in rec.items][:20], "tlp": d.tlp, "member": m, "via": via,
                        "acknowledge": d.acknowledge.get(m, []), "from": sorted(p for p, v in d.via.items() if PUBLISHED in v)})
                    added += 1
            for key, prev in list(last.items()):
                if prev["event"] == "shared" and key not in now:
                    last[key] = self.log.append({"at": now_iso(), "ts": time.time(), "event": "withdrawn",
                                                 "record": key[0], "title": prev.get("title"), "member": key[1],
                                                 "via": prev.get("via") or []})
                    added += 1
        return added

    def entries(self, record: str | None = None, member: str | None = None, limit: int = 500) -> list[dict]:
        """The log, newest first (of one record, one member)."""
        out = [e for e in self.log.read() if (record is None or e.get("record") == record)
               and (member is None or e.get("member") == member)]
        return list(reversed(out))[:limit]

    def receipts(self, member: str) -> list[dict]:
        """What reached ``member`` along a relationship that asks for a receipt and is not acknowledged yet."""
        acked = {e["record"]: e for e in self.log.read() if e.get("event") == "acknowledged" and e.get("member") == member}
        out = []
        for (rec, m), e in sorted(self._index().items()):
            if m != member or e["event"] != "shared" or not e.get("acknowledge"):
                continue
            if acked.get(rec) and acked[rec]["ts"] >= e["ts"]:
                continue
            out.append({k: e.get(k) for k in ("record", "title", "items", "tlp", "acknowledge", "at", "from")})
        return out

    def acknowledge(self, member: str, record: str, by: dict) -> dict:
        """Acknowledge receipt of ``record`` for ``member``, by the signed-in person ``by``."""
        if not any(r["record"] == record for r in self.receipts(member)):
            raise LookupError("nothing to acknowledge: it did not reach you along a relationship that asks for a receipt, "
                              "or its receipt is acknowledged")
        with self._lock:
            return self.log.append({"at": now_iso(), "ts": time.time(), "event": "acknowledged", "record": record,
                                    "member": member, "by": by})

    def sent(self, publisher: str) -> dict[str, dict]:
        """For each record ``publisher`` published that asks for receipts: how many members it reached along such a
        relationship and how many acknowledged (counts: who received it is not shown to the publisher)."""
        acked = {(e["record"], e["member"]): e["ts"] for e in self.log.read() if e.get("event") == "acknowledged"}
        out: dict[str, dict] = {}
        for (rec, m), e in self._index().items():
            if e["event"] != "shared" or not e.get("acknowledge") or publisher not in (e.get("from") or []) or m == publisher:
                continue
            row = out.setdefault(rec, {"record": rec, "title": e.get("title"), "items": e.get("items") or [], "awaiting": 0,
                                       "acknowledged": 0})
            row["acknowledged" if acked.get((rec, m), -1) >= e["ts"] else "awaiting"] += 1
        return out
