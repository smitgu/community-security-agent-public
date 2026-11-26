"""Updating keeps Orrery's data: the server brings what an earlier release stored up to date by its steps
(app/server/orrery/steps) before it reads it, and does not start on data a newer Orrery wrote, which it leaves as it
is. Each start runs in a process of its own (the server's state is made when ``orrery.state`` is imported)."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from runpy import run_path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "app" / "core"), str(ROOT / "vendor" / "agent_backend_switch"), str(ROOT / "app" / "server")]
from agent_backend_switch.backend import BackendChoice, write as write_backend  # noqa: E402
from orrery import data_steps, steps  # noqa: E402

START = "import logging; logging.basicConfig(level=logging.INFO); import orrery.state"  # as run.py logs


def start(data: Path) -> subprocess.CompletedProcess:
    # Use the same import paths as this test run so the subprocess starts with the same installation.
    path = os.pathsep.join(p for p in [str(ROOT / "app" / "server"), str(ROOT / "app" / "core"),
                                       str(ROOT / "vendor" / "agent_backend_switch"),
                                       os.environ.get("PYTHONPATH", "")] if p)
    return subprocess.run([sys.executable, "-c", START], env={**os.environ, "ORRERY_DATA_DIR": str(data),
                                                              "PYTHONPATH": path},
                          cwd=ROOT, capture_output=True, text=True, timeout=300)


def earlier(tmp_path: Path) -> Path:
    """A data directory an earlier release wrote: a community and Orrery's sign-in, with no record of steps."""
    data = tmp_path / "data"
    (data / "identity").mkdir(parents=True)
    (data / "identity" / "config.json").write_text(json.dumps(
        {"issuer": "http://idp.test/realms/r", "client_id": "orrery", "client_secret": "x", "services": {}}),
        encoding="utf-8")
    (data / "community.json").write_text(json.dumps({"members": [], "needs": []}), encoding="utf-8")
    return data


@pytest.fixture
def earlier_installation(tmp_path):
    data = earlier(tmp_path)
    write_backend(data / "identity", BackendChoice("none"))
    return data


def record(data: Path, store: str) -> list[tuple[str, str]]:
    raw = json.loads((data / data_steps.FOLDER / f"{store}.json").read_text(encoding="utf-8"))
    return [(f"{s['version']:04d}_{s['name']}", s["method"]) for s in raw["steps"]]


def each_step(store: str, method: str) -> list[tuple[str, str]]:
    """Every step of this Orrery's ``store``, as a record of steps says it was ``method``."""
    return [(s.label, method) for s in data_steps.load_steps(steps.HERE / store)]


LATER = f"{len(each_step('community', '')) + 1:04d}_later"  # a newer Orrery's step of the community's


def assert_the_server_upgrades_data(data):
    r = start(data)
    assert r.returncode == 0, r.stderr[-3000:]
    assert "Orrery's data: community: 0001_baseline applied" in r.stderr
    assert record(data, "community") == each_step("community", "applied")
    assert record(data, "identity") == each_step("identity", "applied")
    # nothing stored yet: written in today's shape
    assert record(data, "orgs") == each_step("orgs", "created")
    assert {s.name for s in steps.STORES} == {p.stem for p in (data / data_steps.FOLDER).glob("*.json")}
    assert sorted(p.name for p in (data / data_steps.FOLDER).iterdir() if not p.name.endswith(".json")) == ["lock"]


def assert_the_server_restarts_without_upgrading(data):
    again = start(data)
    assert again.returncode == 0, again.stderr[-3000:]
    assert "Orrery's data:" not in again.stderr


def test_the_server_brings_the_data_up_to_date_before_it_reads_it(earlier_installation):
    assert_the_server_upgrades_data(earlier_installation)
    assert_the_server_restarts_without_upgrading(earlier_installation)


def test_need_topic_migration_keeps_legacy_ids_and_existing_hashes(tmp_path):
    path = tmp_path / "community.json"
    legacy = {"id": "n-project-previous-title-2", "title": "The redacted title"}
    current = {"id": "n-00000000000000000000000000000000", "topic_hash": "a" * 64}
    path.write_text(json.dumps({"needs": [legacy, current]}), encoding="utf-8")
    upgrade = run_path(str(steps.HERE / "community" / "0006_private_need_topics.py"))["upgrade"]

    upgrade(tmp_path)
    assert json.loads(path.read_text(encoding="utf-8"))["needs"] == [{**legacy, "topic_hash": None}, current]


def assert_newer_data_stops_the_server(data):
    assert start(data).returncode == 0
    ledger = data / data_steps.FOLDER / "community.json"
    newer = json.loads(ledger.read_text(encoding="utf-8"))
    newer["steps"].append({"version": int(LATER[:4]), "name": "later", "checksum": "0" * 64, "method": "applied",
                           "applied_at": "2027-01-01T00:00:00Z"})
    ledger.write_text(json.dumps(newer), encoding="utf-8")
    before = {p: p.read_bytes() for p in sorted(data.rglob("*")) if p.is_file() and p.name != "lock"}
    r = start(data)
    assert r.returncode != 0
    assert ("Orrery does not start: the community data in" in r.stderr and "brought up to date by a newer Orrery: it "
            f"has step {LATER}, which this Orrery does not have" in r.stderr and "install that newer Orrery again"
            in r.stderr), r.stderr[-3000:]
    assert {p: p.read_bytes() for p in sorted(data.rglob("*")) if p.is_file() and p.name != "lock"} == before


def test_data_a_newer_orrery_wrote_stops_the_start_and_is_left_as_it_is(earlier_installation):
    assert_newer_data_stops_the_server(earlier_installation)


SERVE = ("import runpy, sys, uvicorn\n"  # run.py, up to where uvicorn would serve: there it waits until stdin ends
         "uvicorn.run = lambda *a, **k: (print('serving', flush=True), sys.stdin.read())\n"
         "sys.argv = [sys.argv[1]]\nrunpy.run_path(sys.argv[0], run_name='__main__')\n")


def newer(tmp_path: Path, monkeypatch) -> None:
    """A newer Orrery's stores: the community's with a step after this Orrery's."""
    folder = tmp_path / "newer-community"
    shutil.copytree(steps.HERE / "community", folder, ignore=shutil.ignore_patterns("__pycache__"))
    (folder / f"{LATER}.py").write_text("def upgrade(root):\n    (root / 'community.json').write_text('{}')\n",
                                        encoding="utf-8")
    monkeypatch.setattr(steps, "STORES", tuple(data_steps.Store(s.name, folder, s.paths) if s.name == "community"
                                               else s for s in steps.STORES))


def test_no_newer_orrery_changes_the_data_while_the_server_serves_it(tmp_path, monkeypatch):
    """The server (run.py) serves the data from its start to its end: a newer Orrery's update, setup script or server
    started meanwhile changes nothing and says to stop it first."""
    data = earlier(tmp_path)
    write_backend(data / "identity", BackendChoice("none"))
    with (tmp_path / "server.log").open("w", encoding="utf-8") as log:
        server = subprocess.Popen([sys.executable, "-c", SERVE, str(ROOT / "app" / "server" / "run.py")], cwd=ROOT,
                                  env={**os.environ, "ORRERY_DATA_DIR": str(data)}, stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, stderr=log, text=True)
    try:
        assert server.stdout.readline() == "serving\n", (tmp_path / "server.log").read_text(encoding="utf-8")
        assert record(data, "community") == each_step("community", "applied")  # brought up to date before it serves
        newer(tmp_path, monkeypatch)
        before = {p: p.read_bytes() for p in sorted(data.rglob("*"))
                  if p.is_file() and p.name not in ("lock", "serving")}
        with pytest.raises(data_steps.StepError, match=r"Orrery serves the data in .* now .*: nothing was changed. "
                                                       "Stop it, then start again"):
            steps.bring_up_to_date(data, lambda line: None)
        assert {p: p.read_bytes() for p in sorted(data.rglob("*"))
                if p.is_file() and p.name not in ("lock", "serving")} == before
    finally:
        server.stdin.close()
        server.wait(timeout=120)
    lines = []
    steps.bring_up_to_date(data, lines.append)  # once it has ended
    assert lines == [f"community: {LATER} applied"]


def test_a_failed_update_leaves_orrerys_secrets_readable_by_their_owner_only(tmp_path, monkeypatch):
    """identity/, readable by its owner only, is put back as it was when a later store's step fails: a new folder,
    which the data folder's access would let other accounts read, made its owner's only again."""
    from orrery.private_files import exposed, private_dir

    data = earlier(tmp_path)
    if os.name == "nt":  # a data folder every local account may read (a clone under C:\, say)
        subprocess.run(["icacls", str(data), "/grant", "*S-1-5-32-545:(OI)(CI)R"], check=True, capture_output=True)
    else:
        data.chmod(0o755)
    secret = data / "identity" / "config.json"
    secret.chmod(0o600)
    private_dir(data / "identity")
    assert exposed(secret) is None
    fails = tmp_path / "cache-steps"  # the last store's, after identity/
    fails.mkdir()
    (fails / "0001_baseline.py").write_text("def upgrade(root):\n    raise ValueError('no')\n", encoding="utf-8")
    monkeypatch.setattr(steps, "STORES", (*steps.STORES[:-1], data_steps.Store("cache", fails, ("cache",))))
    (data / "cache").mkdir()
    (data / "cache" / "feed.json").write_text("{}", encoding="utf-8")
    with pytest.raises(data_steps.StepError, match=r"step 0001_baseline failed \(ValueError: no\)"):
        steps.bring_up_to_date(data, lambda line: None)
    assert exposed(secret) is None, exposed(secret)
