"""Data model of the triage method.

The model keeps three things apart that a plain agent tends to blend:

* what an external item says (``Item``, with its ``Provenance``),
* what is known about the user (``OrgContext``: components, dependencies,
  controls, each fact carrying the evidence it came from and how it was obtained),
* the relation between the two (``Assessment``), whose ``applicability`` is one
  of four states. Only mechanical evidence or a user's confirmation makes a
  relation ``confirmed``; a language-model mapping is at most ``assumed``.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass, field
from typing import Literal

Applicability = Literal["confirmed", "assumed", "ruled_out", "insufficient"]
FactOrigin = Literal["declared", "mechanical", "quoted", "inferred"]
# declared   - the user stated it (e.g. confirmed in the UI)
# mechanical - parsed from a file (manifest, lockfile, address, config)
# quoted     - a model extracted it and the quoted text was found in the file
# inferred   - a model extracted it without a verifiable quote


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8", "replace")).hexdigest()


@dataclass
class Provenance:
    source_kind: str  # feed | advisory-db | upload | community | user
    publisher: str
    url: str | None
    fetched_at: str
    content_sha256: str
    published_at: str | None = None
    tlp: str = "CLEAR"
    extraction: dict = field(default_factory=lambda: {"method": "mechanical"})
    corroborations: list[str] = field(default_factory=list)


@dataclass
class Evidence:
    kind: str  # file | url | chain | user | item
    ref: str  # "path:line", URL, tx hash, item id
    excerpt: str = ""
    origin: FactOrigin = "mechanical"


@dataclass
class PackageRef:
    ecosystem: str
    name: str
    version: str | None  # exact version when pinned or locked
    spec: str | None  # declared range, e.g. "^1.95.4"
    locked: bool
    file: str


@dataclass
class Control:
    name: str
    covers: list[str]
    evidence: list[Evidence]
    origin: FactOrigin = "quoted"


@dataclass
class Component:
    id: str
    name: str
    kind: str  # contract | service | wallet | worker | infra | process | vendor
    description: str = ""
    paths: list[str] = field(default_factory=list)
    exposure: str = "unknown"  # internet | internal | onchain | unknown
    holds_value: bool | None = None
    value_at_risk_usd: float | None = None
    irreversible: bool | None = None
    owner: str | None = None
    packages: list[PackageRef] = field(default_factory=list)
    addresses: list[str] = field(default_factory=list)
    depends_on: list[str] = field(default_factory=list)  # cluster ids
    controls: list[Control] = field(default_factory=list)
    unknowns: list[str] = field(default_factory=list)
    evidence: list[Evidence] = field(default_factory=list)
    origin: FactOrigin = "quoted"
    # how the value figure is known: {"status": stated | unsupported | missing, "ref", "excerpt"}
    value_basis: dict = field(default_factory=dict)


Support = Literal["verified", "parsed", "supported", "unsupported", "inferred"]
# verified    - a party attested it (a reviewer or a shared verification result)
# parsed      - read mechanically from code or configuration
# supported   - a quoted passage names both the component and the dependency
# unsupported - a quote exists, but it does not connect the two
# inferred    - no quote at all


@dataclass
class Dependency:
    component: str
    target: str  # cluster id on the globe, or a free-form external service
    relation: str  # calls | holds | prices-from | bridges-via | settles-via | rpc
    evidence: list[Evidence]
    origin: FactOrigin
    support: str = ""  # Support, set by grounding.ground_org
    support_note: str = ""


@dataclass
class OrgContext:
    org_id: str
    name: str
    version: str
    components: list[Component]
    dependencies: list[Dependency]
    unknowns: list[str] = field(default_factory=list)
    files: list[str] = field(default_factory=list)
    extraction: dict = field(default_factory=dict)

    def component(self, cid: str) -> Component | None:
        return next((c for c in self.components if c.id == cid), None)


@dataclass
class Item:
    """One piece of external information: advisory, incident class, technique,
    IoC set, or a structured finding shared by the community."""

    id: str
    kind: str  # advisory | incident-class | incident | technique | ioc | finding | actor
    title: str
    summary: str
    provenance: Provenance
    severity: str | None = None  # critical | high | medium | low
    targets: list[str] = field(default_factory=list)  # cluster ids
    packages: list[dict] = field(default_factory=list)  # {ecosystem, name, ranges:[{introduced, fixed}]}
    modules: list[str] = field(default_factory=list)  # identifiers named by the advisory
    addresses: list[str] = field(default_factory=list)
    conditions: list[str] = field(default_factory=list)
    impact: str = ""
    remedy: str = ""
    techniques: list[str] = field(default_factory=list)
    actors: list[str] = field(default_factory=list)
    related: list[str] = field(default_factory=list)
    date: str | None = None
    loss_usd: float | None = None
    stats: dict = field(default_factory=dict)


@dataclass
class Assessment:
    id: str
    item_id: str
    component_id: str
    title: str
    applicability: Applicability
    because: list[str]
    evidence: list[Evidence]
    unconfirmed: list[str]
    general_importance: float  # 0..1, independent of this user
    user_need: float  # 0..1, need for this user's check or decision
    priority: str  # P1 | P2 | P3 | watch | downgraded
    whom_to_ask: str = ""
    decision: str = ""
    actions: list[dict] = field(default_factory=list)
    downgrade_reason: str | None = None
    review: dict | None = None  # {status, reason_code, note, by: {sub, name}, at}: the team's decision now
    merged: list[str] = field(default_factory=list)
    # kept with the organization's analysis: when it first had this finding (its act-by counts from then), the
    # targeted triage of new records that wrote it ({at, records}; None when the full analysis did), and what the
    # agent gave it before the team's review ({applicability, priority, downgrade_reason})
    seen_at: str | None = None
    targeted: dict | None = None
    assessed: dict | None = None


@dataclass
class Chokepoint:
    id: str
    target: str  # component id or cluster id
    target_kind: str  # component | dependency
    title: str
    blast_radius: float
    irreversible: bool
    uncertainty: list[str]
    pressure: list[str]  # item ids of related threats
    score: float
    question: str
    evidence_needed: list[str]
    who_can_verify: str
    related_assessments: list[str] = field(default_factory=list)
    verified_by: list[dict] = field(default_factory=list)
    exposures: list[dict] = field(default_factory=list)  # per dependent: relation, support, value and its basis
    loss_bound: dict = field(default_factory=dict)  # {"status": "verified" | "missing", ...}


def to_dict(obj) -> dict:
    return json.loads(json.dumps(asdict(obj), default=str))


def item_from_dict(d: dict) -> Item:
    """Inverse of ``to_dict`` for an ``Item``."""
    d = dict(d)
    d["provenance"] = Provenance(**d["provenance"])
    return Item(**d)


def org_from_dict(d: dict) -> OrgContext:
    """Inverse of ``to_dict`` for an ``OrgContext``."""
    ev = lambda xs: [Evidence(**e) for e in xs or []]
    comps = []
    for c in d.get("components", []):
        c = dict(c)
        c["packages"] = [PackageRef(**p) for p in c.get("packages", [])]
        c["controls"] = [Control(x["name"], x.get("covers", []), ev(x.get("evidence")), x.get("origin", "quoted")) for x in c.get("controls", [])]
        c["evidence"] = ev(c.get("evidence"))
        comps.append(Component(**c))
    deps = [Dependency(x["component"], x["target"], x["relation"], ev(x.get("evidence")), x.get("origin", "inferred"),
                       x.get("support", ""), x.get("support_note", "")) for x in d.get("dependencies", [])]
    return OrgContext(d["org_id"], d["name"], d["version"], comps, deps, d.get("unknowns", []), d.get("files", []), d.get("extraction", {}))
