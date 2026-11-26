"""The one-command launcher (``start.py`` -> ``app/launcher/start.py``), the parts that do not depend on the operating system:
what it finds already done (stamps with the inputs' hashes) and how it reads the virtual environment's Python version."""
from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("orrery_start_common", ROOT / "app" / "launcher" / "start.py")
start = importlib.util.module_from_spec(_spec)
sys.modules["orrery_start_common"] = start  # dataclasses look their module up
_spec.loader.exec_module(start)


def _venv(repo: Path) -> None:
    py = start.venv_python(repo)
    py.parent.mkdir(parents=True, exist_ok=True)
    py.write_text("", encoding="utf-8")


def test_python_packages_are_installed_again_only_when_pyproject_changes(tmp_path):
    repo, stamps = tmp_path / "repo", tmp_path / "stamps"
    repo.mkdir()
    (repo / "pyproject.toml").write_text("[project]\nname='x'\n", encoding="utf-8")
    assert start.python_env_reason(repo, stamps) == "there is no .venv yet"
    _venv(repo)
    assert "has not installed" in start.python_env_reason(repo, stamps)  # a .venv made by hand: installed once
    start.write_stamp("python-env", {"pyproject_sha256": start.sha256_file(repo / "pyproject.toml")}, stamps)
    assert start.python_env_reason(repo, stamps) is None
    (repo / "pyproject.toml").write_text("[project]\nname='x'\ndependencies=['y']\n", encoding="utf-8")
    assert start.python_env_reason(repo, stamps) == "pyproject.toml changed since the last install"


def test_web_packages_are_installed_again_only_when_the_lockfile_changes(tmp_path):
    web, stamps = tmp_path / "web", tmp_path / "stamps"
    web.mkdir()
    (web / "package-lock.json").write_text('{"lockfileVersion": 3}', encoding="utf-8")
    assert "node_modules does not exist" in start.web_env_reason(web, stamps)
    (web / "node_modules").mkdir()
    assert "has not installed" in start.web_env_reason(web, stamps)
    start.write_stamp("web-env", {"package_lock_sha256": start.sha256_file(web / "package-lock.json")}, stamps)
    assert start.web_env_reason(web, stamps) is None
    (web / "package-lock.json").write_text('{"lockfileVersion": 3, "packages": {}}', encoding="utf-8")
    assert "package-lock.json changed" in start.web_env_reason(web, stamps)
    (web / "node_modules").rmdir()
    assert "node_modules does not exist" in start.web_env_reason(web, stamps)


def test_a_stamp_holds_no_more_than_it_is_given_and_a_broken_one_counts_as_none(tmp_path):
    start.write_stamp("x", {"h": "1"}, tmp_path)
    assert set(json.loads((tmp_path / "x.json").read_text(encoding="utf-8"))) == {"h", "at"}
    (tmp_path / "y.json").write_text("{not json", encoding="utf-8")
    assert start.read_stamp("y", tmp_path) == {}


def test_the_venv_python_version_is_read_from_pyvenv_cfg(tmp_path):
    assert start.venv_version(tmp_path) is None
    (tmp_path / ".venv").mkdir()
    (tmp_path / ".venv" / "pyvenv.cfg").write_text("home = C:\\Python310\nversion = 3.10.11\n", encoding="utf-8")
    assert start.venv_version(tmp_path) == (3, 10)
    (tmp_path / ".venv" / "pyvenv.cfg").write_text("home = /usr/bin\nversion_info = 3.12.4.final.0\n", encoding="utf-8")
    assert start.venv_version(tmp_path) == (3, 12)
