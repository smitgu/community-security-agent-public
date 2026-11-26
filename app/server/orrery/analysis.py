"""Run an organization's analysis again when shared information arrives. Apply reviewers' decisions,
update address and dependency watches, publish its private graph, and extract its response controls."""
from __future__ import annotations

import threading
import time

from risk_triage.model import to_dict
from risk_triage.sources import now_iso

from .chain import TOKEN_BY_ADDR
from .identity import spawn
from .member_agent import _event, _member
from .state import S, log
from .timing import iso


def _progress(oid):
    """What the screen is told of an analysis as it runs: ``step`` is its stage (start, agent, complete, error), which
    nothing in ``info`` replaces; an agent event's own step number is ``n`` (``agent_progress``)."""
    return lambda step, info: S.emit({"type": "progress", "org": oid, **info, "step": step, "ts": time.time()})


def agent_progress(kind: str, d: dict) -> dict:
    """An agent event of an analysis, for its progress (``_progress``): its display form (``agent_runner.event_text``),
    with the agent's step number as ``n``, so that it never takes the place of the stage."""
    from . import agent_runner

    e = agent_runner.event_text(kind, d)
    return {"kind": kind, **{k: v for k, v in e.items() if k != "step"}, "n": e.get("step")}


def _review_context(oid: str) -> str:
    """Decisions this organization's reviewers recorded, given to the agent as declared facts."""
    from . import history

    reviews = history.reviews(oid)
    if not reviews:
        return ""
    lines = []
    for e in reviews.values():
        r = e.get("review") or {}
        lines.append(f"- {e.get('title') or e['id']} [{e.get('item_id') or ''} on {e.get('component') or '?'}]: "
                     f"{r.get('status')}" + (f" ({r['reason_code']})" if r.get("reason_code") else "")
                     + (f" — {r['note']}" if r.get("note") else ""))
    return "Decisions already recorded by this organization's reviewers (declared facts; respect them):\n" + "\n".join(lines)


OWN = ("applicability", "priority", "downgrade_reason")


def _apply_reviews(tri: dict, reviews: dict) -> dict:
    """A reviewer's decision is the organization's own statement: it sets the state it names. ``reviews``: each
    finding's review now, by its key (``history.reviews``). What the agent gave a finding is kept with it
    (``assessed``), so a review cleared shows the agent's state again."""
    from . import history

    for a in tri.get("assessments", []):
        own = a.get("assessed") or {k: a.get(k) for k in OWN}
        a["assessed"] = own
        a.update({k: own.get(k) for k in OWN})
        rv = reviews.get(history.key(a))
        a["review"] = history.review_view(rv)
        status = (a["review"] or {}).get("status")
        if status in ("confirmed", "ruled_out", "assumed", "insufficient"):
            a["applicability"] = status
            if status == "ruled_out":
                r = a["review"]
                a["priority"] = "downgraded"
                a["downgrade_reason"] = f"reviewer: {r.get('reason_code') or ''} {r.get('note') or ''}".strip()
    return tri


def agent_by(tri: dict) -> dict:
    """Who an analysis's findings are by, in the history: the agent, with the model it ran on."""
    return {"agent": "orrery-triage", "model": tri.get("llm")}


# re-analysis asked for while an analysis runs: one follow-up per organization, with every reason given meanwhile
_PENDING: dict[str, list[str]] = {}
_JOBS = threading.Lock()
_READERS: dict[str, object] = {}
_STOP_REQUESTED: dict[str, object] = {}


def stop_state(oid: str) -> dict:
    """The current analysis controller's actual IDs and confirmation state."""
    client = S.running.get(f"analysis:{oid}")
    return {"stop_pending": bool(client is not None and client.stop_pending),
            "task_id": client.task_id if client is not None else None,
            "context_id": client.context_id if client is not None else None}


def stop_blocked(oid: str) -> bool:
    return oid in _STOP_REQUESTED or stop_state(oid)["stop_pending"]


def request_stop(oid: str, client) -> None:
    with _JOBS:
        if S.running.get(f"analysis:{oid}") is client:
            _STOP_REQUESTED[oid] = client
            _PENDING.pop(oid, None)


def record_stop(oid: str, client, answer) -> None:
    """Retain an uncertain controller; retire only the matching acknowledged work."""
    from agent_backend_switch.outcomes import CancelAnswer, NotCompleted
    from risk_triage.wording import sentence

    terminal = isinstance(answer, CancelAnswer) and answer.state in {"canceled", "completed", "failed", "rejected"}
    with _JOBS:
        if S.running.get(f"analysis:{oid}") is not client:
            return
        _PENDING.pop(oid, None)
        reading = _READERS.get(oid) is client
        if not reading and _STOP_REQUESTED.get(oid) is client:
            _STOP_REQUESTED.pop(oid, None)
        if terminal:
            S.jobs[oid] = "error"
            S.job_errors[oid] = (sentence("stopped") if answer.state == "canceled"
                                 else "The analysis had ended before Stop was confirmed.")
            if not reading:
                S.running.pop(f"analysis:{oid}", None)
        elif client.stop_pending:
            S.jobs[oid] = "running"
            S.job_errors[oid] = sentence(NotCompleted("interrupted",
                outcome={"stop_requested": True, "cancel_confirmed": False}),
                platform_name=getattr(S, "platform_name", None))
        error = S.job_errors.get(oid)
        fields = {"stop_pending": client.stop_pending, "task_id": client.task_id, "context_id": client.context_id}
        if terminal:
            fields["state"] = answer.state
    if error:
        _progress(oid)("error", {"error": error, **fields})


def _analyze(oid: str, note: str = "") -> None:
    """The Orrery agent analyses the organization (see risk_triage.agent_triage and the
    orrery-triage skill). Every step it takes is streamed to the UI as progress. When it ends, a re-analysis
    asked for meanwhile starts (``_reanalyze``)."""
    try:
        _run_analysis(oid, note)
    finally:
        _follow_up(oid)


def _run_analysis(oid: str, note: str) -> None:
    from . import agent_runner

    from . import targeted
    from .trial_results import visible_reply

    say = _progress(oid)
    started = time.time()
    started_at = iso(started)
    S.job_started_at[oid] = started_at
    llms: list = []
    try:
        meta = S.orgs.meta(oid).read()
        files = S.orgs.read_files(oid)
        if not files:
            raise RuntimeError("no readable files uploaded")
        say("start", {"files": len(files), "started_at": started_at})
        from . import profile as prof

        ctx = "\n\n".join(x for x in (note, _review_context(oid), prof.text(S.orgs.doc(oid, "profile").read() or None, meta["name"]))
                          if x)
        on = lambda kind, d: say("agent", agent_progress(kind, d))
        def running(llm) -> None:  # the run's model client, which Stop ends (``stop``)
            llms.append(llm)
            with _JOBS:
                S.running[f"analysis:{oid}"] = llm
                _READERS[oid] = llm

        try:
            res = agent_runner.run(S, oid, meta["name"], files, on_event=on, context_note=ctx, on_llm=running)
        finally:
            with _JOBS:
                for llm in llms:
                    if S.running.get(f"analysis:{oid}") is llm and not llm.stop_pending:
                        S.running.pop(f"analysis:{oid}", None)
        if llms and _STOP_REQUESTED.get(oid) is llms[-1]:
            from agent_backend_switch.outcomes import NotCompleted

            raise NotCompleted("interrupted", task_id=llms[-1].task_id, context_id=llms[-1].context_id,
                outcome={"stop_requested": True, "cancel_confirmed": not llms[-1].stop_pending})
        org_json = to_dict(res.org)
        previous = S.orgs.doc(oid, "triage").read()
        _had_triage = bool(previous)
        S.orgs.doc(oid, "org").write(org_json)
        model = llms[0].name if llms else None
        tri = {**res.result.to_json(), "at": now_iso(), "llm": model, "answer": res.answer,
               "requests": [{**request, "llm": model or ""} for request in res.requests]}
        # when each finding was first seen, and what targeted triage found while this analysis ran (``targeted``)
        tri = targeted.stamp(visible_reply(S, previous), tri, started)
        from . import history

        tri = _apply_reviews(tri, history.reviews(oid))
        S.orgs.doc(oid, "triage").write(tri)
        history.assessed(oid, tri, agent_by(tri), "analysis")
        _register_watch(oid, org_json)
        spawn(_publish_org_graph, oid)
        first = not S.orgs.doc(oid, "profile").read() and not _had_triage
        say("complete", {"assessments": len(res.result.assessments), "chokepoints": len(res.result.chokepoints)})
        S.jobs[oid] = "done"
        S.job_errors.pop(oid, None)
        if first and S.after_first_analysis:  # the profile is drafted from the documents, for the team to confirm
            S.after_first_analysis(oid)
    except Exception as e:  # noqa: BLE001 - shown on the screen
        log_failure(f"analysis of {oid}", e)
        pending = stop_state(oid)["stop_pending"]
        S.jobs[oid] = "running" if pending else "error"
        error = failure_text(e)
        if llms and not llms[-1].stop_pending and getattr(e, "outcome", {}).get("stop_requested") is True:
            from agent_backend_switch.outcomes import CancelAnswer
            from risk_triage.wording import sentence

            answer = llms[-1].stop()
            if isinstance(answer, CancelAnswer) and answer.state in {"canceled", "completed", "failed", "rejected"}:
                error = (sentence("stopped") if answer.state == "canceled"
                         else "The analysis had ended before Stop was confirmed.")
        S.job_errors[oid] = error
        say("error", {"error": error, "started_at": started_at, **stop_state(oid), **not_completed_fields(e)})
    finally:
        with _JOBS:
            for llm in llms:
                if _READERS.get(oid) is llm:
                    _READERS.pop(oid, None)
                if S.running.get(f"analysis:{oid}") is llm and not llm.stop_pending:
                    S.running.pop(f"analysis:{oid}", None)


NOT_PUBLISHED = ("Orrery could not publish the shared records to the agent backend yet. "
                 "Orrery will try again automatically. You can resend the request in a few minutes.")


def failure_text(e: Exception) -> str:
    """A typed Task outcome or ordinary request failure in words, with diagnostics in the log."""
    import httpx

    from agent_backend_switch.outcomes import NotCompleted
    from risk_triage.llm import UNREACHED, LLMUnavailable
    from risk_triage import wording

    from .pseudonymize import DisclosureRefused
    from .state import NotPublished, STOPPED_WAITING
    from .backend import BackendError, BackendStarting

    name = getattr(S, "platform_name", None)
    label = name or "The agent backend"
    if isinstance(e, NotCompleted):
        if e.code == "output_cut" and S.trial:
            return ("The answer stopped at the model's context or output limit. "
                    "Give the model a larger context (docs/LOCAL_TRIAL.md) and analyze again.")
        if (e.code == "stopped" and e.detail == STOPPED_WAITING
                and e.task_id is None and e.context_id is None):
            return STOPPED_WAITING
        return wording.sentence(e, platform_name=name, local_harness=S.trial)
    if isinstance(e, LLMUnavailable) and str(e) == UNREACHED:
        return wording.with_platform_name(UNREACHED, name)
    if isinstance(e, (LLMUnavailable, DisclosureRefused)):
        return str(e)[:400]
    if isinstance(e, BackendError):
        log.warning("%s did not take a request (HTTP %s, reason %s): %s", label, e.status, e.reason or e.code, e.message[:300])
        return wording.request_failure(e.status, platform_name=name)
    if isinstance(e, BackendStarting):
        log.warning("%s is still starting: %s", label, str(e)[:300])
        return wording.request_failure(503, platform_name=name)
    if isinstance(e, httpx.HTTPError):
        log.warning("%s did not answer: %s: %s", label, type(e).__name__, str(e)[:300])
        return wording.with_platform_name(UNREACHED, name)
    if isinstance(e, NotPublished):
        log.warning("%s", str(e)[:400])
        return wording.with_platform_name(NOT_PUBLISHED, name)
    return f"{type(e).__name__}: {e}"[:400]


def passing(e: Exception) -> bool:
    """Whether a later attempt may succeed after an unanswered turn, a run limit, a backend failure,
    pending publication, or expired sign-in or delegation."""
    import httpx

    from agent_backend_switch.outcomes import NotCompleted
    from risk_triage.llm import LLMUnavailable

    from .identity import NoActor
    from .state import NotPublished
    from .backend import BackendError

    if isinstance(e, NotCompleted):
        return e.outcome.get("stop_requested") is not True and e.passing
    if isinstance(e, BackendError):
        return e.status >= 500 or e.status in (408, 429)
    return isinstance(e, (LLMUnavailable, NoActor, NotPublished, httpx.HTTPError))


def log_failure(what: str, e: Exception) -> None:
    """Log temporary failures and backend refusals as warnings, and faults in Orrery as errors."""
    from agent_backend_switch.outcomes import NotCompleted

    from .pseudonymize import DisclosureRefused

    if passing(e) or isinstance(e, (NotCompleted, DisclosureRefused)):
        log.warning("%s: %s: %s", what, type(e).__name__, str(e)[:400])
    else:
        log.exception("%s failed", what)


def not_completed_fields(e: Exception) -> dict:
    """The outcome's actual Task/context identifiers and supplied decision URL."""
    from agent_backend_switch.outcomes import NotCompleted

    if not isinstance(e, NotCompleted):
        return {}
    return {"code": e.code, "task_id": e.task_id, "context_id": e.context_id,
            "resolveInPlatform": e.pause is not None, "resolveAt": e.pause.url if e.pause else None}


def _publish_org_graph(oid: str) -> None:
    """Publish the organization's components and dependencies in its private provenance graph. When it
    cannot be written, the graph's state says why (``error``), the screen shows it with a component's relations, and
    the next look at them writes it again."""
    from . import org_graph

    org = S.orgs.doc(oid, "org").read()
    if not org:
        return
    doc = S.orgs.doc(oid, "graph")
    try:
        if not S.sys.health().get("ok"):
            raise RuntimeError(f"{S.platform_name or 'The platform'} does not answer")
        controls = (S.orgs.doc(oid, "controls").read() or {}).get("controls")
        if controls is None:
            controls = [] if S.acp_trial else _extract_controls(oid)
        st = org_graph.publish(S.sys, S.actor(oid), oid, S.orgs.meta(oid).read()["name"], org, doc.read() or {},
                               S.resolver().name, controls=controls)
        doc.write(st)
        S.emit({"type": "org-graph", "org": oid, "nodes": len(st["nodes"]), "edges": len(st["edges"])})
    except Exception as e:  # noqa: BLE001 - kept with the graph's state and shown; written again when next looked at
        log.warning("org graph for %s: %s", oid, e)
        doc.update(lambda d: d.update(error=failure_text(e), failedAt=now_iso()))


def _extract_controls(oid: str) -> list[dict]:
    """The organization's response controls, read by its agent from its own files (private)."""
    from . import respond

    member = _member("org", oid)[0]
    say = lambda kind, d: S.emit({"type": "incident-step", "org": oid, "phase": "controls", "kind": kind, **_event(kind, d)})
    ctl = respond.extract_controls(member, S.orgs.meta(oid).read()["name"], on_event=say)
    S.orgs.doc(oid, "controls").write({"at": now_iso(), "llm": member.model, "controls": ctl})
    S.emit({"type": "controls", "org": oid, "count": len(ctl)})
    return ctl


def _reanalyze(oid: str, note: str) -> bool:
    """The organization itself changed (its files, its profile): let the agent look again at everything, in the
    background. A new record (a feed item, a report, a shared result) gets a targeted triage instead
    (``targeted.triage_item``). While an analysis runs, one follow-up is queued with every reason given meanwhile, and starts when
    it ends; nothing is dropped. False when the organization has not been analysed yet."""
    if not S.orgs.doc(oid, "org").read():
        return False
    with _JOBS:
        if stop_blocked(oid):
            return True
        if S.jobs.get(oid) == "running":
            _PENDING.setdefault(oid, [])
            if note and note not in _PENDING[oid]:
                _PENDING[oid].append(note)
            S.emit({"type": "progress", "org": oid, "step": "queued", "note": note, "ts": time.time()})
            return True
        S.jobs[oid] = "running"
    S.emit({"type": "progress", "org": oid, "step": "reanalyze", "note": note, "ts": time.time()})
    spawn(_analyze, oid, note)
    return True


def queue_analysis(oid: str, note: str) -> bool | None:
    """Start the analysis now, or queue one follow-up when one is running (the screen's "analyze" while the
    agent is still at it, e.g. after new files). True when queued; None while Stop needs confirmation."""
    with _JOBS:
        if stop_blocked(oid):
            return None
        if S.jobs.get(oid) != "running":
            S.jobs[oid] = "running"
            queued = False
        else:
            _PENDING.setdefault(oid, [])
            if note not in _PENDING[oid]:
                _PENDING[oid].append(note)
            queued = True
    if not queued:
        spawn(_analyze, oid)
    return queued


def _follow_up(oid: str) -> None:
    """The analysis ended: run the queued follow-up, if any, with every reason given while it ran."""
    with _JOBS:
        stopped = _STOP_REQUESTED.pop(oid, None)
        if stopped is not None or stop_state(oid)["stop_pending"]:
            _PENDING.pop(oid, None)
            return
        notes = _PENDING.pop(oid, None)
        if notes is None:
            from . import targeted

            targeted.resume(oid)  # records that arrived while it ran: their targeted triage now
            return
        S.jobs[oid] = "running"
    note = "Asked again while the last analysis ran:\n" + "\n".join(f"- {n}" for n in notes) if notes else ""
    S.emit({"type": "progress", "org": oid, "step": "reanalyze", "note": note or "queued analysis", "ts": time.time()})
    spawn(_analyze, oid, note)


def _register_watch(oid: str, org_json: dict) -> None:
    addrs = set()
    targets = set()
    labeled = S.labels.by_address
    for c in org_json.get("components", []):
        for a in c.get("addresses", []):
            a = a.lower()
            # the org's own addresses, not labelled counterparties or public token contracts
            if a not in labeled and a not in TOKEN_BY_ADDR:
                addrs.add(a)
        targets.update(t for t in c.get("depends_on", []) if t in S.labels.clusters)
    S.watch[oid] = {"addresses": addrs, "targets": targets, "baseline": {}}
