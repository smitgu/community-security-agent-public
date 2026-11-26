"""List and test the models available to a signed-in person.

The selected backend applies the person's model setting and the organization policy. Orrery tries a proposed
model once before saving it and shows the backend's refusal if the organization does not allow it.
"""
from __future__ import annotations

import asyncio
import logging
import time
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Request

from agent_backend_switch.mock.models import MockModels
from agent_backend_switch.outcomes import NotCompleted
from agent_backend_switch.ports import NotAvailable, Principal, Refused
from agent_backend_switch.ports.models import ModelList, Models
from risk_triage.agent import Run
from risk_triage.sources import now_iso
from risk_triage.task_handles import HANDLES
from risk_triage.wording import sentence

from .. import access
from ..backend import Backend, TRIAL_SIGN_IN, TrialActor, installation_status
from ..identity import CURRENT, configures
from ..state import S

log = logging.getLogger(__name__)
router = APIRouter()
CHECKS: dict[tuple, dict] = {}  # (person, "provider:model") -> {"ok", "seconds", "error", "at"}
# The message for a check that could not start. The log records the cause.
NOT_TRIED = "it could not be tried just now. Try again in a moment, or choose another model."
# What a model is tried with before it becomes the person's own: Orrery's work asks every model for one JSON object (an
# analysis, a triage, a chat answer), so the try asks for one, in words no model reads as two instructions ("Answer in
# JSON." with 'Return {"ok": true}' was answered "JSON", twice, by Gemini 3.5 Flash); any JSON object passes
TRY_ASK = 'Reply with this JSON object and nothing else: {"ok": true}'


def _person(request: Request):
    person = S.person_of(access.who(request))
    if person is None:
        raise HTTPException(409, "the model is a person's own: sign in as yourself to see and choose yours")
    return person


def _trial_models_port(backend: Backend) -> tuple[Models, Principal]:
    person = CURRENT.get()  # verified and scoped by the request middleware
    if not isinstance(person, TrialActor):
        raise HTTPException(409, TRIAL_SIGN_IN)
    if backend.ports is None:
        raise NotAvailable("models", "The local trial's models are not available just now.")
    return backend.ports.models, person.principal


def _trial_current(port: Models, installed: ModelList) -> dict:
    # The bundled mock has no model to switch to, even though its ModelList is not pinned.
    fixed_mock = isinstance(port, MockModels)
    name = next((choice.label for choice in installed.choices if choice.id == installed.chosen), installed.chosen)
    return {"provider": "mock" if fixed_mock else "trial", "model": installed.chosen, "name": name,
            "source": "local trial", "pinned": fixed_mock or installed.pinned, "note": None}


def _trial_catalog(backend: Backend) -> dict:
    port, principal = _trial_models_port(backend)
    try:
        installed = port.models(principal)
        readiness = port.readiness(principal)
    except Refused as e:
        raise HTTPException(e.status, e.message) from e
    current = _trial_current(port, installed)
    provider = current["provider"]
    return {"current": current, "allowed": None,
            "providers": {provider: {"models": [choice.id for choice in installed.choices]}},
            "ready": readiness.get("ready"), "problem": readiness.get("problem"),
            "models": {"names": {f"{provider}:{choice.id}": choice.label for choice in installed.choices},
                       "providers": {provider: "Local trial"}},
            "configures": False, "pseudonymization": readiness.get("pseudonymization"), "checks": {}}


def _choose_trial_model(backend: Backend, payload: dict) -> dict:
    port, principal = _trial_models_port(backend)
    try:
        installed = port.models(principal)
        current = _trial_current(port, installed)
        if current["pinned"]:
            raise HTTPException(409, "The local trial's model choice is fixed and cannot be changed here.")
        model = payload.get("model")
        if (payload.get("provider") != current["provider"] or not isinstance(model, str)
                or model not in {choice.id for choice in installed.choices}):
            raise HTTPException(400, "That model is not among the local trial's installed choices.")

        t0 = time.time()
        try:
            handle = uuid4().hex
            run = Run([], None, lambda *_: None)
            with backend.running(), HANDLES.open(handle, run, person=principal.subject,
                                                 organization=principal.organization):
                result = backend.ports.agent.run("orrery.model-check", text=TRY_ASK, model=model, handle=handle)
            if not isinstance(result.answer_json, dict):
                raise NotCompleted("output_invalid")
        except NotCompleted as error:
            raise HTTPException(400, sentence(error)) from error
        check = {"ok": True, "seconds": round(time.time() - t0, 1), "error": None, "at": now_iso()}
        port.choose_model(principal, model)
        return {"current": _trial_current(port, port.models(principal)), "check": check}
    except Refused as e:
        raise HTTPException(e.status, e.message) from e


@router.get("/api/models")
def models(request: Request):
    """Return the backend's model choices, current selection, readiness and previous model checks.

    The backend supplies the model and provider names. The ``configures`` flag controls whether to show their IDs.
    """
    backend = S.sys
    if S.trial:
        return {**_trial_catalog(backend), **installation_status(backend)}
    person = _person(request)
    r = S.sys.agent_readiness(person, force=True)
    if r is None:
        raise HTTPException(503, f"{S.platform_label} did not say which model you use just now. Try again in a moment.")
    available = list((r.get("models") or {}).get("available") or [])
    providers: dict[str, dict] = {}
    for route in available:
        prov, _, model = route.partition(":")
        providers.setdefault(prov, {"models": []})["models"].append(model)
    named = r.get("models") or {}
    return {**installation_status(backend), "current": {"provider": r.get("provider"), "model": r.get("model"), "name": r.get("name"),
                        "source": r.get("source"), "pinned": S.sys.pinned, "note": r.get("note")},
            "allowed": r.get("allowed"), "providers": providers, "ready": r.get("ready"), "problem": r.get("problem"),
            "models": {"names": named.get("names") or {}, "providers": named.get("providers") or {}},
            "configures": configures(S.me(person)),
            "pseudonymization": r.get("pseudonymization"),
            "checks": {k[1]: v for k, v in CHECKS.items() if k[0] == person.key}}


@router.put("/api/models")
async def choose_model(payload: dict, request: Request):
    """The person's own model. It is tried once first, as them, in the context they act for (so a model the
    organization does not allow is refused before anything is saved); a model that does not answer is refused and the
    current one stays."""
    backend = S.sys
    if S.trial:
        return await asyncio.to_thread(_choose_trial_model, backend, payload)
    person = _person(request)
    prov, model = str(payload.get("provider") or ""), str(payload.get("model") or "")
    if S.sys.pinned:
        raise HTTPException(409, "Orrery's operator set the model every call uses, so it is not changed here")
    offered = await asyncio.to_thread(models, request)
    name = offered["models"]["names"].get(f"{prov}:{model}") or model
    if model not in (offered["providers"].get(prov) or {}).get("models", []):
        raise HTTPException(400, f"{name} is not among the models {S.platform_label} offers you here")
    ok, err = await asyncio.to_thread(_try, person, prov, model)
    if not ok:
        raise HTTPException(400, f"{name} did not answer: {err}")
    await asyncio.to_thread(S.sys.set_own_model, person, prov, model)
    return {"current": {"provider": prov, "model": model, "name": name, "source": "person", "pinned": False},
            "check": CHECKS[(person.key, f"{prov}:{model}")]}


def _try(person, prov: str, model: str) -> tuple[bool, str | None]:
    """Try ``prov:model`` once as ``person`` through Orrery's named JSON check, kept in ``CHECKS``.
    Return the backend's explanation when the check fails, and log the cause of a failure without an outcome."""
    t0 = time.time()
    try:
        llm = S.llm_for(person, route=(prov, model))
        if llm is None:
            raise RuntimeError(f"{S.platform_label} did not provide a model check agent")
        out = llm.run("orrery.model-check", TRY_ASK).answer_json
        if not isinstance(out, dict):
            raise NotCompleted("output_invalid")
        ok, err = True, None
    except NotCompleted as e:
        log.warning("the try of %s:%s ended %s: %s", prov, model, e.code, e.detail[:400])
        ok, err = False, sentence(e, platform_name=getattr(S, "platform_name", None))
    except Exception as e:  # noqa: BLE001 - said to the person in words, the error itself in the log
        log.warning("the try of %s:%s failed: %s: %s", prov, model, type(e).__name__, str(e)[:400])
        ok, err = False, NOT_TRIED
    CHECKS[(person.key, f"{prov}:{model}")] = {"ok": ok, "seconds": round(time.time() - t0, 1), "error": err,
                                               "at": now_iso()}
    return ok, err
