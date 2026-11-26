"""Triage by the Orrery agent.

The agent reads the organization's files and the shared records through tools and
decides what applies, following the ``orrery-triage`` skill. This module only states
the task, runs the agent and turns its answer into the data the demo displays.
Turning the answer into data includes checking it against the files and the
records, so the reader sees how each claim is known:

* a quote is either found in the file (``quoted``) or marked as not found;
* a dependency is ``parsed`` when the files themselves link the component to the
  target (an address or host it uses), ``supported`` when a quote names both, and
  otherwise ``unsupported`` or ``inferred`` (see ``grounding``);
* a value figure is ``stated`` only when a file states it;
* a loss bound is ``verified`` only when the cited shared record publishes one and is a verified result (its
  verifier on the community's trusted verifier list for the target when it was published);
* a ``confirmed`` finding whose evidence cannot be found is shown as ``assumed``,
  with the reason (the README's rule: a model's guess never becomes confirmed).
"""
from __future__ import annotations

import copy
import re
import time
from collections.abc import Callable
from dataclasses import dataclass

from .agent import Agent
from .grounding import GROUNDED, ground_org
from .offers import actions_for
from .model import Assessment, Chokepoint, Component, Control, Dependency, Evidence, Item, OrgContext, sha256_text, to_dict
from .tools import TOOLS, Shared, Workspace, context
from .triage_answer import analysis_problems

DEFAULT_QUESTION = (
    "Does anything need action right now, within the hour? Then: which risks actually apply to this organization, "
    "what should it act on first and on what evidence, which reported items are ruled out, and what information is "
    "missing to judge the rest?"
)

FINAL_SHAPE = """Final answer, one JSON object:
{"answer": "<markdown answer to the question, with the basis for each claim>",
 "organization": {"name": str, "components": [{"id": "<short-slug>", "name": str,
     "kind": "contract|service|wallet|worker|infra|process", "description": str, "paths": ["<directory>"],
     "exposure": "internet|internal|onchain|unknown", "value_usd": number|null,
     "value_quote": {"ref": "path:line", "text": "<verbatim>"}|null, "irreversible": bool|null, "owner": str|null,
     "depends_on": [{"target": "<entity id from resolve, or a short name>", "relation": "calls|holds|prices-from|bridges-via|settles-via|rpc",
                     "quote": {"ref": "path:line", "text": "<verbatim>"}|null}],
     "controls": [{"name": str, "covers": [str], "quote": {"ref": "path:line", "text": "<verbatim>"}}],
     "unknowns": [str]}]},
 "findings": [{"title": str, "component": "<component id>", "records": ["<record ids this finding is about, the primary one first>"],
     "state": "confirmed|assumed|ruled_out|insufficient", "priority": "P1|P2|P3|watch",
     "because": [str], "evidence": [{"ref": "path:line or record id", "text": "<verbatim quote for files>"}],
     "unconfirmed": [str], "importance": 0..1, "need": 0..1, "decision": str, "whom_to_ask": str}],
 "chokepoints": [{"target": "<entity id>", "title": str, "question": str, "missing": [str], "evidence_needed": [str],
     "who_can_verify": str, "exposure": {"value_usd": number|null, "basis": "path:line or none"},
     "loss_bound": {"status": "verified|missing", "record": "<finding id>"|null}, "impact": 0..1,
     "threat_records": ["<record ids>"]}],
 "requests": [{"target": "<entity id>", "question": str, "public_question": "<same question without private details>",
     "evidence_needed": [str], "why": str}]}
Every chokepoint needs a request for the information that would settle it (here or through request_information).
Keep it compact: quoted "text" fragments of at most 120 characters (escape double quotes), and one finding for advisories
that are ruled out for the same reason on the same component (list all their ids in "records").
Include ruled-out items as findings with state "ruled_out" and the evidence that rules them out.
Do not state deadlines or time frames ("this week", "within 30 days"): when to act on each finding is derived by
Orrery from cited signals (exploitation listings, EPSS, incidents, the organization's remediation targets)."""


@dataclass
class TriageResult:
    org_version: str
    assessments: list[Assessment]
    chokepoints: list[Chokepoint]
    stats: dict
    llm_calls: list[dict]

    def to_json(self) -> dict:
        return {"orgVersion": self.org_version, "assessments": [to_dict(a) for a in self.assessments],
                "chokepoints": [to_dict(c) for c in self.chokepoints], "stats": self.stats, "llmCalls": self.llm_calls}


@dataclass
class AgentTriage:
    org: OrgContext
    result: TriageResult
    answer: str
    requests: list[dict]


def _slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", str(s).lower()).strip("-")[:48] or "x"


def _money(v: float | None) -> str:
    if v is None:
        return "?"
    return f"${v/1e6:,.1f}M" if v >= 1e6 else f"${v/1e3:,.0f}k" if v >= 1e3 else f"${v:,.0f}"


class _Checker:
    """Checks the agent's claims against the files and the shared records."""

    def __init__(self, ws: Workspace, items: dict[str, Item]):
        self.ws, self.items = ws, items

    def quote(self, q: dict | None, origin_ok: str = "quoted") -> Evidence | None:
        if not isinstance(q, dict):
            return None
        ref, text = str(q.get("ref") or ""), str(q.get("text") or "").strip()
        if not ref:
            return None
        if ref in self.items or not re.search(r":\d+$|\.\w+$", ref):
            return Evidence("item", ref, text[:240], "declared") if ref in self.items else None
        path = ref.rsplit(":", 1)[0] if re.search(r":\d+$", ref) else ref
        if not text:
            return Evidence("file", ref, "", "inferred")
        line = self.ws.index.contains(path, text)
        if line is None:
            # the agent may quote a fragment of a longer line, or the wrong line number
            first = re.split(r"\s{2,}|\n", text)[0][:80]
            line = self.ws.index.contains(path, first) if len(first) > 12 else None
        if line is None:
            return Evidence("file", ref, f"{text[:200]} (quote not found in the file)", "inferred")
        return Evidence("file", f"{path}:{line}", text[:240], origin_ok)

    def target(self, t: str) -> str:
        t = str(t or "").strip()
        if not t:
            return "ext:unknown"
        if self.ws.category_of(t) or t.startswith("ext:"):
            return t
        hits = self.ws.resolve_text(t)
        return hits[0] if hits else f"ext:{_slug(t)}"

    def parsed_link(self, target: str, comp_paths: list[str]) -> Evidence | None:
        """Evidence that the files themselves link the component to the target: an address
        or host resolving to it, used in the component's files or through a variable they read."""
        inside = lambda f: any(cp and (f == cp or f.startswith(cp.rstrip("/") + "/")) for cp in comp_paths)
        f = self.ws.facts
        for addr, hits in f.addresses.items():
            if self.ws.resolve_address(addr) == target:
                for h in hits:
                    if inside(h.file):
                        return h.evidence()
        for host, hits in f.hosts.items():
            if self.ws.resolve_host(host) == target:
                for h in hits:
                    if inside(h.file):
                        return h.evidence()
        for var, h in f.env_vars.items():
            val = h.text.split("=", 1)[-1].strip().strip("'\"")
            m = re.search(r"0x[0-9a-fA-F]{40}", val)
            hm = re.search(r"https?://([^/:\s]+)", val)
            hit = (m and self.ws.resolve_address(m.group(0).lower()) == target) or (hm and self.ws.resolve_host(hm.group(1).lower()) == target)
            if not hit:
                continue
            readers = [x for x in self.ws.index.search(rf"\b{re.escape(var)}\b", None, limit=10) if inside(x.file) and x.file != h.file]
            if readers:
                r = readers[0]
                return Evidence("file", f"{r.file}:{r.line}", f"{r.text.strip()[:160]} — {var} set in {h.file}:{h.line}", "mechanical")
        return None


def _quotes_in(final: dict):
    """Every (where, {ref, text}) the answer cites."""
    for ci, c in enumerate((final.get("organization") or {}).get("components") or []):
        if isinstance(c.get("value_quote"), dict):
            yield f"organization.components[{ci}] value of {c.get('id')}", c["value_quote"]
        for d in c.get("depends_on") or []:
            if isinstance(d.get("quote"), dict):
                yield f"organization.components[{ci}] dependency {c.get('id')} -> {d.get('target')}", d["quote"]
        for x in c.get("controls") or []:
            if isinstance(x.get("quote"), dict):
                yield f"organization.components[{ci}] control '{x.get('name')}'", x["quote"]
    for fi, f in enumerate(final.get("findings") or []):
        for e in f.get("evidence") or []:
            if isinstance(e, dict):
                yield f"findings[{fi}] '{str(f.get('title'))[:60]}'", e


RECORD_ID = re.compile(r"^(GHSA-|CVE-|MAL-|PYSEC-|ADT\d|INC:|HACK:|ACTOR:|IOC:|VEX:|finding:)")


def review_final(final, ws: Workspace, items: dict, seen: dict) -> list[str]:
    """Problems in a draft answer that the agent must fix: quotes not in the file, files cited
    but never read, unknown record ids, a verified bound no record publishes, advisories decided
    without searching the code."""
    if not isinstance(final, dict):
        return ["the final answer must be a JSON object in the requested shape"]
    problems: list[str] = []
    lines = seen.get("lines", {})
    for where, q in _quotes_in(final):
        ref, text = str(q.get("ref") or ""), str(q.get("text") or "").strip()
        if not ref:
            continue
        if ref in items:
            continue
        if RECORD_ID.match(ref):
            problems.append(f"{where}: unknown record id {ref}")
            continue
        path = re.sub(r":\d+(-\d+)?$", "", ref)
        if path not in ws.files:
            problems.append(f"{where}: cites {ref}, but there is no such file")
            continue
        if path not in lines:
            problems.append(f"{where}: cites {path}, which you have not read in this session")
            continue
        if text and ws.index.contains(path, text) is None:
            problems.append(f"{where}: the quote \"{text[:80]}\" is not in {path}")
    for fi, f in enumerate(final.get("findings") or []):
        for r in f.get("records") or []:
            if r not in items:
                problems.append(f"findings[{fi}] '{str(f.get('title'))[:60]}': unknown record id {r}")
    for ci, c in enumerate(final.get("chokepoints") or []):
        lb = c.get("loss_bound") or {}
        if lb.get("status") == "verified":
            rec = items.get(str(lb.get("record") or ""))
            if rec is None or not rec.stats.get("bound"):
                problems.append(f"chokepoints[{ci}] '{str(c.get('title'))[:60]}': loss_bound is 'verified' but record "
                                f"{lb.get('record')} publishes no bound")
            elif not rec.stats.get("verified"):
                problems.append(f"chokepoints[{ci}] '{str(c.get('title'))[:60]}': loss_bound is 'verified' but record "
                                f"{lb.get('record')} is a result not on the community's trusted verifier list for it: "
                                "report its bound as not counted, with no verified bound")
    read = seen.get("records", set())
    for fi, f in enumerate(final.get("findings") or []):
        adv = [r for r in f.get("records") or [] if items.get(r) is not None and items[r].kind == "advisory"]
        if adv and f.get("state") in ("confirmed", "ruled_out") and adv[0] not in read:
            problems.append(f"findings[{fi}] '{str(f.get('title'))[:60]}' decides {adv[0]} without reading its conditions; "
                            f"call advisory('{adv[0]}') and check them against the code")
    decided = [f for f in final.get("findings") or [] if any(items.get(r) is not None and items[r].kind == "advisory"
                                                              for r in f.get("records") or [])]
    if decided and not seen.get("searches"):
        problems.append(f"{len(decided)} advisory findings were decided without searching the code (search_code) "
                        "for the affected API; search, read the matches, then decide")
    return problems


PRIORITY_ORDER = {"P1": 0, "P2": 1, "P3": 2, "watch": 3, "downgraded": 4}


def findings_to_assessments(final: dict, items: dict[str, Item], comps: list[Component], chk: _Checker) -> list[Assessment]:
    """The answer's findings as assessments, each claim checked (``_Checker``): one per record and component."""
    assessments: list[Assessment] = []
    for n, f in enumerate(final.get("findings") or [], 1):
        if not isinstance(f, dict):
            continue
        state = f.get("state") if f.get("state") in ("confirmed", "assumed", "ruled_out", "insufficient") else "insufficient"
        recs = [r for r in f.get("records") or [] if r in items]
        evidence = [e for e in (chk.quote(x) for x in f.get("evidence") or []) if e]
        evidence += [Evidence("item", r, items[r].title[:200], "declared") for r in recs if all(e.ref != r for e in evidence)]
        unconfirmed = [str(u) for u in f.get("unconfirmed") or []]
        shown = [e for e in evidence if e.origin in ("quoted", "mechanical", "declared")]
        if state == "confirmed" and not any(e.kind == "file" and e.origin in ("quoted", "mechanical") for e in shown) \
                and not any(items[r].kind in ("finding", "ioc") for r in recs):
            state = "assumed"
            unconfirmed.insert(0, "the agent marked this confirmed, but none of its quoted evidence could be found in the files")
        cid = _slug(f.get("component") or "")
        comp = next((c for c in comps if c.id == cid), None) or next((c for c in comps if _slug(c.name) == cid), None)
        it = items.get(recs[0]) if recs else None
        prio = str(f.get("priority") or "watch")
        if state == "ruled_out":
            prio = "downgraded"
        elif prio not in ("P1", "P2", "P3", "watch"):
            prio = "watch"
        a = Assessment(
            id=f"A{n}", item_id=it.id if it else f"agent:{_slug(f.get('title'))}", component_id=comp.id if comp else cid,
            title=str(f.get("title") or "finding"), applicability=state,
            because=[str(b) for b in f.get("because") or []], evidence=evidence, unconfirmed=unconfirmed,
            general_importance=float(f.get("importance") or 0.5), user_need=float(f.get("need") or 0.5), priority=prio,
            whom_to_ask=str(f.get("whom_to_ask") or ""), decision=str(f.get("decision") or ""),
            downgrade_reason=("; ".join(str(b) for b in f.get("because") or [])[:400] or "ruled out") if state == "ruled_out" else None,
            merged=recs[1:])
        a.actions = actions_for(it, comp, state)
        assessments.append(a)
    # one finding per record and component: a revision that sends an item again replaces the earlier one
    assessments = list({(a.item_id, a.component_id): a for a in assessments}.values())
    assessments.sort(key=lambda a: (PRIORITY_ORDER.get(a.priority, 5), -a.user_need))
    return assessments


def run_agent_triage(llm, org_id: str, name: str, ws: Workspace, sh: Shared, *, question: str = DEFAULT_QUESTION,
                     on_event: Callable[[str, dict], None] | None = None, data: dict | None = None,
                     validate_answer: bool = False) -> AgentTriage:
    """Run the named triage agent and validate its answer against the organization's evidence."""
    t0 = time.time()
    c = context(ws, sh)
    requests = c.requests
    n_calls0 = len(getattr(llm, "calls", []) or [])
    details = copy.deepcopy(data or {})
    details["files"] = [{"path": p, "lines": t.count("\n") + 1} for p, t in sorted(ws.files.items())]
    task = f"Organization: {name}.\nQuestion: {question}\n\n{FINAL_SHAPE}"
    out = Agent(llm, "orrery.triage", tools=TOOLS, context=c, data=details, on_event=on_event,
                purpose="orrery").run(task, review=lambda final: review_final(final, ws, c.items, c.seen),
                                      validate=analysis_problems if validate_answer else None)
    final = out["final"] if isinstance(out["final"], dict) else {"answer": str(out["final"])}
    for r in final.get("requests") or []:
        if isinstance(r, dict) and r.get("question") and not any(x["question"] == r["question"] for x in requests):
            requests.append({"id": f"R{len(requests) + 1}", "target": str(r.get("target") or ""), "question": str(r["question"]),
                             "public_question": str(r.get("public_question") or r["question"]),
                             "evidence_needed": [str(x) for x in r.get("evidence_needed") or []], "why": str(r.get("why") or "")})
    items = c.items
    chk = _Checker(ws, items)

    # ---------------------------------------------------------------- organization
    comps: list[Component] = []
    deps: list[Dependency] = []
    seen_ids: set[str] = set()
    for c in (final.get("organization") or {}).get("components") or []:
        cid = _slug(c.get("id") or c.get("name"))
        while cid in seen_ids:
            cid += "-2"
        seen_ids.add(cid)
        paths = [str(p).rstrip("/") for p in c.get("paths") or [] if p]
        within = lambda f, ps=paths: any(f == p or f.startswith(p + "/") for p in ps)
        comp = Component(
            id=cid, name=str(c.get("name") or cid), kind=str(c.get("kind") or "service"), description=str(c.get("description") or ""),
            paths=paths, exposure=str(c.get("exposure") or "unknown"),
            holds_value=c.get("value_usd") is not None or None, value_at_risk_usd=c.get("value_usd"),
            irreversible=c.get("irreversible"), owner=c.get("owner"),
            packages=[p for p in ws.facts.packages if within(p.file)],
            addresses=[a for a, hs in ws.facts.addresses.items() if any(within(h.file) for h in hs)],
            unknowns=[str(u) for u in c.get("unknowns") or []], origin="quoted")
        for ctl in c.get("controls") or []:
            ev = chk.quote(ctl.get("quote"))
            comp.controls.append(Control(str(ctl.get("name")), [str(x) for x in ctl.get("covers") or []], [ev] if ev else [],
                                         ev.origin if ev else "inferred"))
        vq = chk.quote(c.get("value_quote"))
        if vq:
            comp.evidence.append(vq)
        for d in c.get("depends_on") or []:
            tgt = chk.target(d.get("target"))
            if any(x.component == cid and x.target == tgt for x in deps):
                continue
            ev = []
            mech = chk.parsed_link(tgt, paths)
            if mech:
                ev.append(mech)
            q = chk.quote(d.get("quote"))
            if q:
                ev.append(q)
            origin = "mechanical" if mech else (q.origin if q else "inferred")
            deps.append(Dependency(cid, tgt, str(d.get("relation") or "calls"), ev, origin))
            comp.depends_on.append(tgt)
        comps.append(comp)
    version = sha256_text("\n".join(f"{p}:{sha256_text(t)}" for p, t in sorted(ws.files.items())))[:16]
    org = OrgContext(org_id, (final.get("organization") or {}).get("name") or name, version, comps, deps, [],
                     sorted(ws.files), {"llm": getattr(llm, "name", None), "method": "agent", "skill": "orrery-triage"})
    ground_org(org, ws.index, ws.resolve_text, ws.name_of)

    assessments = findings_to_assessments(final, items, comps, chk)

    # ---------------------------------------------------------------- chokepoints
    chokepoints: list[Chokepoint] = []
    for n, c in enumerate(final.get("chokepoints") or [], 1):
        tgt = chk.target(c.get("target"))
        ds = [d for d in deps if d.target == tgt]
        exposures = []
        for d in ds:
            comp = org.component(d.component)
            if not comp:
                continue
            ev = next((e for e in d.evidence if e.origin in ("mechanical", "quoted")), d.evidence[0] if d.evidence else None)
            vb = comp.value_basis or {}
            exposures.append({"component": comp.id, "name": comp.name, "relation": d.relation, "support": d.support or "inferred",
                              "support_note": d.support_note, "evidence": ev.ref if ev else None,
                              "excerpt": ev.excerpt[:160] if ev else "", "value": comp.value_at_risk_usd,
                              "value_basis": vb.get("status", "missing"), "value_ref": vb.get("ref")})
        records = [it for it in items.values() if it.kind == "finding" and tgt in it.targets]
        lb_in = c.get("loss_bound") or {}
        rec = items.get(str(lb_in.get("record") or ""))
        if (lb_in.get("status") == "verified" and rec is not None and rec.kind == "finding" and rec.stats.get("bound")
                and rec.stats.get("verified")):
            loss_bound = {"status": "verified", **rec.stats["bound"], "by": rec.provenance.publisher, "item": rec.id,
                          "first_party": (rec.stats.get("verification") or {}).get("first_party")}
        else:
            note = f"no verified bound on what can be lost through {ws.name_of(tgt)}"
            if lb_in.get("status") == "verified" and rec is not None and rec.stats.get("bound"):
                note += (f" ({rec.provenance.publisher} published one, not counted: not on the community's trusted "
                         "verifier list for it)")
            elif lb_in.get("status") == "verified":
                note += " (the agent cited a bound that no shared record publishes)"
            loss_bound = {"status": "missing", "note": note}
        grounded_values = [x for x in exposures if x["support"] in GROUNDED and x["value"] and x["value_basis"] == "stated"]
        top = max(grounded_values, key=lambda x: x["value"], default=None)
        question = str(c.get("question") or f"What is the most that can be lost through {ws.name_of(tgt)}?")
        if loss_bound["status"] == "verified" and loss_bound.get("first_party"):
            # counted, and its provider's own declaration about what it operates or maintains: never "verified"
            question += f" Counted bound: {loss_bound.get('value')} ({loss_bound.get('by')}, its provider's own declaration)."
        elif loss_bound["status"] == "verified":
            question += f" Verified bound: {loss_bound.get('value')} ({loss_bound.get('by')})."
        elif top:
            question += f" No verified bound exists; {top['name']} depends on it and holds up to ~{_money(top['value'])} (upper bound only)."
        else:
            question += " No verified bound exists, and no grounded dependent value is known."
        impact = float(c.get("impact") or 0.5)
        chokepoints.append(Chokepoint(
            id=f"CP:{tgt}", target=tgt, target_kind="dependency" if ds else "component",
            title=str(c.get("title") or ws.name_of(tgt)), blast_radius=round(impact, 3),
            irreversible=any((org.component(d.component) or Component("", "", "")).irreversible for d in ds),
            uncertainty=[str(x) for x in c.get("missing") or []][:6], pressure=[r for r in c.get("threat_records") or [] if r in items][:8],
            score=round(impact * (1 - 0.05 * (n - 1)), 4), question=question,
            evidence_needed=[str(x) for x in c.get("evidence_needed") or []], who_can_verify=str(c.get("who_can_verify") or ""),
            related_assessments=[a.id for a in assessments if a.component_id in {d.component for d in ds}
                                 and a.applicability == "insufficient"][:6],
            verified_by=[{"id": r.id, "by": r.provenance.publisher, "result": r.stats.get("result"),
                          "scope": r.conditions[0] if r.conditions else "", "verified": bool(r.stats.get("verified")),
                          # whether it is its provider's own declaration about what it operates or maintains
                          "first_party": (r.stats.get("verification") or {}).get("first_party")}
                         for r in records],
            exposures=exposures, loss_bound=loss_bound))
    chokepoints = list({c.id: c for c in chokepoints}.values())  # one per dependency, the latest statement

    count = lambda xs, k: {v: sum(1 for x in xs if getattr(x, k) == v) for v in {getattr(x, k) for x in xs}}
    calls = [c.__dict__ for c in (getattr(llm, "calls", []) or [])[n_calls0:]]
    stats = {"seconds": round(time.time() - t0, 2), "byState": count(assessments, "applicability"),
             "byPriority": count(assessments, "priority"), "agentSteps": out["steps"], "toolCalls": out["calls"],
             "requests": len(requests), "items": len(items)}
    result = TriageResult(org.version, assessments, chokepoints, stats, calls)
    return AgentTriage(org, result, str(final.get("answer") or ""), requests)


# ------------------------------------------------------------------ targeted triage
TARGETED_SHAPE = """Final answer, one JSON object:
{"answer": "<markdown: for each new record, whether it applies to this organization and the basis; what needs action now first>",
 "findings": [{"title": str, "component": "<one of the component ids listed>", "records": ["<record ids, the new one first>"],
     "state": "confirmed|assumed|ruled_out|insufficient", "priority": "P1|P2|P3|watch",
     "because": [str], "evidence": [{"ref": "path:line or record id", "text": "<verbatim quote for files>"}],
     "unconfirmed": [str], "importance": 0..1, "need": 0..1, "decision": str, "whom_to_ask": str}]}
One finding per new record and component it concerns. A mechanical match is a precondition, not a conclusion: read the
record's conditions and the code. When a record does not apply, give a "ruled_out" finding with the evidence.
Do not state deadlines or time frames: when to act is derived from cited signals (exploitation listings, EPSS,
incidents, the organization's own remediation targets), not written by you."""


@dataclass
class TargetedTriage:
    assessments: list[Assessment]
    answer: str
    stats: dict
    llm_calls: list[dict]


def _targeted_problems(final, item_ids: list[str], items: dict) -> list[str]:
    if not isinstance(final, dict):
        return []
    named = {r for f in final.get("findings") or [] if isinstance(f, dict) for r in f.get("records") or []}
    return [f"say whether {i} applies: add a finding for it (state ruled_out, with the evidence, when it does not)"
            for i in item_ids if i in items and i not in named]


def run_targeted_triage(llm, org: OrgContext, ws: Workspace, sh: Shared, item_ids: list[str], *, notes: str = "",
                        matches: list[dict] | None = None, on_event: Callable[[str, dict], None] | None = None,
                        data: dict | None = None) -> TargetedTriage:
    """The agent's triage of a few new records for one organization whose analysis exists (``org``): the same
    skill, tools and checks as the full analysis, with the records named and the mechanical matches given, and
    the answer limited to findings about those records. The caller merges them into the stored analysis."""
    import json

    t0 = time.time()
    c = context(ws, sh)
    n_calls0 = len(getattr(llm, "calls", []) or [])
    recs = "\n".join(f"- {i}: {c.items[i].title}" if i in c.items else f"- {i}" for i in item_ids)
    comps = "\n".join(f"- {x.id}: {x.name} ({x.kind}; {', '.join(x.paths) or 'no path'})" for x in org.components)
    details = copy.deepcopy(data or {})
    details["files"] = [{"path": p, "lines": t.count("\n") + 1} for p, t in sorted(ws.files.items())]
    task = (f"Organization: {org.name}.\nNew records arrived. Triage them for this organization only, now; its full "
            f"analysis exists and is not redone.\n{recs}\n\nWhat Orrery matched mechanically, without a model "
            f"(package versions, addresses, dependencies in the files):\n{json.dumps(matches or [], ensure_ascii=False)[:6000]}\n"
            + (f"\n{notes}\n" if notes else "") + f"\nComponents (use these ids):\n{comps or '- none'}\n\n{TARGETED_SHAPE}")
    out = Agent(llm, "orrery.triage-targeted", tools=TOOLS, context=c, data=details, on_event=on_event,
                purpose="orrery-targeted").run(
        task,
        review=lambda final: review_final(final, ws, c.items, c.seen) + _targeted_problems(final, item_ids, c.items))
    final = out["final"] if isinstance(out["final"], dict) else {"answer": str(out["final"])}
    assessments = findings_to_assessments(final, c.items, org.components, _Checker(ws, c.items))
    calls = [x.__dict__ for x in (getattr(llm, "calls", []) or [])[n_calls0:]]
    stats = {"seconds": round(time.time() - t0, 2), "agentSteps": out["steps"], "toolCalls": out["calls"],
             "records": list(item_ids)}
    return TargetedTriage(assessments, str(final.get("answer") or ""), stats, calls)
