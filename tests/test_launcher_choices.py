"""The launcher's two choices that outlive a layout change: which data folder it uses, and what it says when the
harness profile a saved backend names is gone (app/launcher/start.py, app/launcher/scripts/start_trial.py).

The data folder is, in this order: ORRERY_DATA_DIR; else the folder an earlier layout made, <checkout>/demo/.data, when
it exists (used where it is, never moved or copied); else <checkout>/.data. Both are ignored by Git (checked here) and
by Docker (checked in tests/test_container.py)."""
import importlib.util
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
LAUNCHER = ROOT / "app" / "launcher" / "start.py"


def unexpected(what):
    def fail(*args, **kwargs):
        pytest.fail(f"unexpected {what}")
    return fail


@pytest.fixture
def launcher(tmp_path, monkeypatch):
    """The launcher module on a checkout of its own (an empty folder: no integration, so the local trial), with
    nothing installed, started or opened."""
    spec = importlib.util.spec_from_file_location("orrery_launcher_choices", LAUNCHER)
    start = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, spec.name, start)
    spec.loader.exec_module(start)
    checkout = tmp_path / "checkout"
    checkout.mkdir()
    monkeypatch.setattr(start, "REPO", checkout)
    monkeypatch.delenv("ORRERY_DATA_DIR", raising=False)
    monkeypatch.delenv("ORRERY_HOST", raising=False)
    for name in ("inspect", "program", "run_update", "local"):
        monkeypatch.setattr(start, name, unexpected(name))
    monkeypatch.setattr(start._trial, "node_tools", lambda start: ((24, 2, 0), "npm", "11.2.0"))
    monkeypatch.setattr(start, "listening", lambda port: None)
    monkeypatch.setattr(start, "can_make_venv", lambda: True)
    monkeypatch.setattr(start, "Child", unexpected("real child process"))
    monkeypatch.setattr(start.Launcher, "packages", unexpected("package installation"))
    monkeypatch.setattr(start._windows_processes, "open_app_window", unexpected("browser launch"))
    monkeypatch.setattr(start.signal, "signal", lambda *args: None)
    logs = []

    class Console(start.Console):
        def open_log(self, path):
            super().open_log(path)
            logs.append(self.log)

    monkeypatch.setattr(start, "Console", Console)
    yield start, checkout
    for log in logs:
        log.close()


def snapshot(folder: Path) -> dict[str, bytes]:
    return {p.relative_to(folder).as_posix(): p.read_bytes() for p in sorted(folder.rglob("*")) if p.is_file()}


def former_data(checkout: Path, backend="none") -> Path:
    """The data folder of the earlier layout, holding an earlier run's saved backend and some records."""
    former = checkout / "demo" / ".data"
    (former / "identity").mkdir(parents=True)
    (former / "identity" / "backend.json").write_text(json.dumps({"backend": backend}), encoding="utf-8")
    (former / "orgs").mkdir()
    (former / "orgs" / "kept.json").write_text('{"kept": true}', encoding="utf-8")
    return former


def test_the_environment_names_the_data_folder_before_any_checkout_folder(launcher, tmp_path):
    start, checkout = launcher
    former_data(checkout)
    (checkout / ".data").mkdir()
    chosen = tmp_path / "chosen"
    assert start.data_dir({"ORRERY_DATA_DIR": str(chosen)}) == chosen
    assert not chosen.exists()  # naming a folder makes none


def test_a_former_data_folder_is_the_one_used_where_it_is(launcher):
    start, checkout = launcher
    former = former_data(checkout)
    before = snapshot(former)
    assert start.data_dir({}) == former
    assert snapshot(former) == before
    assert not (checkout / ".data").exists(), "the contents were not to be moved or copied to the new folder"


def test_with_no_former_folder_the_data_is_in_the_checkouts_dot_data(launcher):
    start, checkout = launcher
    assert start.data_dir({}) == checkout / ".data"
    assert not (checkout / ".data").exists() and not (checkout / "demo").exists()  # choosing a folder makes none


def test_the_former_folder_is_only_taken_when_it_exists(launcher):
    start, checkout = launcher
    (checkout / "demo").mkdir()  # an old checkout's other folders do not make its data folder
    assert start.data_dir({}) == checkout / ".data"
    (checkout / "demo" / ".data").mkdir()
    assert start.data_dir({}) == checkout / "demo" / ".data"


def test_a_check_with_a_former_data_folder_changes_nothing_in_it(launcher, capsys):
    start, checkout = launcher
    former = former_data(checkout)
    before = snapshot(former)
    assert start.main(["--check"]) == 0
    assert "Nothing was changed." in capsys.readouterr().out
    assert snapshot(former) == before and not (checkout / ".data").exists()


def test_both_data_folders_are_left_out_of_git():
    """Docker's side of this (.dockerignore) is checked in tests/test_container.py, which is not shipped here."""
    git = [line.strip() for line in (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()]
    assert {"/.data/", "/demo/.data/"} <= set(git) or {".data/", "demo/.data/"} <= set(git), git


def saved_harness(checkout: Path, harness: Path) -> Path:
    identity = checkout / ".data" / "identity"
    identity.mkdir(parents=True)
    saved = identity / "backend.json"
    saved.write_text(json.dumps({"backend": "acp", "harness": str(harness), "ports": {}}), encoding="utf-8")
    return saved


def test_a_saved_harness_profile_that_is_gone_says_which_path_and_how_to_choose_again(launcher, tmp_path, capsys):
    start, checkout = launcher
    gone = tmp_path / "profiles" / "my harness.json"
    saved = saved_harness(checkout, gone)
    before = saved.read_bytes()

    assert start.main(["--check"]) != 0
    said = capsys.readouterr()
    refusal = said.err
    assert str(gone) in refusal, refusal  # the saved path, as saved
    assert "--harness" in refusal and "--backend" in refusal, refusal  # the way to choose again
    assert "Traceback" not in said.out + said.err
    assert saved.read_bytes() == before, "a check does not forget the saved choice"


def test_choosing_again_after_the_saved_profile_is_gone_goes_ahead(launcher, tmp_path, capsys):
    start, checkout = launcher
    saved = saved_harness(checkout, tmp_path / "gone.json")
    before = saved.read_bytes()
    assert start.main(["--backend", "none", "--check"]) == 0
    assert "no agent connected" in capsys.readouterr().out
    assert saved.read_bytes() == before  # --check changes nothing, the choice included
