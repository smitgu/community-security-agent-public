"""The first line: incidents that may already be hurting an organization, answered in minutes.

* **Controls**: what the organization can execute to contain damage (pause, stop,
  revoke, rotate, withdraw, block, fail over), read by the agent from its own files
  with who, approval, time to effect, undo and evidence. They are private: shown to
  the organization and used by its agent, written to its private provenance graph,
  never shared.
* **Incidents**: a live chain alert, a shared record or a drill opens an incident;
  the agent answers with an ordered plan. The controls are information it can use (a
  control is prepared with one click); any other step it finds in the files it gives
  with where, as whom, the operation and the check.
* **Execution**: each action is prepared when a member approves it, after confirming that
  the sign-off its files state (``signoff``: who may run it, the approval it needs, each
  with its sources) is obtained; a sign-off that needs more than one person is shown as one
  click cannot give. The record keeps the approver (the signed-in person) and what they
  confirmed (``confirmed``). Orrery is not connected to any organization's systems: it
  produces exactly what would be executed (the Safe transaction, the command) and records
  what would run; nothing runs.
"""
from __future__ import annotations

import re
import time
import uuid

from risk_triage.agent import Tool
from risk_triage.sources import now_iso

CONTROLS_SHAPE = """Final answer, one JSON object:
{"controls": [{"id": "<short kebab-case id>", "name": str, "kind": "pause|stop|revoke|rotate|withdraw|block|failover|freeze|other",
  "components": ["<component id>"],
  "steps": [{"where": "<system, host, console or contract where it runs>", "as": "<account, role or signer that runs it>",
             "do": "<the exact command, API call, or contract call with its arguments>",
             "check": "<how to confirm it took effect>", "basis": [<source>]}],
  "who": "<people or role who may execute it>", "approval": str, "time_to_effect": "<as a file states it, else unknown>",
  "reversible": true|false, "undo": str, "breaks": str,
  "basis": {"who": [<source>], "approval": [<source>], "time_to_effect": [<source>], "reversible": [<source>],
            "undo": [<source>], "breaks": [<source>]},
  "missing": ["<what an executor would still need that no file states (host name, account, address, credential location)>"]}]}
A <source> is {"ref": "<path>:<line> or <path>:<from>-<to>", "quote": "<the exact words on those lines>"}.
The team decides from these in minutes, so each step and each of who, approval, time_to_effect, reversible, undo and
breaks carries the lines it comes from. Where no file states one, leave its sources empty and write "unknown" (or put
what is missing in "missing"); do not fill it from general knowledge.
A step must be concrete enough to run: name the system, the account and the command. When a file gives only the intent
("rotate the key"), keep the step and put what is missing in "missing"."""

RESPONSE_SHAPE = """Final answer, one JSON object:
{"severity": "act-now|watch|no-action", "headline": "<one line>", "situation": "<what happened and how it touches this organization>",
 "situation_basis": [<basis>],
 "affects": ["<component id>"],
 "actions": [{"control": "<control id, or null when no control covers this step>", "order": 1, "what": str,
   "where": str, "as": str, "do": "<the exact operation>", "check": str, "by": "<deadline or time, when the files give one>",
   "why_now": str, "effect": str, "if_not": str, "basis": [<basis>]}],
 "watch": ["<what to watch for next>"], "not_now": [{"control": "<control id or null>", "what": str, "why": str, "basis": [<basis>]}]}
A <basis> is {"ref": "<source>", "fact": "<what that source shows, in a few words>", "quote": "<for a file source: the exact
words on those lines that show it>"}. The team decides from these, so every
statement a decision depends on (that it touches you, the operation, who can run it, the deadline, why not something else)
carries the sources it rests on. A source is: "<path>:<line>" or "<path>:<from>-<to>" in the organization's files (lines you
read); a shared record id as the tools return it; a finding id (e.g. A3) or chokepoint id (CP:<target>) from the analysis;
a control id; the event's transaction hash, "block <number>", or "event" for what the alert itself states. Where nothing
supports a statement, say so in it instead of citing."""

DRILLS = {
    "bridge-drain": {"kind": "dependency-outflow", "target": "across", "title": "Abnormal outflow from Across: $48.0M in one block",
                     "detail": "The Across SpokePool on Ethereum sent $48.0M in one block, 30x its recent rate."},
    "hot-wallet": {"kind": "org-address", "title": "Unexpected transfer from your Ethereum hot wallet / vault keeper",
                   "detail": "A transaction signed by the vault keeper (0x4b41…0002) sent 180,000 USDC to an address not in "
                             "your files, outside the treasury-ops schedule."},
    "npm-malware": {"kind": "shared-record", "target": "npm-registry",
                    "title": "New malicious release of @solana/web3.js reported",
                    "detail": "A shared advisory reports that a new @solana/web3.js release in your declared range exfiltrates "
                              "private keys on import."},
}


def normalize_control(c: dict) -> dict:
    """A control in the shape CONTROLS_SHAPE asks for: the model sometimes gives a list field
    as one string, or one step as an object."""
    c = dict(c)
    for k in ("missing", "evidence", "components"):
        v = c.get(k)
        c[k] = [v] if isinstance(v, str) and v.strip() else [str(x) for x in v] if isinstance(v, list) else []
    steps = c.get("steps")
    steps = [steps] if isinstance(steps, dict) else steps if isinstance(steps, list) else []
    c["steps"] = [s for s in steps if isinstance(s, dict)]
    return c


def controls(c) -> dict:
    return {"controls": c.controls or [], "note": "" if c.controls else "no controls on record; say what the team should prepare"}


# the organization's response controls (context: controls)
TOOLS = [Tool("controls", "The organization's response controls (private): what it can execute, how, who approves, "
              "time to effect, undo, evidence.", controls)]


def extract_controls(member, name: str, on_event=None) -> list[dict]:
    out = member.run("orrery.response-controls",
                     f"List the response controls {name} can execute in an incident, from its own files.\n\n{CONTROLS_SHAPE}",
                     purpose="controls", on_event=on_event)
    files = member.context.ws.files
    final = out["final"] if isinstance(out["final"], dict) else {}
    seen, ctl = set(), []
    for c in final.get("controls") or []:
        if not isinstance(c, dict) or not c.get("name"):
            continue
        cid = re.sub(r"[^a-z0-9-]+", "-", str(c.get("id") or c["name"]).lower()).strip("-")[:48] or f"c{len(ctl) + 1}"
        if cid in seen:
            continue
        seen.add(cid)
        ctl.append(check_control(normalize_control({**c, "id": cid}), files))
    return ctl


def review_plan(final) -> list[str]:
    """What a plan the team acts on must have: steps when it says to act or watch, and what each rests on."""
    if not isinstance(final, dict):
        return ["The answer must be the JSON object described above."]
    problems = []
    acts = [a for a in final.get("actions") or [] if isinstance(a, dict)]
    if final.get("severity") in ("act-now", "watch") and not acts:
        problems.append(f"The plan says {final.get('severity')} but has no actions: give the steps, in order, with "
                        f"where, as, do and check, or change the severity.")
    unsourced = [str(a.get("what") or a.get("control") or i + 1) for i, a in enumerate(acts) if not a.get("basis")]
    if unsourced:
        problems.append("These actions cite no sources; add the basis each rests on: " + "; ".join(unsourced[:6]))
    return problems


def plan(member, controls: list[dict], name: str, event: dict, on_event=None, refs: dict[str, str] | None = None) -> dict:
    member.context.controls = controls
    # what the alert names may already be known to the community: addresses, incidents, techniques
    out = member.run("orrery.response-plan",
                     f"Incident for {name}{' (DRILL)' if event.get('drill') else ''}: {event.get('title')}\n"
                     f"{event.get('detail') or ''}\nEvent data: {event}\n\nDecide now.\n\n{RESPONSE_SHAPE}",
                     purpose="incident-response", review=review_plan,
                     on_event=on_event)
    final = out["final"] if isinstance(out["final"], dict) else {"severity": "watch", "situation": str(out["final"])}
    known = {c["id"] for c in controls}
    actions = []
    for a in final.get("actions") or []:
        if not isinstance(a, dict):
            continue
        if not isinstance(a.get("control"), str) or a["control"] not in known:
            a["control"] = None  # a step of its own, not a prepared control: shown with its steps, run by the team
        actions.append(a)
    final["actions"] = sorted(actions, key=lambda a: _order(a.get("order")))
    return check_basis(final, member.context.ws.files, {**{c["id"]: "control" for c in controls}, **(refs or {})})


def _order(value) -> float:
    """An action's place in the plan, however the agent wrote its number ("2" or 2); last when it gave none."""
    try:
        return float(value)
    except (TypeError, ValueError):
        return 99


FILE_REF = re.compile(r"^(?P<path>[^\s:]+?):(?P<a>\d+)(?:[-–](?P<b>\d+))?$")


def source_checker(files: dict[str, str], known: dict[str, str]):
    """Checks cited sources: a line that exists in the organization's files (and, with a quote, that the quoted
    words are on it), or an id it can look up (shared record, finding, chokepoint, control, incident, the
    event's transaction or block). A source that cannot be found stays, marked, so the team sees what a
    statement rests on and what it does not. Returns a function from a list of sources to checked sources."""
    lines = {p: t.count("\n") + 1 for p, t in files.items()}
    norm = lambda x: re.sub(r"\s+", " ", str(x)).strip().lower()

    def quoted(path: str, a: int, b: int, q: str) -> int | None:
        """The line where the quoted words are: on the cited lines (with two lines either side), else anywhere.
        A quote that leaves words out ("...") is found when each of its pieces is."""
        rows = files[path].split("\n")
        parts = [norm(x) for x in re.split(r"\.{3}|…", q) if len(norm(x)) >= 8] or [norm(q)]
        lo, hi = max(1, a - 2), min(len(rows), b + 2)
        window = norm(" ".join(rows[lo - 1:hi]))
        if all(x in window for x in parts):
            return a
        for width in (1, 2, 3):  # the line that holds the words, else where a quote across lines starts
            for i in range(len(rows)):
                if parts[0] in norm(" ".join(rows[i:i + width])):
                    tail = norm(" ".join(rows[i:i + width + 6]))
                    if all(x in tail for x in parts):
                        return i + 1
        return None

    def one(b) -> dict | None:
        b = {"ref": b} if isinstance(b, str) else b
        if not isinstance(b, dict) or not str(b.get("ref") or "").strip():
            return None
        ref = str(b["ref"]).strip().strip("`")
        m = FILE_REF.match(ref)
        if m and m["path"] in lines:
            n = lines[m["path"]]
            a, z = int(m["a"]), int(m["b"] or m["a"])
            ok = a <= n and a <= z <= n
            out = {**b, "ref": ref, "kind": "file", "ok": ok, **({} if ok else {"note": "not within the file"})}
            q = str(b.get("quote") or "").strip().strip('"')
            if len(q) >= 8:  # the quoted words are checked against the file
                at = quoted(m["path"], a, z, q)
                if at is None:
                    out.update(ok=False, quoted=False, note="the quoted words are not in this file")
                elif at != a:
                    out.update(ref=f"{m['path']}:{at}", ok=True, quoted=True, note=f"cited as line {a}; the words are at line {at}")
                else:
                    out.update(quoted=True)
            elif ok:
                out["quoted"] = False
            return out
        if ref.lower().startswith("event") and "event" in known:  # what the alert itself states
            return {**b, "ref": "event", "kind": "event", "ok": True}
        for k in (ref, ref.removeprefix("finding:"), ref.removeprefix("incident:"), ref.removeprefix("incident "),
                  ref.removeprefix("control:"), ref.removeprefix("finding ")):
            if k in known:
                return {**b, "ref": k if known[k] != "record" else ref, "kind": known[k], "ok": True}
        return {**b, "ref": ref, "kind": "file" if m else "unknown", "ok": False,
                "note": "not in your files" if m else "not found in your files, the shared records or your analysis"}

    def many(xs) -> list[dict]:
        return [x for x in (one(b) for b in (xs if isinstance(xs, list) else [xs] if xs else [])) if x]

    return many


CONTROL_FIELDS = ("who", "approval", "time_to_effect", "reversible", "undo", "breaks")


def check_control(c: dict, files: dict[str, str], known: dict[str, str] | None = None) -> dict:
    """A capability with every part's sources checked. Controls read before sources were asked for part by
    part keep their overall evidence, checked the same way."""
    many = source_checker(files, known or {})
    basis = c.get("basis") if isinstance(c.get("basis"), dict) else {}
    c["basis"] = {k: many(basis.get(k)) for k in CONTROL_FIELDS if basis.get(k)}
    for s in c.get("steps") or []:
        s["basis"] = many(s.get("basis"))
    overall = many(c.get("evidence"))
    refs = [b["ref"] for b in [*[b for v in c["basis"].values() for b in v],
                               *[b for s in c.get("steps") or [] for b in s["basis"]], *overall]
            if b["kind"] == "file" and b["ok"]]  # the lines it rests on (sources that cannot be found stay in basis)
    c["evidence"] = list(dict.fromkeys(refs))
    c["evidence_checked"] = overall
    return c


def check_basis(final: dict, files: dict[str, str], known: dict[str, str]) -> dict:
    """The sources of a response plan's statements, checked (see source_checker)."""
    many = source_checker(files, known)
    final["situation_basis"] = many(final.get("situation_basis"))
    for a in final.get("actions") or []:
        a["basis"] = many(a.get("basis"))
    for n in final.get("not_now") or []:
        if isinstance(n, dict):
            n["basis"] = many(n.get("basis"))
    return final


NUMBER = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7}
_N = r"(\d+|one|two|three|four|five|six|seven)"
UNKNOWN = {"", "unknown", "none", "not stated", "n/a", "unspecified"}


def people_needed(approval: str) -> tuple[int, str] | None:
    """How many people a stated sign-off needs, and the words that say so ("2 of 3 signers", "two signatures", "four
    eyes", "dual control", "the Compliance Officer and the General Counsel"); None when it names one or says nothing
    of a number."""
    t = str(approval or "")
    low = t.lower()
    m = re.search(rf"\b{_N}\s*(?:-|\s)?\s*(?:of|out of)\s*(?:-|\s)?\s*{_N}\b", low)
    if m:
        n = int(NUMBER.get(m.group(1), m.group(1)))
        return (n, m.group(0)) if n > 1 else None
    m = re.search(rf"\b{_N}\s+(?:\w+\s+)?(?:signers|signatures|approvers|approvals|people|persons|officers|keys"
                  rf"|members)\b", low)
    if m and int(NUMBER.get(m.group(1), m.group(1))) > 1:
        return int(NUMBER.get(m.group(1), m.group(1))), m.group(0)
    m = re.search(r"\b(four[- ]eyes|dual[- ](?:control|approval|sign-?off)|two[- ]person"
                  r"|both (?:of them|signers|approvers|officers|directors|owners))\b", low)
    if m:
        return 2, m.group(0)
    roles = r"(?:the\s+)?[A-Z][A-Za-z]+(?:\s+[A-Z][A-Za-z]+)*"
    m = re.search(rf"{roles}(?:\s*,\s*{roles})*\s+and\s+{roles}", t)
    if m:
        return len(re.split(r"\s*,\s*|\s+and\s+", m.group(0))), m.group(0)
    return None


def signoff(control: dict) -> dict:
    """What a control's own files say it needs before it runs, for the approval dialog and the execution record: who
    may run it and the sign-off it needs, each with its sources as checked (``check_control``); how many people that
    sign-off names, and how many a step is run as (``runs_as``); whether the one person confirming can meet them
    (``alone``: False when either names more than one, shown as what a single click cannot give); and what else the
    dialog must point out (``limits``: no stated sign-off or runner, or sources not found). ``digest``: what the
    approver saw, which the execution sends back."""
    import hashlib
    import json

    basis = control.get("basis") if isinstance(control.get("basis"), dict) else {}
    who, approval = str(control.get("who") or "").strip(), str(control.get("approval") or "").strip()
    who_src, approval_src = list(basis.get("who") or []), list(basis.get("approval") or [])
    stated = approval.lower() not in UNKNOWN
    people = people_needed(approval) if stated else None
    # a step run as several people ("as": "2 of 3 Safe signers") cannot be run by the one person confirming either
    runs_as = max((x for x in (people_needed(str(st.get("as") or "")) for st in control.get("steps") or []
                               if isinstance(st, dict)) if x), default=None, key=lambda x: x[0])
    limits: list[str] = []
    if not stated:
        limits.append("No file states the sign-off this step needs: your confirmation is the only approval on record.")
    elif not any(b.get("ok") for b in approval_src):
        limits.append("The stated sign-off cites no line found in your files: check it before you confirm it.")
    if who.lower() in UNKNOWN:
        limits.append("No file states who may run it.")
    elif not any(b.get("ok") for b in who_src):
        limits.append("Who may run it cites no line found in your files.")
    out = {"who": who if who.lower() not in UNKNOWN else None, "who_sources": who_src,
           "approval": approval if stated else None, "approval_sources": approval_src,
           "people": people[0] if people else 1 if stated else None, "people_words": people[1] if people else None,
           "runs_as": {"people": runs_as[0], "words": runs_as[1]} if runs_as else None,
           "alone": not people and not runs_as, "limits": limits}
    out["digest"] = hashlib.sha256(json.dumps([who, approval, [b.get("ref") for b in who_src],
                                               [b.get("ref") for b in approval_src]]).encode()).hexdigest()[:16]
    return out


def _words(text: str) -> str:
    return " " + re.sub(r"[\s\-_/.]+", " ", str(text or "").lower()).strip() + " "


def runner_check(control: dict, groups: list[str] | None) -> dict:
    """Whether the person confirming is named by the control's stated runner or sign-off, as far as Orrery can tell:
    their groups in the organization (from their sign-in) against the words of who may run it, the sign-off and the
    steps' "as". ``met``: one of their groups is named; never a guess beyond that."""
    steps = [st for st in control.get("steps") or [] if isinstance(st, dict)]
    named_in = _words(" ".join([str(control.get("who") or ""), str(control.get("approval") or ""),
                                *[str(st.get("as") or "") for st in steps]]))
    if groups is None:
        return {"groups": None, "named": [], "met": False,
                "note": "Orrery does not know your groups in this organization (your sign-in did not say): it cannot "
                        "tell whether you are among those who may run it or sign it off."}
    last = {g: _words(g.rsplit("/", 1)[-1]) for g in groups}  # a group by its own name: "/org/treasury-ops"
    named = [g for g, w in last.items() if len(w.strip()) >= 3 and w in named_in]
    if named:
        return {"groups": groups, "named": named, "met": True,
                "note": f"Your group {', '.join(named)} is named in who may run it or the sign-off."}
    return {"groups": groups, "named": [], "met": False,
            "note": ("None of your groups here (" + ", ".join(groups) + ")" if groups else "You are in no group here")
                    + " is named in who may run it or the sign-off: Orrery cannot tell that you are one of them."}


def confirmed(control: dict, given, by: dict, groups: list[str] | None = None) -> dict:
    """The sign-off an approver confirmed for ``control`` (``given``: ``{"digest": <signoff digest>}``, what the dialog
    showed them), as the execution keeps it, with whether the approver's groups are named (``you``, ``runner_check``):
    refused (``ValueError``) when nothing was confirmed or the control changed since it was shown."""
    s = signoff(control)
    if not isinstance(given, dict) or given.get("digest") != s["digest"]:
        raise ValueError("confirm the sign-off this step needs first: the approval shows it with its sources"
                         if not isinstance(given, dict) or not given.get("digest") else
                         "the step's stated runner or sign-off changed since you saw it: review it again")
    return {**{k: v for k, v in s.items() if k != "digest"}, "you": runner_check(control, groups), "confirmed_by": by,
            "confirmed_at": now_iso()}


def new_incident(event: dict) -> dict:
    return {"id": uuid.uuid4().hex[:10], "at": now_iso(), "ts": time.time(), "event": event, "status": "analyzing",
            "plan": None, "executions": []}


def execute(control: dict, org_files: dict[str, str]) -> dict:
    """What would be executed for one control, prepared and recorded; nothing runs."""
    steps = control.get("steps") or []
    how = " ; ".join(str(x.get("do") or "") for x in steps)
    artifact: dict = {"steps": [{k: x.get(k) for k in ("where", "as", "do", "check")} for x in steps], "missing": control.get("missing") or []}
    call = re.search(r"\b(setKeeper|emergencyWithdraw|setBaseRecipient|setParams|pause|unpause)\s*\(([^;\n]*)\)", how)
    if call:
        # addresses are taken by name from the organization's own address book, never guessed
        book = named_addresses(org_files)
        text = " ".join(f"{s.get('where') or ''} {s.get('do') or ''}" for s in steps) or how
        contract = re.search(r"\b([A-Z][A-Za-z0-9]+)(?:\.|\s+contract)", text)
        target = find_address(book, contract.group(1)) if contract else None
        safe = find_address(book, "safe")
        artifact["safe_transaction"] = {
            "contract": contract.group(1) if contract else None, "to": target and target["address"],
            "method": call.group(1), "args": call.group(2).strip() or "", "value": "0", "operation": "CALL",
            "signatures_required": control.get("approval") or "per Safe policy", "safe": safe and safe["address"],
            "sources": [x["source"] for x in (target, safe) if x]}
        if not target or not safe:
            artifact["missing"] = artifact["missing"] + [f"{'contract' if not target else 'Safe'} address: not found by name "
                                                         f"in the organization's files"]
    cmd = re.search(r"`([^`]+)`", how)
    if cmd:
        artifact["command"] = cmd.group(1)
    return {"control": control["id"], "name": control.get("name"), "at": now_iso(), "status": "prepared, not executed",
            "artifact": artifact,
            "note": "Orrery records what would run; nothing runs: Orrery is not connected to this organization's "
                    "systems. In production this step goes to the executor the organization connects (for example its "
                    "Safe, cloud account or deployment pipeline)."}


def cacao(name: str, title: str, controls: list[dict], order: list[str] | None = None) -> dict:
    """A CACAO 2.0 playbook: one action step per control step, with its agent (who) and target (where)."""
    from .exports import cacao as playbook

    by = {c["id"]: c for c in controls}
    agents, targets, steps = {}, {}, []
    for c in (by[cid] for cid in order or by if cid in by):
        for st in c.get("steps") or []:
            step = {"name": c.get("name"), "description": f"{c.get('kind') or ''}: {st.get('check') or ''}".strip(": "),
                    "commands": [{"type": "manual", "command": str(st.get("do") or "")}]}
            if st.get("as"):
                aid = f"individual--{uuid.uuid5(uuid.NAMESPACE_URL, str(st['as']))}"
                agents[aid] = {"type": "individual", "name": st["as"]}
                step["agent"] = aid
            if st.get("where"):
                tid = f"net-address--{uuid.uuid5(uuid.NAMESPACE_URL, str(st['where']))}"
                targets[tid] = {"type": "net-address", "name": st["where"]}
                step["targets"] = [tid]
            steps.append(step)
    return playbook(name, title, steps, "mitigation", agents, targets)


def named_addresses(files: dict[str, str]) -> list[dict]:
    """Addresses the organization names in its own JSON files: {"name", "label", "address", "source"}."""
    import json

    out = []

    def walk(node, name, path):
        if isinstance(node, dict):
            addr = node.get("address")
            if isinstance(addr, str) and re.fullmatch(r"0x[0-9a-fA-F]{40}", addr):
                out.append({"name": name, "label": str(node.get("label") or ""), "address": addr, "source": path})
            for k, v in node.items():
                walk(v, str(k), path)

    for path, text in files.items():
        if path.endswith(".json"):
            try:
                walk(json.loads(text), "", path)
            except ValueError:
                continue
    return out


def find_address(book: list[dict], word: str) -> dict | None:
    w = word.lower()
    hits = [x for x in book if w in x["name"].lower() or w in x["label"].lower()]
    return hits[0] if len(hits) == 1 else next((x for x in hits if w in x["name"].lower()), None)
