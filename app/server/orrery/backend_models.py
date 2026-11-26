"""Model readiness and a person's own model, through the backend's ``models`` port.

``BackendModels`` uses the supplied models port and keeps Orrery's existing response fields. ``Backend`` supplies
``actor``, ``port_call``, ``pin`` and ``pinned``.
"""
from __future__ import annotations

import time

READINESS_FRESH = 30  # seconds a readiness answer is reused unless a caller forces a new one


def _route_id(provider: str, model: str) -> str:
    """A route (provider, model) as the models port names it: ``provider:model``."""
    return f"{provider}:{model}"


def recorded_model(provider: str | None, model: str | None) -> str:
    """The route stored for a run, with an explicit marker for an unknown provider or model."""
    return _route_id(provider or "default", model or "default")


class BackendModels:
    """``agent_readiness``, ``model_of``, ``model_name`` and ``set_own_model`` over ``ports.models``."""

    @staticmethod
    def _readiness_actor_key(actor):
        key = getattr(actor, "key", None)
        if key is not None:
            return key
        who = getattr(actor, "principal", None)
        return (who.kind, who.subject, who.organization) if who is not None else id(actor)

    def agent_readiness(self, who, force: bool = False, route: tuple | None = None) -> dict | None:
        """The model ``who``'s calls use and whether it can answer (``ready``, ``provider``, ``model``, ``source``,
        ``allowed``, ``models``, ``pseudonymization``, ``problem`` as the backend says), for ``route`` or else the
        pinned model when calls name one. None when the backend does not answer, so that only a known problem is
        reported. An answer is reused for 30 seconds unless ``force``."""
        actor = self.actor(who)
        route = route or self.pin
        cache = self.last_readiness
        key = (self._readiness_actor_key(actor), route)
        last = cache.get(key)
        if not force and last and time.time() - last["checked"] < READINESS_FRESH:
            return last["value"]
        args = (route[1] if self.trial else _route_id(*route),) if route else ()
        try:
            value = self.port_call("models", "read the model readiness", actor, "readiness", *args)
            value = value if isinstance(value, dict) and "ready" in value else None
            if not self.trial and value is not None:
                provider, model = value.get("provider"), value.get("model")
                if isinstance(provider, str) and provider and isinstance(model, str):
                    value = {**value, "model": model.removeprefix(f"{provider}:")}
        except Exception:  # noqa: BLE001 - not knowing is not a problem to report
            value = None
        cache[key] = {"checked": time.time(), "value": value}
        return value

    def model_of(self, who) -> tuple:
        """(provider, model) that ``who``'s calls use; (None, None) when the backend does not say."""
        r = self.agent_readiness(who) or {}
        return r.get("provider"), r.get("model")

    def model_name(self, who, route: tuple | None = None) -> str:
        """The model a call as ``who`` (naming ``route``, if any) runs on, as analyses and runs record it."""
        prov, model = route or self.pin or self.model_of(who)
        return recorded_model(prov, model)

    def set_own_model(self, who, provider: str, model: str) -> None:
        """A person's own model: the choice the ``models`` port offers for ``provider`` and ``model`` (its id is
        ``provider:model``, else the bare ``model`` where the port lists models without a provider). The port refuses
        a model it does not allow. A pinned Backend is not changed here: the route checks ``pinned`` first."""
        actor = self.actor(who)
        chosen = model if self.trial else _route_id(provider, model)
        self.port_call("models", "choose the model", actor, "choose_model", chosen)
        mine = self._readiness_actor_key(actor)
        cache = self.last_readiness
        for key in [k for k in cache if k[0] == mine]:
            cache.pop(key, None)

    def optional_model(self, who, name: str) -> dict:
        return self.port_call("models", "read the optional model", who, "optional_model", name)

    def add_optional_model(self, who, name: str) -> dict:
        return self.port_call("models", "add the optional model", who, "add_optional_model", name)
