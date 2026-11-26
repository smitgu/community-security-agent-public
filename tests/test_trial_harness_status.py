from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace
import json
import sys

import pytest

from test_start_trial import trial  # noqa: F401 - the isolated launcher's fixture


@pytest.mark.parametrize("version, expected", [("1.19.6", "1.19.6"), ("2.0.0", None), (None, None)])
def test_harness_preflight_checks_the_profile_without_starting_a_session(tmp_path, version, expected):
    from risk_triage.trial_harness import version as check_version

    root = Path(__file__).resolve().parents[1]
    profile = json.loads((root / "vendor/agent_backend_switch/agent_backend_switch/profiles/opencode.json").read_bytes())
    command = [sys.executable, "-c", f"print({version!r})"] if version else [str(tmp_path / "absent-program.exe")]
    profile["version"]["command"] = command
    path = tmp_path / "harness.json"
    path.write_text(json.dumps(profile), encoding="utf-8")

    assert check_version(str(path), tmp_path) == expected
    assert not (tmp_path / "trial").exists()


@pytest.mark.parametrize("probe, prepare", [("1.19.6", False), ("", True)])
def test_a_trial_start_checks_its_harness_once_and_tells_the_server(trial, monkeypatch, capsys, probe, prepare):
    start, data = trial
    checks = []
    environments = []

    def check(_start, python, selection):
        assert selection.data == data
        checks.append(python)
        return probe

    monkeypatch.setattr(start, "python_env_reason", lambda: "packages need preparation" if prepare else None)
    monkeypatch.setattr(start._trial, "_harness_version", check)
    monkeypatch.setattr(start.Launcher, "packages", lambda *_: None)
    monkeypatch.setattr(start.Launcher, "start", lambda _self, name, _command, **options:
                        environments.append((name, options["env"])))
    monkeypatch.setattr(start.Launcher, "wait_ready", lambda *_: None)
    monkeypatch.setattr(start.Launcher, "wait_for_stop", lambda *_: 0)
    monkeypatch.setattr(start._trial, "_browser_link", lambda *_: "http://localhost:5173/api/trial/open?key=fixture")
    monkeypatch.setattr(start, "run_managed", lambda _launcher, work: work())

    assert start.main(["--backend", "acp", "--harness", "opencode", "--no-browser"]) == 0
    assert len(checks) == 1
    assert environments[0][0] == "orrery"
    assert environments[0][1]["ORRERY_TRIAL_HARNESS_VERSION"] == probe
    lines = capsys.readouterr().out.splitlines()
    if probe:
        assert lines[0] == "Orrery: local trial, no platform, OpenCode 1.19.6"
    else:
        assert lines.count("OpenCode was not found: agent features say so until it is installed. "
                           "Everything else works. See docs/LOCAL_TRIAL.md.") == 1
    assert any(line == "Press Ctrl+C to stop Orrery." for line in lines)


@dataclass
class StatusRow:
    port: str = "agent"
    description: str = "Agent: OpenCode on this computer.\nMasking: not available in the local trial."


@pytest.mark.parametrize("version, tag", [("1.19.6", "1.19.6"), ("", "not found")])
def test_the_installation_shows_the_harness_preflight_result(monkeypatch, version, tag):
    from orrery.backend import Backend, installation_status

    monkeypatch.setenv("ORRERY_TRIAL_HARNESS_VERSION", version)
    ports = SimpleNamespace(choice=SimpleNamespace(backend="acp"), status=lambda: [StatusRow()],
                            banner=lambda: "Local trial", _profile=SimpleNamespace(label="OpenCode"),
                            records_by_port={"agent": SimpleNamespace(card_version=None)})
    row, = installation_status(Backend(ports))["trial"]["status"]

    assert row["tag"] == tag
    if not version:
        assert row["description"] == ("Agent: OpenCode was not found. See docs/LOCAL_TRIAL.md.\n"
                                      "Masking: not available in the local trial.")
