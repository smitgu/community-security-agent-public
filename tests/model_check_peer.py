"""Serve two fixed model choices over the ACP stdio test peer."""
import asyncio
import json
from pathlib import Path
import sys

from acp import run_agent
from acp.schema import (SessionConfigOptionSelect, SessionConfigSelectOption,
                        SetSessionConfigOptionResponse)

from agent_backend_switch import namespace
from agent_backend_switch.mock_agent.__main__ import MockAgent, options


MODEL_OPTIONS = {"alpha": "Alpha", "beta:q4": "Beta Q4"}


class ModelCheckPeer(MockAgent):
    def __init__(self, scripts, observations):
        super().__init__(options(["--scripts", str(scripts)]))
        self.observations = observations
        self.agents = {}
        self.models = {}

    def model_option(self, session_id):
        return SessionConfigOptionSelect(id="model", name="Model", category="model",
            current_value=self.models[session_id], options=[
                SessionConfigSelectOption(value=value, name=label) for value, label in MODEL_OPTIONS.items()
            ])

    async def new_session(self, cwd, mcp_servers=None, **kwargs):
        session = await super().new_session(cwd, mcp_servers, **kwargs)
        self.agents[session.session_id] = kwargs[namespace.meta_key("named-agent")]
        self.models[session.session_id] = "alpha"
        session.config_options = [self.model_option(session.session_id)]
        return session

    async def set_config_option(self, config_id, session_id, value, **kwargs):
        assert config_id == "model" and value in MODEL_OPTIONS
        self.models[session_id] = value
        return SetSessionConfigOptionResponse(config_options=[self.model_option(session_id)])

    async def prompt(self, session_id, prompt, **kwargs):
        async with self._mcp(self.sessions[session_id]) as mcp:
            tools = await mcp.list_tools()
        with self.observations.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps({
                "agent": self.agents[session_id],
                "model": self.models[session_id],
                "tools": [tool.name for tool in tools.tools],
                "prompt": "\n".join(part.text for part in prompt if part.type == "text"),
            }) + "\n")
        return await super().prompt(session_id, prompt, **kwargs)


if __name__ == "__main__":
    asyncio.run(run_agent(ModelCheckPeer(Path(sys.argv[1]), Path(sys.argv[2]))))
