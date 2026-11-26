"""The verifier's side: the information needs a provider can answer, and the Orrery agent that recommends what to
verify and plans how.

Facts (who needs what: how many institutions and supervisors, the strongest exposure band; who else can answer;
which organizations hold an open chokepoint; whether this provider's answer would count as verified, and what it
would be recorded as for the verification fund) are listed as they are. What is worth verifying for this verifier,
and how, is decided by the agent with the ``orrery-verification`` skill, which reads the same facts and the shared
records through tools. Until it has been asked, the open needs are listed by how many organizations ask, then the
oldest, and after them the needs another provider answered that this one may still verify. Whose answer counts is the
trusted verifier list's (``trusted.py``); a result from any other provider is published as not on the list for its
target. The verification fund's rule is ``fund_rule.py`` (provisional): no need carries a share of it.
"""
from __future__ import annotations

import time

from risk_triage.agent import Tool

from . import fund, fund_rule, share
from .commons import strongest_band


def open_needs(verifier: dict, community: dict, org_runs: list[dict], items: dict, activity: dict,
               cat_of, name_of, trusted_list: list[dict] = (), provider_name=lambda vid: vid,
               first_party_of=lambda target: None) -> list[dict]:
    """The needs this verifier can answer, as facts: the open ones, then those another provider's counted result
    answered while this provider's result would count now and it has published no counted result for them (a later
    counted result is a contribution the same). By the agent's rank when it ranked them, else by how many
    organizations ask, then the oldest first signal. Who asked is not among them: an anonymous asker is "anonymous
    institution" and is not listed as a dependent, and no asker's id is given (``viewer``); only the provider's own
    organization sees its own signals whole. Each says whether this provider's answer would count as verified now
    (``trusted``, from the trusted verifier list), which providers' would (``countsFrom``), what it would be recorded
    as for the verification fund (``contribution``: ``verification``, or None, ``fund.not_verifying``), whether its
    result would be its own declaration about what it operates or maintains (``firstParty``, from
    ``first_party_of(target)``: None when no organization acts for it), and how many results not on the list it has."""
    from . import trusted
    from .viewer import public_members, redact_need

    me = verifier.get("org")
    named = {m["id"]: m for m in community.get("members", [])}  # names, for signals given under a name
    members = {m["id"]: m for m in public_members(community, me)}
    verifiers = community.get("verifiers", [])
    rec = ((community.get("recommendations") or {}).get(verifier["id"]) or {})
    agent = {r.get("need"): r for r in rec.get("items") or []}
    tasks = []
    for n in community.get("needs", []):
        target = n["target"]
        verdict = trusted.verdict(list(trusted_list), verifier["id"], target, name=verifier.get("name"),
                                  target_name=name_of(target))
        counts = verdict["status"] == "verified"
        if n.get("status") == "answered":
            # another provider's counted result answered it: listed while this one may still verify it
            if not counts or any(f.get("request_id") == n["id"] and f.get("verifier_id") == verifier["id"]
                                 and trusted.verified(f) for f in community.get("findings") or []):
                continue
        elif n.get("status") not in ("open", "in-progress"):
            continue
        inst = [x for x in n.get("requesters", []) if x.get("role") == "institution"]
        sup = [x for x in n.get("requesters", []) if x.get("role") == "supervisor"]
        providers = [v for v in verifiers if any(m.get("target") == target for m in v.get("modules", []))]
        dependents = [m for m in members.values() if target in (m.get("depends_on") or []) and m.get("role") != "supervisor"]
        # an organization's chokepoint reaches verifiers only when it disclosed this need, and anonymously if it chose to
        disclosed = {x.get("from"): x for x in n.get("requesters", [])}
        org_cps = [(o, c) for o in org_runs if o["org"]["id"] in disclosed
                   for c in o.get("chokepoints", []) if c.get("target") == target]
        related = [it.id for it in items.values() if it.kind in ("incident", "finding", "actor") and target in it.targets][:8]
        signals = []
        for x in n.get("requesters", []):
            m = named.get(x.get("from"), {})
            anon = x.get("anonymous") and not m.get("sample") and x.get("from") != me
            signals.append({**{k: v for k, v in x.items() if k not in ("from", "contribution")},
                            "from": x.get("from") if x.get("from") == me else None,
                            "name": "anonymous institution" if anon else m.get("name") or "an institution",
                            "sample": m.get("sample"), "kind": None if anon else m.get("kind")})
        tasks.append({
            "need": redact_need(n, me), "target": target, "targetName": name_of(target), "category": cat_of(target),
            "covers": any(m.get("target") == target for m in verifier.get("modules", [])),
            "institutions": len(inst), "supervisors": len(sup), "band": strongest_band(n.get("requesters", [])),
            "contribution": None if fund.not_verifying(community, n, verifier, counts) else "verification",
            "signals": signals, "providers": [v["name"] for v in providers],
            "dependents": [{"id": m["id"], "name": m["name"], "sample": m.get("sample")} for m in dependents],
            "orgChokepoints": [{"org": "anonymous institution" if disclosed[o["org"]["id"]].get("anonymous") else o["org"]["name"],
                                "orgId": None if disclosed[o["org"]["id"]].get("anonymous") else o["org"]["id"],
                                "title": n.get("title"), "question": n.get("question"), "evidence_needed": n.get("evidence_needed")}
                               for o, c in org_cps],
            "related": related, "flowUsd": activity.get(target, 0),
            "agent": agent.get(n["id"]), "trusted": verdict,
            "countsFrom": [provider_name(x) for x in trusted.trusted_for(list(trusted_list), target)],
            "firstParty": first_party_of(target),
            "unverified": len(n.get("unverified") or []),
            "answeredUnverified": verifier["id"] in (n.get("unverified_by") or []),
        })
    tasks.sort(key=lambda t: (t["need"].get("status") == "answered", t["agent"] is None,
                              (t["agent"] or {}).get("rank") or 0, -(t["institutions"] + t["supervisors"]),
                              min((str(x.get("at") or "") for x in t["signals"]), default="")))
    return tasks


def files_of(S, verifier: dict) -> dict[str, str]:
    """A provider's own files: an organization provides from the same files it defends with.
    A directory entry with no organization behind it has none here."""
    if verifier.get("org") and S.orgs.exists(verifier["org"]):
        return S.orgs.read_files(verifier["org"])
    return {}


def raw_of(S, verifier: dict, path: str):
    if verifier.get("org") and S.orgs.exists(verifier["org"]):
        return S.orgs.raw(verifier["org"], path)
    return None


def member(S, verifier: dict, tasks: list[dict], approvals=None):
    """The provider's agent: its own workspace (the modules and services it maintains or operates,
    with their closed parts), the shared records it may read, and the open needs."""
    from risk_triage.tools import context

    from .agent_actions import Approvals
    from .agent_runner import Member, shared, workspace

    from .agent_runner import org_member

    if not (verifier.get("org") and S.orgs.exists(verifier["org"])):
        raise RuntimeError(f"{verifier.get('name') or verifier['id']} is a sample entry of the directory: no organization "
                           "acts for it")
    files = files_of(S, verifier)
    actor, principal = org_member(S, verifier["org"])
    return Member(S, actor, principal, context(workspace(S, files), shared(S, principal), S=S, verifier=verifier,
                                               vid=verifier["id"], tasks=tasks, approvals=approvals or Approvals(),
                                               drafts={}), oid=verifier["org"])


def provider_workspace(c) -> dict:
    v = c.verifier
    org = v.get("org")
    profile = c.S.orgs.doc(org, "profile").read() if org and c.S.orgs.exists(org) else None
    # Open needs alone cannot recover a result once it answered the need or was withdrawn. Give the agent the
    # organization's own publication receipts, bounded, without other providers' private drafts or requester identities.
    results = [f for f in c.S.community.read().get("findings") or [] if f.get("verifier_id") == v["id"]]
    receipts = [{"id": f["id"], "need": f.get("request_id"), "target": f.get("target"), "title": f.get("title"),
                 "result": f.get("result"), "published_at": f.get("at"), "tlp": f.get("tlp"),
                 "verification": f.get("verification"),
                 "state": "superseded" if (f.get("withdrawal") or {}).get("superseded_by") else "withdrawn" if f.get("withdrawal") else "published",
                 **({"superseded_by": f["withdrawal"]["superseded_by"]} if (f.get("withdrawal") or {}).get("superseded_by") else {})}
                for f in results[-20:]]
    return {"provider": v["name"], "modules": v.get("modules"), "methods": v.get("methods"),
            "files": len(c.ws.files), "profile": profile or None,
            "your_results": receipts, "fund_note": "The verification fund is simulated and provisional; a publication is not an actual payout.",
            "note": "" if c.ws.files else "no files: only the listed modules are known"}


def _summary(t: dict) -> dict:
    tr = t.get("trusted") or {}
    return {"need": t["need"]["id"], "title": t["need"]["title"], "target": t["target"], "target_name": t["targetName"],
            "category": t["category"], "covers": t["covers"], "institutions": t["institutions"], "supervisors": t["supervisors"],
            "strongest_band": t["band"], "providers": t["providers"], "org_chokepoints": len(t["orgChokepoints"]),
            "status": t["need"].get("status"),
            # whether this provider's answer counts as verified, or why not; what it is recorded as for the fund
            "your_answer_counts": tr.get("status") == "verified",
            **({"why_not": tr.get("why")} if tr.get("status") != "verified" else {}),
            "your_answer_is_recorded_as": t["contribution"],
            # whether its result would be its own declaration about what it operates or maintains (first party)
            "your_result_is_first_party": t.get("firstParty"),
            "trusted_verifiers_for_target": t.get("countsFrom") or [], "unverified_results": t.get("unverified") or 0}


def list_needs(c) -> dict:
    v = c.verifier
    return {"verifier": {"name": v["name"], "covers": v.get("modules"), "methods": v.get("methods")},
            "needs": [{**_summary(t), "you_are_working": v["id"] in (t["need"].get("claims") or [])} for t in c.tasks], "fund_rule": fund_rule.described()}


def need(c, id: str) -> dict:
    by_id = {t["need"]["id"]: t for t in c.tasks}
    t = by_id.get(id)
    if not t:
        from .viewer import Viewer

        n = Viewer(c.S, {"org": fund.provider_org(c.vid)}).need(c.S.community.read(), id, check_share=False)
        if n:  # disclosed, but no longer open for this provider (one it may not see, as one that does not exist)
            return {"error": f"need {id} is {n.get('status')}" + (f" (answered by {n['finding']})" if n.get("finding") else ""),
                    "open_needs": list(by_id)}
        return {"error": f"unknown need {id}", "open_needs": list(by_id)}
    return {**_summary(t), "question": t["need"].get("question"), "evidence_needed": t["need"].get("evidence_needed"),
            "requesters": [{"role": x.get("role"), "kind": x.get("kind"), "exposure_band": x.get("exposure_band"),
                        "scope": x.get("scope")} for x in t["signals"]],
            "organizations_holding_it_open": t["orgChokepoints"], "related_records": t["related"],
            "observed_flow_usd_15m": t["flowUsd"], "fund_rule": fund_rule.described()}


# the provider's side (context: S, verifier, tasks)
TOOLS = [
    Tool("workspace", "This provider's own side: the organization's profile (what it operates, maintains and can verify, "
         "how it shares), the modules it is listed for, and the number of its files.", provider_workspace),
    Tool("open_needs", "Information needs this provider can answer: the open ones, then those another provider answered that "
         "it may still verify. How many institutions and supervisors share each and the strongest exposure band, which "
         "other providers cover the target, whether this verifier covers the target, whether its answer would count "
         "(the community's trusted verifier list) and so be recorded as a verification contribution to the "
         "community's fund, under the provisional rule in fund_rule, and whether its result would be its own "
         "declaration about what it operates or maintains (first party).", list_needs),
    Tool("need", "Details of one need: the question, evidence requested, who needs it, organizations holding it open, "
         "related records.", need, {"id": "need id"}),
]


RECOMMEND_SHAPE = """Final answer, one JSON object:
{"summary": "<two or three sentences for the verifier>",
 "recommendations": [{"need": "<need id>", "rank": 1, "fit": "covers|adjacent|outside",
   "why": ["<reasons with need ids and record ids>"], "effort_days": number,
   "methods": [{"name": str, "tool": str, "why": str, "declared": bool}]}]}
Rank every open need."""

PLAN_SHAPE = """Final answer, one JSON object:
{"scope": str, "assumptions": [str], "steps": [{"title": str, "method": str, "detail": str, "evidence_produced": str}],
 "scaffold": {"language": str, "filename": str, "code": "<short runnable starting point>"},
 "exit_criteria": [str], "estimated_days": number}"""


def recommend(S, verifier: dict, tasks: list[dict]) -> dict:
    m = member(S, verifier, tasks)
    out = m.run("orrery.verification", f"Verifier: {verifier['name']}. Recommend which open needs this "
                f"verifier should answer, in order, and how.\n\n{RECOMMEND_SHAPE}",
                purpose="verifier-recommend")
    final = out["final"] if isinstance(out["final"], dict) else {}
    known = {t["need"]["id"] for t in tasks}
    items = [r for r in final.get("recommendations") or [] if isinstance(r, dict) and r.get("need") in known]
    return {"at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "summary": final.get("summary"), "items": items,
            "llm": m.model, "steps": out["steps"], "calls": out["calls"]}


def plan(S, verifier: dict, tasks: list[dict], need_id: str) -> dict:
    m = member(S, verifier, tasks)
    out = m.run("orrery.verification", f"Verifier: {verifier['name']} (declared methods: "
                f"{verifier.get('methods')}). Write a concrete verification plan for need {need_id}. Read the need and the "
                f"shared records first.\n\n{PLAN_SHAPE}",
                purpose="verification-plan")
    return out["final"] if isinstance(out["final"], dict) else {"scope": str(out["final"])}


# ------------------------------------------------------------------ results from its own records
DRAFT_SHAPE = """Final answer, one JSON object:
{"result": "no-issue-found|issue-found|partial", "title": str,
 "scope": "<exactly what this result covers (deployment, versions, period) and what it does not>",
 "summary": "<what was found, with figures only where a file states them>", "impact": str, "remedy": str,
 "evidence": ["path:line - what it shows"],
 "bound": {"value": "<the most that can be lost, as stated or computed from the files>", "method": str, "inputs": str} | null,
 "share": [{"what": "<one fact the result discloses>", "answers": "<which part of the need's question it answers>",
            "source": "path:line", "quote": "<the exact words on those lines>"}],
 "keep_private": [{"what": "<information in the workspace the result does not disclose>",
                   "why": "<why the need's question does not depend on it>"}],
 "tlp": "GREEN|AMBER"}
Use only this provider's own files; read every file you cite. If its records cannot answer the need, say so in
summary with result "partial" and no bound.
Disclose the minimum: "share" lists only what the need's question and evidence_needed require; everything else in the
workspace that you read (code, configuration values, providers, customers, volumes, incident details) goes to
"keep_private" with the reason it is not needed. The summary, scope and bound must not contain anything that is
not in "share".
Each source and quote is checked against the files before the provider sees the draft; they stay with the provider (only
a hash of each cited file is published)."""


def draft_finding(S, verifier: dict, tasks: list[dict], need_id: str) -> dict:
    """A draft result for one need, from this provider's own records. Its sources and quotes are checked by the same
    source checker as the response plans and the conversation (``respond.source_checker`` over the provider's files and
    the shared records): what it cannot find goes back to the agent once, and the draft keeps what it found
    (``share.sources_checked``), which the provider sees before it submits."""
    from .respond import source_checker

    m = member(S, verifier, tasks)
    check = source_checker(m.context.ws.files, {i: "record" for i in S.intel.items})
    out = m.run("orrery.verification", f"Provider: {verifier['name']}. Draft its result for need {need_id} "
                f"from its own files. Read the need first (need), then the files that answer it.\n\n{DRAFT_SHAPE}",
                purpose="verifier-draft",
                review=lambda final: share.source_problems(final, check))
    final = out["final"] if isinstance(out["final"], dict) else {"summary": str(out["final"]), "result": "partial"}
    return {"draft": final, **share.sources_checked(final, check),
            "commitments": share.commitments(lambda path: raw_of(S, verifier, path), final), "llm": m.model,
            "steps": out["steps"]}



