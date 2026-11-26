"""Named Tasks whose tools keep the workflow's captured app context.

Each Task has an opaque handle bound to its verified principal. App tools run in
the context captured when the workflow began, regardless of the callback thread.
Answer reviews create new Tasks in the same platform context.
"""
from __future__ import annotations

import contextvars
import copy
import inspect
import json
import threading
import time
import types
import typing
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from agent_backend_switch.outcomes import NotCompleted, Progress

from . import limits
from .task_handles import HANDLES

# The MCP server registered as "orrery" uses names of the form orrery_<tool>.
PREFIX = "orrery_"


# ------------------------------------------------------------------ tools
_JSON_TYPES = {str: "string", int: "integer", float: "number", bool: "boolean", dict: "object"}


def _json_schema(t) -> dict:
    """The JSON schema of a parameter annotation (``str``, ``int | None``, ``list[str]``, ...)."""
    origin = typing.get_origin(t)
    if origin in (typing.Union, types.UnionType):
        inner = [a for a in typing.get_args(t) if a is not type(None)]
        return _json_schema(inner[0]) if len(inner) == 1 else {}
    if t is list or origin is list:
        args = typing.get_args(t)
        return {"type": "array", **({"items": _json_schema(args[0])} if args else {})}
    if origin is dict:
        return {"type": "object"}
    return {"type": _JSON_TYPES[t]} if t in _JSON_TYPES else {}


@dataclass(frozen=True)
class Tool:
    """One of Orrery's tools. ``fn(c, **arguments)`` works on the task's context ``c``; the
    arguments' types and defaults come from its signature, their descriptions from ``params``."""

    name: str
    description: str
    fn: Callable[..., Any]
    params: dict[str, str] = field(default_factory=dict)

    def schema(self) -> dict:
        hints = typing.get_type_hints(self.fn)
        props, required = {}, []
        for name, p in list(inspect.signature(self.fn).parameters.items())[1:]:
            props[name] = {**_json_schema(hints.get(name)),
                           **({"description": self.params[name]} if name in self.params else {})}
            if p.default is inspect.Parameter.empty:
                required.append(name)
            elif p.default is not None:
                props[name]["default"] = p.default
        return {"type": "object", "properties": props, "required": required}


class Run:
    """One workflow's tools and context while its named Tasks run. Each call of an Orrery
    tool is reported (``tool``, then ``observation``) as it happens, and runs in the context the
    run was made in (``contextvars``, copied then): a tool reached from another thread acts as the
    task it belongs to, never as that thread. ``outgoing(result)`` shapes what every tool gives the
    agent before it sees it (Orrery: what the member it works for may see of the community)."""

    def __init__(self, tools: list[Tool], context: Any, on_event: Callable[[str, dict], None],
                 outgoing: Callable[[Any], Any] | None = None) -> None:
        self.tools = {t.name: t for t in tools}
        self.context, self.on_event = context, on_event
        self.outgoing = outgoing or (lambda res: res)
        self.started_in = contextvars.copy_context()
        self.calls: dict[str, int] = {}
        self.steps = 0
        self._count = threading.Lock()
        self._work = threading.Lock()  # the context (what was read, requests drafted) changes one call at a time

    def step(self, tool: str | None = None) -> int:
        with self._count:
            self.steps += 1
            if tool:
                self.calls[tool] = self.calls.get(tool, 0) + 1
            return self.steps

    def call(self, name: str, args: dict) -> str:
        t = self.tools.get(name)
        if t is None:
            return json.dumps({"error": f"{name} is not one of this task's tools: {sorted(self.tools)}"})
        n = self.step(name)
        self.on_event("tool", {"step": n, "tool": name, "args": args})
        notice = {}
        try:
            with self._work:
                res = self.started_in.copy().run(lambda: self.outgoing(t.fn(self.context, **(args or {}))))
            text = res if isinstance(res, str) else json.dumps(res, ensure_ascii=False, default=str)
            ok = not (isinstance(res, dict) and res.get("error"))
            notice = _search_notice(res)
        except TypeError as e:
            text, ok = json.dumps({"error": f"bad arguments for {name}: {e}"}), False
        except Exception as e:  # noqa: BLE001 - the agent sees the error and can adapt
            notice = _search_notice({"optional_model": getattr(e, "optional_model", None),
                                     "notice": getattr(e, "notice", None)})
            error = notice.get("notice") or f"{type(e).__name__}: {str(e)[:300]}"
            text, ok = json.dumps({"error": error, **notice}), False
        self.on_event("observation", {"step": n, "tool": name, "ok": ok, "summary": _summarize(text), **notice})
        if len(text) > limits.OBSERVATION_CHARS:
            text = text[: limits.OBSERVATION_CHARS] + "\n…(truncated)"
        return text


def apply_revision(draft: Any, patch: dict) -> Any:
    """The draft with only the changed parts replaced: lists by index ({"3": item, "5": None, "+": [...]}),
    nested objects field by field, anything else as given."""
    out = copy.deepcopy(draft) if isinstance(draft, dict) else {}
    for k, v in patch.items():
        cur = out.get(k)
        if isinstance(cur, list) and isinstance(v, dict):
            items, drop = list(cur), set()
            for idx, item in v.items():
                if idx == "+":
                    continue
                try:
                    i = int(idx)
                except (TypeError, ValueError):
                    continue
                if 0 <= i < len(items):
                    if item is None:
                        drop.add(i)
                    else:
                        items[i] = item
            out[k] = [x for i, x in enumerate(items) if i not in drop] + [x for x in v.get("+") or [] if x is not None]
        elif isinstance(cur, dict) and isinstance(v, dict):
            out[k] = apply_revision(cur, v)
        else:
            out[k] = v
    return out


class Agent:
    """A named agent whose app tools operate on this workflow's captured context."""

    def __init__(self, llm, agent: str, tools: list[Tool] = (), context: Any = None, *, data=None,
                 on_event: Callable[[str, dict], None] | None = None, purpose: str = "agent",
                 outgoing: Callable[[Any], Any] | None = None) -> None:
        self.llm, self.agent, self.tools, self.context = llm, agent, list(tools), context
        self.data, self.outgoing, self.purpose = copy.deepcopy(data), outgoing, purpose
        self.on_event = on_event or (lambda *_: None)
        self._context_id = None
        self._last_result = None

    def run(self, task: str, *, context_id: str | None = None,
            review: Callable[[Any], list[str]] | None = None, review_rounds: int = 2,
            validate: Callable[[Any], list[str]] | None = None) -> dict:
        """Answer and review through separate Tasks in the same returned context."""
        t0 = time.time()
        self._context_id = context_id
        run = Run(self.tools, self.context, self.on_event, self.outgoing)
        reviews = 0
        final = self._answer(task, run)
        while review is not None or validate is not None:
            invalid = validate(final) if validate is not None else []
            if reviews >= review_rounds:
                if invalid:
                    raise NotCompleted("output_invalid", task_id=self._last_result.task_id, context_id=self._context_id)
                break
            problems = invalid or (review(final) if review is not None else [])
            if not problems:
                break
            if not self._context_id:
                raise NotCompleted("session_context", detail="The platform gave no context for this answer's review.")
            reviews += 1
            self.on_event("review", {"step": run.steps, "problems": problems[:12]})
            instruction = ("Return the complete analysis as one JSON object in the requested shape. Fix these problems"
                           if invalid else "Your answer was checked against the files and records. Fix these problems "
                           "(read the files, correct or remove the claims)")
            reply = self._answer(instruction + ":\n- " + "\n- ".join(problems[:40]), run)
            if not invalid and isinstance(reply, dict) and isinstance(reply.get("revise"), dict):
                try:
                    final = apply_revision(final, reply["revise"])
                except TypeError:
                    if validate is None:
                        raise
                    final = reply
            else:
                final = reply
        self.on_event("final", {"step": run.steps})
        return {"final": final, "steps": run.steps, "reviews": reviews, "calls": dict(run.calls),
                "seconds": round(time.time() - t0, 1), "context_id": self._context_id,
                "task_id": self._last_result.task_id, "session": self._last_result.run.session_id}

    def _answer(self, message: str, run: Run) -> Any:
        result = self._turn(message, run)
        if result.answer_json is not None:
            return result.answer_json
        if result.answer_text.strip():
            return result.answer_text
        raise NotCompleted("output_invalid", task_id=result.task_id, context_id=result.context_id)

    def _turn(self, message: str, run: Run):
        relay = self._relay(run)
        handle = uuid.uuid4().hex
        try:
            with HANDLES.open(handle, run, person=self.llm.person, organization=self.llm.organization):
                result = self.llm.run(self.agent, text=message, data=copy.deepcopy(self.data),
                    context_id=self._context_id, handle=handle, on_progress=relay, purpose=self.purpose)
                if result.state != "completed":
                    raise NotCompleted("interrupted", task_id=result.task_id, context_id=result.context_id)
                self._last_result, self._context_id = result, result.context_id
                return result
        finally:
            relay.flush()

    def _relay(self, run: Run):
        return _ProgressRelay(run, self.on_event, getattr(self.llm, "platform_name", None) or "Agent")


class _ProgressRelay:
    """Typed platform progress as app events, with app tool calls counted locally."""

    def __init__(self, run, emit, label):
        self.run, self.emit = run, emit
        self.label = label
        self.buffers = {"delta": [], "thinking": []}
        self.last = time.monotonic()

    def flush(self):
        for kind, values in self.buffers.items():
            if values:
                self.emit(kind, {"step": self.run.steps, "text": "".join(values)})
                values.clear()
        self.last = time.monotonic()

    def __call__(self, progress: Progress):
        if progress.kind in {"text", "reasoning"}:
            self.buffers["delta" if progress.kind == "text" else "thinking"].append(progress.text or "")
            if time.monotonic() - self.last >= 0.3 or sum(map(len, self.buffers["delta"] + self.buffers["thinking"])) > 600:
                self.flush()
            return
        self.flush()
        if progress.kind in {"wait", "wait-over"}:
            detail = progress.output if isinstance(progress.output, dict) else {}
            self.emit(progress.kind, {"thought": progress.text or "", **detail})
            return
        tool = progress.tool or ""
        if tool.startswith(PREFIX):
            return
        if progress.kind == "tool_start" and tool:
            self.emit("tool_start", {"step": self.run.steps, "tool": tool})
        elif progress.kind == "tool_end" and tool:
            step = self.run.step(tool)
            self.emit("tool", {"step": step, "tool": tool, "args": progress.input or {}})
            self.emit("observation", {"step": step, "tool": tool, "ok": progress.ok is not False,
                "summary": _summarize(progress.output), "truncated": progress.truncated,
                **_search_notice(progress.output)})
        elif progress.text:
            self.emit("plan", {"step": self.run.steps, "label": self.label, "text": progress.text})


def _search_notice(result: Any) -> dict:
    if isinstance(result, dict) and result.get("optional_model") == "document-search":
        notice = result.get("notice")
        if isinstance(notice, str) and notice.strip():
            return {"optional_model": "document-search", "notice": notice}
    return {}


def _summarize(result: Any) -> str:
    d = result
    if isinstance(result, str):
        try:
            d = json.loads(result)
        except ValueError:
            return result[:160]
    if isinstance(d, dict):
        if d.get("error"):
            return f"error: {str(d['error'])[:150]}"
        if "catalog_tool_count" in d:  # select_tools
            names = [t.get("name") for t in d.get("tools") or [] if isinstance(t, dict) and t.get("enabled") is not False]
            return "loaded " + ", ".join(n.removeprefix(PREFIX) for n in names if n) if names else "no tool found"
        for k in ("hits", "advisories", "results", "records", "matches", "entities", "files", "findings"):
            if isinstance(d.get(k), list):
                return f"{len(d[k])} {k}" + (f" of {d['total']}" if d.get("total") and d["total"] != len(d[k]) else "")
        if "text" in d and "path" in d:
            return f"{d.get('path', '')} lines {d.get('from', '')}–{d.get('to', '')}"
        return ", ".join(list(d.keys())[:6])
    if isinstance(d, list):
        return f"{len(d)} items"
    return str(d)[:160]
