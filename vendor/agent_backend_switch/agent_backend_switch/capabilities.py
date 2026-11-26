"""A backend's declared task features and the checks made before a call."""
from __future__ import annotations

import asyncio
import copy
import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass
from urllib.parse import quote

import httpx
from a2a.client import A2ACardResolver, ClientConfig, ClientFactory
from a2a.types import AgentCard, GetExtendedAgentCardRequest
from google.protobuf.json_format import MessageToDict

from . import namespace as ns
from .outcomes import NotCompleted


@dataclass(frozen=True)
class CapabilityRecord:
    protocol: str
    protocol_version: str
    extensions: frozenset[str]
    optional_ports: frozenset[str]
    lacks: tuple[str, ...]
    streaming: bool
    subscribe: bool
    list_tasks: bool
    cancel: bool
    extended_card: bool
    tenant: bool
    bindings: tuple[str, ...]
    card_version: str
    note: str | None = None


def from_cards(card: AgentCard, extended: AgentCard | None = None, *, tenant: bool | None = None) -> CapabilityRecord:
    """Read declared extensions; standard operations remain subject to runtime refusals."""
    cards = (card, extended) if extended is not None else (card,)
    root = ns.choose_root(item.uri for item in card.capabilities.extensions)
    extensions = frozenset(name for value in cards for item in value.capabilities.extensions
                           if ns.root_of(item.uri) == root and (name := ns.name_of(item.uri)) is not None)
    interfaces = tuple(card.supported_interfaces)
    versions = [item.protocol_version for item in interfaces]
    streaming = card.capabilities.streaming
    return CapabilityRecord('a2a', max(versions, default='1.0'), extensions, frozenset(),
        tuple(sorted({'handling', 'pseudonymization', 'task-handle', 'readiness'} - extensions)),
        streaming, streaming, True, True, extended is not None,
        any(item.tenant for item in interfaces) if tenant is None else tenant,
        tuple(dict.fromkeys(item.protocol_binding for item in interfaces)), card.version)


def _read_a2a(base_url, token, agent=None):
    async def read():
        headers = {'Authorization': f'Bearer {token() if callable(token) else token}', 'A2A-Version': '1.0'}
        async with httpx.AsyncClient(headers=headers, timeout=30, trust_env=False) as http:
            resolver = A2ACardResolver(http, base_url.rstrip('/'))
            path = '/a2a/agents/' + quote(agent, safe='') + '/agent-card.json' if agent else '/.well-known/agent-card.json'
            card = await resolver.get_agent_card(path)
            tenant = any(item.tenant == agent for item in card.supported_interfaces) if agent else any(item.tenant for item in card.supported_interfaces)
            if agent is None:
                listing = await http.get(base_url.rstrip('/') + '/a2a/agents')
                if listing.status_code == 200:
                    agents = listing.json()
                    if isinstance(agents, list) and agents and isinstance(agents[0], dict) and agents[0].get('id'):
                        named = await resolver.get_agent_card('/a2a/agents/' + quote(agents[0]['id'], safe='') + '/agent-card.json')
                        tenant = any(item.tenant == agents[0]['id'] for item in named.supported_interfaces)
            extended = None
            if card.capabilities.extended_agent_card:
                root = ns.choose_root(item.uri for item in card.capabilities.extensions)
                extended_headers = dict(headers)
                if root is not None:
                    extended_headers["A2A-Extensions"] = ns.uri("readiness", root)
                sdk = ClientFactory(ClientConfig(httpx_client=http, supported_protocol_bindings=['HTTP+JSON', 'JSONRPC'])).create(card)
                from a2a.client import ClientCallContext
                from a2a.utils.errors import MethodNotFoundError, UnsupportedOperationError
                try:
                    extended = await sdk.get_extended_agent_card(GetExtendedAgentCardRequest(tenant=agent or ''),
                        context=ClientCallContext(service_parameters=extended_headers))
                except (MethodNotFoundError, UnsupportedOperationError, NotImplementedError):
                    pass
            readiness = {}
            if extended is not None:
                for extension in extended.capabilities.extensions:
                    if ns.name_of(extension.uri) == 'readiness':
                        readiness = MessageToDict(extension.params)
                        break
            readiness['tenant'] = agent if tenant else None
            readiness['required'] = [ns.name_of(item.uri) or item.uri for item in card.capabilities.extensions if item.required]
            return from_cards(card, extended, tenant=tenant), readiness
    return asyncio.run(read())


def read_a2a(base_url, token) -> CapabilityRecord:
    """Read the public and extended Cards over their SDK transport, with a fresh bearer."""
    return _read_a2a(base_url, token)[0]


def readiness_a2a(base_url, token, agent) -> dict:
    """Read one named agent's readiness, digest, required extensions and declared tenant."""
    return _read_a2a(base_url, token, agent)[1]


def refusal_for_call(record, *, handling, pseudonymization) -> NotCompleted | None:
    if (handling is not None and tuple(handling.allowed_model_routes) == ('in-environment',)
            and 'handling' not in record.extensions):
        return NotCompleted('handling_model_route', detail='the platform does not declare handling')
    if (pseudonymization is not None and pseudonymization.minimum != 'off'
            and 'pseudonymization' not in record.extensions):
        return NotCompleted('pseudonymization_layer_unavailable', detail='the platform does not declare pseudonymization')
    return None


def canonical_definition(obj: dict) -> dict:
    """Normalize optional fields and inherited limits exactly as an imported definition does."""
    result = copy.deepcopy(obj)
    result.setdefault('needs', {}).setdefault('task_handle', False)
    if isinstance(limits := result.get('limits'), dict):
        if 'temperature' in limits:
            limits['temperature'] = float(limits['temperature'])
        if isinstance(inside := limits.get('in_environment'), dict):
            limits['in_environment'] = {**{key: value for key, value in limits.items() if key != 'in_environment'}, **inside}
            if 'temperature' in limits['in_environment']:
                limits['in_environment']['temperature'] = float(limits['in_environment']['temperature'])
    return result


def digest(obj: dict) -> str:
    value = json.dumps(canonical_definition(obj), sort_keys=True, separators=(',', ':'), ensure_ascii=False)
    return 'sha256:' + hashlib.sha256(value.encode('utf-8')).hexdigest()


@dataclass(frozen=True)
class LocalDefinition:
    id: str
    definition: dict
    digest: str


@dataclass(frozen=True)
class Capability:
    agent: str
    on: bool
    reason: str | None


def check(agents: dict[str, LocalDefinition], record: CapabilityRecord, readiness_by_agent) -> list[Capability]:
    results = []
    for name, local in sorted(agents.items()):
        ready = readiness_by_agent.get(name)
        reason = None
        if not record.tenant or not isinstance(ready, Mapping) or ready.get('tenant', name) != name:
            reason = 'this platform does not have this agent'
        elif ready.get('ready') is not True:
            problem = ready.get('problem')
            reason = (problem if isinstance(problem, str) else
                      (problem.get('detail') or problem.get('message') or problem.get('code'))
                      if isinstance(problem, Mapping) else None) or 'this agent is not ready'
        else:
            unknown = next((ns.name_of(item) or item for item in ready.get('required', ())
                            if (ns.name_of(item) or item) not in ns.NAMES), None)
            if unknown:
                reason = f'this platform requires {unknown}, which this app does not send'
            elif not isinstance(ready.get('definition'), Mapping) or ready['definition'].get('digest') != local.digest:
                reason = "the platform has another version of this agent: import the app's agents again"
        results.append(Capability(name, reason is None, reason))
    return results


LACKS = {
    'pseudonymization': 'pseudonymization of model calls',
    'egress_control': 'egress control',
    'organization_policy': 'organization policy',
    'approval': 'platform approvals',
    'audit': 'audit records',
    'sign_in': 'sign-in',
}
OPTIONAL_PORTS = frozenset({'records', 'knowledge', 'disclosure', 'models'})
MOCK_RECORD = CapabilityRecord('mock', '1', frozenset({'handling', 'pseudonymization'}), OPTIONAL_PORTS,
    tuple(LACKS), False, False, False, False, False, False, (), '1')


def read_acp(initialize_result, profile) -> CapabilityRecord:
    if hasattr(initialize_result, 'model_dump'):
        initialize_result = initialize_result.model_dump(by_alias=True)
    if not isinstance(initialize_result, Mapping):
        raise ValueError('An ACP initialize result must be an object.')
    version = initialize_result.get('protocolVersion')
    if type(version) is not int or version < 1:
        raise ValueError('An ACP initialize result needs a positive protocolVersion.')
    capabilities = initialize_result.get('agentCapabilities', {})
    if not isinstance(capabilities, Mapping):
        raise ValueError('ACP agentCapabilities must be an object.')
    meta = capabilities.get('_meta') or {}
    if not isinstance(meta, Mapping):
        raise ValueError('ACP capability metadata must be an object.')
    extensions = frozenset(name for name in ns.NAMES - {'handling', 'pseudonymization'}
        if any(key in meta and meta[key] is not False and meta[key] is not None for key in ns.meta_keys(name)))
    info = initialize_result.get('agentInfo') or {}
    agent_version = info.get('version', '') if isinstance(info, Mapping) else ''
    agent_version = agent_version if isinstance(agent_version, str) else ''
    return CapabilityRecord('acp', str(version), extensions, frozenset({'models'}), tuple(LACKS),
        True, False, False, capabilities.get('cancel') is True, False, False, (), agent_version,
        note=None if profile.takes_limits else 'Temperature and output limit: set in '
            f"{profile.label}'s own settings, not by the agent's definition.")


def record_for_yours(port, module) -> CapabilityRecord:
    return CapabilityRecord('yours', '', frozenset(), frozenset(), tuple(LACKS),
        False, False, False, False, False, False, (), '',
        note=f'your {port} implementation ({module}) is not vouched for')
