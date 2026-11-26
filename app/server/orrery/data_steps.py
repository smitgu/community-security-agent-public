"""Updating keeps the data: what an app has stored is brought up to date by ordered, numbered steps, each applied once.

Standard library only.

A store is data the app writes in one shape, with its own steps: ``NNNN_<what>.py`` files in one folder, numbered from
``0001_baseline.py`` (the format of the day the steps began) with none missing, each defining ``upgrade(place)``. Keep
a step self-contained (standard library only, none of the app's code, which changes later). A released step never
changes: its checksum (SHA-256, line endings normalised) is recorded when it is applied, and data recorded with a step
that differs from the app's, or with one the app does not have (a newer app wrote it), is refused with what to do and
left as it is. A change to a released step is a new step. Data with no record of steps was written before the steps
began, in the baseline's format: every step is applied to it, the baseline first.
If the same step is reissued under a neutral name or with new wording, it can declare the former name and checksum
as a literal ``REPLACES`` dictionary. The old entry counts as applied and takes the new name and checksum when rewritten.

- **Files** under the app's data directory (``upgrade``, before the app serves): a store names its files and folders
  there (``paths``), and its record is ``data-steps/<store>.json``, which keeps those paths too. Its steps change those
  paths in place (``upgrade(root)``, the data directory), and only those: a store kept elsewhere from a release on
  names its new paths, and its step moves the data there from the paths its record keeps. Before any step runs, every
  store's paths (those its record keeps too) and record are set aside in ``data-steps/before/``: what a folder holds,
  and a file, is moved there and a copy made in its place for the steps, the folder itself staying where it is. A
  failure moves the very folders and files set aside back, so that what they carry besides their bytes stays as it
  was (on Windows, the access list that keeps a store's secrets its owner's only, which the copies take from their
  folder too); so does the next start after a run that did not finish (the process ended). What is left of the copy
  is then moved aside and removed, never put back again. A store whose paths hold a link (a symbolic link, a Windows
  junction or a drive mounted on a folder) or data on another drive than ``data-steps/`` is refused before any step
  runs, saying which path: its steps would change data that is not set aside (what the link points to), or cannot
  be (another drive). The data directory itself may be a link. A store that holds nothing yet is written by the app in
  today's shape: its steps are recorded (``created``), not run. One process at a time (``data-steps/lock``), and only
  while no process serves the data: the app's server serves it from its start to its end (``serve``,
  ``data-steps/serving``), so a newer release started meanwhile changes nothing and says so. ``pending`` says what
  ``upgrade`` would do, changing nothing.
- **Documents** held elsewhere, such as a platform record (``upgrade_document``, when the app reads one): a JSON object
  that carries its own record of steps under ``data_steps``. Its steps (``upgrade(doc)``) change a copy, returned with
  them recorded; the document as read is left as it is. One the app makes now is ``stamp``-ed.
"""
from __future__ import annotations

import ast
import copy
import hashlib
import json
import os
import re
import shutil
import stat
import time
import uuid
from collections.abc import Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath

FOLDER = "data-steps"  # in the data directory: each store's record of steps, the locks, a run's copy of the stores
KEY = "data_steps"  # in a document: its record of steps
PARTIAL = ".partial"  # a store in before/ of which only some was set aside, or is put back: only that goes back
_STEP_FILE = re.compile(r"^(\d{4})_([a-z0-9][a-z0-9_]*)\.py$")
_NAME = re.compile(r"^[a-z0-9][a-z0-9_-]*$")


class StepError(RuntimeError):
    """The data was not brought up to date: why, and what to do."""


@dataclass(frozen=True)
class Step:
    version: int
    name: str
    path: Path
    checksum: str
    text: str = field(repr=False)
    replaces: tuple[str, str] | None = None

    @property
    def label(self) -> str:
        return f"{self.version:04d}_{self.name}"

    def run(self, place) -> None:
        namespace = {"__file__": str(self.path), "__name__": f"data_step_{self.label}"}
        exec(compile(self.text, str(self.path), "exec"), namespace)  # noqa: S102 - a shipped, checksummed step
        if not callable(namespace.get("upgrade")):
            raise StepError(f"{self.path} defines no upgrade(place) function")
        namespace["upgrade"](place)


@dataclass(frozen=True)
class Store:
    """Data the app writes in one shape: its ``name``, the folder of its ``steps`` and, for files under the data
    directory, their ``paths`` there (a document's store names none)."""
    name: str
    steps: Path
    paths: tuple[str, ...] = ()


def load_steps(folder: Path) -> tuple[Step, ...]:
    """The steps in ``folder``, in order: ``0001_baseline.py``, then ``0002_<what>.py`` and on, none missing."""
    folder, found = Path(folder), []
    for p in sorted(folder.iterdir()) if folder.is_dir() else ():
        if p.is_dir() or p.name.startswith((".", "_")) or p.suffix in (".pyc", ".pyo"):
            continue
        m = _STEP_FILE.match(p.name)
        if not m:
            raise StepError(f"{p}: a step is named NNNN_<what>.py, lowercase")
        data = p.read_bytes()
        source = data.decode("utf-8-sig")
        found.append(Step(int(m[1]), m[2], p, hashlib.sha256(data.replace(b"\r\n", b"\n")).hexdigest(),
                          source, _replacement(p, source)))
    if not found or found[0].label != "0001_baseline" or [s.version for s in found] != list(range(1, len(found) + 1)):
        raise StepError(f"{folder}: steps are numbered from 0001_baseline.py with none missing or repeated (found: "
                        f"{', '.join(s.label for s in found) or 'none'})")
    return tuple(found)


def _replacement(path: Path, source: str) -> tuple[str, str] | None:
    if "REPLACES" not in source:
        return None
    try:
        body = ast.parse(source, filename=str(path)).body
    except SyntaxError as error:
        raise StepError(f"{path}: its replacement declaration could not be read") from error
    assignment = next((node for node in body
                       if isinstance(node, ast.Assign) and len(node.targets) == 1
                       and isinstance(node.targets[0], ast.Name) and node.targets[0].id == "REPLACES"), None)
    if assignment is None:
        return None
    message = f"{path}: REPLACES must give the previous name and SHA-256 checksum"
    try:
        value = ast.literal_eval(assignment.value)
    except (ValueError, TypeError) as error:
        raise StepError(message) from error
    if not (isinstance(value, dict) and value.keys() == {"name", "checksum"}
            and isinstance(value["name"], str) and _NAME.fullmatch(value["name"])
            and isinstance(value["checksum"], str) and re.fullmatch(r"[a-f0-9]{64}", value["checksum"])):
        raise StepError(message)
    return value["name"], value["checksum"]


def _entry(step: Step, method: str) -> dict:
    return {"version": step.version, "name": step.name, "checksum": step.checksum, "method": method,
            "applied_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}


def _recorded(raw, store: str, where: str) -> list[dict]:
    """The steps a record holds, in order; StepError when it is not one this runner writes."""
    if not (isinstance(raw, dict) and raw.get("store") == store and isinstance(raw.get("steps"), list) and all(
            isinstance(r, dict) and r.get("version") == i and isinstance(r.get("name"), str)
            and isinstance(r.get("checksum"), str) for i, r in enumerate(raw["steps"], 1))
            and isinstance(raw.get("paths", []), list) and all(_inside(p) for p in raw.get("paths", []))):
        raise StepError(f"{where}: its record of the steps applied to it is not one this app writes; it is left as "
                        "it is")
    return list(raw["steps"])


def _pending(app: str, where: str, steps: Sequence[Step], recorded: list[dict]) -> list[Step]:
    """Normalize reissued entries and return the steps still needed. Refuse unrecognized steps."""
    for i, r in enumerate(recorded):
        s, label = steps[i] if i < len(steps) else None, f"{r['version']:04d}_{r['name']}"
        if s is None:
            raise StepError(f"{where} was brought up to date by a newer {app}: it has step {label}, which this {app} "
                            f"does not have. This {app} leaves it as it is: install that newer {app} again")
        previous = r["name"], r["checksum"]
        if previous == s.replaces:
            recorded[i] = {**r, "name": s.name, "checksum": s.checksum}
        elif previous != (s.name, s.checksum):
            raise StepError(f"{where} has step {label} ({r['checksum'][:12]}), not this {app}'s {s.label} "
                            f"({s.checksum[:12]}): another {app} wrote it. This {app} leaves it as it is: install the "
                            f"{app} that wrote it again (a released step never changes: a change to one is a new step)")
    return list(steps[len(recorded):])


# ------------------------------------------------------------------ files under the data directory
def upgrade(root: Path, stores: Sequence[Store], *, app: str, wait: float = 60, serve: bool = False) -> list[str]:
    """Bring each store of files under the data directory ``root`` up to date, in order: call before the app serves.
    Returns what was done, a line each, for the app to show. Raises StepError, with why and what to do, when they
    cannot be: then every store is as it was before. With ``serve`` (the app's server), this process then serves the
    data until it ends: meanwhile no other process applies steps to it, or serves it."""
    root, folder = Path(root), Path(root) / FOLDER
    _check(stores)
    steps = {s.name: load_steps(s.steps) for s in stores}
    with _locked(folder, wait):
        done = _recover(root, folder)
        todo = _todo(root, stores, steps, app)  # checked before anything changes: a store refused leaves every store
        if todo or serve:  # as it is
            _serving(folder, app, serve)
        if not todo:
            return done
        before = folder / "before"
        try:
            for s, _, _, paths, _ in todo:  # every store whole, before any step runs
                _back_up(root, s.name, paths, before)
            for s, recorded, pending, _, held in todo:
                if held:
                    for step in pending:
                        try:
                            step.run(root)
                        except Exception as e:
                            raise StepError(f"{app} could not bring its {s.name} data in {root} up to date: step "
                                            f"{step.label} failed ({type(e).__name__}: {e}). The data is as it was "
                                            f"before, which the {app} that wrote it still reads; report this") from e
                        recorded.append(_entry(step, "applied"))
                        done.append(f"{s.name}: {step.label} applied")
                else:
                    recorded += [_entry(step, "created") for step in pending]
                    done.append(f"{s.name}: new, at {pending[-1].label}")
                _write_json(folder / f"{s.name}.json", {"store": s.name, "paths": list(s.paths), "steps": recorded})
            committed = folder / f"done-{uuid.uuid4().hex[:8]}"
            os.replace(before, committed)  # from here the run is done
        except BaseException as e:
            try:
                left = _put_back(root, before)
            except (OSError, ValueError) as e2:
                raise StepError(f"the data in {root} was not brought up to date ({e}), and could not be put back as it "
                                f"was ({e2}): its copy from before is kept in {before}, and put back at the next "
                                "start") from e
            if not isinstance(e, Exception):
                raise
            why = str(e) if isinstance(e, StepError) else (f"the data in {root} was not brought up to date "
                                                           f"({type(e).__name__}: {e}): it is as it was before")
            raise StepError("; ".join([why, *left])) from e
        return done + _remove_copy(committed)


def pending(root: Path, stores: Sequence[Store], *, app: str) -> list[str]:
    """What ``upgrade`` would do in the data directory ``root``, a line each, changing nothing. Raises StepError, with
    why and what to do, when it would refuse the data."""
    root = Path(root)
    _check(stores)
    todo = _todo(root, stores, {s.name: load_steps(s.steps) for s in stores}, app)
    return ([f"an update of the data in {root} that did not finish is undone first"]
            if (root / FOLDER / "before").exists() else []) + [
        f"{s.name}: {', '.join(step.label for step in steps)}{'' if held else ' (new: recorded, not run)'}"
        for s, _, steps, _, held in todo]


def _todo(root: Path, stores: Sequence[Store], steps: dict, app: str) -> list[tuple]:
    """Each store with steps to apply: (store, the steps its record holds, those to apply, its paths, whether it holds
    data there); StepError when a store's data is refused."""
    folder, todo = root / FOLDER, []
    for s in stores:
        where, ledger = f"the {s.name} data in {root}", folder / f"{s.name}.json"
        raw = {"store": s.name, "steps": []}
        if ledger.exists():
            try:
                raw = json.loads(ledger.read_text(encoding="utf-8"))
            except (OSError, ValueError) as e:
                raise StepError(f"{where}: its record of steps ({ledger}) cannot be read ({e}); it is left as "
                                "it is") from e
        recorded = _recorded(raw, s.name, where)
        was = [p for p in raw.get("paths", []) if p not in s.paths]  # where its record keeps it, no longer named
        pending = _pending(app, where, steps[s.name], recorded)
        if not pending and (stale := [p for p in was if (root / p).exists()]):
            raise StepError(f"{where} holds data in {', '.join(stale)}, which this {app} does not keep it in, and "
                            "no step moves it from there: it is left as it is; report this")
        if pending:
            paths = [*s.paths, *was]
            held = any((root / p).exists() for p in paths)
            if held and (bad := _unmovable(root, paths)):
                raise StepError(f"{where}: {bad} is a link to data elsewhere (or on another drive than {folder}): its "
                                "steps would change data that cannot be set aside before they run, so a step that "
                                "failed could not be undone. It is left as it is, and so is every store: put that data "
                                f"in {root} itself, in place of the link (the data directory itself may be a link), "
                                "then start again")
            todo.append((s, recorded, pending, paths, held))
    return todo


def _unmovable(root: Path, paths: Sequence[str]) -> Path | None:
    """The first of a store's ``paths`` in ``root``, or of what they hold, that setting the store aside (moving it into
    the runner's folder) does not keep: a link (a symbolic link, a Windows junction or a drive mounted on a folder),
    whose steps change what it points to, or what is on another drive than that folder."""
    folder = root / FOLDER
    dev = (folder if folder.is_dir() else root).stat().st_dev
    todo = [root / p for p in paths if os.path.lexists(root / p)]
    while todo:
        p = todo.pop()
        st = os.lstat(p)
        junction = os.name == "nt" and st.st_reparse_tag == stat.IO_REPARSE_TAG_MOUNT_POINT  # a tag Windows alone has
        if stat.S_ISLNK(st.st_mode) or junction or st.st_dev != dev:
            return p
        if stat.S_ISDIR(st.st_mode):
            todo += p.iterdir()
    return None


def _check(stores: Sequence[Store]) -> None:
    seen: list[tuple[str, tuple[str, ...]]] = []
    for s in stores:
        if not _NAME.match(s.name) or any(s.name == other for other, _ in seen):
            raise StepError(f"store {s.name!r}: each store has a lowercase name of its own")
        if not s.paths:
            raise StepError(f"store {s.name}: a store of files names its paths in the data directory")
        for p in s.paths:
            if not _inside(p):
                raise StepError(f"store {s.name}: {p!r} is not a path inside the data directory")
            parts = PurePosixPath(p).parts
            for other, q in seen:
                if parts[:len(q)] == q or q[:len(parts)] == parts:
                    raise StepError(f"store {s.name}: {p} overlaps {'/'.join(q)} of store {other}: a path belongs to "
                                    "one store")
            seen.append((s.name, parts))


def _inside(p) -> bool:
    """Whether ``p`` is a relative path inside the data directory, written with ``/``, outside the runner's folder."""
    parts = PurePosixPath(p).parts if isinstance(p, str) else ()
    return bool(parts) and not (p.startswith("/") or "\\" in p or ":" in p or ".." in parts or parts[0] == FOLDER)


def _back_up(root: Path, name: str, paths: Sequence[str], before: Path) -> None:
    """Set a store's ``paths`` and record of steps aside in ``before/<name>``, whole before any of them changes: what a
    folder holds, and a file, is moved there, and a copy made in its place for the steps. A folder stays, with its
    access list, which the copies made in it take; what is set aside keeps its own."""
    rels = [*paths, f"{FOLDER}/{name}.json"]
    entry = before / f"{name}{PARTIAL}"
    entry.mkdir(parents=True)
    _write_json(entry / "paths.json", rels)  # first: from here on, what is set aside is put back
    for rel in rels:
        src, kept = root / rel, entry / "files" / rel
        if _folder(src):
            kept.mkdir(parents=True)
            moved = [(p, kept / p.name) for p in sorted(src.iterdir())]
        elif src.exists():
            kept.parent.mkdir(parents=True, exist_ok=True)
            moved = [(src, kept)]
        else:
            moved = []
        for p, k in moved:
            os.replace(p, k)
            if _folder(k):
                shutil.copytree(k, p, symlinks=True)
            else:
                shutil.copy2(k, p, follow_symlinks=False)
    os.replace(entry, before / name)


def _put_back(root: Path, before: Path) -> list[str]:
    """Put every store set aside in ``before`` back as it was, moving back what was moved aside, then remove what is
    left of the copy (``_remove_copy``). What the steps made goes first: a store's folder is emptied, never made again
    while it is there. A store only partly set aside (``PARTIAL``) has only that moved back. Done again, it does the
    same."""
    if not before.exists():
        return []
    said = []
    for entry in sorted(before.iterdir()):
        try:
            rels = json.loads((entry / "paths.json").read_text(encoding="utf-8"))
        except FileNotFoundError:
            continue  # nothing of it was set aside yet
        if not entry.name.endswith(PARTIAL):
            for rel in rels:
                target, kept = root / rel, entry / "files" / rel
                if _folder(kept) and _folder(target):
                    for p in sorted(target.iterdir()):
                        _remove(p)
                    continue
                _remove(target)
                if _folder(kept):  # a step removed the store's folder: the one made again has its parent's access
                    target.mkdir(parents=True)
                    said.append(f"{target}, which a step removed, was made again: it has the access of the folder it "
                                "is in, not its own as before")
            entry = entry.replace(entry.with_name(entry.name + PARTIAL))  # emptied: only what is set aside goes back
        for rel in rels:
            target, kept = root / rel, entry / "files" / rel
            back = [(k, target / k.name) for k in sorted(kept.iterdir())] if _folder(kept) else [(kept, target)]
            for k, t in back:
                if k.exists():
                    _remove(t)
                    t.parent.mkdir(parents=True, exist_ok=True)
                    os.replace(k, t)
    return said + _remove_copy(before)


def _folder(p: Path) -> bool:
    return p.is_dir() and not p.is_symlink()


def _remove(p: Path) -> None:
    if _folder(p):
        shutil.rmtree(p)
    elif p.exists() or p.is_symlink():
        p.unlink()


def _recover(root: Path, folder: Path) -> list[str]:
    """What a run that did not finish left: a finished run's copy removed, its changes undone."""
    done = []
    for left in sorted(folder.glob("done-*")):
        done += _remove_copy(left)
    if (folder / "before").exists():
        try:
            left = _put_back(root, folder / "before")
        except (OSError, ValueError) as e:
            raise StepError(f"an update of the data in {root} did not finish, and its changes could not be undone "
                            f"({e}): its copy from before is kept in {folder / 'before'}; start again") from e
        done += [f"an update of the data in {root} that did not finish was undone: it is as it was before it", *left]
    for tmp in folder.glob("*.tmp"):  # a record of steps whose writing the process ended in
        tmp.unlink()
    return done


def _remove_copy(path: Path) -> list[str]:
    """Remove a copy of the data, moved aside first (``done-*``): what is left of one whose removal stopped partway is
    removed at the next start, never put back."""
    try:
        if not path.name.startswith("done-"):
            path = path.replace(path.with_name(f"done-{uuid.uuid4().hex[:8]}"))
        shutil.rmtree(path)
        return []
    except OSError as e:
        return [f"the copy of the data from before its update could not be removed ({e}): {path} is removed at the "
                "next start"]


def _write_json(path: Path, obj) -> None:
    tmp = path.with_name(f"{path.name}.{uuid.uuid4().hex[:8]}.tmp")
    tmp.write_text(json.dumps(obj, indent=1), encoding="utf-8")
    os.replace(tmp, path)


_SERVING: dict[str, int] = {}  # the data this process serves: its data-steps/serving, held open until the process ends


def _serving(folder: Path, app: str, serve: bool) -> None:
    """Refuse while another process serves the data (it holds ``folder/serving``); with ``serve``, serve it: hold that
    lock until this process ends, however it ends."""
    path = folder / "serving"
    if str(path.resolve()) in _SERVING or not (serve or path.exists()):
        return  # this process serves it, or none ever did
    fd = os.open(path, os.O_RDWR | os.O_CREAT)
    if not _lock(fd, True):
        os.close(fd)
        raise StepError(f"{app} serves the data in {folder.parent} now (another process holds {path}): nothing was "
                        f"changed. Stop it, then start again")
    if serve:
        _SERVING[str(path.resolve())] = fd
    else:
        _lock(fd, False)
        os.close(fd)


@contextmanager
def _locked(folder: Path, wait: float):
    """``folder``'s lock, held by one process at a time (released when the process ends, however it ends)."""
    folder.mkdir(parents=True, exist_ok=True)
    fd = os.open(folder / "lock", os.O_RDWR | os.O_CREAT)
    try:
        deadline = time.monotonic() + wait
        while not _lock(fd, True):
            if time.monotonic() >= deadline:
                raise StepError(f"another process is bringing the data in {folder.parent} up to date now (it holds "
                                f"{folder / 'lock'}): nothing was changed; start again once it has finished")
            time.sleep(0.1)
        try:
            yield
        finally:
            _lock(fd, False)
    finally:
        os.close(fd)


def _lock(fd: int, take: bool) -> bool:
    try:
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(fd, msvcrt.LK_NBLCK if take else msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            fcntl.flock(fd, (fcntl.LOCK_EX | fcntl.LOCK_NB) if take else fcntl.LOCK_UN)
        return True
    except OSError:
        if not take:
            raise
        return False


# ------------------------------------------------------------------ documents held elsewhere
def stamp(store: Store, doc: dict) -> dict:
    """``doc``, which the app makes now in today's shape, with every step of ``store`` recorded in it (``created``)."""
    doc[KEY] = {"store": store.name, "steps": [_entry(s, "created") for s in load_steps(store.steps)]}
    return doc


def upgrade_document(store: Store, doc: dict, *, app: str, where: str) -> tuple[dict, list[str]]:
    """``doc``, a JSON object as it was read (``where`` names it), brought up to date: a copy with the steps of
    ``store`` it lacks applied in order and recorded in it, and those steps' labels; ``doc`` itself, and [], when it
    lacks none. Raises StepError, with why and what to do, when it cannot be: ``doc`` is left as it is."""
    where = f"{where} ({store.name})"
    if not isinstance(doc, dict):
        raise StepError(f"{where} is not a JSON object; it is left as it is")
    original = doc.get(KEY, {"store": store.name, "steps": []})
    recorded = _recorded(original, store.name, where)
    pending = _pending(app, where, load_steps(store.steps), recorded)
    if not pending and recorded == original["steps"]:
        return doc, []
    out = copy.deepcopy(doc)
    for step in pending:
        try:
            step.run(out)
        except Exception as e:
            raise StepError(f"{app} could not bring {where} up to date: step {step.label} failed ({type(e).__name__}: "
                            f"{e}). It is left as it was, which the {app} that wrote it still reads; report "
                            "this") from e
    out[KEY] = {"store": store.name, "steps": [*recorded, *(_entry(s, "applied") for s in pending)]}
    return out, [s.label for s in pending]
