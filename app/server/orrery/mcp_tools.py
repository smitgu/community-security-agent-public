"""Orrery's tools served over MCP (Streamable HTTP at ``/mcp/``).

The connected platform uses its deployment secret and a verified subject plus task
metadata. The local trial uses only the bearer attached to a live local run;
the attached run determines the person and tools.
"""
from __future__ import annotations

import hmac
import json
from functools import partial
from pathlib import Path

import anyio
from fastapi.responses import JSONResponse
from mcp import types
from mcp.server.lowlevel import Server
from mcp.server.streamable_http_manager import StreamableHTTPSessionManager

from agent_backend_switch.components import load_components, serve_components
from agent_backend_switch.handles import HandleRefused
from risk_triage import __version__, limits
from risk_triage.task_handles import HANDLES

from .agent_runner import catalog
from .backend import loopback_request
from .identity import mcp_token
from .paths import DEFINITIONS, REPO, SKILLS
from .platform import find_integration

ROOT = REPO
_LOCAL_BEARER = "orrery.local_mcp_bearer"
server = Server("orrery", version=__version__)
manifest, agents, skills = load_components(REPO, definitions=DEFINITIONS, skills=SKILLS)
manifest.update(app_version=__version__, mcp={"timeout_seconds": limits.LLM_TIMEOUT})
serve_components(server, manifest=manifest, agents=agents, skills=skills)


@server.list_tools()
async def list_tools(message: types.ListToolsRequest) -> list[types.Tool]:
    request = server.request_context.request
    bearer = request.scope.get(_LOCAL_BEARER) if request is not None else None
    allowed = HANDLES.tools_for(bearer) if bearer is not None else None
    tools = [types.Tool(name=t.name, description=t.description, inputSchema=t.schema())
             for t in catalog().values() if allowed is None or t.name in allowed]
    # MCP also calls this handler with no message to refresh its cache during tools/call.
    if bearer is not None and message is not None:
        HANDLES.note_listed(bearer)
    return tools


@server.call_tool(validate_input=False)  # a bad argument reaches the agent as the tool's error, so it can adapt
async def call_tool(name: str, arguments: dict) -> list[types.TextContent]:
    ctx = server.request_context
    bearer = ctx.request.scope.get(_LOCAL_BEARER) if ctx.request is not None else None
    try:
        if bearer is not None:
            # Handles.call still requires the attached entry's person in bearer mode.
            caller = HANDLES._resolve_token(bearer).person
            meta = {}
        else:
            meta = ctx.meta.model_extra or {} if ctx.meta else {}
            integration = find_integration(ROOT)
            caller = (integration.mcp_subject(ctx.request.headers)
                      if integration is not None and ctx.request is not None else None)
        text = await anyio.to_thread.run_sync(partial(HANDLES.call, meta, caller, name, arguments or {},
                                                     bearer=bearer, invoke=lambda run, tool, args: run.call(tool, args)))
    except HandleRefused as exc:
        text = json.dumps({"error": str(exc)})
    return [types.TextContent(type="text", text=text)]


class McpApp:
    """The ASGI app at ``/mcp/``; ``run()`` belongs in the server's lifespan."""

    def __init__(self, *, local=lambda: False) -> None:
        self.local = local
        self.manager = StreamableHTTPSessionManager(server, stateless=True, json_response=True)

    def run(self):
        return self.manager.run()

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] == "http":
            auth = dict(scope.get("headers") or []).get(b"authorization", b"").decode("latin-1")
            if self.local():
                scheme, _, bearer = auth.partition(" ")
                try:
                    if scheme != "Bearer" or not bearer or not loopback_request(scope):
                        raise HandleRefused("this tool runs only inside a live local task")
                    if HANDLES.tools_for(bearer) is None:  # also rejects expired and detached bearers
                        raise HandleRefused("the local task has no named tool scope")
                except HandleRefused:
                    await JSONResponse({"error": "only a live local trial task may call Orrery's tools"},
                                       status_code=401)(scope, receive, send)
                    return
                scope = {**scope, _LOCAL_BEARER: bearer}
            elif not hmac.compare_digest(auth.encode("latin-1"), f"Bearer {mcp_token()}".encode()):
                integration = find_integration(ROOT)
                error = (integration.mcp_refusal() if integration is not None
                         else "only the connected platform may call Orrery's tools")
                await JSONResponse({"error": error}, status_code=401)(scope, receive, send)
                return
        await self.manager.handle_request(scope, receive, send)
