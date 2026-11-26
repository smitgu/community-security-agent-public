"""The local trial's launcher record, wait, stop and restart: standard library only.

A trial has no platform, so it needs none of the update or Gateway modules (team_updates.py, shared_services.py,
app_restart.py). They keep the connected app's Launched, stop_app and start_again; this file does the same for a trial
and nothing else, in the same shape: the launcher records itself in <data>/start/launcher.json, `start.py --stop` asks
it to stop through <data>/start/stop.json, and `start.py --restart` starts it again from that record.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

FINISHING = "finishing.json"  # in <data>/start: left by a connected stop; a trial's launcher removes it as well


def read_json(path) -> dict:
    for attempt in range(20):  # on Windows a replace under way (atomic_json) refuses a reader for a moment
        try:
            value = json.loads(Path(path).read_text(encoding="utf-8"))
            return value if isinstance(value, dict) else {}
        except PermissionError:
            if attempt == 19:
                return {}
            time.sleep(0.05)
        except (OSError, ValueError):
            return {}
    return {}


def atomic_json(path, value) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(dir=path.parent, prefix=".update-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as out:
            json.dump(value, out, ensure_ascii=False)
        for attempt in range(20):  # on Windows a reader that holds the file open refuses the replace for a moment
            try:
                os.replace(name, path)
                break
            except PermissionError:
                if attempt == 19:
                    raise
                time.sleep(0.05)
    finally:
        if os.path.exists(name):
            os.unlink(name)


def process_alive(pid) -> bool:
    try:
        pid = int(pid)
    except (TypeError, ValueError, OverflowError):
        return False
    if pid <= 0:
        return False
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.OpenProcess.restype = wintypes.HANDLE
        kernel.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        handle = kernel.OpenProcess(0x1000, False, pid)
        if not handle:
            return False
        try:
            code = wintypes.DWORD()
            kernel.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
            return bool(kernel.GetExitCodeProcess(handle, ctypes.byref(code))) and code.value == 259
        finally:
            kernel.CloseHandle.argtypes = [wintypes.HANDLE]
            kernel.CloseHandle(handle)
    if sys.platform.startswith("linux"):
        try:
            stat = Path(f"/proc/{pid}/stat").read_bytes()
        except OSError:
            pass
        else:
            # The process name can contain parentheses. Its state follows the last one.
            state = stat.rpartition(b")")[2].split(maxsplit=1)
            if state and state[0] in (b"Z", b"X"):
                return False
    try:
        os.kill(pid, 0)
        return True
    except (OSError, OverflowError):
        return False


def _remove(path: Path) -> None:
    """Remove ``path``. On Windows a reader that holds it open (the launcher looks at stop.json several times a second)
    refuses that for a moment."""
    for _ in range(20):
        try:
            path.unlink(missing_ok=True)
            return
        except PermissionError:
            time.sleep(0.05)


def runs_app(folder: Path, pid: int) -> bool:
    """Whether the launcher of process ``pid`` still runs the trial."""
    return process_alive(pid) and read_json(Path(folder) / "launcher.json").get("pid") == pid


class TrialLaunched:
    """The trial launcher's side: it records itself, and tells when start.py --stop asked it to stop."""

    def __init__(self, data: Path, argv: list[str] | None = None) -> None:
        folder = Path(data) / "start"
        self.asked = folder / "stop.json"
        for left in (self.asked, folder / FINISHING):  # what a stop that went wrong left asks nothing of this start
            _remove(left)
        atomic_json(folder / "launcher.json", {"pid": os.getpid(), "started": time.time(), "program": None,
                                               "argv": list(sys.argv[1:] if argv is None else argv)})

    def stop_asked(self, watched) -> bool:
        """Whether --stop asked this launcher to stop. A stop whose process ended without asking that (it was
        cancelled) is forgotten. ``watched`` is kept for the connected launcher's shape: a trial drains nothing."""
        asked = read_json(self.asked)
        if not asked or asked.get("now"):
            return bool(asked)
        if not process_alive(asked.get("pid", 0)):
            _remove(self.asked)
            return False
        return any(not c.running() for c in watched)


def stop(data: Path, say, *, server_busy, wait: float = 60) -> int:
    """Ask only this trial's recorded launcher to stop its children; never drain a shared Gateway. ``server_busy``
    tells whether something else listens on the trial's server port."""
    folder = Path(data) / "start"
    pid = read_json(folder / "launcher.json").get("pid")
    if not pid or not runs_app(folder, pid):
        say("No local trial started from this data folder is running.")
        return 1 if server_busy() else 0
    atomic_json(folder / "stop.json", {"pid": os.getpid(), "now": True})
    deadline = time.monotonic() + wait
    while runs_app(folder, pid):
        if time.monotonic() >= deadline:
            say("Orrery has not stopped: press Ctrl+C in its window, or close that window.")
            return 1
        time.sleep(0.2)
    say("Orrery stopped.")
    return 0


def start_again(*, name: str, data: Path, start_py: Path, say=print, wait: float = 540) -> int:
    """start.py --restart: start the trial again without opening a browser, in a console window of its own, minimized
    (Windows), or in the background (macOS, Linux: its lines in <data>/logs/restart.log); then wait until it runs, that
    is until its launcher records itself. Its saved backend and harness give the rest: nothing is kept from the last
    start's options. Nothing while it runs."""
    record = Path(data) / "start" / "launcher.json"
    last = read_json(record)
    if last.get("pid") and process_alive(last["pid"]):
        say(f"{name} runs (start.py, process {last['pid']}): nothing to start.")
        return 0
    # the base interpreter, as a person's own `python start.py`: a launcher run from the app's virtual environment would
    # hold its files while a later update makes it again
    command = [getattr(sys, "_base_executable", sys.executable), str(start_py), "--no-browser"]
    began = time.time()
    say(f"Starting {name} again: {subprocess.list2cmdline(command)}")
    if os.name == "nt":
        # Ctrl+C in that window stops it, as in a terminal: the app's server runs in a process group of its own, which
        # turns Ctrl+C off there, and every program it starts inherits that
        import ctypes
        ctypes.windll.kernel32.SetConsoleCtrlHandler(None, False)
        shown = subprocess.STARTUPINFO()
        shown.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        shown.wShowWindow = 7  # SW_SHOWMINNOACTIVE: in the taskbar, and the page stays in front
        process = subprocess.Popen(command, cwd=str(Path(start_py).parent), startupinfo=shown,
                                   creationflags=subprocess.CREATE_NEW_CONSOLE)
    else:
        log = Path(data) / "logs" / "restart.log"
        log.parent.mkdir(parents=True, exist_ok=True)
        with log.open("ab") as out:
            process = subprocess.Popen(command, cwd=str(Path(start_py).parent), stdin=subprocess.DEVNULL, stdout=out,
                                       stderr=subprocess.STDOUT, start_new_session=True)
    deadline = time.monotonic() + wait
    while time.monotonic() < deadline:
        now = read_json(record)
        if now.get("started", 0) >= began and process_alive(now.get("pid", 0)):
            say(f"{name} runs again.")
            return 0
        if process.poll() is not None:
            say(f"{name}'s start.py ended (exit code {process.returncode}) before {name} ran: its lines say why.")
            return 1
        time.sleep(1)
    say(f"{name} did not start within {int(wait // 60)} minutes: see its window or its logs.")
    return 1
