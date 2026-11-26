"""The community's shared records, as Orrery holds them.

Orrery keeps the canonical copy of everything it shares: feed snapshots, OSV
advisories, curated actor attributions, uploaded documents, verifiers' results,
the disclosed information needs and the verifier directory. This module turns
that data into *shared records*: one record per source document, each with its
items, its provenance, its TLP and the members allowed to read it, as the
relationships registry decides (``audience_policy``, ``relationships.py``). The
provisioner (``provision.py``) publishes these records through the backend. The agent
reads the records shared with its member.
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field

from risk_triage.model import Item, Provenance, sha256_text, to_dict

from . import tlp as TLP
from .relationships import Decision, Policy
from .share import public_disclosure, public_evidence

COLLECTION = "orrery-commons"  # search collection for the shared records
GRAPH = "orrery-commons"  # provenance graph for the shared records
FORMAT = "orrery-shared-record/1"
# the exposure bands an asker's signal may carry, the weakest first, each with the amount it stays under
BANDS = [(1e5, "under $100k"), (1e6, "$100k–$1M"), (1e7, "$1M–$10M"), (1e8, "$10M–$100M"), (float("inf"), "$100M+")]


def _slug(s: str, n: int = 40) -> str:
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")[:n] or "x"


def _tlp(values) -> str:
    """A record's TLP: the strictest of its items' (an empty one is CLEAR; one that is not a TLP 2.0 label, RED)."""
    return TLP.strictest([v or "CLEAR" for v in values])


def need_tlp(n: dict) -> str:
    """A disclosed need's TLP: the strictest any of its askers chose (GREEN for a signal stored without one, as
    every need was published before the askers' choice was honoured). The question is the first asker's words,
    so a later, looser choice does not open it up."""
    return TLP.strictest([n.get("tlp") or "GREEN", *[(x.get("tlp") or "GREEN") for x in n.get("requesters") or []]])


@dataclass
class Record:
    """One shared source document and the items drawn from it."""

    key: str
    title: str
    kind: str
    publisher: str
    tlp: str
    items: list[Item]
    source: dict = field(default_factory=dict)  # url, fetched_at, sha256 of what was fetched or submitted
    audience: list[str] | None = None  # member principals (organization:<alias>, user:<service>); None = every member
    # extra relations beyond the items' own fields: (from item id, to item id, edge category, label)
    links: list[tuple[str, str, str, str]] = field(default_factory=list)
    # what the relationships decided for it (its TLP in effect, why each member reads it); never published
    decision: Decision | None = None

    @property
    def restricted(self) -> bool:
        """Shared on a need-to-know basis: not with every member (a TLP above GREEN in effect, or a source that
        concerns some members only)."""
        if self.decision is not None:
            return self.decision.restricted
        return self.audience is not None and TLP.need_to_know(self.tlp)

    def data(self) -> bytes:
        body = {"format": FORMAT, "key": self.key, "title": self.title, "kind": self.kind, "publisher": self.publisher,
                "tlp": self.tlp, "source": self.source, "items": [to_dict(i) for i in self.items]}
        return json.dumps(body, sort_keys=True, ensure_ascii=False).encode("utf-8")

    def text(self) -> str:
        """Readable form for search and for people: one section per item, headed by its id."""
        out = [f"# {self.title}", f"Publisher: {self.publisher}. TLP:{self.tlp}. Record {self.key}."]
        if self.source.get("url"):
            out.append(f"Source: {self.source['url']} (fetched {self.source.get('fetched_at') or 'unknown'})")
        for it in self.items:
            head = f"## [{it.id}] {it.title}"
            meta = [it.kind] + [x for x in (it.severity, it.date) if x]
            lines = [head, f"({', '.join(meta)})", it.summary.strip()[:2500]]
            if it.targets:
                lines.append("Targets: " + ", ".join(it.targets[:12]))
            if it.packages:
                lines.append("Packages: " + ", ".join(f"{p.get('ecosystem')}:{p.get('name')}" for p in it.packages[:12]))
            if it.modules:
                lines.append("Named API: " + ", ".join(it.modules[:12]))
            for label, val in (("Conditions", "; ".join(c for c in it.conditions if c)), ("Impact", it.impact),
                               ("Remedy", it.remedy)):
                if val:
                    lines.append(f"{label}: {val[:800]}")
            if it.addresses:
                lines.append(f"Addresses listed: {len(it.addresses)}")
            if it.loss_usd:
                lines.append(f"Loss (USD): {it.loss_usd:,.0f}")
            if it.stats.get("bound"):
                b = it.stats["bound"]
                lines.append(f"Published loss bound: {b.get('value')} (method: {b.get('method')})")
            out.append("\n".join(lines))
        return "\n\n".join(out)

    def digest(self) -> str:
        return hashlib.sha256(self.data()).hexdigest()

    def edges(self) -> list[tuple[str, str, str, str]]:
        """Relations between items: (parent id, child id, edge category, label)."""
        out = []
        for it in self.items:
            for a in it.actors:
                out.append((it.id, a, "DERIVED", "attributed_to"))
            for r in it.related:
                if r != it.id:
                    out.append((it.id, r, "DERIVED", "related"))
        return out + list(self.links)


# ----------------------------------------------------------------- builders
def _apply(rec: Record, audience_for, default: list[str] | None) -> Record:
    """The record's audience, as ``audience_for`` decides it: a ``Policy`` (the relationships registry's, which also
    gives its TLP in effect and why each member reads it), any callable giving the audience, or none (``default``)."""
    if audience_for is None:
        rec.audience = default
    elif isinstance(audience_for, Policy):
        d = audience_for.decide(rec)
        rec.tlp, rec.audience, rec.decision = d.tlp, d.audience, d
    else:
        rec.audience = audience_for(rec)
    return rec


def records_from_items(items: list[Item], audience_for=None, prefix: str = "commons") -> list[Record]:
    """Group items by the source document they were drawn from."""
    groups: dict[str, list[Item]] = {}
    for it in items:
        p = it.provenance
        src = p.url or p.content_sha256
        groups.setdefault(f"{p.publisher}\0{src}", []).append(it)
    out = []
    for gkey, its in sorted(groups.items()):
        p = its[0].provenance
        publisher = p.publisher
        src = p.url or p.content_sha256
        kinds = sorted({i.kind for i in its})
        kind = max(kinds, key=lambda k: sum(1 for i in its if i.kind == k))
        title = its[0].title if len(its) == 1 else f"{publisher}: {len(its)} {kind} records"
        key = f"{prefix}-{_slug(kind, 16)}-{_slug(publisher, 24)}-{hashlib.sha256(src.encode()).hexdigest()[:10]}"
        rec = Record(key=key, title=title, kind=kind, publisher=publisher, tlp=_tlp(i.provenance.tlp for i in its),
                     items=sorted(its, key=lambda i: i.id),
                     source={"url": p.url, "fetched_at": p.fetched_at, "sha256": p.content_sha256,
                             "published_at": p.published_at, "source_kind": p.source_kind})
        out.append(_apply(rec, audience_for, None))
    return out


def strongest_band(signals: list[dict]) -> str | None:
    """The strongest exposure band among a need's signals (``BANDS``), or None when none carries one."""
    order = [label for _, label in BANDS]
    return max((s["exposure_band"] for s in signals if s.get("exposure_band") in order), key=order.index, default=None)


def need_item(n: dict) -> Item:
    """A disclosed need as a shared item: the question and how many organizations share it, without who asked. Orrery's
    own bookkeeping (who published a result not on the list, each signal's contribution to the verification fund) is
    no part of it."""
    dem = n.get("requesters", [])
    shared = {**{k: v for k, v in n.items() if k not in ("unverified_by", "withdrawn_requesters")},
              "requesters": [{k: v for k, v in x.items() if k != "contribution"} for x in dem]}
    return Item(
        id=f"NEED:{n['id']}", kind="need", title=n.get("title") or n["id"], summary=n.get("question") or "",
        provenance=Provenance("community", "Orrery community", None, "", sha256_text(json.dumps(shared, sort_keys=True)),
                              tlp=need_tlp(n), extraction={"method": "disclosed need"}),
        targets=[n["target"]] if n.get("target") else [],
        stats={"need": n["id"], "status": n.get("status"), "question_type": n.get("question_type"),
               "evidence_needed": n.get("evidence_needed") or [],
               "institutions": sum(1 for x in dem if x.get("role") == "institution"),
               "supervisors": sum(1 for x in dem if x.get("role") == "supervisor"),
               # the verified result that answered it; counted partial results, which leave it open for the rest;
               # results from providers not on the trusted list leave it open
               "finding": n.get("finding"), "partly": list(n.get("partly") or []),
               "unverified_results": list(n.get("unverified") or [])},
    )


def need_record(n: dict, policy=None) -> Record:
    """A need disclosed above GREEN, as a record of its own, shared by ``policy`` (``audience_policy``) with the
    organizations it concerns; without a policy, with no one."""
    it = need_item(n)
    key = f"commons-need-{_slug(n['id'], 40)}-{hashlib.sha256(n['id'].encode()).hexdigest()[:8]}"
    rec = Record(key, it.title, "need", "Orrery community", it.provenance.tlp, [it],
                 {"source_kind": "community", "url": None, "fetched_at": None, "sha256": it.provenance.content_sha256},
                 [], links=[(it.id, n["finding"], "VERIFIED_BY", "answered_by")] if n.get("finding") else [])
    return _apply(rec, policy, [])


def community_records(community: dict, audience: list[str] | None = None, policy=None,
                      trusted: list[dict] | None = None) -> list[Record]:
    """The disclosed information needs (how many organizations share each, without who asked) and the
    verifier directory, for the community's members (``audience``; None = every member). Each directory entry says
    what the provider declares it covers and, from the trusted verifier list (``trusted``), the targets its results
    count as verified for, since when.

    A need disclosed CLEAR or GREEN is in the one record of open needs; a need disclosed above GREEN is a
    record of its own, which ``policy`` shares with the organizations it concerns (its askers and the
    providers that cover its target, ``audience_policy``)."""
    from .trusted import for_verifier

    needs, links, restricted = [], [], []
    for n in community.get("needs", []):
        if TLP.need_to_know(need_tlp(n)):
            restricted.append(need_record(n, policy))
            continue
        it = need_item(n)
        needs.append(it)
        if n.get("finding"):
            links.append((it.id, n["finding"], "VERIFIED_BY", "answered_by"))
    verifiers = [Item(
        id=f"VERIFIER:{v['id']}", kind="verifier", title=v["name"],
        summary="Covers: " + "; ".join(m.get("name", "") for m in v.get("modules", [])),
        provenance=Provenance("community", "Orrery community", None, "",
                              sha256_text(json.dumps({**{k: v.get(k) for k in ("id", "name", "modules", "methods")},
                                                      "trusted": for_verifier(trusted or [], v["id"])}, sort_keys=True)),
                              tlp="GREEN", extraction={"method": "verifier directory"}),
        targets=sorted({m["target"] for m in v.get("modules", []) if m.get("target")}),
        stats={"verifier": v["id"], "methods": v.get("methods") or [], "modules": v.get("modules") or [],
               "trusted": for_verifier(trusted or [], v["id"])},
    ) for v in community.get("verifiers", [])]
    src = {"source_kind": "community", "url": None, "fetched_at": None,
           "sha256": sha256_text(json.dumps([to_dict(i) for i in needs + verifiers], sort_keys=True))}
    directory = [Record("commons-needs", "Disclosed information needs", "need", "Orrery community", "GREEN", needs, src,
                        audience, links=links),
                 Record("commons-verifiers", "Verifier directory", "verifier", "Orrery community", "GREEN", verifiers, src,
                        audience)]
    if isinstance(policy, Policy):  # the relationships decide them too; "every member" is this community's
        for rec in directory:
            d = policy.decide(rec)
            if d.audience is None and audience is not None:
                d.audience = sorted(audience)
            rec.tlp, rec.audience, rec.decision = d.tlp, d.audience, d
    return [*directory, *restricted]


def finding_item(f: dict) -> Item:
    """A verifier's structured result as a shared item. Of its evidence only public links are shared: the
    provider's own files are cited by their SHA-256 (``disclosure.commitments``), never by path and line. It carries
    whether it was verified when published (its provider on the trusted verifier list for its target,
    ``trusted.verdict``): one not on the list is read as its provider's own result, not counted as verification."""
    from .trusted import verified

    return Item(
        id=f["id"], kind="finding", title=f["title"],
        summary=("Withdrawn or superseded; kept for history. " if f.get("withdrawal") else "") + f["summary"],
        provenance=Provenance("community", f["verifier_name"], None, f["at"], sha256_text(json.dumps(f, sort_keys=True)),
                              published_at=f["at"][:10], tlp=f.get("tlp", "GREEN"),
                              extraction={"method": "structured submission", "methods": f.get("methods")}),
        severity={"issue-found": "high", "partial": "medium"}.get(f["result"], "low"),
        targets=[f["target"]], addresses=[a.lower() for a in f.get("addresses") or []],
        conditions=[f.get("scope") or ""], impact=f.get("impact") or "", remedy=f.get("remedy") or "",
        stats={"result": f["result"], "request": f.get("request_id"), "evidence": public_evidence(f.get("evidence")),
               "bound": f.get("bound"), "verifier": f.get("verifier_id"), "disclosure": public_disclosure(f.get("disclosure")),
               "indicators": list(f.get("indicators") or []), "verified": verified(f),
               "verification": f["verification"], "withdrawal": f.get("withdrawal"), "supersedes": f.get("supersedes")},
    )


def shared_item(d: dict) -> Item:
    """Another shared item (an incident report, an IoC set) as published to the community."""
    return Item(
        id=d["id"], kind=d.get("kind", "incident"), title=d["title"], summary=d["summary"],
        provenance=Provenance("community", d.get("publisher") or d.get("verifier_name") or "community", None, d["at"],
                              sha256_text(json.dumps(d, sort_keys=True)), published_at=d["at"][:10], tlp=d.get("tlp", "GREEN"),
                              extraction={"method": "structured submission", "methods": d.get("methods"),
                                          "verified_by": d.get("verifier_name")}),
        severity=d.get("severity"), targets=list(d.get("targets") or []),
        addresses=[a.lower() for a in d.get("addresses") or []], conditions=list(d.get("conditions") or []),
        techniques=list(d.get("techniques") or []), date=d["at"][:10],
    )


def report_shared_item(r: dict) -> Item:
    """A member's published incident report or advisory, as a shared item (with its named recipients, and the embargo
    it was published under, the one record that embargo releases: ``relationships.Policy.in_effect``)."""
    it = shared_item(r)
    it.stats = {"audience_ids": list(r.get("audience_ids") or []), "publisher_org": r.get("org"),
                "report_kind": r.get("report_kind"), "disclosure": r.get("disclosure"),
                "indicators": list(r.get("indicators") or []), "embargo": r.get("embargo")}
    return it


def audience_policy(community: dict, members: list[str], member_of: dict[str, str], *, relationships: list[dict],
                    community_members: list[str] | None = None, dependents=None, concerns=None,
                    now: float | None = None) -> Policy:
    """Use the relationships registry to decide the recipients of each record, route response and live event
    (``viewer.py``, ``relationships``: its records, checked;
    ``relationships.Policy``). As shipped (``app/data/relationships.yaml``):

    * **CLEAR, GREEN**: every member (Member of the community). What members themselves published goes to the
      members of this community (``community_members``), not to members of other communities that share the same
      platform (the head-to-head scenarios each have their own).
    * **AMBER** (need-to-know): only the organizations the record concerns: those that depend on any of its targets
      (Depends on: ``dependents(target)``, the organizations whose components depend on it); for a provider's result,
      the organizations that asked for the need it answers (Asked); for a disclosed need, the providers that cover its
      target (Answers for); the record's named recipients (Named recipient); and the member that published it.
    * **AMBER+STRICT, RED**: only the named recipients: a result's provider and the organizations that asked for it;
      a report's named recipients (which include its publisher); a need's askers and the providers that cover its
      target.
    * A TLP that is not a TLP 2.0 label counts as RED (``tlp.level``).

    Relationships an administrator adds carry records between the parties they list (supervisor of, audit
    engagement), and an embargo releases an AMBER+STRICT record as GREEN at its date. A record from a source that
    concerns some members only (``concerns``: source id -> those members) reaches them alone.

    ``member_of`` maps community ids (organizations, the providers that are an organization's side) to the principals
    the backend shares with (``organization:<alias>``: every member acting for it); whoever has none (a sample member,
    a sample provider) receives nothing."""
    return Policy(relationships, community, members, member_of, community_members=community_members,
                  dependents=dependents, concerns=concerns, now=now)
