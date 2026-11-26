"""Head-to-head runs: a plain agent and Orrery on the same fixed scenario.

Both conditions use the same configured agent, with the same message, the same files inlined, the
same model and the same web tools, and start at the same moment. The Orrery condition is
that agent with everything Orrery adds, as in the product: it works as the scenario's
community member, with the backend's tools on the records shared with it, Orrery's tools
(served over MCP) on the same files and those records, and Orrery's skill after
the agent's system prompt, which is its plan (the agent's default planner is off, as in
the product). When both finish, the same judge scores each answer
against criteria written before any run. Every event is stored with its time offset, so
a run can be replayed later and labelled as a recording.

A live run calls paid models (two agent turns and four judge calls), so it starts only from the administration API
(``routes/admin.py``: the deployment's operator, who is shown the model it would use and an estimate drawn from the
recorded runs of that scenario, ``estimates``, and starts it naming that model; ``start``). Anyone signed in watches it
live and replays recorded runs.
"""
from __future__ import annotations

import asyncio
import json
import re
import threading
import time
import uuid
from contextlib import nullcontext
from pathlib import Path

import yaml
from fastapi import HTTPException

from agent_backend_switch.outcomes import NotCompleted
from risk_triage import agent as orrery_agent
from risk_triage import evaluate
from risk_triage import tools as file_tools
from risk_triage.resolver import Resolver
from risk_triage.sources import now_iso
from risk_triage.wording import sentence

from . import evidence, race_records  # noqa: E402
from .paths import DEFINITIONS, REPO, RISK_TRIAGE, SERVER, SKILLS  # noqa: E402

SRC = RISK_TRIAGE


def method_version() -> str:
    """Hash of the method, stored with every run: results from different versions of the
    method are never pooled silently. The method is the agent's code, its skills and the
    server code that runs the Orrery side; line endings do not count."""
    import hashlib

    root = REPO
    files = sorted(SRC.glob("*.py")) + sorted(SKILLS.glob("*/SKILL.md")) + [
        SERVER / "orrery" / n for n in ("agent_runner.py", "respond.py", "race.py")]
    h = hashlib.sha256()
    for f in files:
        h.update(f.relative_to(root).as_posix().encode() + b"\0" + f.read_bytes().replace(b"\r\n", b"\n"))
    return h.hexdigest()[:10]


def earlier_method(run: dict, current: str) -> bool:
    """A run recorded with another method version than the current one: shown and replayed like any run,
    labelled as recorded with an earlier version of the method, and never pooled with the current version's."""
    return run.get("method") != current


def inputs_version(sc: dict) -> str:
    import hashlib

    # everything the conditions or the judge see: the files, the question and alert (scenario.yaml),
    # the shared record and the criteria; line endings do not count
    h = hashlib.sha256()
    for f in sorted([*sc["_files"].rglob("*"), sc["_gt"], sc["_dir"] / "scenario.yaml",
                     *([sc["_shared"]] if sc["_shared"] else [])]):
        if f.is_file():
            h.update(str(f.name).encode() + b"\0" + f.read_bytes().replace(b"\r\n", b"\n"))
    return h.hexdigest()[:10]


def commons_fingerprint(records: list, member: str) -> dict:
    """What the scenario's member (a principal) could read: how many shared records and items, a hash of them, and
    how many items members of a community published (results, reports), which a scenario should not see."""
    import hashlib

    from .relationships import from_members

    mine = [r for r in records if r.audience is None or member in r.audience]
    h = hashlib.sha256("\n".join(sorted(f"{r.key}:{r.source.get('sha256') or ''}" for r in mine)).encode())
    own = [r for r in mine if r.audience is not None]
    return {"records": len(mine), "items": sum(len(r.items) for r in mine), "sha": h.hexdigest()[:10],
            "scenario_records": len(own), "from_members": sum(1 for r in mine if r.audience is None
                                                             for it in r.items if from_members(it))}


def scenario_subject(sid: str) -> str:
    """The service the Orrery side of a scenario works as (one of Orrery's own clients, acting for no organization)."""
    return f"orrery-race-{sid}"


def scenario_member(sid: str) -> str:
    """The member whose subject receives the scenario's records (``State.readers``)."""
    return f"user:{scenario_subject(sid)}"


# A scenario's community is fixed with the scenario: the verifiers' results it shares count as verified there, as a
# result from a provider on a live community's trusted verifier list does (``trusted.py``). Each is a verifier's about
# what another operates (samples/scenarios/*/shared.yaml), never its provider's own declaration.
SCENARIO_VERIFIED = {"status": "verified", "entry": "scenario",
                     "basis": "a verifier of the scenario's community, fixed with the scenario", "first_party": False}


def scenario_records(scs: dict[str, dict]) -> list:
    """Share each scenario's records with its member, using the community's publication rules."""
    from .commons import finding_item, records_from_items, shared_item

    out = []
    for sid, sc in scs.items():
        sh = scenario_shared(sc)
        items = ([finding_item({**f, "verification": f.get("verification") or SCENARIO_VERIFIED})
                  for f in sh.get("findings") or []] + [shared_item(x) for x in sh.get("items") or []])
        if items:
            out += records_from_items(items, lambda _r, s=sid: [scenario_member(s)], prefix=f"scenario-{sid}")
    return out


def scenario_shared(sc: dict) -> dict:
    """What the community shared before the scenario starts: verifiers' findings and other
    shared items (an incident report, an IoC set). Only the Orrery side can read it."""
    return (yaml.safe_load(sc["_shared"].read_text(encoding="utf-8")) or {}) if sc["_shared"] else {}


# ------------------------------------------------------------------ scenarios
def load_scenarios(root: Path) -> dict[str, dict]:
    out = {}
    for f in sorted(root.glob("*/scenario.yaml")):
        sc = yaml.safe_load(f.read_text(encoding="utf-8"))
        base = f.parent.resolve()  # absolute, so the inputs hash does not depend on how the folder was named
        sc["_dir"] = base
        sc["_files"] = (base / sc["files"]).resolve()
        sc["_gt"] = (base / sc["ground_truth"]).resolve()
        sc["_shared"] = (base / sc["shared"]).resolve() if sc.get("shared") else None
        out[sc["id"]] = sc
    return dict(sorted(out.items(), key=lambda kv: kv[1].get("order", 99)))


def read_files(root: Path) -> dict[str, str]:
    files = {}
    for p in sorted(root.rglob("*")):
        if p.is_file():
            try:
                files[p.relative_to(root).as_posix()] = p.read_text(encoding="utf-8")
            except UnicodeDecodeError:
                continue
    return files


def public(sc: dict) -> dict:
    gt = yaml.safe_load(sc["_gt"].read_text(encoding="utf-8"))
    criteria = [{"id": g["id"], "section": sec, "title": g.get("title"), "needs": evaluate.needs_of(sec, g)}
                for sec in ("critical", "chokepoints", "downgrades", "traps") for g in gt.get(sec) or []]
    sh = scenario_shared(sc)
    shared = [{k: f.get(k) for k in ("title", "verifier_name", "result", "summary", "bound", "methods", "at")}
              for f in sh.get("findings") or []]
    shared += [{"title": x.get("title"), "verifier_name": x.get("verifier_name") or x.get("publisher"),
                "result": x.get("kind", "incident"), "summary": x.get("summary"), "methods": x.get("methods"), "at": x.get("at"),
                "addresses": x.get("addresses"), "tlp": x.get("tlp")} for x in sh.get("items") or []]
    return {k: v for k, v in sc.items() if not k.startswith("_")} | {
        "files": sorted(read_files(sc["_files"])), "criteria": criteria, "groundTruthFixedAt": gt.get("fixed_at"),
        "shared": shared,
    }


def scenario_resolver(base: Resolver, labels: list[dict]) -> Resolver:
    """The globe's resolver plus scenario-local catalog entries (fictional dependencies
    that must not appear on the live globe)."""
    if not labels:
        return base
    by_id = {x["id"]: x for x in labels}
    by_addr = {a.lower(): x["id"] for x in labels for a in x.get("addresses") or []}

    def hits(text: str) -> list[str]:
        t = text.lower()
        return [x["id"] for x in labels if any(re.search(rf"\b{re.escape(a)}\b", t) for a in x.get("aliases") or [])]

    return Resolver(
        address=lambda a: by_addr.get(a.lower()) or base.address(a),
        host=lambda h: (hits(h.replace(".", " ")) or [base.host(h)])[0],
        text=lambda t: hits(t) or base.text(t),
        category=lambda c: by_id[c]["category"] if c in by_id else base.category(c),
        name=lambda c: by_id[c]["name"] if c in by_id else base.name(c),
    )


# ------------------------------------------------------------------ runs
class Run:
    def __init__(self, sc: dict, emit, model: str = "", route: tuple | None = None) -> None:
        self.id = time.strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:4]
        self.sc = sc
        self.t0 = time.time()
        self.events: list[dict] = []
        self.lock = threading.Lock()
        self._emit = emit
        self.arms: dict[str, dict] = {"plain": {"status": "running"}, "orrery": {"status": "running"}}
        self.judge: dict = {}
        self.status = "running"
        self.started = now_iso()
        self.method = method_version()
        self.inputs = inputs_version(sc)
        self.model = model
        # the model every call of the run names (both conditions and the judge): the starter's own, so that both
        # sides run on the same one; None names none (the installation's default, or the pinned model)
        self.route = route
        self.commons: dict = {}

    def ev(self, arm: str, kind: str, **data) -> None:
        e = {"t": round(time.time() - self.t0, 2), "arm": arm, "kind": kind, **data}
        with self.lock:
            self.events.append(e)
        self._emit({"type": "race", "run": self.id, "scenario": self.sc["id"], **e})

    def record(self) -> dict:
        rec = {"id": self.id, "scenario": self.sc["id"], "title": self.sc["title"], "started": self.started,
               "method": self.method, "inputs": self.inputs, "model": self.model, "commons": self.commons,
               "status": self.status, "arms": self.arms, "judge": self.judge, "events": self.events}
        return rec


class TextBuffer:
    """Coalesces streamed tokens into a few events per second."""

    def __init__(self, run: Run, arm: str, every: float = 0.25) -> None:
        self.run, self.arm, self.every = run, arm, every
        self.buf, self.last = "", time.time()

    def add(self, s: str) -> None:
        self.buf += s
        if time.time() - self.last >= self.every:
            self.flush()

    def flush(self) -> None:
        if self.buf:
            self.run.ev(self.arm, "text", delta=self.buf)
            self.buf = ""
        self.last = time.time()


def _tool_summary(tool: str, out) -> str:
    out = evidence.parse_output(out)
    if isinstance(out, str):
        return out[:160]
    if not isinstance(out, dict):
        return str(out)[:160]
    if out.get("error"):
        return f"error: {str(out['error'])[:140]}"
    if tool == "select_tools":
        names = [t.get("name") if isinstance(t, dict) else t for t in (out.get("tools") or out.get("selected") or [])]
        return "loaded " + ", ".join(n for n in names if n)[:140] if names else "tools loaded"
    if "results" in out and isinstance(out["results"], list):
        first = next((r for r in out["results"] if isinstance(r, dict)), {})
        return f"{len(out['results'])} results" + (f" · top: {first.get('title') or first.get('url')}"[:150] if first else "")
    if out.get("content") or out.get("text"):
        body = out.get("content") or out.get("text")
        return f"read {len(str(body)):,} chars" + (f" · {out.get('title')}"[:120] if out.get("title") else "")
    return ", ".join(list(out.keys())[:6])


def _definition(agent: str) -> dict:
    from agent_backend_switch.components import load_components

    return load_components(REPO, definitions=DEFINITIONS, skills=SKILLS)[1][agent]


def _task_error(error: Exception) -> str:
    return sentence(error) if isinstance(error, NotCompleted) else f"{type(error).__name__}: {error}"[:300]


def _lane(S, run: Run, files: dict[str, str], arm_name: str, subject: str, agent: str,
          *, context=None, member: str | None = None) -> None:
    """One named no-history Task as its configured service, on the run's chosen model."""
    from risk_triage.task_handles import HANDLES

    from .agent_runner import common_data

    sc, arm = run.sc, run.arms[arm_name]
    llm = S.llm_for(subject, route=run.route)
    ports = getattr(getattr(S, "sys", None), "ports", None)
    choice = getattr(ports, "choice", None)
    harness = "acp" if getattr(choice, "backend", None) == "acp" else None
    if llm is None:
        raise RuntimeError("No agent was available for the comparison.")
    definition = _definition(agent)
    tools = list(definition["tools"]["platform"]) + [orrery_agent.PREFIX + name for name in definition["tools"]["app"]]
    arm.update(agent=agent, planning=False)
    run.ev(arm_name, "start", model=llm.name, tools=tools, files=len(files), subject=subject,
           agent=agent, planning=False)
    text = TextBuffer(run, arm_name)

    def progress(value) -> None:
        if value.kind == "text":
            text.add(value.text or "")
        elif value.kind in {"plan", "notice", "wait"} and value.text:
            text.flush()
            run.ev(arm_name, "step", label=value.text,
                   **({"url": value.output.get("url")} if value.kind == "wait" and isinstance(value.output, dict) else {}))
        elif value.kind == "gap":
            text.flush()
            run.ev(arm_name, "step", label="part of this task's progress was not kept; its answer is whole")
        elif value.kind == "tool_start":
            text.flush()
            run.ev(arm_name, "tool", tool=value.tool, status="started")
        elif value.kind == "tool_end" or (harness == "acp" and value.kind == "tool" and value.ok is not None):
            text.flush()
            got = evidence.retrieved(value, harness=harness)
            have = {source["id"] for source in arm.setdefault("retrieved", [])}
            arm["retrieved"] += [source for source in got if source["id"] not in have]
            status = "succeeded" if value.ok is True else "failed" if value.ok is False else "finished"
            run.ev(arm_name, "tool", tool=value.tool, status=status,
                   input=json.dumps(value.input or {}, ensure_ascii=False)[:240],
                   summary=_tool_summary(value.tool or "", value.output), truncated=value.truncated,
                   retrieved=[{key: source.get(key) for key in ("type", "id", "title", "kind", "publisher")}
                              for source in got[:20]])

    t0 = time.time()
    handle = uuid.uuid4().hex if context is not None else None
    opened = HANDLES.open(handle, orrery_agent.Run(file_tools.TOOLS, context, lambda *_: None),
                          person=llm.person, organization=llm.organization) if handle else nullcontext()
    with opened:
        result = llm.run(agent, evaluate.plain_message(sc["question"], files),
                         data=common_data(member) if member else None, handle=handle, on_progress=progress)
    text.flush()
    answer = result.answer_text
    if not answer.strip():
        raise NotCompleted("output_invalid", task_id=result.task_id, context_id=result.context_id)
    usage = result.run.token_usage
    if note := evidence.web_provenance_note(harness, arm.get("retrieved", [])):
        run.ev(arm_name, "step", label=note)
    arm.update(status="done", answer=answer, seconds=round(time.time() - t0, 1), model=llm.name,
               tokens=usage.get("total_tokens"), error=None, tools=tools, task_id=result.task_id,
               context_id=result.context_id, session=result.run.session_id)
    run.ev(arm_name, "answer", text=answer, seconds=arm["seconds"], tokens=arm["tokens"], error=None,
           task_id=result.task_id, context_id=result.context_id)


def run_plain(S, run: Run, files: dict[str, str]) -> None:
    _lane(S, run, files, "plain", f"orrery-race-plain-{run.sc['id']}", "orrery.race-plain")


def run_orrery(S, run: Run, files: dict[str, str]) -> None:
    from . import agent_runner

    subject, member = scenario_subject(run.sc["id"]), scenario_member(run.sc["id"])
    resolver = scenario_resolver(S.resolver(), run.sc.get("labels") or [])
    context = file_tools.context(agent_runner.workspace(S, files, resolver), agent_runner.shared(S, member))
    agent = "orrery.race-response" if run.sc.get("mode") == "incident" else "orrery.race-triage"
    _lane(S, run, files, "orrery", subject, agent, context=context, member=member)

def judge_both(S, run: Run) -> None:
    gt = yaml.safe_load(run.sc["_gt"].read_text(encoding="utf-8"))
    llm = S.llm_for("orrery-race-judge", route=run.route)
    if llm is None:
        raise RuntimeError("No judge was available for the comparison.")
    run.ev("judge", "start", model=llm.name)
    out: dict[str, dict] = {}

    def one(name: str) -> None:
        arm = run.arms[name]
        if arm.get("status") != "done":
            out[name] = {"score": {"passed": 0, "total": 0, "items": []}, "error": arm.get("error") or "no answer"}
            return
        try:
            judge = S.llm_for("orrery-race-judge", route=run.route)
            if judge is None:
                raise RuntimeError("No judge was available for the comparison.")
            v = evaluate.judge(judge, arm["answer"], gt)
            sc = evaluate.score(v, gt)
            out[name] = {"verdict": v, "score": sc, "metrics": evaluate.metrics(v, gt)}
            run.ev("judge", "verdict", target=name, score=sc)
            met = [i for i in sc["items"] if i["pass"] and i["section"] != "traps"]
            try:
                out[name]["attribution"] = evidence.attribute(judge, arm["answer"], met, sorted(read_files(run.sc["_files"])),
                                                              arm.get("retrieved") or [])
            except Exception as e:  # noqa: BLE001 - the score stands without it
                out[name]["attribution"] = {"items": [], "error": _task_error(e)}
        except Exception as e:  # noqa: BLE001 - surfaced to the viewer
            out[name] = {"score": {"passed": 0, "total": 0, "items": []}, "error": _task_error(e)}
            run.ev("judge", "error", target=name, error=out[name]["error"])

    threads = [threading.Thread(target=one, args=(n,)) for n in ("plain", "orrery")]
    [t.start() for t in threads]
    [t.join() for t in threads]
    p, o = (out[n]["score"] for n in ("plain", "orrery"))
    fp = p["passed"] / p["total"] if p["total"] else 0.0
    fo = o["passed"] / o["total"] if o["total"] else 0.0
    if not p["total"] or not o["total"]:
        winner = None  # a verdict is missing: no winner
    else:
        winner = "tie" if abs(fp - fo) < 1e-9 else ("orrery" if fo > fp else "plain")
    # what the judge's calls took (a verdict and an attribution for each condition), for the next runs' estimate
    tokens = sum(int((c.tokens or {}).get("total_tokens") or 0) for c in getattr(llm, "calls", []) or [])
    run.judge = {"model": llm.name, "arms": out, "winner": winner, "tokens": tokens}
    run.ev("judge", "done", winner=winner, plain=p, orrery=o)


# ------------------------------------------------------------------ what a run takes
JUDGE_CALLS = 4  # a verdict and an attribution for each condition


def _median(xs: list[float]) -> float:
    s = sorted(xs)
    n = len(s)
    return s[n // 2] if n % 2 else (s[n // 2 - 1] + s[n // 2]) / 2


def estimates(runs: list[dict], model: str | None) -> dict[str, dict]:
    """For each scenario, what a live run took when it was recorded (``runs``: the stored runs): the tokens of the two
    agent turns together and the minutes until it was judged, from its runs on ``model`` when there are any, else from
    its runs on any model (said so); and the tokens of the judge's calls when every run used recorded them (runs
    recorded before the judge's tokens were kept did not: ``judgeTokens`` is then None, and the screen says so)."""
    by: dict[str, list[dict]] = {}
    for d in runs:
        arms = d.get("arms") or {}
        tokens = [(arms.get(a) or {}).get("tokens") for a in ("plain", "orrery")]
        if d.get("status") not in ("done", "error") or not all(isinstance(t, (int, float)) for t in tokens):
            continue
        done = [e.get("t") for e in d.get("events") or [] if e.get("arm") == "judge" and e.get("kind") == "done"]
        secs = done[0] if done and isinstance(done[0], (int, float)) else max(
            float((arms.get(a) or {}).get("seconds") or 0) for a in ("plain", "orrery"))
        judge = (d.get("judge") or {}).get("tokens")
        by.setdefault(d.get("scenario"), []).append({"model": d.get("model"), "tokens": sum(tokens), "seconds": secs,
                                                     "judge": judge if isinstance(judge, (int, float)) else None})
    out = {}
    for sid, rs in by.items():
        same = [r for r in rs if model and r["model"] == model]
        use = same or rs
        tok = [r["tokens"] for r in use]
        mins = [r["seconds"] / 60 for r in use]
        judge = [r["judge"] for r in use]
        out[sid] = {"runs": len(use), "sameModel": bool(same), "models": sorted({str(r["model"]) for r in use}),
                    "tokens": {"median": round(_median(tok)), "low": min(tok), "high": max(tok)},
                    "minutes": {"median": round(_median(mins), 1), "high": round(max(mins), 1)},
                    "judgeTokens": round(_median(judge)) if all(j is not None for j in judge) else None}
    return out


def ceiling() -> dict:
    """What a run may take at most: two agent turns and the judge's calls, each within the evaluation's budget."""
    limits = _definition("orrery.race-plain")["limits"]
    return {"agentTurns": 2, "judgeCalls": JUDGE_CALLS, "iterations": limits["max_iterations"],
            "outputTokens": limits["max_tokens"]}


# ------------------------------------------------------------------ API
# what every recorded run has: a file in the runs folder without them is not one
RUN_KEYS = ("id", "scenario", "started", "status")


def install(app, S, state_dir: Path, scenarios_dir: Path) -> None:
    runs_dir = state_dir / "race"
    runs_dir.mkdir(parents=True, exist_ok=True)
    active: dict[str, Run] = {}
    model_key = getattr(S, "recorded_model_key", lambda model: model)

    def scenarios() -> dict[str, dict]:
        return load_scenarios(scenarios_dir)

    S.scenario_records = lambda: scenario_records(scenarios())
    S.race_busy = lambda: bool(active)
    S.scenario_subjects = lambda: [scenario_subject(sid) for sid in scenarios()]

    def save(run: Run) -> None:
        (runs_dir / f"{run.id}.json").write_text(json.dumps(run.record(), ensure_ascii=False, indent=1, default=str),
                                                 encoding="utf-8")

    def stored() -> tuple[list[dict], list[dict]]:
        """The recorded runs, newest first, and each file in the runs folder that is not one, with why: left out of
        the results, the evidence and the estimates, and listed where they are shown."""
        runs, unreadable = [], []
        for f in sorted(runs_dir.glob("*.json"), reverse=True):
            try:
                d = json.loads(f.read_text(encoding="utf-8"))
            except OSError as e:  # held by another program, or refused to the server
                unreadable.append({"file": f.name, "why": f"could not be read: {e.strerror or e}"[:200]})
                continue
            except ValueError as e:
                unreadable.append({"file": f.name, "why": f"not JSON: {e}"[:200]})
                continue
            if not isinstance(d, dict):
                unreadable.append({"file": f.name,
                                   "why": f"not a run: a JSON {'array' if isinstance(d, list) else 'value'}, not an object"})
            elif missing := [k for k in RUN_KEYS if k not in d]:
                unreadable.append({"file": f.name, "why": f"not a run: no {', '.join(missing)}"})
            elif not race_records.is_scripted(d):
                runs.append(race_records.normalize_model(d, model_key))
        return runs, unreadable

    def summaries(runs: list[dict]) -> list[dict]:
        out, current = [], method_version()
        for d in runs:
            j = d.get("judge") or {}
            arms = j.get("arms") or {}
            out.append({"id": d["id"], "scenario": d["scenario"], "started": d["started"], "status": d["status"],
                        "method": d.get("method"), "inputs": d.get("inputs"),
                        "earlier_method": earlier_method(d, current),
                        "model": d.get("model"),
                        "winner": j.get("winner"),
                        "plain": (arms.get("plain") or {}).get("score", {}) | {"seconds": d["arms"]["plain"].get("seconds"),
                                                                              "attribution": (arms.get("plain") or {}).get("attribution")},
                        "orrery": (arms.get("orrery") or {}).get("score", {}) | {"seconds": d["arms"]["orrery"].get("seconds"),
                                                                                "attribution": (arms.get("orrery") or {}).get("attribution")}})
        return out

    async def race(run: Run, files: dict[str, str]) -> None:
        async def arm(name, fn, *args):
            try:
                await asyncio.to_thread(fn, S, run, *args)
            except Exception as e:  # noqa: BLE001 - shown in the lane
                run.arms[name].update({"status": "error", "error": _task_error(e)})
                run.ev(name, "error", error=run.arms[name]["error"])

        try:
            await asyncio.gather(arm("plain", run_plain, files), arm("orrery", run_orrery, files))
            failed = [n for n, a in run.arms.items() if a.get("status") != "done"]
            if failed:
                # a run where a condition produced no answer is not judged and not counted
                run.status = "error"
                run.ev("judge", "error", error=f"not judged: {', '.join(failed)} produced no answer")
                return
            await asyncio.to_thread(judge_both, S, run)
            run.status = "error" if any(a.get("error") for a in (run.judge.get("arms") or {}).values()) else "done"
        except Exception as e:  # noqa: BLE001
            run.status = "error"
            run.ev("judge", "error", error=_task_error(e))
        finally:
            save(run)
            active.pop(run.id, None)

    @app.get("/api/race/scenarios")
    def race_scenarios():
        return {"scenarios": [public(s) for s in scenarios().values()],
                "method": method_version(), "model": S.sys.model_name(*run_model()),
                "active": [r.id for r in active.values()]}

    def run_model() -> tuple:
        """(who, route): the model a run started now would name, the starter's own (a person's, in the context they
        act for), else the pinned one, else none (the installation's default, as a service sees it)."""
        from .identity import CURRENT

        person = CURRENT.get()
        if S.sys.pin or person is None:
            return S.sys.actor("orrery-race-judge"), S.sys.pin
        prov, model = S.sys.model_of(person)
        return person, ((prov, model) if prov and model else None)

    def view() -> dict:
        """What the operator sees before starting a run: each scenario with what its recorded runs took, the model a
        run started now would use, the ceiling of a run, the daily quota, the run in progress and the files in the
        runs folder the estimates leave out (``unreadable``)."""
        from .routes.race_runs import quota

        model = S.sys.model_name(*run_model())
        runs, unreadable = stored()
        est = estimates(runs, model)
        last = {}
        for d in runs:  # newest first
            if d["scenario"] not in last:
                last[d["scenario"]] = {k: d.get(k) for k in ("id", "started", "status", "model")}
        return {"model": model, "method": method_version(), "ceiling": ceiling(), "quota": quota(), "unreadable": unreadable,
                "active": [{"id": r.id, "scenario": r.sc["id"], "started": r.started, "model": r.model}
                           for r in active.values()],
                "scenarios": [{"id": sid, "title": sc["title"], "status": sc.get("status"), "mode": sc.get("mode"),
                               "order": sc.get("order", 99), "estimate": est.get(sid), "last": last.get(sid)}
                              for sid, sc in scenarios().items()]}

    async def start(sid: str, model_seen, by: dict) -> dict:
        """Start a live run of scenario ``sid`` on the model the operator was shown (``model_seen``): refused when a run
        started now would use another one (the operator's model changed meanwhile). Recorded in the platform's history
        under the signed-in person, with the model and the estimate shown."""
        from .history import platform

        sc = scenarios().get(str(sid))
        if not sc:
            raise HTTPException(404, "unknown scenario")
        if active:
            raise HTTPException(409, "a run is already in progress")
        if not S.sys.health(force=True).get("ok"):
            raise HTTPException(503, "The agent did not answer.")
        who, route = await asyncio.to_thread(run_model)
        model = S.sys.model_name(who, route)
        if not isinstance(model_seen, str) or model_key(model_seen) != model:
            raise HTTPException(409, f"a run started now uses {model}, not {model_seen!r}: look at the model and its "
                                     "estimate again before you start it")
        files = read_files(sc["_files"])
        run = Run(sc, S.emit, model, route=route)
        run.commons = await asyncio.to_thread(lambda: commons_fingerprint(S.shared_records(), scenario_member(sc["id"])))
        active[run.id] = run
        est = estimates((await asyncio.to_thread(stored))[0], model).get(sc["id"])
        platform("race", run.id, "started", by, scenario=sc["id"], model=model, estimate=est, ceiling=ceiling())
        asyncio.create_task(race(run, files))
        return {"id": run.id, "scenario": sc["id"], "started": run.started, "model": model}

    S.race_view, S.race_start = view, start

    @app.get("/api/race/evidence")
    def race_evidence(method: str | None = None, model: str | None = None, status: str | None = None):
        """For one method version and model: which kind of information carried which decisions, pooled over runs."""
        scs = {sid: public(sc) for sid, sc in scenarios().items() if not status or sc.get("status") == status}
        model = model_key(model)
        runs = []
        for d in reversed(stored()[0]):  # oldest first
            if d["status"] != "done" or d["scenario"] not in scs:
                continue
            if (method and d.get("method") != method) or (model and d.get("model") != model):
                continue
            runs.append(d)
        return evidence.pool(runs, scs)

    @app.get("/api/race/runs")
    def list_runs():
        """The recorded runs, the live ones, and the files in the runs folder that are not runs, each with why."""
        runs, unreadable = stored()
        return {"runs": summaries(runs), "active": [r.record() for r in active.values()], "unreadable": unreadable}

    @app.get("/api/race/runs/{rid}")
    def get_run(rid: str):
        if rid in active:
            return active[rid].record()
        f = runs_dir / f"{re.sub(r'[^0-9a-z-]', '', rid)}.json"
        if not f.exists():
            raise HTTPException(404, "unknown run")
        d = json.loads(f.read_text(encoding="utf-8"))
        if race_records.is_scripted(d):
            raise HTTPException(404, "unknown run")
        d = race_records.normalize_model(d, model_key)
        return d | {"earlier_method": earlier_method(d, method_version())}
