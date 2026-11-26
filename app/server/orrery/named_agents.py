"""Authenticated import state for Orrery's named agents, kept briefly per actor."""
from __future__ import annotations

import copy
from dataclasses import dataclass, field
from pathlib import Path
import threading
import time
from weakref import WeakKeyDictionary

import httpx

from agent_backend_switch.capabilities import LocalDefinition, check, digest, read_a2a, readiness_a2a
from agent_backend_switch.components import load_components

from .paths import REPO


CACHE_SECONDS = 20


def _unavailable_message(backend) -> str:
    return f"{getattr(backend, 'platform_name', None) or 'The agent backend'} did not answer about Orrery's agents."


@dataclass
class _Snapshot:
    public: dict
    states: dict[str, str]
    capabilities: dict


@dataclass
class _Entry:
    lock: threading.Lock = field(default_factory=threading.Lock)
    users: int = 0
    revision: int = 0
    expires: float = 0
    snapshot: _Snapshot | None = None


def _status_code(error: Exception) -> int | None:
    seen = set()
    while error is not None and id(error) not in seen:
        seen.add(id(error))
        code = getattr(error, "status_code", None)
        if isinstance(code, int):
            return code
        if isinstance(error, httpx.HTTPStatusError):
            return error.response.status_code
        error = error.__cause__ or error.__context__
    return None


class NamedAgents:
    def __init__(self, definitions: Path, skills: Path):
        self.definitions, self.skills = Path(definitions), Path(skills)
        self._lock = threading.RLock()
        self._backends = WeakKeyDictionary()
        self._fingerprint = None
        self._definitions = {}
        self._generation = 0

    def _locals(self):
        fingerprint = tuple((path.name, path.stat().st_mtime_ns, path.stat().st_size)
                            for path in sorted(self.definitions.glob("*.json")))
        with self._lock:
            if fingerprint != self._fingerprint:
                _, definitions, _ = load_components(REPO, definitions=self.definitions, skills=self.skills)
                self._definitions = {name: LocalDefinition(name, value, digest(value))
                                     for name, value in definitions.items()}
                self._fingerprint = fingerprint
                self._generation += 1
            return self._definitions, self._generation

    def _snapshot(self, backend, who, *, force=False):
        definitions, generation = self._locals()
        actor = backend.actor(who)
        # The key only separates authenticated reads. Its text never supplies
        # authority: every Card request uses the actor's current bearer.
        key = (backend.url, actor.key, actor.org, generation)
        with self._lock:
            now = time.monotonic()
            for entries in list(self._backends.values()):
                for previous, entry in list(entries.items()):
                    if not entry.users and entry.expires <= now:
                        entries.pop(previous)
            entries = self._backends.setdefault(backend, {})
            entry = entries.setdefault(key, _Entry())
            entry.users += 1
            seen = entry.revision
        try:
            with entry.lock:
                if (entry.snapshot is not None and entry.expires > time.monotonic()
                        and (not force or entry.revision != seen)):
                    return entry.snapshot
                entry.snapshot = self._read(backend, actor, definitions)
                entry.revision += 1
                entry.expires = time.monotonic() + CACHE_SECONDS
                return entry.snapshot
        finally:
            with self._lock:
                entry.users -= 1

    @staticmethod
    def _read(backend, actor, definitions):
        states = dict.fromkeys(definitions, "unavailable")
        ready, record = {}, None
        try:
            if not backend.health().get("ok"):
                return _Snapshot({"status": "unavailable", "count": 0, "message": _unavailable_message(backend)},
                                 states, {})
            try:
                record = read_a2a(backend.url, actor.token)
            except Exception as error:
                if _status_code(error) != 404:
                    raise
            for name, local in definitions.items():
                try:
                    value = readiness_a2a(backend.url, actor.token, name)
                except Exception as error:
                    if _status_code(error) != 404:
                        raise
                    states[name] = "missing"
                    continue
                ready[name] = value
                definition = value.get("definition")
                actual = definition.get("digest") if isinstance(definition, dict) else None
                if value.get("tenant") != name or not isinstance(actual, str):
                    continue
                states[name] = "current" if actual == local.digest else "older"
        except Exception:
            pass  # The public result says what is unknown, without connection or sign-in details.
        capabilities = {value.agent: value for value in check(definitions, record, ready)} if record else {}
        count = sum(state == "current" for state in states.values())
        name = getattr(backend, "platform_name", None)
        where = f" in this {name}" if name else ""
        setup_message = f"Orrery's agents are not set up{where} yet · retrying"
        if any(state == "unavailable" for state in states.values()):
            public = {"status": "unavailable", "count": count, "message": _unavailable_message(backend)}
        elif any(state == "missing" for state in states.values()):
            public = {"status": "missing", "count": count, "message": setup_message}
        elif any(state == "older" for state in states.values()):
            public = {"status": "older", "count": count, "message": setup_message}
        else:
            public = {"status": "current", "count": count}
        return _Snapshot(public, states, capabilities)

    def status(self, backend, who, *, force=False) -> dict:
        try:
            return copy.deepcopy(self._snapshot(backend, who, force=force).public)
        except Exception:
            return {"status": "unavailable", "count": 0, "message": _unavailable_message(backend)}

    def setup(self, backend, who, agent: str, *, force=False) -> str:
        try:
            snapshot = self._snapshot(backend, who, force=force)
        except Exception:
            return "unavailable"
        state = snapshot.states.get(agent, "unavailable")
        capability = snapshot.capabilities.get(agent)
        if state in {"missing", "older"} and (capability is None or not capability.on):
            return state
        return "current" if state == "current" else "unavailable"


def sharing_wait(state, oid: str, *, force=False) -> str | None:
    """Why this organization's sharing draft waits, using only its current actor."""
    try:
        if not state.sys.health().get("ok"):
            name = state.platform_name
            return (f"{name or 'The agent backend'} does not answer: your agent drafts it once "
                    f"{name or 'the agent backend'} answers again (Orrery looks every few seconds)")
        setup = state._named_agents.setup(state.sys, state.actor(oid), "orrery.sharing", force=force)
    except Exception:
        setup = "unavailable"
    if setup in {"missing", "older"}:
        where = f" in {state.platform_name}" if state.platform_name else ""
        return (f"Waiting for Orrery's agents{where}. Orrery imports them when it starts; "
                "the start report says why it could not.")
    if setup != "current":
        return _unavailable_message(state.sys) + " The draft waits and tries again."
    return None
