"""Screen metadata, backend status, and server health."""
from __future__ import annotations

import time
from fastapi import APIRouter, Request

from risk_triage import __version__

from .. import access, freshness, samples
from ..backend import installation_status
from ..identity import commons_for, health_for
from ..platform import find_integration
from ..state import REPO, S

router = APIRouter()
# when this server process started: a page that waits for Orrery to start again after an update reloads once it changes
STARTED = time.time()


def _legacy_readiness_fields(readiness: dict) -> dict:
    integration = None if S.trial else find_integration(REPO)
    fields = getattr(integration, "legacy_readiness_fields", None)
    return fields(readiness) if fields is not None else {}


@router.get("/api/meta")
def meta(request: Request):
    w = access.who(request)
    oid = w.get("org")
    backend = S.sys
    person = None if S.trial else S.person_of(w)
    health = backend.health()
    configures = bool(w.get("configures"))
    readiness = {
        **health_for(health, configures),
        "commons": commons_for(S.provisioner.status(), configures),
        "agent": backend.agent_readiness(person) if person is not None and health.get("ok") else None,
        "named_agents": S.named_agents(person) if person is not None else None,
        "configures": configures,
    }
    installation = installation_status(backend)
    if platform := installation.get("platform"):
        integration = find_integration(REPO)
        if prefix := getattr(integration, "MODEL_RECORD_PREFIX", None):
            platform["modelRecordPrefix"] = prefix
    return {
        "version": __version__,
        **installation,
        **S.labels.to_json(),
        **_legacy_readiness_fields(readiness),
        "backend": readiness,
        "intel": {"sources": freshness.source_list(), "errors": S.intel.errors, "loadedAt": S.intel.loaded_at,
                  "refreshedAt": S.intel.refreshed_at},
        "orgs": [m for m in S.orgs.list() if m["id"] == oid],
        "samples": [samples.public(s) for s in samples.listed()],
    }


@router.get("/api/backend")
def backend_status(request: Request):
    w = access.who(request) or {}
    members = S.members()  # who the members are is the operator's to see; the others see how many
    # Settings editors see connection details, as in /api/meta. Operators also see the publisher's readiness.
    configures = bool(w.get("configures"))
    backend = S.sys
    person = None if S.trial else S.person_of(w)
    return {**installation_status(backend),
            "health": health_for(backend.health(force=True), configures),
            "commons": commons_for(S.provisioner.status(), configures),
            "named_agents": S.named_agents(person, force=True) if person is not None else None,
            "members": members if w.get("operator") else len(members),
            "syncing": bool(S._sync_thread and S._sync_thread.is_alive()),
            "agent": publisher_agent() if configures or w.get("operator") else None}


def publisher_agent() -> dict | None:
    """Report the publisher's platform readiness in the startup window.

    The platform supplies the embedding model and its readiness, the status of name detection, and the active
    pseudonymization preset. Each signed-in person gets their agent readiness from /api/meta.
    """
    backend = S.sys
    if S.trial:
        return None
    agent = backend.agent_readiness(S.provisioner.commons)
    if not agent:
        return None
    embedding = (agent.get("rag") or {}).get("embedding")
    p = agent.get("pseudonymization")
    installation = p.get("installation") if isinstance(p, dict) and isinstance(p.get("installation"), dict) else {}
    optional = agent.get("optional_models")
    return {**({"optional_models": optional} if isinstance(optional, dict) else {}),
            "embedding": {k: embedding.get(k) for k in ("ready", "problem")} if embedding else None,
            "pseudonymization": {**{k: p.get(k) for k in ("preset", "decided_by")},
                                 "installation_preset": installation.get("preset"),
                                 "name_detection": {k: (p.get("name_detection") or {}).get(k)
                                                    for k in ("installed", "missing", "required")}}
            if isinstance(p, dict) else None}


# The public probe reports readiness and chain progress. Configuration details belong in /api/meta.
PUBLIC_BACKEND = ("ok", "state", "version", "compatible")
PUBLIC_CHAIN = ("head", "lastBlockTime", "blocksSeen", "uptime")


@router.get("/api/health")
def health():
    """Report this server's version and start time, the cached backend readiness, and chain progress."""
    backend = S.sys
    health, chain = backend.health(), S.monitor.status()
    readiness = {key: health.get(key) for key in PUBLIC_BACKEND}
    return {"version": __version__, "started": STARTED, "chain": {k: chain.get(k) for k in PUBLIC_CHAIN},
            **_legacy_readiness_fields(readiness), "backend": readiness, "intel": len(S.intel.items),
            **installation_status(backend)}
