"""One construction point for backend ports and the per-call protection rule."""
from collections.abc import Callable
from dataclasses import dataclass, field, replace
import importlib
from pathlib import Path

from . import API_VERSION, PORT_MAJORS
from .backend import BackendChoice, BackendNotChosen, _check_boundary, _reserve, read, validate
from .capabilities import MOCK_RECORD, OPTIONAL_PORTS, LocalDefinition, digest, read_a2a, read_acp, record_for_yours, refusal_for_call
from .components import component_dirs, load_components
from .outcomes import NotCompleted, Pseudonymization
from .ports import Principal, Unavailable

_SERVICE_MISSING = "this app gives no service supplier; pass the app's own, or one that raises NotAvailable when it acts only as people"


@dataclass
class App:
    name: str
    root: Path
    data_dir: Path
    mcp_url: str
    handles: object
    organizations: Callable[[], dict[str, str]]
    platform_token: Callable[[], str] | None = None
    oidc: object | None = None
    standing: Callable[[str, str], str | None] | None = None
    own_space: str | None = None
    service: Callable[[str], Principal] | None = None
    # Optional source folders, relative to `root` or absolute; unset, each is found below `root`
    # (agents/, skills/, agents/mock/). replies_dir applies only to the scripted `none` backend.
    definitions_dir: Path | None = None
    skills_dir: Path | None = None
    replies_dir: Path | None = None


class RuledAgent:
    def __init__(self, agent, record, implementation):
        self._agent, self.record, self.implementation = agent, record, implementation
        self._send = None
        if record.protocol == 'a2a':
            from .tasks import TaskClient
            if isinstance(agent, TaskClient):
                self._send = agent._run_with_record

    def _check(self, record, *, handling, pseudonymization):
        refusal = refusal_for_call(record, handling=handling, pseudonymization=pseudonymization)
        if refusal is not None:
            detail = refusal.detail.replace('the platform', f'the backend ({self.implementation})', 1)
            raise NotCompleted(refusal.code, detail=detail, outcome=refusal.outcome)

    def run(self, agent, *, text, data=None, context_id=None, handle=None, handling=None,
            pseudonymization=None, model=None, on_progress=None, on_task=None):
        arguments = dict(text=text, data=data, context_id=context_id, handle=handle, handling=handling,
                         pseudonymization=pseudonymization, model=model, on_progress=on_progress)
        if on_task is not None:
            arguments["on_task"] = on_task
        if self._send is not None:
            return self._send(agent, self._check, **arguments)
        self._check(getattr(self._agent, "record", None) or self.record,
                    handling=handling, pseudonymization=pseudonymization)
        return self._agent.run(agent, **arguments)

    def follow(self, task_id, *, on_progress=None):
        if on_progress is None:
            return self._agent.follow(task_id)
        return self._agent.follow(task_id, on_progress=on_progress)

    def cancel(self, task_id):
        return self._agent.cancel(task_id)

    def cancel_all(self):
        return self._agent.cancel_all()

    def reject(self, task_id, feedback=''):
        return self._agent.reject(task_id, feedback)


@dataclass
class Ports:
    choice: BackendChoice
    trial: bool
    platform_name: str | None
    agent: object
    identity: object
    records: object
    knowledge: object
    disclosure: object
    models: object
    records_by_port: dict
    _implementations: dict = field(default_factory=dict, repr=False)
    _health: Callable[[], dict] | None = field(default=None, repr=False)
    _profile: object | None = field(default=None, repr=False)
    _copy: object | None = field(default=None, repr=False)
    _closed: bool = field(default=False, repr=False)

    def status(self):
        self._verify_copy()
        actual = getattr(self.agent._agent, "record", None)
        if actual is not None and self.choice.backend == "acp":
            self.records_by_port["agent"] = actual
            if self._implementations["models"] == self._implementations["agent"]:
                self.records_by_port["models"] = actual
        from .status import status
        return status(self)

    def banner(self):
        from .status import banner
        if not self.trial:
            return None
        return banner(self.status())

    def _verify_copy(self):
        if self._copy is not None and not self._copy.matches:
            raise ValueError('The adapter copy no longer matches the verified platform attachment.')

    def health(self):
        self._verify_copy()
        return self._health() if self._health is not None else {'ok': True, 'trial': True}

    def pseudonymization_default(self, readiness):
        return None if self.trial else Pseudonymization.default_for(readiness)

    def rule_for(self, client):
        """Apply the platform's call rule to the task client the app built for one actor."""
        if self.trial:
            return self.agent
        return RuledAgent(client, self.records_by_port['agent'], self._implementations['agent'])

    def close(self):
        if self._closed:
            return
        self._closed = True
        try:
            self.agent.cancel_all()
        finally:
            close = getattr(self.agent._agent, 'close', None)
            if close is not None:
                close()


def _mocks(app):
    from .mock.identity import MockIdentity
    from .mock.records import MockRecords
    from .mock.knowledge import MockKnowledge
    from .mock.models import MockModels
    from .mock.disclosure import TrialDisclosure
    return {'identity': MockIdentity(app.name, app.organizations, own_space=app.own_space),
        'records': MockRecords(Path(app.data_dir) / 'trial/records', organizations=app.organizations, own_space=app.own_space),
        'knowledge': MockKnowledge(), 'disclosure': TrialDisclosure(), 'models': MockModels()}


def open_backend(app, *, handoff=None, choice=None) -> Ports:
    supplied = choice is not None
    identity_dir = Path(app.data_dir) / 'identity'
    saved = read(identity_dir)
    choice = choice if choice is not None else saved
    if choice is None:
        raise BackendNotChosen()
    if errors := validate(choice):
        raise ValueError(' '.join(errors))
    _check_boundary(saved, choice)
    if choice.backend == 'platform' and app.service is None:
        raise ValueError(_SERVICE_MISSING)
    if supplied:
        _reserve(identity_dir, choice)
    _manifest, definitions, _skills = load_components(app.root, **component_dirs(app))
    definitions = {name: LocalDefinition(name, definition, digest(definition)) for name, definition in definitions.items()}
    profile = copied = health = None
    platform_name = None
    implementations = {}
    if choice.backend == 'platform':
        from . import outcomes, ports as port_types
        from .identity import Oidc
        from .loader import AdapterApi, Handoff, attach
        from .tasks import TaskClient
        if app.platform_token is None:
            raise ValueError('The platform backend needs the app\'s platform token supplier.')
        handoff = Handoff.parse(handoff) if isinstance(handoff, dict) else handoff
        if not isinstance(handoff, Handoff):
            raise ValueError('The platform backend needs a versioned handoff.')
        api = AdapterApi(API_VERSION, PORT_MAJORS, TaskClient, Oidc, outcomes, port_types,
                         app.standing, app.service, app_name=app.name)
        attached, copied = attach(handoff, api, Path(app.data_dir) / 'adapter-cache')
        values = {name: getattr(attached, name) for name in PORT_MAJORS if name != 'agent'}
        record = read_a2a(handoff.gateway_url, app.platform_token)
        optional = frozenset(name for name in OPTIONAL_PORTS if values[name] is not None)
        record = replace(record, extensions=record.extensions | attached.extensions, optional_ports=optional)
        values['agent'] = TaskClient(handoff.gateway_url, app.platform_token, agents=definitions)
        platform_name = handoff.platform['name']
        implementation = f'platform:{platform_name}'
        health = attached.health
    else:
        values = _mocks(app)
        if choice.backend == 'none':
            from .mock.agent import ScriptedAgent
            replies_dir = getattr(app, 'replies_dir', None)
            replies = {} if replies_dir is None else {'replies_dir': replies_dir}
            values['agent'] = ScriptedAgent(app.root, app.handles, app.mcp_url, definitions, **replies)
            record, implementation = MOCK_RECORD, 'mock'
        else:
            from .adapters.acp import open_ports
            from .adapters.acp.profiles import load
            profile = load(choice.harness, builtin_dir=Path(__file__).parent / 'profiles')
            values['agent'], values['models'] = open_ports(app, profile, definitions)
            record = read_acp({'protocolVersion': 1, 'agentCapabilities': {}}, profile)
            implementation = f'acp:{profile.name}'
    records = {name: record for name in PORT_MAJORS}
    for name in PORT_MAJORS:
        implementations[name] = implementation if choice.backend == 'platform' or name == 'agent' or choice.backend == 'acp' and name == 'models' else 'mock'
        if choice.backend == 'acp' and name not in ('agent', 'models'):
            records[name] = MOCK_RECORD
    for name, entry in choice.ports.items():
        module, function = entry.split(':')
        values[name] = getattr(importlib.import_module(module), function)(app)
        records[name] = record_for_yours(name, module)
        implementations[name] = f'yours:{module}'
    for name, value in values.items():
        if value is None:
            values[name] = Unavailable(name, f'{name.capitalize()}: not available on this backend.')
    values['agent'] = RuledAgent(values['agent'], records['agent'], implementations['agent'])
    return Ports(choice, choice.backend != 'platform' or bool(choice.ports), platform_name, **values,
        records_by_port=records, _implementations=implementations, _health=health, _profile=profile, _copy=copied)
