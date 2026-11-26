"""A supervisor's view: the institutions it supervises, the incident reports and advisories that reached it from them,
consolidated by what they are about, de-identified figures across them, and the consolidation its agent writes.

The institutions are the from-parties of its links of a relationship in force that grants it ``aggregates``
(``relationships.granted``; *Supervisor of*, which also carries their AMBER+STRICT reports to it and asks for receipts),
never organizations its profile names. The reports are those the relationships carry to it from them, shown as any
route shows a need-to-know record once the backend confirms the share (``viewer.Viewer.may_see``). A share still
pending contributes to the waiting count. The figures are ``aggregates.py``'s,
across those institutions, with no count below the threshold. The agent's task names the institutions and the reports
by number, not by name or record id (what leaves for the model provider is what the consolidation needs); its answer
is read back to them for the supervisor.
"""
from __future__ import annotations

import json
import time

from risk_triage.sources import now_iso

from . import aggregates, relationships
from . import tlp as TLP


def institutions(S, oid: str, now: float | None = None) -> list[dict]:
    """The institutions organization ``oid`` supervises now, each with the relationship that grants it."""
    seen: dict[str, dict] = {}
    for r, party in relationships.granted(S.registry.relationships.all(), oid, "aggregates", now):
        seen.setdefault(party, {"id": party, "name": S.org_name(party) or party, "relationships": []})
        if r["name"] not in seen[party]["relationships"]:
            seen[party]["relationships"].append(r["name"])
    return sorted(seen.values(), key=lambda x: x["name"])


def reports(S, oid: str, supervised: list[dict], *, check_share: bool = True) -> tuple[list[dict], int]:
    """The reports and advisories from the supervised institutions that ``oid`` may read, newest first, and how many
    more that are waiting to be shared with it."""
    from .viewer import Viewer

    from_ = {x["id"]: x["name"] for x in supervised}
    see = Viewer(S, {"org": oid})
    R = S.resolver()
    out, waiting = [], 0
    for r in S.community.read().get("reports") or []:
        if r.get("org") not in from_:
            continue
        if not see.may_see(r["id"], r.get("tlp"), check_share=False):
            continue
        if check_share and not see.may_see(r["id"], r.get("tlp")):
            waiting += 1
            continue
        target = (r.get("targets") or [""])[0]
        out.append({"id": r["id"], "title": r.get("title"), "at": r.get("at"), "tlp": TLP.level(r.get("tlp")),
                    "institution": from_[r["org"]], "kind": r.get("report_kind"), "severity": r.get("severity"),
                    "target": target, "targetName": R.name(target) if target else None,
                    "summary": str(r.get("summary") or "")[:800]})
    out.sort(key=lambda x: x.get("at") or "", reverse=True)
    return out, waiting


def consolidated(rows: list[dict]) -> list[dict]:
    """The reports grouped by what they are about: each group with the institutions behind it and its span."""
    groups: dict[str, dict] = {}
    for x in rows:
        g = groups.setdefault(x["target"] or "", {"target": x["target"] or None, "name": x["targetName"] or "no target named",
                                                  "institutions": [], "reports": []})
        g["reports"].append(x)
        if x["institution"] not in g["institutions"]:
            g["institutions"].append(x["institution"])
    out = []
    for g in groups.values():
        times = sorted(r["at"] for r in g["reports"] if r.get("at"))
        out.append({**g, "first": times[0] if times else None, "last": times[-1] if times else None,
                    "across": len(g["institutions"]) > 1})
    return sorted(out, key=lambda g: (not g["across"], -(len(g["reports"])), g["name"]))


def view(S, oid: str, *, check_share: bool = True) -> dict:
    from .trial_results import hides_reply

    sup = institutions(S, oid)
    rows, waiting = reports(S, oid, sup, check_share=check_share)
    consolidation = (S.orgs.doc(oid, "supervision").read() or {}).get("consolidation")
    if consolidation:
        consolidation = {key: value for key, value in consolidation.items() if not hides_reply(S, value)} or None
    return {"institutions": sup, "groups": consolidated(rows), "reports": len(rows), "waiting": waiting,
            "figures": aggregates.figures(S, [x["id"] for x in sup]),
            "consolidation": consolidation}


# ------------------------------------------------------------------ the supervisor's agent: consolidation
SHAPE = """Final answer, one JSON object:
{"systemic": "<what is systemic across the institutions, if anything, in two sentences>",
 "observations": [{"about": "<the target id of a group, or none>", "reports": ["<report labels of that group: R1, R2>"],
                   "common": "<what the reports have in common>",
                   "ask": "<what to ask or require of the institutions concerned>", "severity": "high|medium|low"}]}
Never pass one institution's details to another: an observation is addressed to the institutions it concerns."""


def labels(groups: list[dict]) -> tuple[dict[str, str], dict[str, str]]:
    """What the agent's task names instead of who: each institution as "Institution n" and each report as "Rn" (its id
    names its publisher), in the order of the groups; the supervisor reads the names back on its screen."""
    inst: dict[str, str] = {}
    reps: dict[str, str] = {}
    for g in groups:
        for r in g["reports"]:
            inst.setdefault(r["institution"], f"Institution {len(inst) + 1}")
            reps.setdefault(r["id"], f"R{len(reps) + 1}")
    return inst, reps


def task(name: str, sup: list[dict], groups: list[dict]) -> str:
    inst, reps = labels(groups)
    slim = [{"about": g["target"] or "none", "name": g["name"], "institutions": [inst[x] for x in g["institutions"]],
             "reports": [{"report": reps[r["id"]], "institution": inst[r["institution"]],
                          **{k: r[k] for k in ("at", "tlp", "kind", "severity", "title", "summary")}}
                         for r in g["reports"]]} for g in groups]
    return (f"{name} supervises {len(sup)} institutions in this community (named here by number). These incident reports "
            f"and advisories reached it from them, grouped by what they are about:\n"
            f"{json.dumps(slim, ensure_ascii=False, indent=1)[:24000]}\n"
            f"Consolidate them: what is common across institutions, what is systemic (one dependency behind several), and "
            f"what to ask or require of the institutions concerned.\n\n{SHAPE}")


def check(final, groups: list[dict]) -> list[str]:
    _, reps = labels(groups)
    given = set(reps.values())
    abouts = {g["target"] or "none" for g in groups}
    problems = []
    for i, o in enumerate((final or {}).get("observations") or [] if isinstance(final, dict) else []):
        if not isinstance(o, dict):
            problems.append(f"observations[{i}]: an object")
            continue
        if str(o.get("about") or "none") not in abouts:
            problems.append(f"observations[{i}]: about {o.get('about')!r} is none of the groups: {', '.join(sorted(abouts))}")
        unknown = [x for x in o.get("reports") or [] if x not in given]
        if unknown or not o.get("reports"):
            problems.append(f"observations[{i}]: name the reports it rests on (R1, R2, ...), from the groups given"
                            + (f" (not given: {', '.join(map(str, unknown))})" if unknown else ""))
    return problems


def consolidate(member, name: str, sup: list[dict], groups: list[dict], on_event=None) -> dict:
    """The consolidation, by the supervisor's agent (``orrery-supervision``), checked: an observation that names a
    report or a group that was not given goes back to the agent once, and one still wrong is listed as dropped. The
    agent's task names the institutions and the reports by number (``labels``); what it gave is read back to them."""
    t0 = time.time()
    out = member.run("orrery.supervision", task(name, sup, groups), purpose="supervision", on_event=on_event,
                     review=lambda final: check(final, groups))
    final = out["final"] if isinstance(out["final"], dict) else {"systemic": str(out["final"]), "observations": []}
    inst, reps = labels(groups)
    back = {v: k for k, v in reps.items()}
    names = {v: k for k, v in inst.items()}

    def named(text) -> str:  # the institutions by name again, for the supervisor's own screen
        text = str(text or "")
        for label, who in sorted(names.items(), key=lambda x: -len(x[0])):
            text = text.replace(label, who)
        return text

    abouts = {g["target"] or "none" for g in groups}
    kept, dropped = [], []
    for o in final.get("observations") or []:
        ok = isinstance(o, dict) and str(o.get("about") or "none") in abouts and o.get("reports") \
            and all(x in back for x in o["reports"])
        if ok:
            kept.append({"about": str(o.get("about") or "none"), "reports": [back[x] for x in o["reports"]],
                         "common": named(o.get("common"))[:800], "ask": named(o.get("ask"))[:800],
                         "severity": o.get("severity") if o.get("severity") in ("high", "medium", "low") else "medium"})
        else:
            dropped.append({"about": (o or {}).get("about") if isinstance(o, dict) else None,
                            "why": "it names a report or a group that was not given"})
    return {"systemic": named(final.get("systemic"))[:800], "observations": kept, "dropped": dropped,
            "reports": sorted(reps), "at": now_iso(), "seconds": round(time.time() - t0, 1), "llm": member.model}
