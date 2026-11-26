"""An organization's analysis results: what kinds of information carried each decision, the reviewers'
decisions (recorded under the signed-in person and applied at once), the history of a finding or an approval,
countermeasures for a finding, and a question about one finding."""
from __future__ import annotations

import asyncio

from fastapi import APIRouter, Depends, HTTPException

from risk_triage.model import to_dict
from risk_triage.sources import now_iso

from .. import access, actions, history
from ..analysis import _apply_reviews
from ..first_line import _incidents
from ..member_agent import _member
from ..state import S
from ..trial_results import incident_view, is_mock_reply, visible_reply, workspace_analysis

router = APIRouter()


@router.get("/api/orgs/{oid}/evidence")
def org_evidence(oid: str):
    """What carried this organization's decisions: for each finding and chokepoint of its analysis, the
    kinds of information its basis rests on (its own files, shared records by kind)."""
    from .. import evidence

    # what a scripted (mock) reply holds is neither counted nor named: only results an agent produced carry decisions
    scripted = False  # a scripted result was left out: the screen says an agent is needed, not that nothing ran

    def agent_made(result: dict | None) -> dict:
        nonlocal scripted
        if is_mock_reply(result):
            scripted = True
            return {}
        return visible_reply(S, result) or {}

    tri = agent_made(S.orgs.doc(oid, "triage").read())
    items = S.intel.items
    rows: dict[str, dict] = {}

    def add(info: str, decision: dict, ref: str, title: str, fact: str) -> None:
        label, standard, position = evidence.TYPES.get(info, (info, "", ""))
        row = rows.setdefault(info, {"info": info, "label": label, "standard": standard, "position": position,
                                     "decisions": 0, "examples": [], "_seen": {}})
        ex = row["_seen"].get(decision["id"])
        if ex is None:  # each decision once, with the facts this kind of information gave it
            ex = row["_seen"][decision["id"]] = {**decision, "facts": []}
            row["decisions"] += 1
            row["examples"].append(ex)
        if len(ex["facts"]) < 4:
            ex["facts"].append({"ref": ref, "source_title": title, "fact": fact[:240]})

    findings = {f["id"]: f for f in S.community.read().get("findings") or []}

    def shared(iid: str) -> tuple[str, str]:
        it = items.get(iid)
        if it is None:
            f = findings.get(iid)
            if f is not None:  # a provider's published result
                return "verifier-result", f"{f.get('verifier_name') or f.get('verifier_id')}: {f.get('title') or f.get('result')}"
            return evidence.classify({"type": "shared", "id": iid}), iid  # no longer in the local index: by its id
        return evidence.classify({"type": "shared", "kind": it.kind, "id": it.id, "publisher": it.provenance.publisher}), it.title

    for a in tri.get("assessments") or []:
        dec = {"id": a["id"], "kind": "finding", "title": a.get("title"), "state": a.get("applicability"), "priority": a.get("priority")}
        if a.get("item_id") and not str(a["item_id"]).startswith("agent:"):  # agent: found in its own files only
            info, title = shared(a["item_id"])
            add(info, dec, a["item_id"], title, "what the finding is about")
        for e in a.get("evidence") or []:
            if e.get("kind") == "file":
                add("own-files", dec, e.get("ref") or "", e.get("ref") or "", e.get("excerpt") or "")
            elif e.get("kind") == "item":
                info, title = shared(str(e.get("ref") or ""))
                add(info, dec, e.get("ref") or "", title, e.get("excerpt") or "")
    control_doc = agent_made(S.orgs.doc(oid, "controls").read())
    controls = {c["id"]: c for c in control_doc.get("controls") or []}
    by_kind = {"file": "own-files", "finding": "own-analysis", "chokepoint": "own-analysis", "control": "capability",
               "tx": "chain", "block": "chain", "event": "chain"}
    steps = 0
    for inc in (_incidents(oid).read() or {}).get("items", []):
        if is_mock_reply(inc):  # its plan was scripted: its steps are no decisions
            scripted = True
            continue
        p = incident_view(S, inc).get("plan") or {}
        for i, a in enumerate(p.get("actions") or []):
            steps += 1
            dec = {"id": f"{inc['id']}:{i}", "kind": "response", "title": a.get("what") or a.get("control"),
                   "state": "drill" if inc["event"].get("drill") else p.get("severity"), "priority": None}
            if a.get("control") in controls:  # the step runs one of the organization's capabilities
                c = controls[a["control"]]
                add("capability", dec, c["id"], c.get("name") or c["id"], "; ".join(
                    f"{k}: {c.get(k)}" for k in ("who", "approval", "time_to_effect") if c.get(k))[:240])
            for b in a.get("basis") or []:
                if not b.get("ok"):
                    continue
                if b.get("kind") == "record":
                    info, title = shared(b["ref"])
                else:
                    info, title = by_kind.get(b.get("kind"), "none"), b["ref"]
                add(info, dec, b["ref"], title, b.get("fact") or b.get("quote") or "")
    for c in tri.get("chokepoints") or []:
        dec = {"id": c["id"], "kind": "chokepoint", "title": c.get("title"), "state": "insufficient", "priority": None}
        for f in c.get("verified_by") or []:  # results others published about it
            fid = f.get("id") if isinstance(f, dict) else str(f)
            info, title = shared(fid)
            if info == "shared-other" and isinstance(f, dict):  # a result not (yet) in the local index
                info, title = "verifier-result", f"{f.get('by') or 'a provider'}: {f.get('result') or 'result'}"
            add(info, dec, fid, title, (f.get("scope") if isinstance(f, dict) else "") or "a published result about it")
        lb = c.get("loss_bound") or {}
        if lb.get("record"):
            info, title = shared(str(lb["record"]))
            add(info, dec, lb["record"], title, f"loss bound: {lb.get('status')}")
    out = sorted(rows.values(), key=lambda x: -x["decisions"])
    for x in out:
        x.pop("_seen", None)
    return {"rows": out, "scripted": scripted,
            "decisions": len(tri.get("assessments") or []) + len(tri.get("chokepoints") or []) + steps}


def _reassess(oid: str) -> dict:
    """Re-apply the reviewers' decisions (``history.reviews``) to the stored analysis (no model call)."""
    def upd(tri):
        _apply_reviews(tri, history.reviews(oid))
        tri["reassessedAt"] = now_iso()
        states = [a["applicability"] for a in tri.get("assessments", [])]
        prios = [a["priority"] for a in tri.get("assessments", [])]
        tri["stats"] = {**(tri.get("stats") or {}), "byState": {k: states.count(k) for k in set(states)},
                        "byPriority": {k: prios.count(k) for k in set(prios)}}
        return tri

    return S.orgs.doc(oid, "triage").update(upd)


REVIEW_STATUSES = ("confirmed", "ruled_out", "assumed", "insufficient", "clear")


@router.post("/api/orgs/{oid}/review")
async def review(oid: str, payload: dict, by: dict = Depends(access.signer)):
    """The team's decision on one finding (``clear`` withdraws it), recorded in the history under the signed-in person
    (``by``; through the agent, the person who asked it) and applied to the stored analysis at once."""
    aid = str(payload.get("assessment_id") or "")
    status = payload.get("status")
    if status not in REVIEW_STATUSES:
        raise HTTPException(400, f"status must be one of {', '.join(REVIEW_STATUSES)}")
    tri = visible_reply(S, S.orgs.doc(oid, "triage").read()) or {}
    a = next((x for x in tri.get("assessments", []) if x["id"] == aid), None)
    if a is None:
        raise HTTPException(404, "unknown finding")
    with history._LOCK:
        entry = history.review(oid, a, status, access.recorded(by), str(payload.get("reason_code") or "")[:80],
                               str(payload.get("note") or "")[:2000])
    out = await asyncio.to_thread(_reassess, oid)
    await S.bus.publish({"type": "triage", "org": oid})
    return {**out, "undo_review": entry["ts"]}


@router.post("/api/orgs/{oid}/review/undo")
async def undo_review(oid: str, payload: dict, by: dict = Depends(access.signer)):
    """Restore the preceding review only while this remains the latest decision; never undo another member's edit."""
    aid = str(payload.get("assessment_id") or "")
    tri = visible_reply(S, S.orgs.doc(oid, "triage").read()) or {}
    a = next((a for a in tri.get("assessments", []) if a["id"] == aid), None)
    if a is None:
        raise HTTPException(404, "this finding is no longer in the analysis; open its history instead")
    with history._LOCK:
        entries = [e for e in history.entries(oid, "finding", history.key(a)) if e.get("event") == "review"]
        if not entries or entries[-1]["ts"] != payload.get("review"):
            raise HTTPException(409, "the review changed meanwhile; your Undo did not replace that newer decision")
        previous = entries[-2].get("review") or {} if len(entries) > 1 else {}
        history.review(oid, a, previous.get("status") or "clear", access.recorded(by),
                       previous.get("reason_code") or "", previous.get("note") or "")
    out = await asyncio.to_thread(_reassess, oid)
    await S.bus.publish({"type": "triage", "org": oid})
    return out


@router.get("/api/orgs/{oid}/history")
def org_history(oid: str, subject: str, id: str):
    """The history of one finding (``subject=finding``, ``id``: its id in the analysis now), incident, share draft or
    need of this organization: each entry with who and when, newest first."""
    if subject == "finding":
        return {"entries": history.of_finding(oid, id)}
    if subject == "share":
        from ..first_line import visible_share

        if visible_share(oid, id) is None:
            return {"entries": []}
    return {"entries": list(reversed(history.entries(oid, subject, id)))}


@router.post("/api/orgs/{oid}/action")
async def run_action(oid: str, payload: dict):
    org, tri = workspace_analysis(S, oid)
    meta = S.orgs.meta(oid).read()
    a = next((x for x in (tri or {}).get("assessments", []) if x["id"] == payload.get("assessment_id")), None)
    kind = payload.get("type")
    comp = next((c for c in (org or {}).get("components", []) if a and c["id"] == a["component_id"]), {})
    if kind == "patch" and a:
        files = S.orgs.read_files(oid)
        act = next((x for x in a["actions"] if x["type"] == "patch" and (x.get("pin") == payload.get("pin"))), None) or {}
        if act.get("pin"):
            return actions.pin_patch(files, comp.get("paths") or [])
        return actions.upgrade_patch(files, act.get("packages") or [act.get("package") or ""], act.get("to") or "")
    if kind == "vex" and a:
        return actions.vex(meta["name"], a, to_dict(S.intel.items[a["item_id"]]), comp.get("name", a["component_id"]))
    if kind == "playbook" and a:
        return actions.playbook(meta["name"], a, comp)
    if kind == "watch":
        w = S.watch.setdefault(oid, {"addresses": set(), "targets": set(), "baseline": {}})
        w["addresses"].update(x.lower() for x in payload.get("addresses") or (a or {}).get("actions", [{}])[0].get("addresses", []) or [])
        for x in (a or {}).get("actions", []):
            if x["type"] == "watch":
                w["targets"].update(t for t in x.get("targets", []) if t in S.labels.clusters)
                w["addresses"].update(ad.lower() for ad in x.get("addresses", []))
        return {"kind": "watch", "addresses": sorted(w["addresses"]), "targets": sorted(w["targets"]),
                "note": "Live rules are active on the chain monitor; alerts appear on the globe and in the alert feed."}
    raise HTTPException(400, "unknown action")


ASK_SHAPE = """Final answer, one JSON object:
{"answer": "<markdown, at most 180 words, citing path:line and record ids>", "citations": [str],
 "missing": ["<what is missing to answer fully, and whom to ask>"]}"""


@router.post("/api/orgs/{oid}/ask")
async def ask(oid: str, payload: dict):
    """A question about one finding, answered by the Orrery agent with the same tools."""
    meta = S.orgs.meta(oid).read()
    tri = visible_reply(S, S.orgs.doc(oid, "triage").read()) or {}
    a = next((x for x in tri.get("assessments", []) if x["id"] == payload.get("assessment_id")), None)
    q = str(payload.get("question") or "")[:500]
    if not a or not q:
        raise HTTPException(400, "assessment and question required")
    try:
        member = (await asyncio.to_thread(_member, "org", oid))[0]
    except RuntimeError as e:
        raise HTTPException(503, str(e)) from e
    finding = {k: a[k] for k in ("title", "item_id", "component_id", "applicability", "because", "unconfirmed", "decision")}
    finding["evidence"] = [e["ref"] for e in a.get("evidence", [])][:8]
    out = await asyncio.to_thread(member.run, "orrery.triage",
                                  "Answer the reviewer's supplied question about the finding.\n"
                                  "Answer from the files and the shared records; read what you cite. If "
                                  f"the answer is not there, say what is missing and whom to ask.\n\n{ASK_SHAPE}",
                                  data={"organization": {"name": meta["name"]}, "finding": finding, "question": q},
                                  purpose="ask")
    final = out["final"] if isinstance(out["final"], dict) else {"answer": str(out["final"])}
    return {"answer": final.get("answer") or "", "citations": final.get("citations") or [], "missing": final.get("missing") or [],
            "llm": member.model, "steps": out["steps"]}
