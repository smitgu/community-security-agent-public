"""Run fixed example scripts as an ACP v1 agent over stdio."""
from __future__ import annotations

import argparse
import asyncio
from contextlib import AsyncExitStack
from dataclasses import dataclass
import json
import os
from pathlib import Path
from uuid import uuid4

from acp import RequestError, run_agent
from acp.schema import (AgentCapabilities, AgentMessageChunk, AuthMethodAgent, ElicitationFormSessionMode,
                        ElicitationSchema, Implementation, InitializeResponse, McpCapabilities, NewSessionResponse,
                        PermissionOption, PromptResponse, TextContentBlock, ToolCallProgress, ToolCallStart,
                        ToolCallUpdate)

from .. import namespace as ns
from ..mock.agent import arguments, load_script, mcp_session, tool_output


@dataclass
class Session:
    script: dict
    server: object | None
    listed: bool = False
    turns: int = 0
    cancelled: bool = False


class MockAgent:
    def __init__(self, options):
        self.options = options
        self.sessions = {}
        self.connection = None
        self.calls = 0

    def on_connect(self, connection):
        self.connection = connection

    async def initialize(self, protocol_version, **kwargs):
        return InitializeResponse(
            protocol_version=1,
            agent_info=Implementation(name="mock-agent", version=self.options.version),
            agent_capabilities=AgentCapabilities(mcp_capabilities=McpCapabilities(http=True)),
            auth_methods=[AuthMethodAgent(id="mock", name="Mock authentication")] if self.options.needs_auth else [])

    async def new_session(self, cwd, mcp_servers=None, **kwargs):
        if self.options.needs_auth:
            raise RequestError.auth_required()
        agent = kwargs.get(ns.meta_key("named-agent"))
        try:
            script = load_script(self.options.scripts, agent)
        except Exception as exc:
            raise RequestError.invalid_params({"reason": str(exc)}) from exc
        servers = mcp_servers or []
        if any(server.type != "http" for server in servers):
            raise RequestError.invalid_params({"reason": "the mock agent needs HTTP MCP"})
        session = Session(script, servers[0] if servers else None)
        session_id = str(uuid4())
        if session.server and not self.options.lazy_tools and not self.options.no_tools_list:
            async with self._mcp(session) as tools:
                await tools.list_tools()
                session.listed = True
        self.sessions[session_id] = session
        return NewSessionResponse(session_id=session_id)

    def _mcp(self, session):
        server = session.server
        return mcp_session(server.url, {header.name: header.value for header in server.headers})

    async def prompt(self, session_id, prompt, **kwargs):
        session = self.sessions[session_id]
        session.cancelled = False
        if self.options.crash_after == 0:
            os._exit(70)
        if self.options.ask_permission:
            kind, tool = self.options.ask_permission.split(":", 1)
            response = await self.connection.request_permission(
                session_id,
                ToolCallUpdate(tool_call_id="permission", title=tool, name=tool, kind=kind, status="pending"),
                [PermissionOption(option_id="allow", name="Allow once", kind="allow_once"),
                 PermissionOption(option_id="deny", name="Reject once", kind="reject_once")])
            if getattr(response.outcome, "option_id", None) != "allow":
                return PromptResponse(stop_reason="cancelled")
        if self.options.elicit:
            await self.connection.create_elicitation(
                "Mock input request",
                ElicitationFormSessionMode(session_id=session_id, requested_schema=ElicitationSchema()))
        calls = list(session.script.get("calls", []))
        if self.options.tool_calls is not None:
            template = calls[0] if calls else {"tool": "read", "args": {"value": "mock"}}
            calls = [template] * self.options.tool_calls
        text = "\n".join(block.text for block in prompt if block.type == "text")
        data = kwargs.get("data", {})
        needs_mcp = calls or (session.server and not session.listed and not self.options.no_tools_list)
        async with AsyncExitStack() as stack:
            tools = None
            if needs_mcp:
                if session.server is None:
                    raise RequestError.invalid_params({"reason": "the script needs the app's MCP endpoint"})
                tools = await stack.enter_async_context(self._mcp(session))
                if not session.listed and not self.options.no_tools_list:
                    await tools.list_tools()
                    session.listed = True
            for index, call in enumerate(calls, 1):
                if session.cancelled:
                    return PromptResponse(stop_reason="cancelled")
                name, args = call["tool"], arguments(call.get("args", {}), text, data)
                call_id = str(index)
                await self.connection.session_update(session_id, ToolCallStart(
                    tool_call_id=call_id, title=name, name=name, kind="other", status="in_progress", raw_input=args))
                try:
                    # The convenience call fetches tools/list to validate uncached output schemas.
                    if self.options.no_tools_list:
                        from mcp import types
                        result = await tools.send_request(
                            types.ClientRequest(types.CallToolRequest(
                                params=types.CallToolRequestParams(name=name, arguments=args))),
                            types.CallToolResult)
                    else:
                        result = await tools.call_tool(name, args)
                    output, ok = tool_output(result), not result.isError
                except Exception as exc:
                    output, ok = str(exc), False
                await self.connection.session_update(session_id, ToolCallProgress(
                    tool_call_id=call_id, status="completed" if ok else "failed", raw_output=output))
                self.calls += 1
                if self.options.crash_after is not None and self.calls >= self.options.crash_after:
                    os._exit(70)
        if session.cancelled:
            return PromptResponse(stop_reason="cancelled")
        session.turns += 1
        answer = session.script.get("answer")
        bad = self.options.bad_json_always or (self.options.bad_json_once and session.turns == 1)
        text = "not JSON" if bad else (answer if isinstance(answer, str) else json.dumps(answer))
        await self.connection.session_update(
            session_id, AgentMessageChunk(content=TextContentBlock(type="text", text=text)))
        reason = self.options.stop_reason_once if session.turns == 1 and self.options.stop_reason_once else self.options.stop_reason
        return PromptResponse(stop_reason=reason)

    async def cancel(self, session_id, **kwargs):
        self.sessions[session_id].cancelled = True


def options(argv=None):
    parser = argparse.ArgumentParser(description="Fixed example ACP agent; no model is called.")
    parser.add_argument("--scripts", type=Path, required=True)
    parser.add_argument("--version", default="1.0.0")
    parser.add_argument("--needs-auth", action="store_true")
    parser.add_argument("--ask-permission")
    parser.add_argument("--elicit", action="store_true")
    parser.add_argument("--crash-after", type=int)
    parser.add_argument("--no-tools-list", action="store_true")
    parser.add_argument("--lazy-tools", action="store_true")
    parser.add_argument("--bad-json-once", action="store_true")
    parser.add_argument("--bad-json-always", action="store_true")
    parser.add_argument("--tool-calls", type=int)
    parser.add_argument("--stop-reason", choices=["end_turn", "max_tokens", "max_turn_requests", "refusal", "cancelled"],
                        default="end_turn")
    parser.add_argument("--stop-reason-once", choices=["end_turn", "max_tokens", "max_turn_requests", "refusal", "cancelled"],
                        help="Return this reason on the first prompt of each actual session.")
    result = parser.parse_args(argv)
    for value in (result.crash_after, result.tool_calls):
        if value is not None and value < 0:
            parser.error("counts must be nonnegative")
    if result.ask_permission:
        kind, separator, tool = result.ask_permission.partition(":")
        if kind not in {"read", "edit", "delete", "move", "search", "execute", "think", "fetch", "switch_mode", "other"} or not separator or not tool:
            parser.error("--ask-permission needs <kind>:<tool>")
    return result


if __name__ == "__main__":
    selected = options()
    asyncio.run(run_agent(MockAgent(selected), use_unstable_protocol=selected.elicit))
