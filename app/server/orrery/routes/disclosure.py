"""Disclosing a need: what an organization could tell the community about one chokepoint and what it keeps
back, and the disclosure itself, recorded in the organization's history under the signed-in person who disclosed it
(never in the need others see). A disclosure is recorded as a contribution to the verification fund: sharing from the
organization's own risk analysis, one per organization and need (``fund.py``; its rule is provisional,
``fund_rule.py``).

The backend prepares a need's title, question and evidence request for the TLP the
member chooses, as a share is (``need_outgoing``); the disclosure carries the digest of what the member reviewed and
publishes exactly that, or nothing: it never drafts the request again.

A signal joins an open need only when its organization may see that need and the review showed the join (``joins``, in
the digest): the need stays in its first asker's words, and the words reviewed are not published. A need it may not see
is never joined, and is to it as if it were not there: its own need takes another id (``_where_it_goes``)."""
from __future__ import annotations

import hashlib
import json
import re
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException

from risk_triage.sources import now_iso

from .. import access, fund, fund_rule, history, viewer
from .. import tlp as TLP
from ..commons import BANDS, need_tlp
from ..first_line import _on_need
from ..need_policy import OPEN_NEED
from ..member_agent import _member
from ..state import S
from ..trial_results import hides_reply, is_mock_reply, visible_reply, visible_requests

router = APIRouter()
# one refusal for whatever changed since the review, so that a need that may not be seen is not told from the rest
REVIEW_AGAIN = ("what would be disclosed has changed since you reviewed it (the analysis, your terms, the TLP or the need "
                "it would join): review it again")


def _band(v: float | None) -> str | None:
    if not v:
        return None
    return next(label for limit, label in BANDS if v < limit)


def _request_for(oid: str, tri: dict, cp: dict, draft_missing: bool = True) -> dict:
    """The agent's request for the information that would settle this chokepoint. If the analysis did not write one,
    the agent drafts it now (and it is saved with the analysis), when preparing the need (``draft_missing``); never
    when disclosing it, which publishes only what was prepared and reviewed."""
    R = S.resolver()
    target = cp["target"]

    def matching(requests):
        for request in visible_requests(S, requests):
            rt = str(request.get("target") or "")
            if rt and (rt == target or target in (R.text(rt) or []) or rt.lower() in (cp.get("title") or "").lower()):
                return request
        return None

    if existing := matching(tri.get("requests") or []):
        return existing
    if not draft_missing:
        raise HTTPException(409, "the request this need was prepared from is no longer in your analysis (it ran again): "
                                 "prepare the need again and review it before you disclose it")
    meta = S.orgs.meta(oid).read()
    try:
        member = _member("org", oid)[0]
    except RuntimeError as e:
        raise HTTPException(503, str(e)) from e
    out = member.run("orrery.disclosure-check",
                     "Draft the request for information that would settle the supplied organization's chokepoint.\n"
                     "Check shared_records for the same need from others. Final answer, one JSON object: "
                     '{"target": str, "title": "<short public title>", "question": str, "public_question": "<no component '
                     'names, amounts or file contents>", "evidence_needed": [str], "why": str, "joins_need": "<need id or null>"}',
                     data={"organization": {"name": meta["name"]},
                           "chokepoint": {k: cp.get(k) for k in ("target", "title", "question", "uncertainty",
                                                               "evidence_needed")}}, purpose="draft-request")
    drafted = out["final"] if isinstance(out["final"], dict) else {}

    def append_request(current):
        latest = next((item for item in current.get("chokepoints", []) if item["id"] == cp["id"]), None)
        if hides_reply(S, current) or latest != cp:
            raise HTTPException(409, "the chokepoint changed while its request was being drafted; prepare it again")
        requests = current.get("requests") or []
        if existing := matching(requests):
            return existing
        ids = (re.fullmatch(r"R(\d+)", str(item.get("id") or "")) for item in requests)
        number = max((int(match[1]) for match in ids if match), default=0) + 1
        request = {"id": f"R{number}", "target": target, "llm": member.model, **{key: drafted.get(key) for key in
                   ("title", "question", "public_question", "evidence_needed", "why", "joins_need")}}
        current["requests"] = [*requests, request]
        return request

    return S.orgs.doc(oid, "triage").update(append_request)


def asker_role(oid: str) -> str:
    """The role an asker's signal carries: ``supervisor`` when it supervises institutions in this community (the
    to-party of a relationship in force that grants it ``aggregates``, which the deployment's operator records), else
    ``institution``. Never its profile's roles, which the organization writes itself."""
    from .. import supervision

    return "supervisor" if supervision.institutions(S, oid) else "institution"


TITLE_MAX = 120  # characters of a need's title, which every member reads in the community record


def need_title(text: str) -> str:
    """A need's title from ``text`` (the agent's title, else the question): its first sentence when it fits in
    ``TITLE_MAX`` characters, else cut where a word ends and marked as cut (…): never mid-word."""
    text = re.sub(r"\s+", " ", str(text or "")).strip()
    m = re.match(r"(.{20,}?[?.!])(?:\s|$)", text)  # a sentence, not an abbreviation such as "e.g."
    first = m.group(1) if m else text
    if len(first) <= TITLE_MAX:
        return first
    cut = first[:TITLE_MAX]
    cut = cut[:cut.rfind(" ")] if " " in cut else cut
    return cut.rstrip(" ,;:-") + "…"


def _asks(n: dict, oid: str) -> bool:
    return any(x.get("from") == oid for x in n.get("requesters") or [])


def _topic(target: str, title: str) -> str:
    return f"n-{re.sub(r'[^a-z0-9]+', '-', target)}-{re.sub(r'[^a-z0-9]+', '-', title.lower())[:28].strip('-')}"


def _where_it_goes(oid: str, needs: list[dict], asked: str | None, topic: str) -> dict | None:
    """Find the named open need or the first visible open need for the topic, including legacy IDs."""
    see = viewer.Viewer(S, {"org": oid})
    named = next((n for n in needs if n["id"] == asked), None)
    if named is not None and named.get("status") in OPEN_NEED and see.may_see_need(named):
        return named
    legacy_id = re.compile(rf"{re.escape(topic)}(?:-\d+)?")
    topic_hash = hashlib.sha256(topic.encode()).hexdigest()
    for need in needs:
        saved_topic = need.get("topic_hash")
        if (need.get("status") in OPEN_NEED
                and (saved_topic == topic_hash or (saved_topic is None and legacy_id.fullmatch(need["id"])))
                and see.may_see_need(need)):
            return need
    return None


def _draft_need(oid: str, cp_id: str, draft_missing: bool = True) -> dict:
    """What this organization could disclose about one gap, and what it keeps back. The question is the agent's; band,
    withheld items and joins are facts; disclosing it is recorded as sharing from its own risk analysis, under the
    verification fund's provisional rule (``fund_rule``)."""
    tri = visible_reply(S, S.orgs.doc(oid, "triage").read()) or {}
    meta = S.orgs.meta(oid).read()
    cp = next((c for c in tri.get("chokepoints", []) if c["id"] == cp_id), None)
    if cp is None:
        raise HTTPException(404, "unknown chokepoint")
    R = S.resolver()
    target = cp["target"]
    name = R.name(target)
    req = _request_for(oid, tri, cp, draft_missing)
    question = req.get("public_question") or req.get("question") or cp.get("question")
    title = need_title(req.get("title") or question)
    grounded = [x for x in cp.get("exposures", []) if x.get("support") in ("verified", "parsed", "supported")
                and x.get("value") and x.get("value_basis") == "stated"]
    upper = max((x["value"] for x in grounded), default=None)
    d = S.community.read()
    providers = [v["name"] for v in d["verifiers"] if any(m["target"] == target for m in v.get("modules", []))]
    withheld = sorted({x["name"] for x in cp.get("exposures", [])})
    selected = _where_it_goes(oid, d["needs"], req.get("joins_need"), _topic(target, title))
    joins = selected if selected and not _asks(selected, oid) else None
    role = asker_role(oid)
    evidence = req.get("evidence_needed") or cp.get("evidence_needed") or []
    evidence = evidence if isinstance(evidence, list) else [evidence]
    model = req.get("llm") or (tri["llm"] if is_mock_reply(tri) else "")
    return {
        "chokepoint": cp_id, "target": target, "targetName": name, "need_id": selected["id"] if selected else None,
        "question_type": "agent-drafted", "_asked": req.get("joins_need"), "llm": model,
        "title": title, "question": question, "why": req.get("why"), "role": role,
        "evidence_needed": [str(e) for e in evidence],
        "exposure_band": _band(upper),
        "withheld": [f"component names ({', '.join(withheld)})" if withheld else None,
                     f"exact value (~${upper:,.0f}); only a band is offered" if upper else None,
                     "file paths and quotes used as evidence", "your other dependencies and open questions",
                     f"your name ({meta['name']}) unless you choose to sign the disclosure"],
        # the need its signal would join, in the words those it reaches read: a need this organization may see
        "joins": ({"id": joins["id"], "title": joins.get("title"), "question": joins.get("question"), "tlp": need_tlp(joins),
                   "institutions": sum(1 for x in joins["requesters"] if x.get("role") == "institution"),
                   "supervisors": sum(1 for x in joins["requesters"] if x.get("role") == "supervisor")} if joins else None),
        "providers": providers,
        # what disclosing it is recorded as for the verification fund (the operator confirms it)
        "contribution": {"type": "own-analysis"}, "fund_rule": fund_rule.described(),
        "drafted_from": f"the agent's request for chokepoint {cp['title'].split(' — ')[0]}",
    }


def need_outgoing(oid: str, d: dict, tlp: str) -> dict:
    """What disclosing the need publishes (its title, its question and the evidence it asks for), as the backend prepares
    it for ``tlp`` with what is internal to the organization replaced (``pseudonymize.outgoing``, as a share's preview),
    with the digest the disclosure must carry back, which says too which need it joins (``joins``): a join that appeared
    or went since the review is a change like any other. When preparation fails, nothing is disclosed
    (``DisclosureRefused``)."""
    from .. import pseudonymize as ps
    from ..first_line import org_terms, share_engine

    keep = [d["target"], d.get("targetName") or ""]
    view = {"title": str(d.get("title") or ""), "question": str(d.get("question") or ""),
            "evidence_needed": [str(e) for e in d.get("evidence_needed") or []]}
    out = ps.outgoing(view, org_terms(oid, keep), tlp, engine=share_engine(oid), keep=keep)
    joined = (d.get("joins") or {}).get("id")
    if joined:
        out["digest"] = hashlib.sha256(json.dumps([out["digest"], joined]).encode()).hexdigest()
    return out


@router.post("/api/orgs/{oid}/need-draft")
def need_draft(oid: str, payload: dict):
    """What the organization could disclose about one chokepoint, and that text as it would leave at the TLP chosen
    (``tlp``, GREEN unless given): ``outgoing``, with its digest. A change like any other (it may run the agent and
    store the request it drafts), so it is a POST and carries the CSRF token."""
    tlp = TLP.require((payload or {}).get("tlp") or "GREEN")
    d = _draft_need(oid, str(payload.get("chokepoint_id") or ""))
    d.pop("_asked")
    d["withheld"] = [w for w in d["withheld"] if w]
    d["outgoing"] = need_outgoing(oid, d, tlp)
    return d


@router.post("/api/orgs/{oid}/disclose")
def disclose(oid: str, payload: dict, by: dict = Depends(access.signer)):
    """Disclose the need prepared and reviewed (its digest), as the signed-in person. Its signal is recorded as a
    contribution of sharing from the organization's own risk analysis; disclosed again (another TLP, band or anonymity),
    the signal keeps the contribution it was first recorded with."""
    by = access.recorded(by)
    # the asker's TLP decides who the need reaches, along the relationships (``commons.audience_policy``): above
    # GREEN, only the organizations it concerns (its askers and the providers that cover its target, and others a
    # relationship names when the asker signs it)
    tlp = TLP.require(payload.get("tlp"), "GREEN")
    seen = payload.get("digest")
    if not isinstance(seen, str) or not seen:
        raise HTTPException(400, "review the need first: disclosing it publishes exactly what its preparation showed "
                                 "(its digest)")
    # Publish the prepared and reviewed request without drafting it again.
    draft = _draft_need(oid, str(payload.get("chokepoint_id") or ""), draft_missing=False)
    out = need_outgoing(oid, draft, tlp)
    if out["digest"] != seen:
        raise HTTPException(409, REVIEW_AGAIN)
    public = out["view"]
    meta = S.orgs.meta(oid).read()
    anonymous = bool(payload.get("anonymous", True))
    signal = {"from": oid, "role": draft["role"], "at": now_iso()[:10], "tlp": tlp,
              "exposure_band": draft["exposure_band"] if payload.get("include_band", True) else None,
              "anonymous": anonymous}
    topic = _topic(draft["target"], draft["title"])

    def upd(d):
        n = _where_it_goes(oid, d["needs"], draft["_asked"], topic)
        shown = (draft.get("joins") or {}).get("id")
        joined = n["id"] if n and not _asks(n, oid) else None
        if joined != shown or (draft["need_id"] and (n is None or n["id"] != draft["need_id"])):
            raise HTTPException(409, REVIEW_AGAIN)
        # a signed disclosure lists the organization as a member depending on what it disclosed; an
        # anonymous one lists nothing about it
        if not anonymous and not any(m["id"] == oid for m in d["members"]):
            d["members"].append({"id": oid, "name": meta["name"], "sample": False, "role": draft["role"],
                                 "kind": "Uploaded organization", "tlp": tlp,
                                 "depends_on": [draft["target"]]})  # only what was disclosed
        elif not anonymous:
            m = next(m for m in d["members"] if m["id"] == oid)
            if draft["target"] not in m["depends_on"]:
                m["depends_on"].append(draft["target"])
        if n is None:
            ids = {need["id"] for need in d["needs"]}
            while (nid := f"n-{uuid4().hex}") in ids:
                pass
            n = {"id": nid, "target": draft["target"], "tlp": tlp, "topic_hash": hashlib.sha256(topic.encode()).hexdigest(),
                 "question_type": draft["question_type"], "title": public["title"], "question": public["question"],
                 "evidence_needed": public["evidence_needed"], "status": "open", "requesters": []}
            d["needs"].append(n)
        prior = next((x for x in n["requesters"] if x.get("from") == oid), None)
        prior = prior or next((x for x in reversed(n.get("withdrawn_requesters") or []) if x.get("from") == oid), {})
        signal["contribution"] = prior.get("contribution") or fund.contribution("own-analysis")
        n["requesters"] = [x for x in n["requesters"] if x.get("from") != oid] + [signal]
        return n

    n = S.community.update(upd)
    history.append(oid, "need", n["id"], "disclosed", by, chokepoint=draft["chokepoint"], tlp=tlp, anonymous=anonymous,
                   exposure_band=signal["exposure_band"], digest=out["digest"], replaced=len(out["replacements"]))
    S.request_sync()
    S.emit({"type": "community", "need": n})
    _on_need(n, requester=oid)
    # as the asker sees it: the other askers are not named
    return {"need": viewer.redact_need(n, oid), "contribution": fund.own(signal["contribution"]),
            "fund_rule": fund_rule.described()}
