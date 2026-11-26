"""Restrict app tool calls to their live task and context."""
from __future__ import annotations

from collections.abc import Callable, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
import secrets
from threading import RLock
import time
from typing import Any

from . import namespace as ns


class HandleRefused(ValueError):
    def __init__(self, reason: str):
        self.reason = reason
        super().__init__(reason)


@dataclass(frozen=True)
class Entry:
    run: Any
    person: str
    organization: str | None


@dataclass(frozen=True)
class ContextKey:
    person: str
    organization: str | None
    agent: str
    context_id: str


@dataclass
class _Context:
    key: ContextKey
    tools: frozenset[str] | None
    touched: float
    handle: str | None = None
    entry: Entry | None = None
    attachment: object | None = None
    listed: bool = False


class Handles:
    def __init__(self):
        self._entries: dict[str, Entry] = {}
        self._contexts: dict[str, _Context] = {}
        self._tokens: dict[ContextKey, str] = {}
        self._bindings: dict[str, ContextKey] = {}
        self._lock = RLock()

    @contextmanager
    def open(self, handle, run, *, person, organization=None):
        if not isinstance(handle, str) or not handle:
            raise ValueError("a task handle must be a nonempty string")
        entry = Entry(run, person, organization)
        with self._lock:
            if handle in self._entries:
                raise ValueError("the task handle is already open")
            self._entries[handle] = entry
        try:
            yield entry
        finally:
            with self._lock:
                if self._entries.get(handle) is entry:
                    del self._entries[handle]
                    self._bindings.pop(handle, None)

    def _resolve(self, meta) -> Entry:
        values = [meta[key] for key in ns.meta_keys("task-handle") if isinstance(meta, Mapping) and key in meta]
        handles = {value.get("handle") for value in values if isinstance(value, Mapping)
                   and isinstance(value.get("handle"), str) and value.get("handle")}
        if not handles:
            raise HandleRefused("this tool runs only inside the task that opened it")
        if len(handles) != 1:
            raise HandleRefused("this task has ended")
        entry = self._entries.get(next(iter(handles)))
        if entry is None:
            raise HandleRefused("this task has ended")
        return entry

    def key_for(self, handle: str, agent: str, context_id: str) -> ContextKey:
        """Build a local context from the verified live task owner."""
        with self._lock:
            entry = self._resolve({ns.meta_key("task-handle"): {"handle": handle}})
            key = ContextKey(entry.person, entry.organization, agent, context_id)
            if self._bindings.get(handle, key) != key:
                raise HandleRefused("this task belongs to another context")
            self._bindings[handle] = key
            return key

    def _expire(self):
        cutoff = time.monotonic() - 600
        for token, context in tuple(self._contexts.items()):
            attached = context.attachment is not None and self._entries.get(context.handle) is context.entry
            if not attached and context.touched <= cutoff:
                self.discard(token)

    def context(self, key: ContextKey, *, tools: frozenset[str] | None = None) -> str:
        if not isinstance(key, ContextKey) or not key.person or not key.agent or not key.context_id:
            raise ValueError("a context needs a person, named agent and context id")
        allowed = None if tools is None else frozenset(tools)
        with self._lock:
            self._expire()
            token = self._tokens.get(key)
            if token is not None:
                context = self._contexts[token]
                if allowed is not None and allowed != context.tools:
                    if context.attachment is not None:
                        raise HandleRefused("this context has a different tool scope")
                    context.tools = allowed
                context.touched = time.monotonic()
                return token
            token = secrets.token_urlsafe(32)
            self._tokens[key] = token
            self._contexts[token] = _Context(key, allowed, time.monotonic())
            return token

    def _context(self, bearer: str) -> _Context:
        self._expire()
        if not isinstance(bearer, str):
            raise HandleRefused("this tool runs only inside the task that opened it")
        context = self._contexts.get(bearer)
        if context is None:
            raise HandleRefused("this tool runs only inside the task that opened it")
        context.touched = time.monotonic()
        return context

    @contextmanager
    def attach(self, token: str, handle: str):
        marker = object()
        with self._lock:
            context = self._context(token)
            entry = self._resolve({ns.meta_key("task-handle"): {"handle": handle}})
            if (entry.person, entry.organization) != (context.key.person, context.key.organization):
                raise HandleRefused("this task belongs to another context")
            if context.attachment is not None or self._bindings.get(handle, context.key) != context.key:
                raise HandleRefused("this context already has another task")
            self._bindings[handle] = context.key
            context.handle, context.entry, context.attachment = handle, entry, marker
        try:
            yield
        finally:
            with self._lock:
                if self._contexts.get(token) is context and context.attachment is marker:
                    context.handle, context.entry, context.attachment = None, None, None
                    context.touched = time.monotonic()

    def _attached_entry(self, context: _Context) -> Entry:
        entry = self._entries.get(context.handle)
        if entry is None or entry is not context.entry:
            raise HandleRefused("this task has ended")
        if (entry.person, entry.organization) != (context.key.person, context.key.organization):
            raise HandleRefused("this task belongs to another context")
        return entry

    def _resolve_token(self, bearer) -> Entry:
        with self._lock:
            return self._attached_entry(self._context(bearer))

    def tools_for(self, bearer) -> frozenset[str] | None:
        with self._lock:
            self._resolve_token(bearer)
            return self._contexts[bearer].tools

    def note_listed(self, bearer):
        with self._lock:
            self._context(bearer).listed = True

    def listed(self, token) -> bool:
        with self._lock:
            self._expire()
            context = self._contexts.get(token)
            return context is not None and context.listed

    def listed_for_turn(self, token: str, handle: str) -> bool:
        """Read the listing state of the context still attached to this task."""
        with self._lock:
            self._expire()
            context = self._contexts.get(token)
            if context is None:
                raise HandleRefused("the app's tool context ended during this task")
            if context.handle != handle:
                raise HandleRefused("this task has ended")
            self._attached_entry(context)
            return context.listed

    def discard(self, token):
        with self._lock:
            context = self._contexts.pop(token, None)
            if context is not None:
                self._tokens.pop(context.key, None)

    def call(self, meta, caller, name, args, *, invoke: Callable[[Any, str, dict], str], bearer=None) -> str:
        with self._lock:
            entry = self._resolve_token(bearer) if bearer is not None else self._resolve(meta)
            if caller != entry.person:
                raise HandleRefused("this task belongs to someone else")
            if bearer is not None:
                tools = self._contexts[bearer].tools
                if tools is not None and name not in tools:
                    raise HandleRefused("this tool is not available to this named agent")
        return invoke(entry.run, name, args)
