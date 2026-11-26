"""The trial reports a fixed mock and checks a changeable model before saving it."""
import json
from contextlib import nullcontext
from types import SimpleNamespace

import pytest

from conftest import WAIT, make_org
from test_backend_start import _serve_trial, trial_browser


def test_trial_models_reports_the_bundled_mock_as_pinned(A, tmp_path, monkeypatch):
    from agent_backend_switch.mock.models import MockModels
    from orrery.mcp_tools import McpApp
    from orrery.store import CommunityStore
    from orrery.task_lifecycle import TaskLifecycle

    state = A.S
    identity = tmp_path / "identity"
    identity.mkdir()
    (identity / "backend.json").write_text(json.dumps({"backend": "none"}), encoding="utf-8")
    monkeypatch.setenv("ORRERY_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(A, "STATE_DIR", tmp_path)
    # Run the real lifespan without consuming the shared fixture's MCP manager or task lifecycle.
    monkeypatch.setattr(A.MCP, "manager", McpApp().manager)
    monkeypatch.setattr(state, "task_lifecycle", TaskLifecycle())
    orgs = tmp_path / "orgs"
    orgs.mkdir()
    monkeypatch.setattr(state.orgs, "root", orgs)
    monkeypatch.setattr(state, "community", CommunityStore(tmp_path, {}))
    oid = make_org(A, "TW11 local models")

    with _serve_trial(A, monkeypatch) as base_url, trial_browser(A, base_url, oid, monkeypatch) as browser:
        models_port = state.sys.ports.models
        assert isinstance(models_port, MockModels)
        installed = models_port.models(state.sys.person({"sub": "local-trial-user", "org": oid}).principal)

        response = browser.get("/api/models")
        assert response.status_code == 200, response.text
        catalog = response.json()
        current = catalog["current"]
        assert current["model"] == installed.chosen == "mock"
        labels = {choice.id: choice.label for choice in installed.choices}
        assert current["name"] == labels[installed.chosen] == "Mock"
        assert current["pinned"] is True

        provider = current["provider"]
        assert isinstance(provider, str) and provider
        assert catalog["providers"] == {provider: {"models": [choice.id for choice in installed.choices]}}
        assert catalog["models"]["names"] == {f"{provider}:{model}": label for model, label in labels.items()}

        refused = browser.put("/api/models", json={"provider": provider, "model": installed.chosen})
        assert refused.status_code == 409 and "fixed" in refused.json()["detail"], refused.text


class _Models:
    """A stand-in models port with two choices; it records what is saved."""

    def __init__(self):
        from agent_backend_switch.ports.models import ModelChoice

        self.choices = (ModelChoice("alpha", "Alpha", True, None, True), ModelChoice("beta", "Beta", True, None, True))
        self.chosen, self.saved = "alpha", []

    def models(self, who):
        from agent_backend_switch.ports.models import ModelList

        return ModelList(chosen=self.chosen, choices=self.choices)

    def choose_model(self, who, model):
        self.saved.append(model)
        self.chosen = model


class _Agent:
    """A stand-in agent port: records each run and answers with what it was given, or raises it."""

    def __init__(self, answer):
        self.answer, self.calls = answer, []

    def run(self, tenant, text=None, model=None, handle=None):
        self.calls.append((tenant, text, model))
        if isinstance(self.answer, Exception):
            raise self.answer
        return SimpleNamespace(answer_json=self.answer)


@pytest.fixture
def trial(A):
    from agent_backend_switch.ports import Principal
    from orrery import identity
    from orrery.backend import TrialActor

    def make(answer):
        models, agent = _Models(), _Agent(answer)
        backend = SimpleNamespace(ports=SimpleNamespace(models=models, agent=agent), running=nullcontext)
        return backend, models, agent

    token = identity.CURRENT.set(TrialActor(Principal("person", "local-trial-user", "org", "Local trial user")))
    try:
        yield make
    finally:
        identity.CURRENT.reset(token)


def test_a_chosen_trial_model_is_checked_once_and_saved_only_for_a_json_object(trial):
    from orrery.routes import models as M

    backend, models, agent = trial({"ok": True})
    result = M._choose_trial_model(backend, {"provider": "trial", "model": "beta"})

    assert agent.calls == [("orrery.model-check", M.TRY_ASK, "beta")]
    assert models.saved == ["beta"]
    assert result["check"]["ok"] is True and result["check"]["error"] is None
    assert result["current"]["model"] == "beta" and result["current"]["name"] == "Beta"


def test_a_trial_model_whose_check_is_not_a_json_object_is_rejected_and_not_saved(trial):
    from agent_backend_switch.outcomes import NotCompleted
    from fastapi import HTTPException
    from orrery.routes import models as M

    for answer in (["ok"], "ok", None, NotCompleted("output_invalid"), NotCompleted("executor_unavailable")):
        backend, models, agent = trial(answer)
        with pytest.raises(HTTPException) as refused:
            M._choose_trial_model(backend, {"provider": "trial", "model": "beta"})
        assert refused.value.status_code == 400, answer
        assert agent.calls == [("orrery.model-check", M.TRY_ASK, "beta")], answer
        assert models.saved == [] and models.chosen == "alpha", answer


def test_a_model_outside_the_trial_choices_is_rejected_without_a_check(trial):
    from fastapi import HTTPException
    from orrery.routes import models as M

    backend, models, agent = trial({"ok": True})
    for payload in ({"provider": "trial", "model": "gamma"}, {"provider": "other", "model": "beta"},
                    {"provider": "trial", "model": ["beta"]}):
        with pytest.raises(HTTPException) as refused:
            M._choose_trial_model(backend, payload)
        assert refused.value.status_code == 400, payload
    assert agent.calls == [] and models.saved == []


def test_trying_a_model_runs_the_model_check_agent_in_both_modes(A, tmp_path, monkeypatch):
    """Trial selection reaches the ACP peer with the requested model and no app tools."""
    import sys
    from pathlib import Path
    from uuid import uuid4

    pytest.importorskip("acp", reason="the ACP trial uses the optional ACP SDK")
    from agent_backend_switch.backend import BackendChoice, write
    from orrery.mcp_tools import McpApp
    from orrery.routes.models import TRY_ASK
    from orrery.task_lifecycle import TaskLifecycle
    from risk_triage.agent import Run
    from risk_triage.task_handles import HANDLES

    tests = Path(__file__).resolve().parent
    trace = tmp_path / "model-prompts.jsonl"
    profile = tmp_path / "model-peer.json"
    profile.write_text(json.dumps({
        "profile": 1, "name": "model-peer", "label": "Model peer", "command": sys.executable,
        "args": ["-P", str(tests / "model_check_peer.py"), str(tests.parent / "app" / "agent" / "mock"), str(trace)],
        "version": {"command": [sys.executable, "-P", "-c", "print('1.0.0')"], "range": ">=1,<2"},
        "env": {}, "launch_config": {"kind": "env-json", "variable": "ORRERY_TEST_HARNESS", "template": {}},
        "tools": {}, "mcp_prefix": "{app}_", "takes_limits": [], "sign_in_help": "Local test agent.",
        "removes": [], "tested_at_releases": False,
    }), encoding="utf-8")
    write(tmp_path / "identity", BackendChoice("acp", str(profile)))
    monkeypatch.setenv("ORRERY_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(A, "STATE_DIR", tmp_path)
    monkeypatch.setattr(A.MCP, "manager", McpApp().manager)
    monkeypatch.setattr(A.S, "task_lifecycle", TaskLifecycle())
    orgs = tmp_path / "orgs"
    orgs.mkdir()
    monkeypatch.setattr(A.S.orgs, "root", orgs)
    oid = make_org(A, "Model check trial")

    with _serve_trial(A, monkeypatch) as url, trial_browser(A, url, oid, monkeypatch) as browser:
        state = A.S
        assert state.sys.ports.choice.backend == "acp"
        # ACP supplies the model choices after the first session for the local member.
        actor = state.sys.person({"sub": "local-trial-user", "org": oid})
        principal = actor.principal
        handle = uuid4().hex
        with HANDLES.open(handle, Run([], None, lambda *_: None), person=principal.subject, organization=oid):
            state.sys.ports.agent.run("orrery.model-check", text="Discover the available models.", handle=handle)

        initial = browser.get("/api/models")
        assert initial.status_code == 200, initial.text
        assert initial.json()["current"]["model"] == "alpha"
        chosen = "beta:q4"
        assert initial.json()["providers"] == {"trial": {"models": ["alpha", chosen]}}
        invalid = browser.put("/api/models", json={"provider": "trial", "model": "missing"})
        assert invalid.status_code == 400, invalid.text
        assert len(trace.read_text(encoding="utf-8").splitlines()) == 1

        changed = browser.put("/api/models", json={"provider": "trial", "model": chosen}, timeout=WAIT)
        assert changed.status_code == 200, changed.text
        assert changed.json()["check"]["ok"] is True
        assert changed.json()["current"]["model"] == chosen
        saved = browser.get("/api/models")
        assert saved.status_code == 200, saved.text
        assert saved.json()["current"]["model"] == chosen
        assert state.sys.model_of(actor) == (None, chosen)
        assert state.sys.agent_readiness(actor, route=("trial", chosen))["model"] == chosen

    _, check = map(json.loads, trace.read_text(encoding="utf-8").splitlines())
    assert check["agent"] == "orrery.model-check" and check["model"] == chosen
    assert TRY_ASK in check["prompt"]
    assert check["tools"] == []


@pytest.mark.parametrize("trial, provider, raw, exposed, recorded", [
    (True, None, "qwen:review:q8", "qwen:review:q8", "default:qwen:review:q8"),
    (False, None, "qwen:review:q8", "qwen:review:q8", "default:qwen:review:q8"),
    (False, "ollama", "ollama:qwen:review:q8", "qwen:review:q8", "ollama:qwen:review:q8"),
    (False, "ollama", "qwen:review:q8", "qwen:review:q8", "ollama:qwen:review:q8"),
    (False, "ollama", "ollama:ollama:tag", "ollama:tag", "ollama:ollama:tag"),
    (False, "vertex", "vertex:gemini::region", "gemini::region", "vertex:gemini::region"),
    (True, None, None, None, "default:default"),
])
def test_model_keys_keep_the_id_and_require_a_declared_provider(trial, provider, raw, exposed, recorded):
    from orrery.backend_models import BackendModels

    class Backend(BackendModels):
        pin = None
        last_readiness = {}

        def actor(self, person):
            return person

        def port_call(self, *args):
            return {"ready": True, "provider": provider, "model": raw}

    backend = Backend()
    backend.trial = trial
    who = object()
    assert backend.model_of(who) == (provider, exposed)
    assert backend.model_name(who) == recorded
    assert backend.model_name(who, ("ollama", "pinned:tag")) == "ollama:pinned:tag"
