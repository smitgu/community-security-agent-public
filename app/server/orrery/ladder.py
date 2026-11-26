"""Where existing standards stop, for one assessment or chokepoint: the ladder.

``ladder`` places one assessment (or chokepoint) on a ladder of six rungs. The
lower rungs are what standard records already carry (a published advisory, a
supplier's VEX statement, an SBOM or lockfile); the upper rungs are what only
the user's context and other parties' verified answers can supply. Each rung
says which standard applies, whether a record exists, and what it says, so a
reader can see that the standards are used, not replaced, and where they end.
Each rung's ``refs`` name what it rests on, for the screen to open: a URL, a
record id, a file line, ``component:<id>``, a chokepoint id, ``action:vex`` or
``action:playbook`` (a document drafted for this assessment) and ``export:vex``
(the organization's CSAF VEX).
"""
from __future__ import annotations

from risk_triage.model import Assessment, Chokepoint, Component, Item, OrgContext

PRESENT, ABSENT, GENERATED, NA, MISSING = "present", "absent", "generated", "n/a", "missing"


def _rung(level: int, name: str, standard: str, status: str, detail: str, refs: list | None = None) -> dict:
    refs = list(dict.fromkeys(r for r in refs or [] if r))  # no empty or repeated refs
    return {"level": level, "name": name, "standard": standard, "status": status, "detail": detail, "refs": refs}


def names_record(item_id: str | None) -> bool:
    """Whether a finding's ``item_id`` names a record. A finding that rests on the organization's files alone has
    none: the agent gives it ``agent:<title>`` (``agent_triage.findings_to_assessments``), which is no record id."""
    return bool(item_id) and not str(item_id).startswith("agent:")


def vex_for(it: Item, c: Component | None, items: dict[str, Item]) -> list[dict]:
    if it.kind != "advisory" or not c:
        return []
    ids = {it.id.upper()} | {str(a).upper() for a in it.stats.get("aliases", [])}
    out = []
    for vx in items.values():
        if vx.kind != "vex" or str(vx.stats.get("vuln", "")).upper() not in ids:
            continue
        for st in vx.stats.get("statements", []):
            if any(p.name == st.get("name") for p in c.packages):
                out.append({"by": vx.provenance.publisher, "format": vx.stats.get("format"), "item": vx.id, **st})
    return out


def vex_status(applicability: str) -> str:
    """The VEX status of an applicability state: confirmed is known_affected, ruled out known_not_affected."""
    return {"confirmed": "known_affected", "ruled_out": "known_not_affected"}.get(applicability, "under_investigation")


def own_vex_status(a: Assessment) -> str:
    return vex_status(a.applicability)


def ladder(a: Assessment, it: Item | None, org: OrgContext, items: dict[str, Item], chokes: list[Chokepoint]) -> list[dict]:
    c = org.component(a.component_id)
    rungs = []
    # 1. public record
    if it is None and not names_record(a.item_id):
        rungs.append(_rung(1, "Public record", "—", ABSENT, "this finding rests on your files"))
    elif it is None:
        rungs.append(_rung(1, "Public record", "—", ABSENT, f"{a.item_id} is no longer in the store"))
    elif it.kind == "advisory":
        cwe = ", ".join(it.stats.get("cwe", []))
        via = "CVE / GHSA via OSV" if it.provenance.publisher.startswith("OSV") else it.provenance.publisher
        rungs.append(_rung(1, "Public record", via, PRESENT,
                           f"{it.id}{' (' + ', '.join(it.stats.get('aliases', [])) + ')' if it.stats.get('aliases') else ''}"
                           f"{' · ' + cwe if cwe else ''} · published {it.date or '?'}", [it.id, it.provenance.url]))
    elif it.kind == "technique":
        rungs.append(_rung(1, "Public record", it.provenance.publisher, PRESENT, f"{it.id} {it.title}",
                           [it.id, it.provenance.url]))
    elif it.kind == "incident-class":
        rungs.append(_rung(1, "Public record", "incident datasets (DeFiLlama)", PRESENT, it.summary[:220], [it.id, it.provenance.url]))
    elif it.kind in ("finding", "report"):
        rungs.append(_rung(1, "Shared record", it.provenance.extraction.get("format") or "community finding", PRESENT,
                           f"{it.title} — by {it.provenance.publisher}", [it.id]))
    else:
        rungs.append(_rung(1, "Public record", it.kind, PRESENT, it.title, [it.id, it.provenance.url]))
    # 2. supplier statement
    if it is not None and it.kind == "advisory":
        vex = vex_for(it, c, items)
        if vex:
            v = vex[0]
            rungs.append(_rung(2, "Supplier statement", f"{v['format']}", PRESENT,
                               f"{v['by']}: {v['product']} is {v['status']}" + (f" — {v['justification']}" if v.get("justification") else ""),
                               [v["item"]]))
        else:
            rungs.append(_rung(2, "Supplier statement", "CSAF VEX / CycloneDX VEX", ABSENT,
                               "no supplier VEX was published or uploaded for these packages and this vulnerability"))
    else:
        rungs.append(_rung(2, "Supplier statement", "CSAF VEX / CycloneDX VEX", NA,
                           "VEX speaks about known vulnerabilities in a product; this is a failure pattern with no vulnerability id"))
    # 3. your configuration
    cfg = [e for e in a.evidence if e.kind == "file" and e.origin == "mechanical"]
    if cfg:
        rungs.append(_rung(3, "Your configuration", "lockfile / manifest / compose / SBOM", PRESENT,
                           "; ".join(f"{e.ref}" for e in cfg[:3]), [e.ref for e in cfg[:3]]))
    else:
        quoted = [e for e in a.evidence if e.kind == "file" and e.origin == "quoted"]
        rungs.append(_rung(3, "Your configuration", "your code and documents", PRESENT if quoted else ABSENT,
                           ("quoted from " + "; ".join(e.ref for e in quoted[:3])) if quoted else "no file evidence",
                           [e.ref for e in quoted[:3]]))
    # 4. your exposure, value and controls
    if c:
        vb = (c.value_basis or {}).get("status", "missing")
        ctl = [x.name for x in c.controls]
        detail = f"exposure {c.exposure}; value {'~$' + format(int(c.value_at_risk_usd), ',') if c.value_at_risk_usd else 'unknown'} ({vb})"
        detail += f"; controls: {', '.join(ctl[:3])}" if ctl else "; no controls on record"
        rungs.append(_rung(4, "Your exposure, value and controls", "OSCAL SSP (not uploaded) / your documents", PRESENT, detail,
                           [f"component:{c.id}"]))
    # 5. your answer in standard form: the documents drafted for this assessment, and the organization's whole VEX
    drafts = [f"action:{t}" for t in ("vex", "playbook") if any(x.get("type") == t for x in a.actions)]
    if it is not None and it.kind == "advisory":
        rungs.append(_rung(5, "Your answer, in standard form", "CSAF VEX (generated)", GENERATED,
                           f"{own_vex_status(a)}" + (f" — {a.downgrade_reason}" if a.downgrade_reason else ""),
                           drafts + ["export:vex"]))
    else:
        rungs.append(_rung(5, "Your answer, in standard form", "STIX Note / CACAO (generated)", GENERATED,
                           f"state {a.applicability}; no VEX status exists for a pattern without a vulnerability id", drafts))
    # 6. above the standards
    open_q = list(a.unconfirmed[:3])
    cps = [cp for cp in chokes if c and any(x.get("component") == c.id for x in cp.exposures)]
    for cp in cps[:2]:
        open_q.append(f"{cp.title.split(' — ')[0]}: loss bound {_bound_words(cp.loss_bound or {})}")
    rungs.append(_rung(6, "Above the standards",
                       "Orrery: applicability and priority · candidates: information requirements, loss bounds",
                       MISSING if open_q else PRESENT,
                       f"{a.priority} within your checking budget ({a.applicability}); still open: "
                       + ("; ".join(open_q) if open_q else "nothing"), [cp.id for cp in cps[:2]]))
    return rungs


def _bound_words(lb: dict) -> str:
    """A chokepoint's loss bound, in words: counted and declared by its provider (first party), verified by another
    party, or with no basis."""
    if lb.get("status") != "verified":
        return "has no basis"
    return f"counted, declared by {lb.get('by')} (first party)" if lb.get("first_party") else f"verified by {lb.get('by')}"


def ladder_for_chokepoint(cp: Chokepoint, org: OrgContext, items: dict[str, Item]) -> list[dict]:
    rungs = []
    inc = [items[i] for i in cp.pressure if i in items]
    rungs.append(_rung(1, "Public record", "incident datasets / advisories", PRESENT if inc else ABSENT,
                       "; ".join(i.title for i in inc[:3]) or "no public record on this dependency", [i.id for i in inc[:3]]))
    rungs.append(_rung(2, "Supplier statement", "CSAF VEX / CycloneDX VEX", NA,
                       "VEX has no field for 'what a customer can lose through this service' — no supplier publishes this"))
    grounded = [x for x in cp.exposures if x.get("support") in ("verified", "parsed", "supported")]
    rungs.append(_rung(3, "Your configuration", "code / config / SBOM", PRESENT if grounded else ABSENT,
                       "; ".join(f"{x['name']} → {x['relation']} ({x['support']})" for x in cp.exposures[:3]),
                       [f"component:{x['component']}" for x in cp.exposures[:3] if x.get("component")]
                       + [x["evidence"] for x in cp.exposures[:3] if x.get("evidence")]))
    unknown_sbom = [u for u in cp.uncertainty if "unknown" in u.lower() or "outside" in u.lower()]
    rungs.append(_rung(4, "Where your knowledge stops", "CycloneDX compositions (unknown) / your documents", PRESENT,
                       "; ".join(unknown_sbom[:2]) or "; ".join(cp.uncertainty[:2])))
    lb = cp.loss_bound or {}
    rungs.append(_rung(5, "Verified answer from someone who can know", "in-toto statement / OSCAL assessment result",
                       PRESENT if lb.get("status") == "verified" else MISSING,
                       f"bound {lb.get('value')} — {lb.get('by')}"
                       + (" (counted: its provider's own declaration about what it operates or maintains)"
                          if lb.get("first_party") else "") if lb.get("status") == "verified" else
                       "no one on the community's trusted verifier list has shared a bound; publish a request so "
                       "verifiers can answer it",
                       [lb.get("item")] if lb.get("status") == "verified" else []))
    counted = sum(1 for v in cp.verified_by if v.get("verified"))
    rungs.append(_rung(6, "Above the standards", "candidates: information requirement → question-bound answer → loss bound",
                       PRESENT, f"chokepoint score {cp.score:.3f}; {len(cp.verified_by)} verification result(s) on record, "
                                f"{counted} from verifiers on the community's trusted list",
                       [v.get("id") for v in cp.verified_by]))
    return rungs
