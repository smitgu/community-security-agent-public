"""Construct the ACP transport only when an ACP operation is actually requested."""
from ...outcomes import NotCompleted
from ...ports import NotAvailable
from threading import RLock

_OPTIONAL_MODELS_UNAVAILABLE = "Optional models: not available in the local trial."


def _failure(profile, code, notice, *, detail=None, action=None):
    """Keep the harness's diagnostic separate from the text an app can display."""
    shown = {"label": profile.label, "notice": notice}
    if action is not None:
        shown["action"] = action
    if action == "install":
        shown["version_range"] = profile.version["range"]
    return NotCompleted(code, detail=notice if detail is None else detail, outcome={"local_harness": shown})


class _Transport:
    def __init__(self, app, profile, definitions):
        self.app, self.profile, self.definitions = app, profile, definitions
        self.agent = self.models = self.processes = None
        self._lock = RLock()

    def open(self):
        with self._lock:
            return self._open()

    def _open(self):
        if self.agent is None:
            try:
                from .adapter import AcpAgent, AcpModels
                from .process import HarnessProcesses
            except ModuleNotFoundError as exc:
                if exc.name not in {__name__ + '.adapter', __name__ + '.process'}:
                    raise
                raise _failure(self.profile, 'harness_unavailable', 'The ACP transport is not available in this bundle.',
                               action='repair_transport') from exc
            self.processes = HarnessProcesses(self.profile, self.app.data_dir)
            self.agent = AcpAgent(self.profile, self.processes, self.app.handles, self.app, self.definitions)
            self.models = self.agent.models
        return self.agent, self.models


class _Agent:
    def __init__(self, transport):
        self.transport = transport

    @property
    def record(self):
        return self.transport.agent.record if self.transport.agent is not None else None

    def run(self, agent, *, text, data=None, context_id=None, handle=None, handling=None,
            pseudonymization=None, model=None, on_progress=None, on_task=None):
        return self.transport.open()[0].run(agent, text=text, data=data, context_id=context_id, handle=handle,
            handling=handling, pseudonymization=pseudonymization, model=model, on_progress=on_progress, on_task=on_task)

    def follow(self, task_id):
        return self.transport.open()[0].follow(task_id)

    def cancel(self, task_id):
        return self.transport.open()[0].cancel(task_id)

    def cancel_all(self):
        return self.transport.agent.cancel_all() if self.transport.agent is not None else []

    def reject(self, task_id, feedback=''):
        if self.transport.agent is not None:
            self.transport.agent.reject(task_id, feedback)

    def close(self):
        if self.transport.processes is not None:
            self.transport.processes.close()


class _Models:
    def __init__(self, transport):
        self.transport = transport

    @property
    def status_label(self):
        return self.transport.models.status_label if self.transport.models is not None else None

    def _call(self, name, *args):
        try:
            return getattr(self.transport.open()[1], name)(*args)
        except NotCompleted as exc:
            raise NotAvailable('models', exc.detail) from exc

    def readiness(self, who, model=None):
        return self._call('readiness', who, model)

    def models(self, who):
        return self._call('models', who)

    def choose_model(self, who, model):
        return self._call('choose_model', who, model)

    def optional_model(self, who, name):
        raise NotAvailable("models", _OPTIONAL_MODELS_UNAVAILABLE)

    def add_optional_model(self, who, name):
        raise NotAvailable("models", _OPTIONAL_MODELS_UNAVAILABLE)


def open_ports(app, profile, definitions):
    transport = _Transport(app, profile, definitions)
    return _Agent(transport), _Models(transport)
