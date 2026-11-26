"""Orrery demo server: live chain, intelligence, org workspaces, triage, community.

This module builds the server: ``app``, its start and stop (``lifespan``), the modules it installs, and the
routes, one APIRouter per domain in ``routes/``. The shared state ``S`` is created in ``state.py``; what runs
in the background is in ``member_agent.py``, ``analysis.py``, ``first_line.py`` and ``watch.py``."""
from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
import os

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from agent_backend_switch.backend import is_trial
from agent_backend_switch.outcomes import NotCompleted
from agent_backend_switch.ports import NotAvailable
from risk_triage.llm import AgentClient, LLMUnavailable
from risk_triage.wording import sentence

from . import access, delivery, freshness, retries, targeted
from .backend import Backend, loopback_request, open_ports, saved_choice
from .analysis import _reanalyze, _register_watch
from .first_line import _resume_shares, _sync_provider
from .pseudonymize import DisclosureRefused
from .platform import find_integration
from .routes import (admin, chat, community, disclosure, fund, hooks, incidents, intel, live, models, orgs, profile,
                     race_runs, relationships, roles, sharing, status, triage, verifiers, withdrawals, file_deletions)
from .routes.race_runs import race_refusal
from .paths import SCENARIOS
from .state import REPO, S, STATE_DIR, log
from .watch import flow_hook, list_ioc
from .task_lifecycle import TERMINAL
from .trial_results import uses_harness, workspace_analysis

# the screen's handlers that the agents' tools call as ``app.<name>`` (``agent_actions._app``)
from .first_line import _incidents, _shares, submit_finding  # noqa: F401
from .routes.community import claim_need  # noqa: F401
from .routes.disclosure import disclose, need_draft  # noqa: F401
from .routes.incidents import incident_execute, incident_resolve, org_controls, org_drill, report_incident  # noqa: F401
from .routes.orgs import analyze  # noqa: F401
from .routes.profile import draft_profile, propose_profile, put_profile  # noqa: F401
from .routes.sharing import dismiss_share, publish_share, start_share  # noqa: F401
from .routes.triage import review, run_action  # noqa: F401
from .routes.verifiers import verification_plan, verifier_draft, verifier_recommend  # noqa: F401


def _recover_services():
    auth = S.sys.auth
    configured = [(key, None) for key in sorted(auth.services)]
    configured.extend((alias, alias) for alias in sorted(auth.service_identities))
    for key, organization in configured:
        label = f"configured service {key}" if organization is None else f"{organization}'s configured service identity"
        try:
            actor = auth.service(key) if organization is None else auth.organization_service(organization)
            label = actor.label
            if S.llm_for(actor, oid=actor.org, startup=True) is None:
                log.warning("Orrery could not check earlier tasks for %s because %s did not answer", label, S.platform_label)
        except Exception as error:  # noqa: BLE001 - that identity's next factory call retries before work
            log.warning("Orrery could not stop earlier tasks for %s: %s", label, type(error).__name__)
    if S.task_lifecycle.startup_stopped:
        log.info("Orrery restarted, so %d earlier service tasks were stopped.", S.task_lifecycle.startup_stopped)


def _close_task_clients():
    S.task_lifecycle.begin_shutdown()
    with S._task_clients_lock:
        raw_clients = set(S._task_clients.values())
    try:
        for answer in AgentClient.stop_all():
            if answer.state not in TERMINAL:
                log.warning("Orrery's task %s may still be running: %s", answer.task_id, answer.said)
    except Exception as error:  # noqa: BLE001 - still cancel and close every owned pool client below
        log.warning("Orrery could not confirm every active task stopped: %s", type(error).__name__)
    for raw in raw_clients:
        try:
            for answer in raw.cancel_all():
                if answer.state not in TERMINAL:
                    log.warning("Orrery's task %s may still be running: %s", answer.task_id, answer.said)
        except Exception as error:  # noqa: BLE001 - a failed recovery may have left this client unregistered
            log.warning("Orrery could not confirm earlier tasks stopped: %s", type(error).__name__)
    for error in AgentClient.close_all():
        log.warning("Orrery's task client could not close: %s", error)
    for raw in raw_clients:
        try:
            raw.close()
        except Exception as error:  # noqa: BLE001 - close the other clients even if this one fails
            log.warning("Orrery's pooled task client could not close: %s", type(error).__name__)
    with S._task_clients_lock:
        S._task_clients.clear()


@asynccontextmanager
async def lifespan(app: FastAPI):
    workers = []
    closed = False
    local = None
    watching = False
    previous = S.sys, S.orgs.sys, S.provisioner.sys

    async def finish():
        nonlocal closed
        if closed:
            return
        closed = True
        S.task_lifecycle.begin_shutdown()
        publication = S.stop_publication()
        for worker in workers:
            worker.cancel()
        await asyncio.gather(*workers, return_exceptions=True)
        if watching:
            S.monitor.hooks.remove(flow_hook)
        try:
            if local is not None:
                await asyncio.to_thread(local.close)
            elif not S.trial:
                await asyncio.to_thread(_close_task_clients)
                if isinstance(S.sys, Backend):
                    await asyncio.to_thread(S.sys.close)
            if publication is not None:
                await asyncio.to_thread(publication.join)
        finally:
            S.loop = None

    try:
        S.loop = asyncio.get_running_loop()
        S.task_lifecycle.start()
        choice = saved_choice(STATE_DIR)
        if choice is not None and is_trial(choice):
            import os

            local = Backend(open_ports(S, choice, root=REPO, data_dir=STATE_DIR,
                                       mcp_url=os.environ.get("ORRERY_MCP_URL", "")))
            S.sys = S.orgs.sys = S.provisioner.sys = local
        elif S.trial:
            raise ValueError("Orrery's saved backend changed during startup; start it again.")
        if local is None:
            # warns when the Gateway reports a release outside the ones Orrery supports
            await asyncio.to_thread(S.sys.health, True)
            await asyncio.to_thread(_recover_services)
        await asyncio.to_thread(S.load_local)
        for it in S.intel.all():
            if it.kind == "ioc":
                list_ioc(it, replace=True)  # by its TLP: a need-to-know list alerts only its audience
        S.monitor.hooks.append(flow_hook)
        watching = True
        S.publishing = True
        for m in S.orgs.list():
            oid = m["id"]
            org = workspace_analysis(S, oid)[0] if uses_harness(S) else S.orgs.doc(oid, "org").read()
            if org:
                _register_watch(oid, org)
            if local is None:
                p = S.orgs.doc(m["id"], "profile").read()
                if p:
                    _sync_provider(m["id"], p)
            _resume_shares(m["id"])
        delivery.after_restart()
        workers.append(asyncio.create_task(S.monitor.run()))
        workers.append(asyncio.create_task(freshness.run()))
        workers.append(asyncio.create_task(retries.run()))
        S.request_sync()
        async with MCP.run():  # keep the tools alive until owned Tasks have stopped
            try:
                yield
            finally:
                await finish()
    finally:
        try:
            await finish()  # recovery, local reads and MCP startup can all fail before yielding
        finally:
            if local is not None:
                S.sys, S.orgs.sys, S.provisioner.sys = previous


from .mcp_tools import McpApp  # noqa: E402

MCP = McpApp(local=lambda: S.trial)
app = FastAPI(title="Orrery — Community Security Agent demo", lifespan=lifespan)
app.mount("/mcp", MCP)

from . import standards_api  # noqa: E402  (needs `app` and `S`)

standards_api.install(app, S, STATE_DIR)

from . import race  # noqa: E402

race.install(app, S, STATE_DIR, SCENARIOS)

from . import race_records  # noqa: E402

# the runs the evaluation record reports, shipped in records/runs/: listed and replayed with the local ones
try:
    race_records.seed(STATE_DIR / "race")
except OSError as e:  # a read-only data folder: the shipped runs are not listed, nothing else changes
    log.warning("shipped head-to-head runs not copied: %s", e)

app.include_router(race_runs.router)
S.race_refusal = race_refusal

from . import access  # noqa: E402

from .identity import CURRENT, NoActor  # noqa: E402


@app.middleware("http")
async def _bind_trial_actor(request: Request, call_next):
    # Installed inside access.guard: the session and CSRF have been checked,
    # and only the server's session supplies the subject and organization.
    who = getattr(request.state, "who", None)
    if not S.trial or not who or not who.get("org"):
        return await call_next(request)
    session = S.sessions.get(S.cookies.get(request, access.COOKIE))
    if not session or (session.get("sub"), session.get("org")) != (who.get("sub"), who.get("org")):
        return JSONResponse({"error": "sign in first"}, status_code=401)
    try:
        actor = S.sys.person(session)
    except (NoActor, NotAvailable) as e:
        return JSONResponse({"error": str(e)}, status_code=403)
    token = CURRENT.set(actor)
    try:
        return await call_next(request)
    finally:
        CURRENT.reset(token)


access.install(app, S, tasks=S.task_lifecycle)


@app.middleware("http")
async def _trial_loopback(request: Request, call_next):
    if S.trial and not loopback_request(request.scope):
        return JSONResponse({"error": "A local trial is accessible on this computer only."}, status_code=403)
    return await call_next(request)


@app.exception_handler(NotAvailable)
async def _unavailable_in_trial(_: Request, e: NotAvailable):
    return JSONResponse({"error": str(e), "port": e.port}, status_code=503)

from .body_limits import BodyLimit  # noqa: E402

app.add_middleware(BodyLimit)  # outside every other layer: a body is counted as it arrives, before anything reads it

from . import aggregates, criteria  # noqa: E402

# what the role views read: a threshold below the floor, or a criteria catalogue that is not complete, stops the
# server here with why, never half-read later
aggregates.threshold()
criteria.load()


@app.exception_handler(LLMUnavailable)
async def _llm_err(_: Request, e: LLMUnavailable):
    return JSONResponse({"error": f"Language model unavailable: {e}"}, status_code=503)


@app.exception_handler(NotCompleted)
async def _task_err(_: Request, e: NotCompleted):
    return JSONResponse({"error": sentence(e, platform_name=getattr(S, "platform_name", None)), "code": e.code, "task": e.task_id,
                         "context": e.context_id}, status_code=503 if e.passing else 409)


@app.exception_handler(DisclosureRefused)
async def _not_prepared(request: Request, e: DisclosureRefused):
    """Report why preparation failed. Only the installation's operator gets the detailed troubleshooting message."""
    who = getattr(request.state, "who", None) or {}
    return JSONResponse({"error": e.said_to(bool(who.get("owner")))}, status_code=503)


# in the order their routes were declared: of two routes that match a path, the first one takes it
app.include_router(status.router)
app.include_router(live.router)
app.include_router(intel.router)
app.include_router(models.router)
app.include_router(chat.router)
app.include_router(orgs.router)
app.include_router(file_deletions.router)
app.include_router(profile.router)
app.include_router(sharing.router)
app.include_router(incidents.router)
app.include_router(triage.router)
app.include_router(disclosure.router)
app.include_router(community.router)
app.include_router(withdrawals.router)
app.include_router(verifiers.router)
app.include_router(relationships.router)
app.include_router(roles.router)  # what each role looks at first: audit, supervision, disclosure, detectors, figures
app.include_router(admin.router)  # the registries: a platform administrator's only (``access.ADMIN``)
app.include_router(fund.router)  # an organization's contributions; the operator's review of them (``access.ADMIN``)
app.include_router(hooks.router)  # off unless ORRERY_GITHUB_WEBHOOK_SECRET is set

S.reanalyze = _reanalyze
S.triage_item = targeted.triage_item  # a new record: its triage for the organizations it concerns
S.after_first_analysis = profile.draft_after_first_analysis  # the profile, drafted for the team to confirm

integration = find_integration(REPO)
if integration is not None and not S.trial:
    install_legacy_status = getattr(integration, "install_legacy_status", None)
    if install_legacy_status is not None:
        install_legacy_status(app, status.backend_status)
    integration.routes(app, repo=REPO, state_dir=STATE_DIR, who=access.who)
