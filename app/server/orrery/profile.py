"""An organization's profile: the roles it plays in the community, visible to its agents.

An organization is not "an institution" or "a verifier". It protects its own systems,
and it may also operate or maintain things others depend on; for those it can answer
questions others cannot. The profile is drafted by its agent from its own files and
edited by its team. What it operates or maintains makes it a provider for those things
in the community directory, so needs about them reach it.

Its roles (protocol developer, operator, integrator, service provider, supervisor,
auditor, researcher, standards body, verifier; the main one first) say who reads what
its agents write: ``text`` gives every agent the role and what to put first and how to
word it for that reader. A role is what the organization says it does; what it may read
of others (an institution's evidence under an audit engagement, figures across the
institutions it supervises) is never its role's, only a relationship's
(``relationships.py``, its ``grants``).
"""
from __future__ import annotations

import time

from risk_triage.deadline import remediation_targets
from risk_triage.sources import now_iso

ROLES = ("protocol developer", "operator", "integrator", "service provider", "supervisor", "auditor", "researcher",
         "standards body", "verifier")

# what each role's reader needs first, and in which words: given to every agent with the profile
ROLE_FOCUS = {
    "protocol developer": "put first the flaws in its own code and in what it ships to others, and what its users must "
                          "do; word it as code paths, fixes and the advisories it should publish",
    "operator": "put first what could stop or drain what it runs now, and the controls it can execute; word it as "
                "operational steps with owners and time to effect",
    "integrator": "put first the components and services it connects and how a failure passes between them; word it as "
                  "which integration, what to configure, and what to ask each supplier",
    "service provider": "put first what others depend on it for and how a failure on its side reaches them; word it as "
                        "service commitments, notices to those who depend on it, and what it can verify for them",
    "supervisor": "put first exposure and incidents shared across the institutions it supervises, and what to require "
                  "or ask of them; word it as consolidated observations, requirements and questions, never one "
                  "institution's details to another and no count below the community's threshold",
    "auditor": "put first the gaps between the audit criteria and the evidence on record for each institution it audits "
               "under an engagement, by control id; word it as criterion, evidence on record or missing, and what to "
               "request, never as an opinion or a certification it has not given",
    "researcher": "put first what it found or can detect, who is affected and how to tell them before anyone else; word "
                  "it as a reproducible finding, the affected parties, the embargo and a detection others can run, with "
                  "no exploit detail beyond what the affected need to fix it",
    "standards body": "put first where the community's standards stop: what no format carries, which candidate rows "
                      "members use and why; word it as de-identified figures and examples for the next standards, "
                      "never one member's details",
    "verifier": "put first what it can verify for others and the evidence that would settle open questions; word it as "
                "scope, method, and what a result can and cannot show",
}

PROFILE_SHAPE = """Final answer, one JSON object:
{"summary": "<two sentences: what this organization is and does>", "kind": "<its business, in a few words>",
 "roles": ["<its roles in the community, the main one first: protocol developer|operator|integrator|service provider|supervisor|auditor|researcher|standards body|verifier>"],
 "protects": [{"what": str, "evidence": ["path:line"]}],
 "operates": [{"target": "<entity id from resolve, or a short name>", "name": str, "scope": str, "evidence": ["path:line"]}],
 "maintains": [{"target": "<entity id from resolve, or a short name>", "name": str, "packages": [str], "evidence": ["path:line"]}],
 "can_verify": [{"what": str, "target": "<entity id it is about, from resolve, or empty>", "how": str, "evidence": ["path:line"]}],
 "sharing": {"default_tlp": "CLEAR|GREEN|AMBER|AMBER+STRICT|RED|unknown", "approval": str, "auto_publish_green": false}}"""

TLPS = ("CLEAR", "GREEN", "AMBER", "AMBER+STRICT", "RED", "unknown")


def _list(v) -> list:
    """A list field, also when the model gave one item (an object or a string) instead of a list."""
    return v if isinstance(v, list) else [v] if isinstance(v, (dict, str)) and v else []


def normalize(p: dict) -> dict:
    """The profile in one shape, whether the agent drafted it or the team edited it."""
    p = dict(p or {})
    out = {"summary": str(p.get("summary") or ""), "kind": str(p.get("kind") or ""), "roles": roles(p.get("roles") or p.get("role"))}
    out["protects"] = [{"what": str(x.get("what") or ""), "evidence": [str(e) for e in _list(x.get("evidence")) or []]}
                       for x in _list(p.get("protects")) if isinstance(x, dict) and x.get("what")]
    for k in ("operates", "maintains"):
        out[k] = [{"target": str(x.get("target") or x.get("name") or "").strip(), "name": str(x.get("name") or x.get("target") or ""),
                   "scope": str(x.get("scope") or ""), "packages": [str(e) for e in _list(x.get("packages")) or [] if e],
                   "evidence": [str(e) for e in _list(x.get("evidence")) or [] if e]}
                  for x in _list(p.get(k)) if isinstance(x, dict) and (x.get("target") or x.get("name"))]
    out["can_verify"] = [{"what": str(x.get("what") or ""), "target": str(x.get("target") or "").strip(), "how": str(x.get("how") or ""),
                          "evidence": [str(e) for e in _list(x.get("evidence")) or [] if e]}
                         for x in _list(p.get("can_verify")) if isinstance(x, dict) and x.get("what")]
    s = p.get("sharing") if isinstance(p.get("sharing"), dict) else {}
    tlp = str(s.get("default_tlp") or "unknown").upper().replace("UNKNOWN", "unknown")
    out["sharing"] = {"default_tlp": tlp if tlp in TLPS else "unknown", "approval": str(s.get("approval") or ""),
                      "auto_publish_green": bool(s.get("auto_publish_green")),
                      # the team's own list: replaced in everything the organization shares, whatever the TLP
                      "confidential_terms": confidential_terms(s.get("confidential_terms"))}
    if isinstance(s.get("auto_publish_set"), dict):  # when and by whom the switch was last set
        out["sharing"]["auto_publish_set"] = s["auto_publish_set"]
    # the team's own remediation targets, hours per severity (critical 72, say): one basis of each finding's act-by
    # (``risk_triage.deadline``); optional, and set by the team, never drafted by the agent
    targets = remediation_targets(p.get("remediation_targets"))
    if targets:
        out["remediation_targets"] = targets
    for k in ("at", "llm", "source", "seconds"):
        if p.get(k) is not None:
            out[k] = p[k]
    return out


def roles(v) -> list[str]:
    """The organization's roles, each once, the main one first, from the known roles only (at most three)."""
    out = []
    for r in _list(v):
        r = str(r).strip().lower().replace("_", " ").replace("-", " ") if isinstance(r, str) else ""
        if r in ROLES and r not in out:
            out.append(r)
    return out[:3]


def confidential_terms(v) -> list[str]:
    """The team's confidential terms (people, projects, internal names): strings, each once, at most 100."""
    out: list[str] = []
    for t in _list(v):
        t = str(t).strip()[:120] if isinstance(t, str) else ""
        if t and t.lower() not in {x.lower() for x in out}:
            out.append(t)
    return out[:100]


def targets(p: dict | None) -> set[str]:
    """What others may ask this organization about: what it operates or maintains, and what its own
    records let it verify."""
    return {x["target"] for k in ("operates", "maintains", "can_verify") for x in (p or {}).get(k) or [] if x.get("target")}


def first_party(p: dict | None, target: str) -> bool:
    """Whether what a result is about is something its provider operates or maintains (its profile's ``operates`` or
    ``maintains``): its result is then its own declaration (first party, ISO/IEC 17000). ``can_verify`` alone is not."""
    return any(x.get("target") == target for k in ("operates", "maintains") for x in (p or {}).get(k) or [])


def text(p: dict | None, name: str) -> str:
    """The profile as its agents read it."""
    if not p:
        return f"{name} has no profile yet."
    lines = [f"Profile of {name}: {p.get('summary') or ''}".strip()]
    if p.get("kind"):
        lines.append(f"Business: {p['kind']}")
    if p.get("roles"):
        main = p["roles"][0]
        lines.append(f"Roles in the community: {main} (main)" + "".join(f", {r}" for r in p["roles"][1:]))
        # the reader of what its agents write: what to put first, and in which words
        lines.append(f"Write for a {main}: {ROLE_FOCUS[main]}.")
    if p.get("protects"):
        lines.append("Protects: " + "; ".join(x["what"] for x in p["protects"]))
    for k, label in (("operates", "Operates for others"), ("maintains", "Maintains for others")):
        if p.get(k):
            lines.append(f"{label}: " + "; ".join(f"{x['name']} ({x['target']})" + (f" — {x['scope']}" if x.get("scope") else "")
                                                  for x in p[k]))
    if p.get("can_verify"):
        lines.append("Can verify for others: " + "; ".join(x["what"] for x in p["can_verify"]))
    s = p.get("sharing") or {}
    lines.append(f"Sharing: default TLP {s.get('default_tlp', 'unknown')}; approval: {s.get('approval') or 'unknown'}; "
                 f"GREEN items published without approval: {'yes' if s.get('auto_publish_green') else 'no'}")
    if s.get("confidential_terms"):
        lines.append("Never name in what is shared (replaced by placeholders anyway): " + "; ".join(s["confidential_terms"]))
    return "\n".join(lines)


def provider_entry(oid: str, name: str, p: dict) -> dict | None:
    """The organization as a provider in the community directory, for what it operates or maintains."""
    mods = [{"target": x["target"], "name": x.get("name") or x.get("what") or x["target"], "packages": x.get("packages") or [],
             "from_profile": True}
            for k in ("operates", "maintains", "can_verify") for x in p.get(k) or [] if x.get("target")]
    mods = list({m["target"]: m for m in reversed(mods)}.values())[::-1]  # one entry per target
    if not mods:
        return None
    return {"id": f"org-{oid}", "name": name, "org": oid, "modules": mods,
            "methods": [x["how"] for x in p.get("can_verify") or [] if x.get("how")][:8]}


def directory_view(entry: dict | None) -> dict:
    """What the directory entry publishes, TLP:GREEN, to every member of the community (``commons``'s verifier
    directory), in the words the profile screen shows: the organization's name, each thing it operates,
    maintains or can verify (its name, the entity it is, the packages listed with it) and how it verifies.
    Nothing else of the profile (its summary, what it protects, its sharing settings) leaves it."""
    if not entry:
        return {"tlp": "GREEN", "published": False, "name": None, "modules": [], "methods": []}
    return {"tlp": "GREEN", "published": True, "name": entry["name"],
            "modules": [{k: m.get(k) for k in ("target", "name", "packages")} for m in entry.get("modules") or []],
            "methods": list(entry.get("methods") or [])}


def draft(member, name: str, on_event=None) -> dict:
    """The profile, drafted by the organization's agent from its own files."""
    t0 = time.time()
    out = member.run("orrery.profile",
                     f"Describe the role of {name} in the security community, from its own files.\n\n{PROFILE_SHAPE}",
                     purpose="profile", on_event=on_event)
    final = out["final"] if isinstance(out["final"], dict) else {"summary": str(out["final"])}
    p = normalize({**final, "at": now_iso(), "llm": member.model, "source": "drafted by the agent",
                   "seconds": round(time.time() - t0, 1)})
    # publishing without a click is the team's own switch in the UI, never the agent's (the server keeps
    # the team's current choice when it stores a drafted profile); remediation targets are the team's too
    p["sharing"]["auto_publish_green"] = False
    p.pop("remediation_targets", None)
    return p
