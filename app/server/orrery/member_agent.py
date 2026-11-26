"""Who acts for a member: the agent of an organization, or of its provider side (``_member``), the provider
entry it acts as, the open needs a provider is pointed to, and the words of an agent's step for the screen."""
from __future__ import annotations

from . import verifier
from .state import S
from .trial_results import visible_reply, workspace_analysis
from .viewer import Viewer, visible_needs


def _event(kind, d):
    from . import agent_runner

    return agent_runner.event_text(kind, d)


def _provider(vid: str) -> dict | None:
    """A provider: its entry in the directory. An organization whose profile names nothing it operates,
    maintains or can verify yet has an entry with no modules: its provider side (and the conversation on
    it) is there before its first role."""
    v = next((x for x in S.community.read().get("verifiers", []) if x["id"] == vid), None)
    if v is None and vid.startswith("org-") and S.orgs.exists(vid[4:]):
        v = {"id": vid, "name": S.orgs.meta(vid[4:]).read().get("name") or vid[4:], "org": vid[4:], "modules": [],
             "methods": []}
    return v


def _org_runs() -> list[dict]:
    out = []
    for m in S.orgs.list():
        tri = visible_reply(S, S.orgs.doc(m["id"], "triage").read())
        if tri:
            out.append({"org": m, "chokepoints": tri.get("chokepoints", [])})
    return out


def _verifier_tasks(v: dict) -> list[dict]:
    R = S.resolver()
    # the records it is pointed to are those its own organization may read
    see = Viewer(S, {"org": v.get("org")})
    items = {k: it for k, it in S.intel.items.items() if see.may_see(k, it.provenance.tlp, check_share=False)}
    # and the needs it may see: one disclosed above GREEN only when it is among those the need concerns
    community = visible_needs(S.community.read(), see, check_share=False)
    names = {x["id"]: x["name"] for x in community.get("verifiers") or []}
    # whose answers count as verified: the trusted verifier list the deployment's operator keeps
    return verifier.open_needs(v, community, _org_runs(), items, S.monitor.cluster_activity(), R.category, R.name,
                               trusted_list=S.registry.verifiers.all(), provider_name=lambda vid: provider_name(names, vid),
                               first_party_of=lambda target: is_first_party(v, target))


def is_first_party(v: dict, target: str) -> bool | None:
    """Whether provider ``v``'s result about ``target`` is its own declaration (``profile.first_party``, from its
    organization's profile as it is now); None for a sample entry of the directory, which no organization acts for."""
    from . import profile as prof

    if not (v.get("org") and S.orgs.exists(v["org"])):
        return None
    return prof.first_party(S.orgs.doc(v["org"], "profile").read(), target)


def provider_name(names: dict[str, str], vid: str) -> str:
    """A provider's name for the screen: its directory entry's, else its organization's (one on the trusted verifier
    list whose profile names nothing yet has no entry), else its id."""
    if names.get(vid):
        return names[vid]
    org = S.org_name(vid[4:]) if vid.startswith("org-") else None
    return org or vid


def _member(kind: str, ident: str, approvals=None, asker: dict | None = None):
    """A conversation's (member, named agent, who asks, data). Its tools read its own
    files and analysis and the shared records it may read, and do what the team can do on the screen (see
    agent_actions); ``approvals`` collects what it prepares for the team's click; ``asker``: the signed-in person who
    asked (``access.person``), under whose name what it does at once (a review decision, say) is recorded."""
    from risk_triage import tools as file_tools

    from . import agent_actions, agent_runner, verifier
    from . import profile as prof

    approvals = approvals or agent_actions.Approvals()
    if kind == "org":
        meta = S.orgs.meta(ident).read()
        ws = agent_runner.workspace(S, S.orgs.read_files(ident))
        from . import urgency

        actor, member = agent_runner.org_member(S, ident)
        org, triage = workspace_analysis(S, ident)
        controls = visible_reply(S, S.orgs.doc(ident, "controls").read()) or {}
        c = file_tools.context(ws, agent_runner.shared(S, member), S=S, oid=ident, approvals=approvals,
                               tri=urgency.annotate(ident, triage or {}), org=org or {}, asker=asker,
                               controls=controls.get("controls") or [])
        data = {"organization": {"name": meta["name"], "file_count": len(ws.files),
                                  "profile": prof.text(S.orgs.doc(ident, "profile").read() or None, meta["name"])}}
        return agent_runner.Member(S, actor, member, c, oid=ident), "orrery.chat", f"The team of {meta['name']}", data
    v = _provider(ident)
    meta = S.orgs.meta(v["org"]).read()
    m = verifier.member(S, v, _verifier_tasks(v), approvals)
    data = {"organization": {"name": meta["name"], "file_count": len(m.context.ws.files),
                              "profile": prof.text(S.orgs.doc(v["org"], "profile").read() or None, meta["name"])}}
    return m, "orrery.chat-provider", f"The team of {meta['name']}", data
