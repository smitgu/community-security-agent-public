"""What the team can do on the screen, its agent can do when asked.

The tools call the same server handlers the screen calls, behind the same checks.

* Preparatory work runs at once: a drill, a share drafted, the profile
  drafted (or changed as the team asked: a draft the team saves in Profile, since saving publishes
  its directory entry), the capabilities read again, the analysis run again, a countermeasure
  produced, a provider's ranking, plan or draft result, export links. One exception reaches others:
  while the team's rule on GREEN items is on, a GREEN or CLEAR share draft whose sources were all
  found publishes without a click, under the name of who set the rule (``first_line._draft_share``).
* Decisions, removals, what reaches others or runs in the organization's systems wait for a member's approval:
  reporting, closing or reopening an incident, recording or clearing a review, setting a draft aside or restoring
  it, removing a file, withdrawing a need or result, replacing a result, withdrawing a claim,
  executing a step of a response plan, publishing a share, disclosing a need, claiming a need,
  publishing a provider's result. The agent says what each will do and never claims it is done.
  What reaches others is approved in its review on the Share screen, on the exact draft, chokepoint
  or need it is about: the approval names that target and carries what the approver saw and chose
  there (the preview's digest, the need's TLP and anonymity, the result as reviewed), or nothing
  runs (``reviewed``). A step of a plan is approved under the answer, after the sign-off its
  control's files state is confirmed (``respond.signoff``). Any of them can be declined there.

Who decided is recorded as Orrery knows them, never as the agent or the screen names them: what
the agent does at once, under the person who asked it in the conversation (``asker``, through the
agent); what it prepared, under the person who approved or declined it, in the organization's
history with the approval (``history``).

The organization's tools work on a context with ``S``, ``oid``, ``asker`` and ``approvals``; the
provider's on one with ``S``, ``vid``, ``approvals`` and ``drafts`` (the results it drafted, by need).
"""
from __future__ import annotations

import asyncio
import time
import uuid

from fastapi import HTTPException

from risk_triage.agent import Tool

from . import tlp as TLP
from .respond import DRILLS

def _app():
    from . import app

    return app


def _call(S, fn, *args, **kwargs):
    """Run a server handler (plain or async) from the agent's thread; its HTTP errors become tool results."""
    try:
        r = fn(*args, **kwargs)
        if asyncio.iscoroutine(r):
            r = asyncio.run_coroutine_threadsafe(r, S.loop).result(timeout=1800)
        return r if isinstance(r, dict) else {"result": r}
    except HTTPException as e:
        return {"error": e.detail}


def _later(S, fn, *args) -> dict:
    """A long action (a profile draft, an analysis): started, its progress shows on the screen."""
    r = _call(S, fn, *args)
    return {**r, "note": "started in the background; its progress and result show on the screen"} if "error" not in r else r


def _for_asker(c, fn, *args) -> dict:
    """Run a handler for what the agent does at once, recorded under the signed-in person who asked it (``asker``),
    through the agent. Without one, nothing is done."""
    asker = getattr(c, "asker", None)
    if not asker:
        return {"error": "no signed-in person asked for this: only a member's question in the conversation can"}
    return _call(c.S, fn, *args, by={**asker, "via": "agent"})


class Approvals:
    """The actions prepared in one answer, waiting for the team's click. ``oid`` and ``asker``: the organization and the
    person who asked, under whom each preparation is added to its history."""

    def __init__(self, oid: str | None = None, asker: dict | None = None) -> None:
        self.items: list[dict] = []
        self.oid, self.asker = oid, asker

    def prepare(self, action: str, args: dict, summary: str, **shown) -> dict:
        """``shown``: what the approval shows besides the summary (the sign-off a step needs, what could not be found
        among a draft's sources, a drafted result as it would leave)."""
        aid = uuid.uuid4().hex[:8]
        self.items.append({"id": aid, "action": action, "args": args, "summary": summary, "status": "pending", **shown})
        if self.oid:
            from . import history

            history.append(self.oid, "approval", aid, "prepared", {"agent": "conversation", "asked_by": self.asker},
                           action=action, summary=summary[:400])
        how = ("they review it on the Share screen and approve it there, or decline it under your answer"
               if action in REVIEWED else "they approve or decline it under your answer")
        return {"prepared": aid, "note": f"Prepared for the team: {how}. Say plainly what it will do and that it waits "
                                         "for them; do not say it is done."}


# what reaches others, approved in its Share review: the argument that names what it is about (the draft, the
# chokepoint, the need), and what the review must send back with the approval
REVIEWED = {"publish_share": ("share", ("digest",)), "disclose_need": ("chokepoint", ("tlp", "digest")),
            "claim_need": ("need", ()), "publish_result": ("need", ("finding",))}


def reviewed(a: dict, confirm) -> dict:
    """The Share review's approval of ``a``, a prepared action that reaches others: it names the same target as the
    action (the exact draft, chokepoint or need) and carries what the approver saw or chose there (the preview's
    digest; the need's TLP and the digest of the text prepared for that TLP; the result as reviewed).
    Anything else runs nothing: the action stays waiting."""
    key, needs = REVIEWED[a["action"]]
    target = (a.get("args") or {}).get(key)
    if not isinstance(confirm, dict) or not confirm.get("target"):
        raise HTTPException(409, "review it on the Share screen first: approving there publishes what you see")
    if confirm["target"] != target:
        raise HTTPException(409, f"this request is about {target}, not {confirm['target']}: review it on the Share screen")
    for need in needs:
        if not confirm.get(need):
            raise HTTPException(409, f"the review sent no {need}: review it on the Share screen again")
    return confirm


# ------------------------------------------------------------------ what the organization's team sees
def _named(obj):
    """``obj`` with each recorded person as their name: the agent reads who approved, not their subject."""
    if isinstance(obj, dict):
        if obj.get("sub") and "name" in obj:
            return obj["name"] + (" (through the agent)" if obj.get("via") == "agent" else "")
        return {k: _named(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_named(v) for v in obj]
    return obj


def incidents(c) -> dict:
    from .trial_results import incident_view

    app = _app()
    items = (app._incidents(c.oid).read() or {}).get("items", [])
    visible = [incident_view(app.S, item) for item in items if item["status"] != "resolved"]
    return _named({"open": [{k: x.get(k) for k in ("id", "at", "event", "status", "stage", "plan", "executions")}
                            for x in visible]})


def shares(c) -> dict:
    from .first_line import visible_shares

    return _named({"drafts": [{k: x.get(k) for k in ("id", "at", "status", "trigger", "draft", "error")}
                              for x in visible_shares(c.oid)["items"]][:20]})


def org_profile(c) -> dict:
    return {"profile": c.S.orgs.doc(c.oid, "profile").read() or None}


# ------------------------------------------------------------------ what the organization's team does
def _incident(c, iid: str) -> dict | None:
    from .trial_results import incident_view

    app = _app()
    incident = next((x for x in (app._incidents(c.oid).read() or {}).get("items", []) if x["id"] == iid), None)
    return incident_view(app.S, incident) if incident else None


def run_drill(c, scenario: str) -> dict:
    return _for_asker(c, _app().org_drill, c.oid, {"scenario": scenario})


def report_incident(c, title: str, detail: str = "") -> dict:
    return c.approvals.prepare("report_incident", {"title": title, "detail": detail},
                               f"Report incident “{title}” to your team: {detail}. Its agent will plan a response and "
                               "draft what others need to know; nothing runs in your systems. A draft waits for your "
                               "approval, except that while your team's rule on GREEN items is on, a GREEN or CLEAR draft "
                               "whose sources were all found publishes without a click.")


def resolve_incident(c, incident: str) -> dict:
    return c.approvals.prepare("resolve_incident", {"incident": incident},
                               f"Close incident {incident}; its plan and history stay, and it can be reopened")


def reopen_incident(c, incident: str) -> dict:
    return c.approvals.prepare("reopen_incident", {"incident": incident}, f"Reopen incident {incident} with its previous plan")


def execute_control(c, incident: str, control: str) -> dict:
    from .trial_results import visible_reply

    inc = _incident(c, incident)
    if not inc or not inc.get("plan"):
        return {"error": "no such incident with a plan"}
    steps = [a for a in inc["plan"].get("actions") or [] if a.get("control") == control]
    controls = visible_reply(c.S, c.S.orgs.doc(c.oid, "controls").read()) or {}
    ctl = next((x for x in controls.get("controls", []) if x["id"] == control), None)
    if not steps or not ctl:
        return {"error": "that capability is not a step of this incident's plan"}
    if any(e.get("control") == control for e in inc.get("executions") or []):
        return {"error": "already approved for this incident (prepared, not executed)"}
    from .respond import signoff

    so = signoff(ctl)  # shown with the approval: the approver confirms it is obtained first
    return c.approvals.prepare("execute_control", {"incident": incident, "control": control},
                               f"Prepare “{ctl['name']}” for incident {incident}"
                               f"{' (drill: ' if inc['event'].get('drill') else ' ('}prepared, not executed): "
                               f"{'; '.join(s.get('do') or '' for s in ctl.get('steps') or [])[:300]}", signoff=so)


def draft_share(c, incident: str = "", need: str = "") -> dict:
    return _call(c.S, _app().start_share, c.oid, {"incident": incident or None, "need": need or None})


def publish_share(c, share: str) -> dict:
    from .first_line import share_outgoing, visible_share

    x = visible_share(c.oid, share)
    if not x or x.get("status") != "ready":
        return {"error": "no ready draft with that id"}
    if (x.get("trigger") or {}).get("drill"):
        return {"error": "a drill is rehearsed, not published"}
    d = x.get("draft") or {}
    o = share_outgoing(c.oid, x)  # what the team sees and approves: the draft as it leaves, internal values replaced
    unfound = int(d.get("unfound") or 0)
    # the approval publishes this preview (its digest) or nothing
    return c.approvals.prepare("publish_share", {"share": share, "digest": o["digest"]},
                               f"Publish “{o['view']['title'] or share}” as TLP:{o['tlp']} to "
                               f"{d.get('audience') or 'the community'}, with {len(o['replacements'])} internal value(s) "
                               f"replaced by placeholders"
                               + (f"; {unfound} of its sources could not be found in your files" if unfound else ""),
                               unfound=unfound)


def dismiss_share(c, share: str) -> dict:
    return c.approvals.prepare("dismiss_share", {"share": share}, f"Set draft {share} aside; it stays available to restore")


def restore_share(c, share: str) -> dict:
    return c.approvals.prepare("restore_share", {"share": share}, f"Bring draft {share} back as it was; nothing is published")


def remove_file(c, path: str) -> dict:
    return c.approvals.prepare("remove_file", {"path": path},
                               f"Remove {path} from this workspace and its stored record. Findings keep their history "
                               "and say source removed; copies already shared with others stay with them")


def record_review(c, finding: str, status: str, reason: str = "", note: str = "") -> dict:
    return c.approvals.prepare("record_review", {"finding": finding, "status": status, "reason": reason, "note": note},
                               f"{'Withdraw the review of' if status == 'clear' else f'Mark {status}:'} {finding}. "
                               f"{reason + ': ' if reason else ''}{note}"[:600])


def draft_need(c, chokepoint: str) -> dict:
    return _call(c.S, _app().need_draft, c.oid, {"chokepoint_id": chokepoint})


def disclose_need(c, chokepoint: str, tlp: str = "GREEN") -> dict:
    try:
        tlp = TLP.parse(tlp, "GREEN")
    except ValueError as e:
        return {"error": str(e)}
    d = draft_need(c, chokepoint)
    if "error" in d:
        return d
    joined = d.get("joins")
    return c.approvals.prepare("disclose_need", {"chokepoint": chokepoint, "tlp": tlp},
                               (f"Add your organization's signal, as TLP:{tlp}, to the need {joined['id']} it may see: "
                                f"“{joined.get('question') or ''}”. That question stays in its first asker's words; "
                                "your own wording is not published." if joined else
                                f"Disclose the need for {chokepoint} as TLP:{tlp}: "
                                f"“{d.get('public_question') or d.get('question') or ''}”")[:400])


def countermeasure(c, finding: str, type: str) -> dict:
    return _call(c.S, _app().run_action, c.oid, {"assessment_id": finding, "type": type})


def draft_profile(c) -> dict:
    return _later(c.S, _app().draft_profile, c.oid)


def save_profile(c, profile: dict) -> dict:
    """The team's change of the profile, kept as a draft the team reviews and saves in Profile: saving publishes its
    directory entry to every member, which the agent never does (``routes.profile.propose_profile``)."""
    return _for_asker(c, _app().propose_profile, c.oid, {"profile": profile})


def read_capabilities(c) -> dict:
    return _later(c.S, _app().org_controls, c.oid)


def reanalyze(c) -> dict:
    return _later(c.S, _app().analyze, c.oid, {})


def export_links(c, incident: str = "") -> dict:
    return {"cacao": f"/api/orgs/{c.oid}/cacao" + (f"?incident={incident}" if incident else ""),
            "vex": f"/api/orgs/{c.oid}/export/vex", "note": "give them as Markdown links"}


# ------------------------------------------------------------------ the provider side
def rank_needs(c) -> dict:
    return _call(c.S, _app().verifier_recommend, c.vid)


def plan_verification(c, need: str) -> dict:
    return _call(c.S, _app().verification_plan, c.vid, {"need_id": need})


def draft_result(c, need: str) -> dict:
    from .need_policy import provider_sees, verifies_answered

    d = c.S.community.read()
    n = provider_sees(d, need, c.vid)  # one its organization may not see, as one that does not exist
    if not n:
        return {"error": f"unknown need {need}"}
    # an answered need, only while this provider's result would count and it has published no counted result for it
    if n.get("status") == "answered" and not verifies_answered(d, n, c.vid):
        return {"error": f"need {need} is already answered" + (f" (by {n['finding']})" if n.get("finding") else "")
                + ": a provider on the list whose result counts publishes one counted result for it"}
    r = _call(c.S, _app().verifier_draft, c.vid, {"need_id": need})
    if "error" not in r:
        c.drafts[need] = r
    return r


def claim_need(c, need: str) -> dict:
    # Do not send the person into a review for work already known to be unavailable. The actual claim checks again
    # under the community lock when they approve, so a concurrent closure/profile change still wins there.
    task = next((t for t in c.tasks if t["need"]["id"] == need and t.get("covers")), None)
    if not task:
        return {"error": "Choose an eligible open need from open_needs that this organization's profile covers. Nothing was claimed or prepared."}
    from .need_policy import _open_need_for
    try:
        current, _provider = _open_need_for(c.S.community.read(), need, c.vid)
    except HTTPException as e:
        return {"error": e.detail, "note": "Nothing was claimed or prepared; read the current open needs again."}
    if c.vid in (current.get("claims") or []):
        return {"already_working": True, "need": need, "note": "Your organization already works on this need. Continue its existing plan/result; no second request was prepared."}
    return c.approvals.prepare("claim_need", {"need": need}, f"Tell the community you are working on {need}")


def unclaim_need(c, need: str) -> dict:
    return c.approvals.prepare("unclaim_need", {"need": need},
                               f"Tell the community you no longer work on {need}; the claim stays in history")


def withdraw_need(c, need: str, reason: str) -> dict:
    return c.approvals.prepare("withdraw_need", {"need": need, "reason": reason},
                               f"Withdraw your organization's disclosure on {need}. Other askers and received copies "
                               f"stay. Reason (kept in your history): {reason}"[:700])


def withdraw_result(c, finding: str, reason: str) -> dict:
    return c.approvals.prepare("withdraw_result", {"finding": finding, "reason": reason},
                               f"Withdraw result {finding}, notify recipients and reopen parts it alone answered. "
                               f"The original stays. Reason (kept in your history): {reason}"[:700])


def replace_result(c, finding: str, result: str, summary: str, reason: str, scope: str = "") -> dict:
    from .result_changes import own_active

    try:
        old = own_active(c.S.community.read(), finding, c.vid)
    except HTTPException as e:
        return {"error": e.detail}
    payload = {"verifier_id": c.vid, "need_id": old["request_id"], "supersedes": finding, "reason": reason,
               "result": result, "summary": summary, "scope": scope, "title": old["title"],
               "tlp": old.get("tlp") or "GREEN", "evidence": old.get("evidence") or [], "methods": old.get("methods") or [],
               "bound": old.get("bound"), "addresses": old.get("addresses") or []}
    return c.approvals.prepare("replace_result", {"finding": finding, "payload": payload},
                               f"Replace {finding} as TLP:{payload['tlp']} ({result}): {summary}. Scope: {scope}. "
                               "The old result stays as superseded, its recipients are told, and the new result alone "
                               "answers its checked part.")


def publish_result(c, need: str) -> dict:
    r = c.drafts.get(need)
    if not r:
        return {"error": "draft the result for this need first (draft_result)"}
    d = r.get("draft") or {}
    try:
        tlp = TLP.parse(d.get("tlp"), "GREEN")
    except ValueError as e:
        return {"error": f"the drafted result's TLP: {e}"}
    unfound = int(r.get("unfound") or 0)
    # the review in Share shows the result as it would leave (``outgoing``) and its sources as Orrery checked them
    return c.approvals.prepare("publish_result", {"need": need, "draft": {**d, "tlp": tlp}, "commitments": r.get("commitments") or []},
                               f"Publish the result for {need} ({d.get('result') or 'partial'}, TLP:{tlp}): "
                               f"“{d.get('title') or ''}”"[:400]
                               + (f"; {unfound} of its sources could not be found in your files" if unfound else ""),
                               unfound=unfound, checked=r.get("checked"), outgoing=r.get("outgoing"))


ORG_READ = [
    Tool("incidents", "Open incidents (live alerts, shared records, drills) with the agent's response plan and the steps "
         "already approved (prepared by Orrery, not executed), as they are now.", incidents),
    Tool("shares", "Share drafts: what others need from this organization now, with their status.", shares),
    Tool("profile", "This organization's profile: what it protects, what it operates or maintains for others, what it can "
         "verify, how it shares.", org_profile),
]
ORG_ACTIONS = [
    Tool("run_drill", f"Rehearse an incident, labelled as a drill everywhere ({', '.join(DRILLS)}). The first line plans "
         "the response at once; it shows on the screen.", run_drill, {"scenario": " | ".join(DRILLS)}),
    Tool("report_incident", "Open an incident the team sees: the first line plans the response and drafts what others need "
         "to know.", report_incident, {"title": "one line", "detail": "what is seen: times, addresses, systems"}),
    Tool("resolve_incident", "Close an incident (it stays in the record).", resolve_incident, {"incident": "incident id"}),
    Tool("reopen_incident", "Propose reopening a resolved incident, with its earlier plan.", reopen_incident,
         {"incident": "incident id"}),
    Tool("execute_control", "Prepare executing a step of an incident's plan that runs one of the organization's "
         "capabilities; the team approves it under your answer, after confirming its sign-off.", execute_control,
         {"incident": "incident id", "control": "control id"}),
    Tool("draft_share", "Draft what others need from you now, from an incident or a disclosed need. A draft waits for the "
         "team's approval, except that while the team's rule on GREEN items is on (the profile says so), a GREEN or CLEAR "
         "draft whose sources were all found publishes without a click: say so when that rule is on.",
         draft_share, {"incident": "incident id (or)", "need": "need id"}),
    Tool("publish_share", "Prepare publishing a ready share draft; the team reviews it on the Share screen and approves "
         "it there.", publish_share,
         {"share": "share draft id"}),
    Tool("dismiss_share", "Set a share draft aside.", dismiss_share, {"share": "share draft id"}),
    Tool("restore_share", "Propose bringing back a share draft set aside with Not now.", restore_share, {"share": "share draft id"}),
    Tool("remove_file", "Propose removing an uploaded file and its stored record; the person confirms first. Other "
         "organizations' copies stay, and existing findings say source removed.", remove_file, {"path": "stored file path"}),
    Tool("record_review", "Record the team's decision on a finding: confirmed, ruled_out, assumed, insufficient, or clear to "
         "withdraw a decision. This is a proposal the person confirms; then the analysis follows it.", record_review,
         {"finding": "finding id, e.g. A3", "status": "confirmed|ruled_out|assumed|insufficient|clear",
          "reason": "for ruled_out: why (e.g. not_reachable, not_used, mitigated)", "note": "the team's words"}),
    Tool("draft_need", "Draft the information need for a chokepoint: what would be disclosed and what stays private.",
         draft_need, {"chokepoint": "chokepoint id, e.g. CP:across"}),
    Tool("withdraw_need", "Propose withdrawing your organization's disclosure; other askers and history stay.",
         withdraw_need, {"need": "need id", "reason": "why; kept in your organization's history"}),
    Tool("disclose_need", "Prepare disclosing that need to the community; the team reviews it on the Share screen "
         "(its TLP, anonymity, what stays private) and approves it there.",
         disclose_need, {"chokepoint": "chokepoint id", "tlp": "CLEAR, GREEN, AMBER, AMBER+STRICT or RED (above GREEN it "
                                                        "reaches only those the community's relationships name for it: "
                                                        "its askers, the providers that cover it and, at AMBER, those "
                                                        "that depend on it; the review shows whom)"}),
    Tool("countermeasure", "Produce a countermeasure for a finding: patch (a diff), vex (a VEX statement), playbook (CACAO) "
         "or watch (a watch rule on the chain).", countermeasure, {"finding": "finding id", "type": "patch|vex|playbook|watch"}),
    Tool("draft_profile", "Draft the organization's profile again from its files (what it protects, operates, can verify, "
         "how it shares).", draft_profile),
    Tool("save_profile", "Put the team's changes to the organization's profile in a draft for the team to review and save "
         "in Profile (saving publishes its directory entry to every member; you never save it): read it with the profile "
         "tool, change what the team asked, and give the whole profile back. Confidential terms can be added here, not "
         "removed; whether GREEN items are published without approval is not changed here: the team switches it on the "
         "screen.", save_profile, {"profile": "the whole profile object"}),
    Tool("read_capabilities", "Read the response capabilities again from the files, each part with its sources.",
         read_capabilities),
    Tool("reanalyze", "Run the organization's analysis again.", reanalyze),
    Tool("export_links", "Links the team can open to download: the response capabilities, or one incident's plan, as a "
         "CACAO 2.0 playbook; the findings as CSAF VEX.", export_links, {"incident": "incident id"}),
]
PROVIDER_ACTIONS = [
    Tool("rank_needs", "Rank the open needs for this provider: fit, value, pressure, with the methods to use.", rank_needs),
    Tool("plan_verification", "Plan how to verify one need, with a runnable scaffold.", plan_verification, {"need": "need id"}),
    Tool("draft_result", "Draft this provider's result for one need from its own files: what it shares and what stays "
         "private.", draft_result, {"need": "need id"}),
    Tool("claim_need", "Prepare claiming a need (others see that this provider works on it); the team reviews it on the "
         "Share screen and approves it there.", claim_need, {"need": "need id"}),
    Tool("unclaim_need", "Propose withdrawing your claim to work on a need; the person confirms before it changes.",
         unclaim_need, {"need": "need id"}),
    Tool("withdraw_result", "Propose withdrawing a result and notifying its recipients; history stays.", withdraw_result,
         {"finding": "your published finding id", "reason": "why; kept in your organization's history"}),
    Tool("replace_result", "Propose replacing your published result, keeping its history and notifying recipients. "
         "The person confirms the replacement text before it is published.", replace_result,
         {"finding": "your published finding id", "result": "no-issue-found|issue-found|partial", "summary": "replacement text",
          "reason": "why; kept in your history", "scope": "what the replacement checked"}),
    Tool("publish_result", "Prepare publishing the drafted result for a need; the team reviews it on the Share screen, "
         "may edit it there, and approves it there.",
         publish_result, {"need": "need id"}),
]
TOOLS = [*ORG_READ, *ORG_ACTIONS, *PROVIDER_ACTIONS]


# ------------------------------------------------------------------ the team's click
RESULTS = ("no-issue-found", "issue-found", "partial")


def _list(v) -> list:
    return [x for x in v if isinstance(x, str)] if isinstance(v, list) else []


def execute(S, kind: str, ident: str, a: dict, by: dict, confirm=None, groups: list[str] | None = None) -> dict:
    """Run an approved action with the handler the screen uses, as the person who approved it (``by``, in their
    ``groups`` of the organization): a step of a plan with the sign-off that person confirmed (``confirm``); what
    reaches others with what that person saw and chose in its Share review (``confirm``, checked by ``reviewed``): the
    preview it publishes, the need's TLP, band and anonymity, the result as reviewed. What it is about is the
    prepared action's own, never the review's."""
    A = _app()
    args = a.get("args") or {}
    seen = confirm if isinstance(confirm, dict) else {}
    if kind == "org":
        if a["action"] == "report_incident":
            return _call(S, A.report_incident, ident, {"title": args["title"], "detail": args.get("detail") or ""}, by=by)
        if a["action"] == "withdraw_need":
            from .routes.withdrawals import withdraw_need as withdraw

            return _call(S, withdraw, ident, args["need"], {"reason": args["reason"]}, by=by)
        if a["action"] == "resolve_incident":
            return _call(S, A.incident_resolve, ident, args["incident"], by=by)
        if a["action"] == "record_review":
            return _call(S, A.review, ident, {"assessment_id": args["finding"], "status": args["status"],
                                           "reason_code": args.get("reason") or None, "note": args.get("note") or ""}, by=by)
        if a["action"] == "dismiss_share":
            return _call(S, A.dismiss_share, ident, args["share"], by=by)
        if a["action"] in ("reopen_incident", "restore_share", "remove_file"):
            from .routes import incidents, orgs, sharing

            fn, argument = {"reopen_incident": (incidents.incident_reopen, "incident"),
                            "restore_share": (sharing.restore_share, "share"), "remove_file": (orgs.remove_file, "path")}[a["action"]]
            return _call(S, fn, ident, args[argument], by=by)
        if a["action"] == "execute_control":
            return _call(S, A.incident_execute, ident, args["incident"],
                         {"control": args["control"], "confirm": confirm}, by=by, groups=groups)
        if a["action"] == "publish_share":
            # what it is recorded as for the verification fund is the approver's choice there, never the agent's
            return _call(S, A.publish_share, ident, args["share"], {"digest": seen.get("digest"),
                                                                    "contribution": seen.get("contribution")}, by=by)
        if a["action"] == "disclose_need":
            return _call(S, A.disclose, ident, {"chokepoint_id": args["chokepoint"], "digest": seen.get("digest"),
                                                "tlp": seen.get("tlp") or args.get("tlp") or "GREEN",
                                                "include_band": bool(seen.get("include_band", True)),
                                                "anonymous": bool(seen.get("anonymous", True))}, by=by)
    else:
        if a["action"] == "withdraw_result":
            from .result_changes import withdraw

            return _call(S, withdraw, ident, args["finding"], args["reason"], by)
        if a["action"] == "replace_result":
            return _call(S, A.submit_finding, args["payload"], by=by)
        if a["action"] == "unclaim_need":
            from .routes.community import unclaim_need as unclaim

            return _call(S, unclaim, args["need"], ident, by)
        if a["action"] == "claim_need":
            return _call(S, A.claim_need, args["need"], ident, by)
        if a["action"] == "publish_result":
            d = args.get("draft") or {}
            f = seen.get("finding") if isinstance(seen.get("finding"), dict) else {}
            bound = f.get("bound")
            # the result as the approver reviewed (and may have edited) it; what it discloses and the files it commits
            # to are the agent's draft, checked when it was drafted
            payload = {"need_id": args["need"], "verifier_id": ident, "title": d.get("title"),
                       "result": f.get("result") if f.get("result") in RESULTS else "partial",
                       "summary": str(f.get("summary") or ""), "scope": str(f.get("scope") or ""),
                       "evidence": _list(f.get("evidence")), "addresses": _list(f.get("addresses")),
                       "methods": _list(f.get("methods")), "tlp": f.get("tlp") or d.get("tlp") or "GREEN",
                       "bound": bound if isinstance(bound, dict) and bound.get("value") else None,
                       "disclosure": {"share": d.get("share") or [], "keep_private": d.get("keep_private") or [],
                                      "commitments": args.get("commitments") or []}}
            return _call(S, A.submit_finding, payload, by=by)
    return {"error": f"unknown action {a.get('action')}"}


def decide(S, chat, kind: str, ident: str, turn_id: str, approval_id: str, approve: bool, by: dict,
           confirm=None, oid: str | None = None, groups: list[str] | None = None) -> dict:
    """The decision of the signed-in person ``by`` (in their ``groups`` of the organization) on a prepared action: run
    it (approve: a step of a plan with the sign-off they confirmed, what reaches others with its Share review,
    ``confirm``) or set it aside (decline). Kept with the approval, and in the history of ``oid`` (the organization
    whose conversation it is)."""
    from .access import recorded
    from .trial_results import hides_reply

    by = recorded(by)
    turns = chat.history()
    t = next((x for x in turns if x.get("id") == turn_id), None)
    approvals = [] if hides_reply(S, t) else (t or {}).get("approvals") or []
    a = next((x for x in approvals if x.get("id") == approval_id), None)
    if not a:
        raise HTTPException(404, "no such prepared action")
    if a.get("status") != "pending":
        raise HTTPException(409, f"already {a.get('status')}")
    if approve:
        if a["action"] in REVIEWED:
            reviewed(a, confirm)  # what reaches others is approved in its Share review, or nothing runs
        r = execute(S, kind, ident, a, by, confirm, groups)
        a.update(status="error" if "error" in r else "done", result=r, decided=time.time(), decided_by=by)
    else:
        a.update(status="declined", decided=time.time(), decided_by=by)
    chat._save(turns)
    if oid:
        from . import history

        history.append(oid, "approval", approval_id, {"done": "approved", "error": "approved, not done",
                                                      "declined": "declined"}[a["status"]], by, action=a["action"],
                       summary=str(a.get("summary") or "")[:400],
                       **({"error": str(a["result"]["error"])[:300]} if a["status"] == "error" else {}))
    chat.emit({"type": "chat", "key": chat.key, "turn": t})
    return a
