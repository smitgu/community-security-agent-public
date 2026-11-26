"""A fixed example agent using the same app MCP transport as a local harness."""
from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
import json
import logging
from pathlib import Path
import re
from uuid import uuid4

from ..capabilities import LocalDefinition
from ..handles import Handles
from ..outcomes import CancelAnswer, NotCompleted, Progress, RunInfo, TaskResult

MOCK_NOTICE = "Mock agent: no model. The answer below is a fixed example, not an analysis."


def load_script(folder: Path, agent: str) -> dict:
    if not isinstance(agent, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", agent):
        raise NotCompleted("agent_unknown", detail=f"no mock script for {agent}")
    path = folder / f"{agent}.json"
    try:
        if path.resolve().parent != folder.resolve():
            raise FileNotFoundError
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise NotCompleted("agent_unknown", detail=f"no mock script for {agent}") from None


def arguments(value, text: str, data: dict):
    if isinstance(value, str):
        if value == "${text}":
            return text
        match = re.fullmatch(r"\$\{data\.([^{}]+)\}", value)
        return data.get(match[1]) if match else value
    if isinstance(value, dict):
        return {key: arguments(item, text, data) for key, item in value.items()}
    if isinstance(value, list):
        return [arguments(item, text, data) for item in value]
    return value


@asynccontextmanager
async def mcp_session(url: str, headers: dict):
    # MCP is optional until the mock needs the app's tools.
    import httpx
    from mcp import ClientSession
    from mcp.client.streamable_http import streamable_http_client
    async with httpx.AsyncClient(headers=headers, timeout=30, trust_env=False) as client:
        async with streamable_http_client(url, http_client=client) as (read, write, _):
            async with ClientSession(read, write) as session:
                await session.initialize()
                yield session


def tool_output(result):
    if result.structuredContent is not None:
        return result.structuredContent
    text = "\n".join(block.text for block in result.content if block.type == "text")
    try:
        return json.loads(text)
    except (ValueError, TypeError):
        return text


def run_sync(coro):
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro)
    with ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(asyncio.run, coro).result()


class ScriptedAgent:
    def __init__(self, app_root: Path, handles: Handles, mcp_url: str, agents: dict[str, LocalDefinition],
                 *, replies_dir: Path | None = None):
        self.app_root = Path(app_root)
        # A relative replies_dir is relative to app_root; an absolute one is used as it is.
        self.replies_dir = self.app_root / ("agents/mock" if replies_dir is None else replies_dir)
        self.handles = handles
        self.mcp_url = mcp_url
        self.agents = agents
        self._results: dict[str, TaskResult] = {}

    def run(self, agent, *, text, data=None, context_id=None, handle=None, handling=None,
            pseudonymization=None, model=None, on_progress=None, on_task=None):
        script = load_script(self.replies_dir, agent)
        definition = self.agents.get(agent)
        if definition is None:
            raise NotCompleted("agent_unknown", detail=f"no mock definition for {agent}")
        context_id = context_id or str(uuid4())
        task_id = str(uuid4())
        if on_task is not None:
            on_task(task_id, context_id)
        progress = on_progress or (lambda event: None)
        progress(Progress(seq=1, kind="notice", text=MOCK_NOTICE))
        calls = script.get("calls", [])
        if calls:
            key = self.handles.key_for(handle, agent, context_id)
            tools = frozenset(definition.definition.get("tools", {}).get("app", []))
            token = self.handles.context(key, tools=tools)
            with self.handles.attach(token, handle):
                run_sync(self._call_tools(calls, text, data or {}, token, progress))
        answer = script.get("answer")
        is_json = definition.definition.get("output", {}).get("media_type") == "application/json"
        result = TaskResult("completed", task_id, context_id,
                            answer_text="" if is_json else (answer if isinstance(answer, str) else json.dumps(answer)),
                            answer_json=answer if is_json else None,
                            run=RunInfo(model="mock", named_agent=agent, pseudonymization=None),
                            handling=handling)
        self._results[task_id] = result
        return result

    async def _call_tools(self, calls, text, data, token, progress):
        async with mcp_session(self.mcp_url, {"Authorization": f"Bearer {token}"}) as session:
            await session.list_tools()
            for seq, call in enumerate(calls, 2):
                name = call["tool"]
                args = arguments(call.get("args", {}), text, data)
                try:
                    result = await session.call_tool(name, args)
                    output, ok = tool_output(result), not result.isError
                except Exception as exc:
                    output, ok = str(exc), False
                progress(Progress(seq=seq, kind="tool", tool=name, input=args, output=output, ok=ok))

    def follow(self, task_id, *, on_progress=None):
        return self._results[task_id]

    def cancel(self, task_id):
        return CancelAnswer(task_id, "completed", "the mock agent had already answered")

    def cancel_all(self):
        return []

    def reject(self, task_id, feedback=""):
        logging.getLogger(__name__).info("the mock agent never pauses")
