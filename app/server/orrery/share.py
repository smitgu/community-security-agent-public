"""The sharing side of the first line: what an organization should give the community now.

The counterpart of the incident plan. When something happens that this organization is
the one to report, its agent drafts what others need, with minimum disclosure, ready for
the team to approve. Three things start a draft:

* a disclosed need about something the organization operates or maintains;
* the organization's own incident;
* an alert on something it operates;
* a coordinated disclosure its team starts under an embargo it is the sending side of (``disclosure``): an advisory
  for the affected parties first, at AMBER+STRICT, which the embargo releases to every member as GREEN at its date,
  exactly as approved (so it is prepared as every member will read it: ``first_line.share_outgoing``).

Each shared fact names the line of the organization's own files (with the words on it) or the
shared record it comes from; the same source checker as the response plans and the conversation
(``respond.source_checker``) checks them and the draft's evidence, sends what it cannot find back
to the agent once, and the draft keeps what it found (``sources_checked``) for the team to see
before it approves.

A published draft reaches the organizations that depend on what it is about, and their
agents re-assess at once.
"""
from __future__ import annotations

import hashlib
import json
import re
import time
import uuid

from risk_triage.sources import now_iso

from . import tlp as TLP

SHARE_SHAPE = """Final answer, one JSON object:
{"worth_sharing": true|false, "why_now": "<why others need this now, or why nothing would help them>",
 "kind": "answer|incident-report|advisory", "target": "<entity id the information is about>",
 "title": "<short public title>", "result": "issue-found|no-issue-found|partial|observed",
 "scope": "<what this covers and what it does not>",
 "summary": "<what others need to know, with no private details>",
 "indicators": [{"type": "address|ip|domain|account|hash|other", "value": str, "note": str}],
 "what_stopped_it": str, "impact": str, "remedy": "<what others can do>",
 "evidence": ["path:line - what it shows (kept private; only a hash of the file is published)"],
 "share": [{"what": str, "answers": "<which question or whose need it serves>",
            "source": "<path>:<line> of your files, or a shared record id, that the fact comes from",
            "quote": "<for a file: the exact words on those lines>"}],
 "keep_private": [{"what": str, "why": str}],
 "tlp": "CLEAR|GREEN|AMBER|AMBER+STRICT|RED", "audience": "everyone|dependents|requesters"}
Every source is checked against the files and the records before the team sees the draft; the sources and quotes stay
with this organization (only a hash of each cited file is published)."""

# Whom each TLP reaches is what the relationships registry says now (``relationships.reach_text``), given in the task
# as well as in the skill (app/agent/skills/orrery-sharing), so the task alone carries what the server applies.
BEFORE_IT_LEAVES = """The team can change the TLP before approving. Before it leaves, what is internal to this organization
(internal names, hosts, accounts, its own addresses, people, file references, secrets) is replaced by placeholders as far
as the TLP requires, and the team sees exactly what will be shared; still write it without them."""

KIND_OF_TRIGGER = {"need": "answer", "incident": "incident-report", "alert": "advisory", "disclosure": "advisory"}


def new_item(trigger: dict) -> dict:
    return {"id": uuid.uuid4().hex[:10], "at": now_iso(), "ts": time.time(), "trigger": trigger, "status": "drafting",
            "draft": None}


def task_for(trigger: dict, name: str) -> str:
    k = trigger.get("kind")
    if k == "need":
        return (f"A member of the community disclosed a need about {trigger.get('target')}, which {name} operates, maintains or "
                f"can verify. Their question (with their private details removed): {trigger.get('question')}\n"
                f"Evidence they would accept: {trigger.get('evidence_needed') or 'not stated'}\n"
                f"Prepare {name}'s answer from its own records, if it has one.")
    if k == "incident":
        return (f"{name} has an incident: {trigger.get('title')}\n{trigger.get('detail') or ''}\n"
                f"Its response plan so far: {json.dumps(trigger.get('plan') or {}, ensure_ascii=False)[:6000]}\n"
                f"Prepare what other members should know now, so they can check and protect themselves.")
    if k == "alert":
        return (f"An alert concerns {trigger.get('target')}, which {name} operates: {trigger.get('title')}\n"
                f"{trigger.get('detail') or ''}\nPrepare what the organizations that depend on it should know now.")
    if k == "disclosure":
        return (f"{name} discloses what it found about {trigger.get('target')} in coordination, under the embargo "
                f"{trigger.get('name')}: first to the affected parties ({', '.join(trigger.get('parties') or []) or 'none named'} "
                f"and, named as recipients, the organizations that depend on it), then to every member when the embargo "
                f"is released on {trigger.get('release_at')}.\n"
                f"Prepare the advisory from its own files: what is affected, how an organization tells whether it is, "
                f"what to do now and what the fix is. No exploit detail beyond what the affected need to fix it. The "
                f"embargo holds only TLP:AMBER+STRICT: keep that TLP. At the release every member reads it exactly as "
                f"written, so it is prepared as for TLP:GREEN (your internal names, hosts and addresses replaced): write "
                f"nothing every member may not read.")
    return f"Prepare what {name} should share now about: {json.dumps(trigger, ensure_ascii=False)[:2000]}"


def reach_kind(trigger: dict) -> str:
    """What a draft started by ``trigger`` is, for whom each TLP reaches (``relationships.reach``)."""
    return "answer" if trigger.get("kind") == "need" else "report"


def draft(member, name: str, trigger: dict, profile_text: str, on_event=None, check=None, reach: str = "") -> dict:
    """The draft, by the organization's agent: its files, the shared records, the web, its profile. ``check``: the
    source checker over the organization's files and the records it may cite (``respond.source_checker``); what it
    cannot find goes back to the agent, and what it found is kept with the draft (``sources_checked``). ``reach``:
    whom each TLP reaches for it, as the relationships say now (``relationships.reach_text``)."""
    if check is None:
        raise ValueError("a share draft's sources are checked: give the source checker")
    if not reach:
        raise ValueError("a share draft's task says whom each TLP reaches: give the relationships' reach_text")
    out = member.run("orrery.sharing",
                     task_for(trigger, name) + f"\n\n{profile_text}\n\n{reach}\n{BEFORE_IT_LEAVES}\n\n{SHARE_SHAPE}",
                     purpose="share", on_event=on_event,
                     review=lambda final: source_problems(final, check))
    d = out["final"] if isinstance(out["final"], dict) else {"worth_sharing": False, "why_now": str(out["final"])}
    d.setdefault("kind", KIND_OF_TRIGGER.get(trigger.get("kind"), "advisory"))
    if trigger.get("target") and not d.get("target"):
        d["target"] = trigger["target"]
    for k in ("indicators", "evidence", "share", "keep_private"):
        v = d.get(k)
        d[k] = v if isinstance(v, list) else [v] if v else []
    try:  # the agent's choice when it names a TLP 2.0 label; AMBER (the organizations it concerns) otherwise
        d["tlp"] = TLP.parse(d.get("tlp"), "AMBER")
    except ValueError:
        d["tlp"] = "AMBER"
    if trigger.get("kind") == "disclosure":  # the embargo holds AMBER+STRICT only; the team may still change it
        d["tlp"] = "AMBER+STRICT"
    return {**d, **sources_checked(d, check)}


LINK = re.compile(r"^https?://\S+$", re.I)
_SHOWS = re.compile(r"\s[-–—]\s")


def sources_checked(d: dict, check) -> dict:
    """A draft's sources as ``check`` (``respond.source_checker``) finds them: ``checked.share``, for each shared fact,
    its source with its quote checked (None when it names none); ``checked.evidence``, each evidence reference that is
    not a public link; ``unfound``: how many of them could not be found, or name no source. Shown before approval."""
    listed = lambda k: d[k] if isinstance(d.get(k), list) else [d[k]] if d.get(k) else []  # noqa: E731
    share = []
    for x in listed("share"):
        src = str(x.get("source") or "").strip() if isinstance(x, dict) else ""
        share.append((check([{"ref": src, "quote": x.get("quote") or "", "fact": x.get("what") or ""}]) or [None])[0]
                     if src else None)
    evidence = []
    for e in listed("evidence"):
        ref, *shows = _SHOWS.split(str(e).strip(), maxsplit=1)
        if ref and not LINK.match(ref):
            evidence.extend(check([{"ref": ref, "fact": shows[0] if shows else ""}]))
    unfound = sum(1 for b in [*share, *evidence] if b is None or not b.get("ok"))
    return {"checked": {"share": share, "evidence": evidence}, "unfound": unfound}


def source_problems(final, check) -> list[str]:
    """What a drafted share or result cites that the source checker cannot find, for the agent to correct once."""
    if not isinstance(final, dict):
        return []
    c = sources_checked(final, check)["checked"]
    items = final["share"] if isinstance(final.get("share"), list) else [final["share"]] if final.get("share") else []
    out = []
    for i, (x, b) in enumerate(zip(items, c["share"])):
        what = str((x or {}).get("what") or "")[:80] if isinstance(x, dict) else ""
        if b is None:
            out.append(f"share[{i}] (“{what}”) names no source: give the <path>:<line> (with the exact words) or the "
                       "record id it comes from, or remove it")
        elif not b.get("ok"):
            out.append(f"share[{i}] (“{what}”): {b['ref']}: {b.get('note') or 'not found'}; read it and correct the "
                       "line or the quote, or remove the fact")
    for b in c["evidence"]:
        if not b.get("ok"):
            out.append(f"evidence {b['ref']}: {b.get('note') or 'not found'}")
    return out


def public_evidence(refs) -> list[str]:
    """Of a result's evidence, what may be published: public links. A reference to the provider's own files
    ("path:line - what it shows") is not: those files are cited by SHA-256 only (``commitments``)."""
    return [str(r).strip() for r in refs or [] if LINK.match(str(r).strip())]


def private_refs(refs) -> list[str]:
    """The evidence references that are not public links: they stay with the organization."""
    return [str(r) for r in refs or [] if str(r).strip() and not LINK.match(str(r).strip())]


def public_disclosure(disc: dict | None) -> dict | None:
    """What a result says it disclosed, as published: each shared fact with the question it answers (not the
    file and line it came from), the commitments to the private files, and how many items stayed private."""
    if not isinstance(disc, dict):
        return disc
    out = dict(disc)
    if isinstance(disc.get("share"), list):
        out["share"] = [{k: v for k, v in x.items() if k != "source"} if isinstance(x, dict) else x for x in disc["share"]]
    if isinstance(out.get("keep_private"), list):  # stored before only the count was kept
        out["kept_private"] = len(out.pop("keep_private"))
    return out


def commitments(raw, draft: dict) -> list[dict]:
    """The private files a draft rests on, published as SHA-256 only: anyone can later check that a
    disclosed file is the one the draft cited, without the file being disclosed now."""
    paths = set()
    for ref in [*(draft.get("evidence") or []), *[s.get("source") or "" for s in draft.get("share") or [] if isinstance(s, dict)]]:
        m = re.match(r"^([^\s:]+\.[A-Za-z0-9]+)", str(ref))
        if m:
            paths.add(m.group(1))
    out = []
    for p in sorted(paths):
        data = raw(p)
        if data is not None:
            out.append({"path": p, "sha256": hashlib.sha256(data).hexdigest()})
    return out


def chain_addresses(indicators) -> list[str]:
    """The indicators that are chain addresses (watched live on the chain monitor)."""
    return [i["value"] for i in indicators or [] if isinstance(i, dict) and re.fullmatch(r"0x[0-9a-fA-F]{40}", str(i.get("value") or ""))]


def typed_indicators(indicators) -> list[dict]:
    """Every indicator with its type and note (a domain, an IP, a hash, an account as well as an address), kept
    as structured facts: what STIX 2.1 would carry as indicator patterns."""
    return [{"type": str(i.get("type") or "other")[:20], "value": str(i["value"])[:300], "note": str(i.get("note") or "")[:300]}
            for i in indicators or [] if isinstance(i, dict) and str(i.get("value") or "").strip()][:100]


def report_item(oid: str, name: str, d: dict, commits: list[dict]) -> dict:
    """A published incident report or advisory, in the community's shared-item form."""
    addrs = chain_addresses(d.get("indicators"))
    other = [f"{i.get('type')}: {i.get('value')}" + (f" ({i.get('note')})" if i.get("note") else "")
             for i in d.get("indicators") or [] if isinstance(i, dict) and i.get("value") and i.get("value") not in addrs]
    summary = "\n".join(x for x in [d.get("summary") or "",
                                    f"What stopped it: {d['what_stopped_it']}" if d.get("what_stopped_it") else "",
                                    f"What others can do: {d['remedy']}" if d.get("remedy") else "",
                                    ("Other indicators: " + "; ".join(other)) if other else ""] if x)
    # an id of its own: two reports of one organization in the same second are two records
    return {"id": f"REPORT:{oid}:{int(time.time())}-{uuid.uuid4().hex[:6]}", "kind": "incident",
            "title": d.get("title") or "Report", "summary": summary, "publisher": name, "verifier_name": name, "org": oid,
            "at": now_iso(), "tlp": TLP.parse(d.get("tlp"), "AMBER"), "severity": "high" if d.get("result") in ("issue-found", "observed") else "medium",
            "targets": [d["target"]] if d.get("target") else [], "addresses": addrs, "conditions": [d.get("scope") or ""],
            "indicators": typed_indicators(d.get("indicators")),
            "methods": ["first-hand observation" if d.get("kind") == "incident-report" else "operator's own records"],
            "report_kind": d.get("kind"), "audience": d.get("audience") or "everyone",
            "disclosure": {"share": [{k: str((x or {}).get(k) or "")[:400] for k in ("what", "answers")} for x in d.get("share") or [] if isinstance(x, dict)][:20],
                           "commitments": commits[:20], "kept_private": len(d.get("keep_private") or [])}}
