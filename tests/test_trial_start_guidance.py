"""Trial start guidance: missing Node.js, unsupported Node.js, missing npm, the Python hint and setup-only wording.

The CLI check runs with an empty PATH. The other cases supply launcher state without starting services.
"""
from __future__ import annotations

import importlib.util
import os
from pathlib import Path
import runpy
import shlex
import subprocess
import sys
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]

NODE_MISSING = ("Node.js was not found. Orrery's web app needs Node.js 22.12+ (22, 24, or 26 and later) with npm. "
                "Install Node.js 22 from https://nodejs.org/en/download (distribution packages are often older; "
                "nvm or NodeSource work), then start Orrery again.")


@pytest.fixture()
def start(monkeypatch):
    spec = importlib.util.spec_from_file_location("orrery_tw25_start", ROOT / "app/launcher/start.py")
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, "orrery_tw25_start", module)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "can_make_venv", lambda: True)
    return module


def _node_checks(start, **state):
    st = start.SetupState(data=ROOT, python_env=None, web_env=None, **state)
    return [c for c in start.run_checks(st, trial=True) if c.title.startswith(("Node.js", "npm"))]


def test_missing_node_shows_one_check_with_the_exact_words(start):
    checks = _node_checks(start)
    assert len(checks) == 1 and checks[0].status == "fail"
    assert checks[0].said == NODE_MISSING


def test_missing_node_prints_one_failure_on_the_command_line(tmp_path):
    path = tmp_path / "empty-path"
    path.mkdir()
    data = tmp_path / "data"
    env = {**os.environ, "PATH": str(path), "ORRERY_DATA_DIR": str(data)}
    env.pop("ORRERY_HOST", None)
    check = subprocess.run(
        [sys.executable, "-B", str(ROOT / "app/launcher/start.py"), "--backend", "none", "--check", "--setup-only"],
        cwd=ROOT, env=env, capture_output=True, encoding="utf-8", timeout=30,
    )
    assert check.returncode == 1 and check.stderr == ""
    assert NODE_MISSING in " ".join(check.stdout.split())
    assert "1 problem above" in check.stdout
    assert sum(line.lstrip().startswith("fail ") for line in check.stdout.splitlines()) == 1
    assert not data.exists()


def test_unsupported_node_keeps_its_own_guidance(start):
    (check,) = _node_checks(start, node=(18, 19, 0), npm="npm", npm_version="10.0.0")
    assert check.status == "fail" and check.said != NODE_MISSING
    assert "18.19.0" in check.said and "cannot be used" in check.fix


def test_missing_npm_keeps_its_own_guidance(start):
    (check,) = _node_checks(start, node=(22, 12, 0))
    assert check.status == "fail" and check.said != NODE_MISSING
    assert check.title == "npm not found" and check.said.startswith("npm was not found.")


def test_supported_node_and_npm_pass(start):
    (check,) = _node_checks(start, node=(24, 2, 0), npm="npm", npm_version="11.2.0")
    assert check.status == "ok" and check.title == "Node.js 24.2.0, npm 11.2.0"


def test_linux_python_hint_uses_uv_in_both_version_checks(start, monkeypatch, capsys):
    monkeypatch.setattr(start, "os_kind", lambda: "linux")
    guidance = ("Install Python 3.13, for example with uv (https://docs.astral.sh/uv/): "
                "uv python install 3.13, then run: uv run --python 3.13 start.py")
    assert guidance in start.python_hint((3, 12, 3))
    with monkeypatch.context() as old_python:
        old_python.setattr(sys, "version_info", (3, 12, 3))
        old_python.setattr(start.platform, "system", lambda: "Linux")
        with pytest.raises(SystemExit) as exit_status:
            runpy.run_path(str(ROOT / "start.py"), run_name="__main__")
    assert exit_status.value.code == 1
    assert capsys.readouterr().err.splitlines()[-1] == guidance


def test_setup_only_names_demo_start(start, monkeypatch):
    said: list[str] = []
    launcher = SimpleNamespace(console=SimpleNamespace(say=said.append), st=None, packages=lambda st: None)
    monkeypatch.setattr(start._trial, "save", lambda selection: None)
    selection = SimpleNamespace(data=ROOT / ".data")
    assert start._trial.launch(start, launcher, SimpleNamespace(setup_only=True), selection, browser=False) == 0
    assert said[-1].startswith("Setup done. Start Orrery with: ") and said[-1].endswith(" start.py")
    if sys.platform == "win32":
        assert said[-1] == "Setup done. Start Orrery with: python start.py"


@pytest.mark.skipif(sys.platform != "linux", reason="checks actual Linux PATH resolution")
@pytest.mark.parametrize("on_path", [True, False])
def test_linux_trial_hints_name_the_python_that_is_running(start, tmp_path, monkeypatch, capsys, on_path):
    executable = tmp_path / "selected environment" / "python3.13"
    executable.parent.mkdir()
    executable.touch(mode=0o755)
    other = tmp_path / "different environment" / executable.name
    other.parent.mkdir()
    other.symlink_to(executable)
    monkeypatch.setenv("PATH", str(executable.parent if on_path else other.parent))
    monkeypatch.delenv("ORRERY_HOST", raising=False)
    monkeypatch.setattr(sys, "executable", str(executable))
    expected = executable.name if on_path else shlex.quote(str(executable))

    said: list[str] = []
    launcher = SimpleNamespace(console=SimpleNamespace(say=said.append), st=None, packages=lambda st: None)
    monkeypatch.setattr(start._trial, "save", lambda selection: None)
    choice = SimpleNamespace(backend="none")
    selection = SimpleNamespace(data=tmp_path / "data", choice=choice, saved=choice)
    assert start._trial.launch(start, launcher, SimpleNamespace(setup_only=True), selection, browser=False) == 0
    assert said[-1] == f"Setup done. Start Orrery with: {expected} start.py"

    monkeypatch.setattr(start._trial, "_running_trial_link", lambda *_: "http://127.0.0.1/api/trial/open?fixture")
    assert start._trial.run(start, SimpleNamespace(check=False, setup_only=False), selection) == 0
    out = capsys.readouterr().out
    assert f"To stop Orrery, press Ctrl+C in its terminal or run {expected} start.py --stop." in out
    assert start.python_cmd() == "python3"
