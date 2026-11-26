"""Ordered data steps run once and leave stored data intact after failures."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SERVER, PACKAGE = ROOT / "app" / "server", "orrery"
if str(SERVER) not in sys.path:
    sys.path.insert(0, str(SERVER))

from orrery import data_steps as D  # noqa: E402

NOTHING = "def upgrade(place):\n    pass\n"
RENAME = '''import json


def upgrade(root):
    p = root / "community.json"
    d = json.loads(p.read_text(encoding="utf-8"))
    d["requesters"] = d.pop("demand", [])
    p.write_text(json.dumps(d), encoding="utf-8")
'''
BREAK = '''def upgrade(root):
    (root / "orgs" / "a" / "meta.json").write_text("half", encoding="utf-8")
    (root / "orgs" / "new.json").write_text("{}", encoding="utf-8")
    raise ValueError("the format is not what this step reads")
'''
FAILS = "def upgrade(place):\n    raise RuntimeError('never run')\n"
THROUGH = '''def upgrade(root):
    (root / "orgs" / "b" / "meta.json").write_text("half", encoding="utf-8")
    raise ValueError("the format is not what this step reads")
'''
TALLY = '''import os


def upgrade(root):
    with (root / "log.txt").open("a", encoding="utf-8") as f:
        f.write("x")
    if os.environ.get("DATA_STEPS_TEST_CRASH"):
        os._exit(3)  # the process ends here, as if it were stopped: nothing of the runner's after this runs
'''
DOC_RENAME = 'def upgrade(doc):\n    doc["requesters"] = doc.pop("demand", [])\n'
DOC_BREAK = 'def upgrade(doc):\n    doc["requesters"] = "half"\n    raise ValueError("no")\n'


def steps(folder: Path, *bodies: str) -> Path:
    """A folder of steps: 0001_baseline.py, then 0002_step2.py and on, one per body."""
    folder.mkdir(parents=True, exist_ok=True)
    for i, body in enumerate(bodies, 1):
        (folder / f"{i:04d}_{'baseline' if i == 1 else f'step{i}'}.py").write_text(body, encoding="utf-8", newline="\n")
    return folder


def snapshot(root: Path) -> dict[str, bytes | None]:
    """Every file under ``root`` (its bytes) and folder (None), but the runner's locks, which stay."""
    return {p.relative_to(root).as_posix(): None if p.is_dir() else p.read_bytes() for p in sorted(root.rglob("*"))
            if p.relative_to(root).as_posix() not in (D.FOLDER, f"{D.FOLDER}/lock", f"{D.FOLDER}/serving")}


def kept(root: Path) -> list[str]:
    """What the runner keeps in the data directory: the lock and each store's record of steps, no copy of the data."""
    return sorted(p.name for p in (root / D.FOLDER).iterdir())


def ids(root: Path) -> dict[str, tuple[int, int]]:
    """Which folder or file each path under ``root`` is (its device and file id), the runner's folder left out: the
    same after a run that was undone when the very ones set aside were moved back, none made again."""
    return {p.relative_to(root).as_posix(): (p.stat().st_dev, p.stat().st_ino) for p in sorted(root.rglob("*"))
            if p.relative_to(root).parts[0] != D.FOLDER}


def owner_only(path: Path) -> None:
    """``path`` open to this account only, as an app keeps its secrets: on Windows, an access list of its own (none of
    its parent's entries), which what is in it inherits; elsewhere, mode 0700."""
    if os.name != "nt":
        path.chmod(0o700)
        return
    me = subprocess.run(["whoami"], capture_output=True, text=True, check=True).stdout.strip()
    subprocess.run(["icacls", str(path), "/inheritance:r", "/grant:r", f"{me}:(OI)(CI)F"], capture_output=True,
                   check=True)


def link(path: Path, target: Path) -> None:
    """``path`` made a link to the folder ``target``: a symbolic link, or a junction where Windows allows this account
    none (a symbolic link needs Developer Mode or an administrator there)."""
    try:
        path.symlink_to(target, target_is_directory=True)
    except OSError:
        if os.name != "nt":
            raise
        import _winapi
        _winapi.CreateJunction(str(target), str(path))


def access(path: Path) -> str:
    """Who may do what with ``path``: its access list as Windows' icacls prints it (the path left out); its mode
    elsewhere."""
    if os.name != "nt":
        return oct(path.stat().st_mode)
    return subprocess.run(["icacls", str(path)], capture_output=True, text=True, errors="replace",
                          check=True).stdout.replace(str(path), "")


@pytest.fixture
def data(tmp_path):
    """A data directory in today's format: the community and two organizations' folders, with no record of steps."""
    root = tmp_path / "data"
    (root / "orgs" / "a").mkdir(parents=True)
    (root / "orgs" / "b").mkdir()
    (root / "community.json").write_text(json.dumps({"demand": ["x"]}), encoding="utf-8")
    (root / "orgs" / "a" / "meta.json").write_text('{"id": "a"}', encoding="utf-8")
    (root / "orgs" / "b" / "meta.json").write_text('{"id": "b"}', encoding="utf-8")
    return root


def test_steps_are_numbered_from_the_baseline_with_none_missing(tmp_path):
    folder = steps(tmp_path / "s", NOTHING, NOTHING)
    (folder / "__pycache__").mkdir()
    loaded = D.load_steps(folder)
    assert [s.label for s in loaded] == ["0001_baseline", "0002_step2"]
    # a checkout that turns line ends into CRLF holds the same step
    (folder / "0002_step2.py").write_bytes(NOTHING.replace("\n", "\r\n").encode())
    assert [s.checksum for s in D.load_steps(folder)] == [s.checksum for s in loaded]
    (folder / "0004_later.py").write_text(NOTHING, encoding="utf-8")
    with pytest.raises(D.StepError, match="none missing"):
        D.load_steps(folder)
    (folder / "0004_later.py").unlink()
    (folder / "0003_Later.py").write_text(NOTHING, encoding="utf-8")
    with pytest.raises(D.StepError, match="NNNN_<what>.py"):
        D.load_steps(folder)
    with pytest.raises(D.StepError, match="0001_baseline"):
        D.load_steps(steps(tmp_path / "none"))
    (tmp_path / "first" / "0001_start.py").parent.mkdir()
    (tmp_path / "first" / "0001_start.py").write_text(NOTHING, encoding="utf-8")
    with pytest.raises(D.StepError, match="0001_baseline"):
        D.load_steps(tmp_path / "first")


def test_a_store_that_holds_nothing_yet_records_its_steps_without_running_them(tmp_path):
    root = tmp_path / "new"
    store = D.Store("community", steps(tmp_path / "s", NOTHING, FAILS), ("community.json",))
    assert D.upgrade(root, [store], app="Test") == ["community: new, at 0002_step2"]
    record = json.loads((root / D.FOLDER / "community.json").read_text(encoding="utf-8"))
    assert [(r["version"], r["method"]) for r in record["steps"]] == [(1, "created"), (2, "created")]
    assert kept(root) == ["community.json", "lock"]
    assert D.upgrade(root, [store], app="Test") == []


def test_data_from_before_the_steps_is_brought_up_to_date_from_the_baseline_once(tmp_path, data):
    folder = steps(tmp_path / "s", NOTHING, RENAME)
    store = D.Store("community", folder, ("community.json",))
    assert D.upgrade(data, [store], app="Test") == ["community: 0001_baseline applied", "community: 0002_step2 applied"]
    assert json.loads((data / "community.json").read_text(encoding="utf-8")) == {"requesters": ["x"]}
    first = json.loads((data / D.FOLDER / "community.json").read_text(encoding="utf-8"))["steps"]
    assert [(r["name"], r["method"]) for r in first] == [("baseline", "applied"), ("step2", "applied")]
    assert kept(data) == ["community.json", "lock"]  # no copy of the data is left behind
    assert D.upgrade(data, [store], app="Test") == []
    # a step added in a later release is the only one applied then; what was recorded stays as it was
    later = RENAME.replace('"requesters"', '"asked_by"').replace('"demand"', '"requesters"')
    (folder / "0003_step3.py").write_text(later, encoding="utf-8")
    assert D.upgrade(data, [store], app="Test") == ["community: 0003_step3 applied"]
    assert json.loads((data / "community.json").read_text(encoding="utf-8")) == {"asked_by": ["x"]}
    assert json.loads((data / D.FOLDER / "community.json").read_text(encoding="utf-8"))["steps"][:2] == first


def test_a_failed_step_leaves_every_store_as_it_was_and_says_why(tmp_path, data):
    stores = [D.Store("community", steps(tmp_path / "c", NOTHING, RENAME), ("community.json",)),
              D.Store("orgs", steps(tmp_path / "o", NOTHING, BREAK), ("orgs",))]
    before = snapshot(data)
    with pytest.raises(D.StepError, match=r"could not bring its orgs data .* step 0002_step2 failed \(ValueError: the "
                                          r"format is not what this step reads\)\. The data is as it was before"):
        D.upgrade(data, stores, app="Test")
    assert snapshot(data) == before  # the community, brought up to date before, too: no record of steps either
    assert kept(data) == ["lock"]


def test_a_failure_moves_back_the_very_folders_and_files_set_aside_so_a_store_keeps_its_access(tmp_path, data):
    """What a store holds is set aside before its steps run (moved, a copy made in its place): a failure moves it back,
    so each folder and file is the one it was, and a store's folder is never made again. A folder of secrets keeps the
    access list that makes them its owner's only (Windows), after a failure as after its steps succeed."""
    folder = steps(tmp_path / "o", NOTHING, BREAK)
    store = D.Store("orgs", folder, ("orgs",))
    owner_only(data / "orgs")
    before, files = snapshot(data), ids(data)
    held = {p: access(data / p) for p in ("orgs", "orgs/a", "orgs/a/meta.json")}
    with pytest.raises(D.StepError, match="step 0002_step2 failed"):
        D.upgrade(data, [store], app="Test")
    assert snapshot(data) == before and ids(data) == files
    assert {p: access(data / p) for p in held} == held
    (folder / "0002_step2.py").write_text(NOTHING, encoding="utf-8")  # the step fixed
    assert D.upgrade(data, [store], app="Test") == ["orgs: 0001_baseline applied", "orgs: 0002_step2 applied"]
    assert ids(data)["orgs"] == files["orgs"] and {p: access(data / p) for p in held} == held


def test_a_store_set_aside_partway_is_put_back(tmp_path, data, monkeypatch):
    """Setting a store aside that stops partway (a file another program holds open) moves back what it moved."""
    store = D.Store("orgs", steps(tmp_path / "o", NOTHING), ("orgs",))
    before, files, real, copies = snapshot(data), ids(data), shutil.copytree, []

    def stops(src, dst, **kwargs):  # the copy of the second folder of orgs/ fails
        copies.append(dst)
        if len(copies) == 2:
            raise PermissionError(13, "The process cannot access the file: another process uses it", str(src))
        return real(src, dst, **kwargs)
    monkeypatch.setattr(D.shutil, "copytree", stops)
    with pytest.raises(D.StepError, match="PermissionError"):
        D.upgrade(data, [store], app="Test")
    assert len(copies) == 2 and snapshot(data) == before and ids(data) == files
    assert kept(data) == ["lock"]


def test_a_put_back_that_stopped_partway_is_finished_at_the_next_start(tmp_path, data, monkeypatch):
    folder = steps(tmp_path / "o", NOTHING, BREAK)
    store = D.Store("orgs", folder, ("orgs",))
    before, real, back = snapshot(data), os.replace, []

    def stops(src, dst):  # the second move back from the copy into the store fails
        if D.FOLDER in Path(src).parts and D.FOLDER not in Path(dst).parts:
            back.append(dst)
            if len(back) == 2:
                raise PermissionError(13, "The process cannot access the file: another process uses it", str(dst))
        return real(src, dst)
    monkeypatch.setattr(D.os, "replace", stops)
    with pytest.raises(D.StepError, match="could not be put back as it was .* put back at the next start"):
        D.upgrade(data, [store], app="Test")
    monkeypatch.undo()
    assert D.pending(data, [store], app="Test")[0].endswith("that did not finish is undone first")
    (folder / "0002_step2.py").write_text(NOTHING, encoding="utf-8")  # the step fixed
    done = D.upgrade(data, [store], app="Test")
    assert "did not finish was undone" in done[0] and done[1:] == ["orgs: 0001_baseline applied",
                                                                  "orgs: 0002_step2 applied"]
    assert {k: v for k, v in snapshot(data).items() if not k.startswith(f"{D.FOLDER}/")} == before
    assert kept(data) == ["lock", "orgs.json"]


def test_every_store_is_copied_before_any_step_runs(tmp_path, data):
    """A step of one store that changed another's paths too is undone with it when a later step fails."""
    reach = 'def upgrade(root):\n    (root / "orgs" / "b" / "meta.json").write_text("changed", encoding="utf-8")\n'
    stores = [D.Store("community", steps(tmp_path / "c", NOTHING, reach), ("community.json",)),
              D.Store("orgs", steps(tmp_path / "o", NOTHING, BREAK), ("orgs",))]
    before = snapshot(data)
    with pytest.raises(D.StepError, match="step 0002_step2 failed"):
        D.upgrade(data, stores, app="Test")
    assert snapshot(data) == before


def test_a_copy_whose_removal_stopped_partway_is_never_put_back(tmp_path, data, monkeypatch):
    """A failed run puts the data back, then removes its copy; when that removal stops partway (a file another program
    holds open, the process ended), what is left of the copy is removed at the next start, never put back."""
    folder = steps(tmp_path / "o", NOTHING, BREAK)
    store = D.Store("orgs", folder, ("orgs",))
    before, real, stopped = snapshot(data), shutil.rmtree, []

    def stops_partway(path, *args, **kwargs):
        if D.FOLDER not in Path(path).parts or stopped:
            return real(path, *args, **kwargs)
        stopped.append(path)
        next(p for p in sorted(Path(path).rglob("*")) if p.is_file()).unlink()  # a file of the copy, not its list
        raise PermissionError(13, "The process cannot access the file: another process uses it", str(path))
    monkeypatch.setattr(D.shutil, "rmtree", stops_partway)
    with pytest.raises(D.StepError) as refused:
        D.upgrade(data, [store], app="Test")
    assert stopped and "The data is as it was before" in str(refused.value)
    assert "could not be removed" in str(refused.value) and "could not be put back" not in str(refused.value)
    assert {k: v for k, v in snapshot(data).items() if not k.startswith(f"{D.FOLDER}/")} == before
    (folder / "0002_step2.py").write_text(NOTHING, encoding="utf-8")  # the step fixed
    assert D.upgrade(data, [store], app="Test") == ["orgs: 0001_baseline applied", "orgs: 0002_step2 applied"]
    assert {k: v for k, v in snapshot(data).items() if not k.startswith(f"{D.FOLDER}/")} == before
    assert kept(data) == ["lock", "orgs.json"]


def test_a_store_kept_elsewhere_is_moved_there_by_its_step(tmp_path, data):
    """A store's record keeps where its data was: a later release that keeps it elsewhere moves it there with a step,
    which runs on the data where it was, and a failure puts it back there. Kept elsewhere with no step that moves it,
    it is refused, never left behind unread."""
    folder = steps(tmp_path / "s", NOTHING)
    assert D.upgrade(data, [D.Store("community", folder, ("community.json",))], app="Test") == [
        "community: 0001_baseline applied"]
    move = 'def upgrade(root):\n    (root / "community.json").replace(root / "shared" / "community.json")\n'
    moved = D.Store("community", folder, ("shared",))
    (folder / "0002_step2.py").write_text(move + '    raise ValueError("no")\n', encoding="utf-8")
    (data / "shared").mkdir()
    before = snapshot(data)
    with pytest.raises(D.StepError, match=r"step 0002_step2 failed \(ValueError: no\)"):
        D.upgrade(data, [moved], app="Test")
    assert snapshot(data) == before
    (folder / "0002_step2.py").write_text(move, encoding="utf-8")
    assert D.upgrade(data, [moved], app="Test") == ["community: 0002_step2 applied"]
    assert not (data / "community.json").exists()
    assert json.loads((data / "shared" / "community.json").read_text(encoding="utf-8")) == {"demand": ["x"]}
    before = snapshot(data)
    with pytest.raises(D.StepError, match=r"holds data in shared, which this Test does not keep it in, and no step "
                                          "moves it"):
        D.upgrade(data, [D.Store("community", folder, ("elsewhere",))], app="Test")
    assert snapshot(data) == before


@pytest.mark.parametrize("linked", ["orgs", "orgs/b"])
def test_a_store_holding_a_link_is_refused_before_any_step_runs(tmp_path, data, linked):
    """Steps change what a link points to (a symbolic link, a Windows junction), which setting a store aside does not
    keep, so a failed step could not be undone: a store holding one, at its paths or inside them, is refused before any
    step runs, every store left as it is, saying which path it is and what to do. Put in its place, it is updated."""
    elsewhere = tmp_path / "elsewhere"
    shutil.move(data / linked, elsewhere)  # kept on another disk, linked from the data directory
    link(data / linked, elsewhere)
    folder = steps(tmp_path / "o", NOTHING, THROUGH)
    stores = [D.Store("community", steps(tmp_path / "c", NOTHING, RENAME), ("community.json",)),
              D.Store("orgs", folder, ("orgs",))]
    before, there = snapshot(data), snapshot(elsewhere)
    for run in (D.pending, D.upgrade):
        with pytest.raises(D.StepError, match=r"the orgs data in .*: .* is a link to data elsewhere \(or on another "
                                              r"drive .*\).* in place of the link") as refused:
            run(data, stores, app="Test")
        assert str(data / linked) in str(refused.value)
    assert snapshot(data) == before and snapshot(elsewhere) == there and kept(data) == ["lock"]
    os.unlink(data / linked)  # the link only: what it points to stays
    shutil.move(elsewhere, data / linked)
    (folder / "0002_step2.py").write_text(NOTHING, encoding="utf-8")  # the step fixed
    assert D.upgrade(data, stores, app="Test")[-1] == "orgs: 0002_step2 applied"


def test_a_store_on_another_drive_is_refused_before_any_step_runs(tmp_path, data, monkeypatch):
    """A folder of a store on another drive than the runner's folder (a mount, a volume of a container) cannot be moved
    aside there: it is refused the same way, before any step runs."""
    real, mounted = os.lstat, data / "orgs" / "b"

    class OnAnotherDrive:  # what os.lstat says of orgs/b: all as it is, but its drive
        def __init__(self, st):
            self.st, self.st_dev = st, st.st_dev + 1

        def __getattr__(self, name):
            return getattr(self.st, name)
    monkeypatch.setattr(D.os, "lstat", lambda p, *args, **kwargs: (OnAnotherDrive if Path(p) == mounted else (
        lambda st: st))(real(p, *args, **kwargs)))
    before = snapshot(data)
    with pytest.raises(D.StepError, match=r"is a link to data elsewhere \(or on another drive") as refused:
        D.upgrade(data, [D.Store("orgs", steps(tmp_path / "o", NOTHING, THROUGH), ("orgs",))], app="Test")
    assert str(mounted) in str(refused.value) and snapshot(data) == before


def test_a_run_that_did_not_finish_is_undone_at_the_next_start(tmp_path, data):
    folder = steps(tmp_path / "s", NOTHING, TALLY)
    (data / "log.txt").write_text("before:", encoding="utf-8")
    child = ("import importlib, sys\nfrom pathlib import Path\nsys.path.insert(0, sys.argv[1])\n"
             "D = importlib.import_module(sys.argv[2] + '.data_steps')\n"
             "D.upgrade(Path(sys.argv[3]), [D.Store('logbook', Path(sys.argv[4]), ('log.txt',))], app='Test')\n")
    ended = subprocess.run([sys.executable, "-c", child, str(SERVER), PACKAGE, str(data), str(folder)], timeout=60,
                           env={**os.environ, "DATA_STEPS_TEST_CRASH": "1"}, capture_output=True, text=True)
    assert ended.returncode == 3, ended.stderr
    assert (data / "log.txt").read_text(encoding="utf-8") == "before:x"  # changed, and not recorded
    done = D.upgrade(data, [D.Store("logbook", folder, ("log.txt",))], app="Test")
    assert "did not finish was undone" in done[0] and done[1:] == ["logbook: 0001_baseline applied",
                                                                  "logbook: 0002_step2 applied"]
    assert (data / "log.txt").read_text(encoding="utf-8") == "before:x"  # the step applied once, to the data as it was
    assert kept(data) == ["lock", "logbook.json"]


def test_data_a_newer_app_wrote_is_refused_and_left_as_it_is(tmp_path, data):
    D.upgrade(data, [D.Store("community", steps(tmp_path / "new", NOTHING, RENAME), ("community.json",))], app="Test")
    before = snapshot(data)
    older = D.Store("community", steps(tmp_path / "old", NOTHING), ("community.json",))
    with pytest.raises(D.StepError, match="brought up to date by a newer Test: it has step 0002_step2, which this Test "
                                          "does not have. This Test leaves it as it is: install that newer Test again"):
        D.upgrade(data, [older], app="Test")
    assert snapshot(data) == before


def test_a_released_step_that_changed_is_refused(tmp_path, data):
    folder = steps(tmp_path / "s", NOTHING, RENAME)
    store = D.Store("community", folder, ("community.json",))
    D.upgrade(data, [store], app="Test")
    before = snapshot(data)
    (folder / "0002_step2.py").write_text(RENAME + "# changed\n", encoding="utf-8")
    with pytest.raises(D.StepError, match=r"has step 0002_step2 .* not this Test's 0002_step2 .* \(a released step "
                                          r"never changes"):
        D.upgrade(data, [store], app="Test")
    assert snapshot(data) == before


@pytest.mark.parametrize("record, why", [
    ('{"store": "community", "steps": [{"version": 2}]}', "not one this app writes"),
    ('{"store": "community", "ste', "cannot be read"),
])
def test_a_record_of_steps_this_runner_did_not_write_is_refused(tmp_path, data, record, why):
    (data / D.FOLDER).mkdir()
    (data / D.FOLDER / "community.json").write_text(record, encoding="utf-8")
    before = snapshot(data)
    with pytest.raises(D.StepError, match=why):
        D.upgrade(data, [D.Store("community", steps(tmp_path / "s", NOTHING), ("community.json",))], app="Test")
    assert snapshot(data) == before


def test_one_process_at_a_time_brings_the_data_up_to_date(tmp_path, data):
    store = D.Store("community", steps(tmp_path / "s", NOTHING), ("community.json",))
    with D._locked(data / D.FOLDER, 0):
        with pytest.raises(D.StepError, match="another process is bringing the data .* up to date now"):
            D.upgrade(data, [store], app="Test", wait=0.3)
    assert D.upgrade(data, [store], app="Test") == ["community: 0001_baseline applied"]


SERVE = ("import importlib, sys\nfrom pathlib import Path\nsys.path.insert(0, sys.argv[1])\n"
         "D = importlib.import_module(sys.argv[2] + '.data_steps')\n"
         "D.upgrade(Path(sys.argv[3]), [D.Store('community', Path(sys.argv[4]), ('community.json',))], app='Test', "
         "serve=True)\nprint('serving', flush=True)\nsys.stdin.read()\n")


def test_no_step_is_applied_while_a_server_serves_the_data(tmp_path, data):
    """The app's server serves the data from its start to its end: a newer release started meanwhile (its update, its
    scripts, a second server) changes nothing and says so; with no step to apply, its scripts go on next to it."""
    folder = steps(tmp_path / "s", NOTHING)
    store = D.Store("community", folder, ("community.json",))
    server = subprocess.Popen([sys.executable, "-c", SERVE, str(SERVER), PACKAGE, str(data), str(folder)],
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    try:
        assert server.stdout.readline() == "serving\n"
        assert D.upgrade(data, [store], app="Test") == []
        (folder / "0002_step2.py").write_text(RENAME, encoding="utf-8")  # the newer release's
        before = snapshot(data)
        for serve in (False, True):
            with pytest.raises(D.StepError, match=r"Test serves the data in .* now \(another process holds "
                                                  r".*serving\): nothing was changed. Stop it, then start again"):
                D.upgrade(data, [store], app="Test", serve=serve)
        assert snapshot(data) == before
    finally:
        server.stdin.close()
        server.wait(timeout=60)
    assert D.upgrade(data, [store], app="Test") == ["community: 0002_step2 applied"]  # once it has ended


def test_pending_says_what_an_upgrade_would_do_and_changes_nothing(tmp_path, data):
    stores = [D.Store("community", steps(tmp_path / "c", NOTHING, RENAME), ("community.json",)),
              D.Store("race", steps(tmp_path / "r", NOTHING), ("race",))]
    before = snapshot(data)
    assert D.pending(data, stores, app="Test") == ["community: 0001_baseline, 0002_step2",
                                                   "race: 0001_baseline (new: recorded, not run)"]
    assert snapshot(data) == before and not (data / D.FOLDER).exists()
    D.upgrade(data, stores, app="Test")
    assert D.pending(data, stores, app="Test") == []
    with pytest.raises(D.StepError, match="brought up to date by a newer Test"):
        D.pending(data, [D.Store("community", steps(tmp_path / "old", NOTHING), ("community.json",))], app="Test")


@pytest.mark.parametrize("stores, why", [
    ([("orgs", ("orgs",)), ("org-a", ("orgs/a",))], "overlaps orgs of store orgs"),
    ([("orgs", ("orgs", "orgs"))], "overlaps"),
    ([("orgs", ("orgs",)), ("orgs", ("community.json",))], "a lowercase name of its own"),
    ([("Orgs", ("orgs",))], "a lowercase name of its own"),
    ([("orgs", ())], "names its paths"),
    ([("orgs", ("../orgs",))], "not a path inside"),
    ([("orgs", ("/orgs",))], "not a path inside"),
    ([("orgs", ("C:/orgs",))], "not a path inside"),
    ([("orgs", ("orgs\\a",))], "not a path inside"),
    ([("orgs", (f"{D.FOLDER}/x",))], "not a path inside"),
])
def test_each_store_names_paths_of_its_own_inside_the_data_directory(tmp_path, stores, why):
    folder = steps(tmp_path / "s", NOTHING)
    with pytest.raises(D.StepError, match=why):
        D.upgrade(tmp_path / "data", [D.Store(name, folder, paths) for name, paths in stores], app="Test")
    assert not (tmp_path / "data").exists()


def test_a_document_is_brought_up_to_date_as_a_copy(tmp_path):
    store = D.Store("world", steps(tmp_path / "s", NOTHING, DOC_RENAME))
    doc = {"demand": ["x"]}
    out, applied = D.upgrade_document(store, doc, app="Test", where="the world of a")
    assert applied == ["0001_baseline", "0002_step2"] and doc == {"demand": ["x"]}
    assert out["requesters"] == ["x"] and [r["method"] for r in out[D.KEY]["steps"]] == ["applied", "applied"]
    assert D.upgrade_document(store, out, app="Test", where="the world of a") == (out, [])
    made = D.stamp(store, {"requesters": []})  # made now, in today's shape: nothing to apply
    assert [r["method"] for r in made[D.KEY]["steps"]] == ["created", "created"]
    assert D.upgrade_document(store, made, app="Test", where="the world of a")[0] is made


def test_a_document_that_cannot_be_brought_up_to_date_is_left_as_it_is(tmp_path):
    store = D.Store("world", steps(tmp_path / "s", NOTHING, DOC_BREAK))
    doc = {"demand": ["x"]}
    with pytest.raises(D.StepError, match=r"could not bring the world of a \(world\) up to date: step 0002_step2 "
                                          r"failed \(ValueError: no\)\. It is left as it was"):
        D.upgrade_document(store, doc, app="Test", where="the world of a")
    assert doc == {"demand": ["x"]}
    newer = D.stamp(D.Store("world", steps(tmp_path / "n", NOTHING, NOTHING, NOTHING)), {})
    with pytest.raises(D.StepError, match=r"the world of a \(world\) was brought up to date by a newer Test: it has "
                                          "step 0002_step2, which this Test does not have"):
        D.upgrade_document(D.Store("world", steps(tmp_path / "o", NOTHING)), newer, app="Test", where="the world of a")
    with pytest.raises(D.StepError, match="not one this app writes"):
        D.upgrade_document(store, {D.KEY: {"store": "other", "steps": []}}, app="Test", where="the world of a")
    (tmp_path / "x").mkdir()
    (tmp_path / "x" / "0001_baseline.py").write_text("x = 1\n", encoding="utf-8")
    with pytest.raises(D.StepError, match=r"defines no upgrade\(place\) function"):
        D.upgrade_document(D.Store("world", tmp_path / "x"), {}, app="Test", where="the world of a")
