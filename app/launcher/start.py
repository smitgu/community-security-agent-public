"""Start Orrery from the repository root. Use --check to see the startup steps before running them."""
from __future__ import annotations

import argparse
import contextlib
import hashlib
import importlib.util
import json
import os
import platform as platform  # also used by the shared launcher helpers
import re
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

REPO = Path(__file__).resolve().parents[2]
APP = REPO / "app"
WEB_DIR = APP / "web"
SCRIPTS = APP / "launcher" / "scripts"
SERVER = APP / "server"
# what this script installed or wrote, with the inputs' hashes: in the data folder, under start/ (see data_dir)

MIN_PYTHON = (3, 13)
# app/web: Vite 8 needs Node ^20.19.0 || >=22.12.0, and Vitest 5, which runs its tests, ^22.12.0 || ^24 || >=26
NODE_OK = (((22, 12), (23, 0)), ((24, 0), (25, 0)), ((26, 0), None))
NODE_TEXT = "22.12+ (22, 24, or 26 and later)"

ORRERY_URL = "http://127.0.0.1:8787"
WEB_URL = "http://localhost:5173"
READY_TIMEOUT = {"orrery": 300, "web": 120}
# what this window calls what it starts and waits for
PLAIN = {"orrery": "Orrery's server", "web": "Orrery's web app"}


# ------------------------------------------------------------------ the operating system
def exit_code(rc: int | None) -> int | None:
    """An exit code as the program meant it: Windows reports a negative code as a large unsigned number."""
    return rc - 2 ** 32 if rc is not None and rc >= 2 ** 31 else rc


def python_cmd() -> str:
    return "python" if os_kind() == "windows" else "python3"


def venv_python(root: Path) -> Path:
    return root / ".venv" / ("Scripts/python.exe" if os_kind() == "windows" else "bin/python")


def rel(p: Path) -> str:
    try:
        return Path(p).resolve().relative_to(REPO).as_posix()
    except ValueError:
        return str(p)


def data_dir(environ=os.environ) -> Path:
    """ORRERY_DATA_DIR; else an existing demo/.data (kept where it is); else .data (scripts/data_location.py)."""
    return _data_location.data_dir(environ, REPO)


def stamps_dir(environ=os.environ) -> Path:
    return data_dir(environ) / "start"


# ------------------------------------------------------------------ hints, per operating system
# This is said before the integration is loaded and works on any Python.
def python_hint(version: tuple) -> str:
    have = ".".join(map(str, version[:3]))
    k = os_kind()
    if k == "windows":
        how = ("Install Python 3.13 or newer from https://www.python.org/downloads/ (or: winget install "
               "Python.Python.3.13), open a new terminal and run: py -3.13 start.py\n"
               "If `python` opens the Microsoft Store or says it was not found, turn off its App execution alias "
               "(Settings > Apps > Advanced app settings > App execution aliases).")
    elif k == "macos":
        how = "Install it with: brew install python@3.13 (or from https://www.python.org/downloads/), then run: python3.13 start.py"
    else:
        how = ("Install Python 3.13, for example with uv (https://docs.astral.sh/uv/): "
               "uv python install 3.13, then run: uv run --python 3.13 start.py")
    return f"Orrery needs Python {MIN_PYTHON[0]}.{MIN_PYTHON[1]} or newer; this is Python {have}.\n{how}"


# ------------------------------------------------------------------ what is already done
def sha256_file(p: Path) -> str | None:
    try:
        return hashlib.sha256(Path(p).read_bytes()).hexdigest()
    except OSError:
        return None


def read_stamp(name: str, stamps: Path | None = None) -> dict:
    try:
        return json.loads(((stamps or stamps_dir()) / f"{name}.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def write_stamp(name: str, data: dict, stamps: Path | None = None) -> None:
    stamps = stamps or stamps_dir()
    stamps.mkdir(parents=True, exist_ok=True)
    body = {**data, "at": time.strftime("%Y-%m-%dT%H:%M:%S%z")}
    (stamps / f"{name}.json").write_text(json.dumps(body, indent=1, sort_keys=True), encoding="utf-8")


def python_env_reason(repo: Path = REPO, stamps: Path | None = None) -> str | None:
    """Why Orrery's Python packages must be installed (None: installed, pyproject.toml unchanged)."""
    if not venv_python(repo).exists():
        return "there is no .venv yet"
    s = read_stamp("python-env", stamps)
    if not s:
        return "start.py has not installed into .venv yet"
    if s.get("pyproject_sha256") != sha256_file(repo / "pyproject.toml"):
        return "pyproject.toml changed since the last install"
    return None


def web_env_reason(web: Path = WEB_DIR, stamps: Path | None = None) -> str | None:
    """Why the web app's packages must be installed (None: installed, package-lock.json unchanged)."""
    if not (web / "node_modules").is_dir():
        return "app/web/node_modules does not exist yet"
    s = read_stamp("web-env", stamps)
    if not s:
        return "start.py has not installed the web packages yet"
    if s.get("package_lock_sha256") != sha256_file(web / "package-lock.json"):
        return "app/web/package-lock.json changed since the last install"
    return None


def identity_reason(data: Path) -> str | None:
    return report().identity_reason(data, rel)


def venv_version(repo: Path = REPO) -> tuple | None:
    """The Python version .venv was made with (from its pyvenv.cfg)."""
    try:
        text = (repo / ".venv" / "pyvenv.cfg").read_text(encoding="utf-8")
    except OSError:
        return None
    m = re.search(r"^\s*version(?:_info)?\s*=\s*(\d+)\.(\d+)", text, re.MULTILINE)
    return (int(m.group(1)), int(m.group(2))) if m else None


def can_make_venv() -> bool:
    return importlib.util.find_spec("venv") is not None and importlib.util.find_spec("ensurepip") is not None


# ------------------------------------------------------------------ integration modules
def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod  # dataclasses look their module up
    spec.loader.exec_module(mod)
    return mod

_data_location = _load("orrery_data_location", SCRIPTS / "data_location.py")  # the data folder's one rule
_trial = _load("orrery_start_trial", SCRIPTS / "start_trial.py")
_trial_launcher = _load("orrery_trial_launcher", SCRIPTS / "trial_launcher.py")
local_report = _load("orrery_local_start_report", SCRIPTS / "local_start_report.py")
_platform = _load("orrery_platform", SERVER / "orrery" / "platform.py")
os_kind, browser_possible = _trial.os_kind, _trial.browser_possible

def _platform_script(name: str):
    integration = _platform.find_integration(REPO)
    if integration is None:
        raise ValueError(_trial.NO_INTEGRATION)
    module, path = integration.launch_script(name)
    return sys.modules.get(module) or _load(module, path)


def program():
    """Load the integration's program discovery support."""
    return _platform_script("program")


def versions():
    """Load the integration's version rules on the platform launch path."""
    integration = _platform.find_integration(REPO)
    if integration is None:
        raise ValueError(_trial.NO_INTEGRATION)
    return integration.version_module()


def checkout_version(root: Path) -> str | None:
    """The version of the integration checkout at ``root``."""
    return versions().project_version(Path(root) / "pyproject.toml")


# ------------------------------------------------------------------ versions
def parse_version(text: str | None) -> tuple | None:
    m = re.search(r"(\d+)\.(\d+)(?:\.(\d+))?", text or "")
    return tuple(int(x or 0) for x in m.groups()) if m else None


def node_ok(version: tuple | None) -> bool:
    if not version:
        return False
    for low, high in NODE_OK:
        if version[:2] >= low and (high is None or version[:2] < high):
            return True
    return False


def _run(cmd: list[str], timeout: float = 20) -> subprocess.CompletedProcess | None:
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, encoding="utf-8", errors="replace",
                              stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired):
        return None


def find_npm() -> str | None:
    return (shutil.which("npm.cmd") if os_kind() == "windows" else None) or shutil.which("npm")


# ------------------------------------------------------------------ ports and the services on them
_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))  # never through a proxy: all of these are local


def listening(port: int, timeout: float = 0.4) -> str | None:
    """The loopback address something accepts connections on at ``port`` (IPv4 first), or None."""
    for host in ("127.0.0.1", "::1"):
        try:
            with socket.create_connection((host, port), timeout=timeout):
                return host
        except OSError:
            continue
    return None


def probe(url: str, timeout: float = 5.0) -> tuple[int, str] | None:
    try:
        with _OPENER.open(url, timeout=timeout) as r:
            return r.status, r.read(65536).decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        try:
            body = e.read(4096).decode("utf-8", "replace")
        except Exception:  # noqa: BLE001
            body = ""
        return e.code, body
    except Exception:  # noqa: BLE001 - refused, timed out, reset: no answer
        return None


def _json(body: str) -> dict:
    try:
        d = json.loads(body)
    except ValueError:
        return {}
    return d if isinstance(d, dict) else {}


def is_orrery(status: int, body: str, *, trial: bool = False) -> bool:
    response = _json(body)
    if status != 200 or "chain" not in response:
        return False
    health = response.get("backend")
    if "backend" not in response and not trial:
        integration = _platform.find_integration(REPO)
        read_legacy = getattr(integration, "legacy_health_readiness", None)
        if read_legacy is not None:
            health = read_legacy(response)
    if not isinstance(health, dict):
        return False
    local = health.get("state") == "trial"
    return local == trial and (not trial or health.get("ok") is True)


def is_web(status: int, body: str) -> bool:
    return local_report.is_web(status, body)


@dataclass
class Service:
    name: str
    label: str
    url: str  # its health URL
    identify: object  # (status, body) -> bool
    starting: object = None  # (status, body) -> bool: the service itself, saying it is starting

    @property
    def port(self) -> int:
        u = urlsplit(self.url)
        return u.port or (443 if u.scheme == "https" else 80)

    @property
    def local(self) -> bool:
        return (urlsplit(self.url).hostname or "") in ("localhost", "127.0.0.1", "::1")


def services(issuer: str, gateway: str) -> dict[str, Service]:
    return team_launcher().services(sys.modules[__name__], issuer, gateway)


def _at(url: str, host: str) -> str:
    u = urlsplit(url)
    h = f"[{host}]" if ":" in host else host
    return urlunsplit((u.scheme, f"{h}:{u.port}" if u.port else h, u.path, u.query, u.fragment))


def look(svc: Service) -> tuple[bool, tuple[int, str] | None]:
    """(something listens on the service's port, its health URL's answer). A local URL is asked on the loopback
    address that listens, so that a name resolving to two addresses costs no wait on the silent one."""
    if not svc.local:
        a = probe(svc.url)
        return a is not None, a
    host = listening(svc.port)
    if host is None:
        return False, None
    return True, probe(_at(svc.url, host))


def classify(listens: bool, answer: tuple[int, str] | None, identify, starting=None) -> str:
    """'expected' (it answers), 'starting' (it says so: ``starting``), 'free' (nothing listens) or 'other' (another)."""
    if answer is not None and identify(*answer):
        return "expected"
    if answer is not None and starting is not None and starting(*answer):
        return "starting"
    return "other" if listens or answer is not None else "free"


def ready(svc: Service) -> bool:
    listens, answer = look(svc)
    return classify(listens, answer, svc.identify) == "expected"


# ------------------------------------------------------------------ starting and stopping processes
_windows_processes = _load("orrery_windows_processes", SCRIPTS / "windows_processes.py")
WinJob = _windows_processes.WinJob
_console = _load("orrery_start_console", SCRIPTS / "start_console.py")  # this window, start.log and each child's log
Console = _console.Console


def spawn(cmd: list[str], *, cwd: Path, env: dict) -> tuple[subprocess.Popen, WinJob | None]:
    """Start a child whose whole process tree can be stopped together."""
    if os_kind() == "windows":
        return _windows_processes.spawn(cmd, cwd=cwd, env=env, job_type=WinJob)
    return subprocess.Popen(cmd, cwd=str(cwd), env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, start_new_session=True), None


def stop_tree(proc, job: WinJob | None = None, grace: float = 5.0) -> None:
    """Stop a child this script started and every process under it, and nothing else.

    Windows: its job object, which holds every process under it, also those whose parent already exited, but not the
    update worker, which left it to stop Orrery and start it again (``taskkill /T`` follows parents, and would end
    it). POSIX: SIGTERM to the child's process group (its own session), then SIGKILL to whatever of the group is left
    after ``grace`` seconds."""
    if os_kind() == "windows":
        if job is not None:
            job.terminate()
        try:
            proc.wait(timeout=grace)
        except subprocess.TimeoutExpired:
            proc.kill()
        return
    pgid = proc.pid  # start_new_session: the child leads its own process group
    with contextlib.suppress(ProcessLookupError, PermissionError):
        os.killpg(pgid, signal.SIGTERM)
    deadline = time.monotonic() + grace
    while True:
        proc.poll()
        try:
            os.killpg(pgid, 0)
        except (ProcessLookupError, PermissionError):
            break  # nothing of the group is left
        if time.monotonic() >= deadline:
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.killpg(pgid, getattr(signal, "SIGKILL", 9))
            break
        time.sleep(0.1)
    with contextlib.suppress(subprocess.TimeoutExpired):
        proc.wait(timeout=grace)


class Child:
    """A process this script started, its output kept in full in its own log (this start's alone: ``set_aside``), or
    in start.log with ``[name]`` in front."""

    def __init__(self, name: str, cmd: list[str], *, cwd: Path, env: dict, console: Console, log: Path | None):
        self.name, self.console, self.log = name, console, log
        if log and (held := _console.set_aside(log)):
            console.note(f"[start] {held}: its last start's lines are not kept.")
        self.proc, self.job = spawn(cmd, cwd=cwd, env=env)
        self.thread = threading.Thread(target=self._pump, daemon=True)
        self.thread.start()

    def _pump(self) -> None:
        f = open(self.log, "wb") if self.log else None
        try:
            for raw in iter(self.proc.stdout.readline, b""):
                if f:
                    f.write(raw)
                    f.flush()
                else:
                    text = raw.decode("utf-8", "replace").rstrip("\r\n")
                    self.console.note(f"[{self.name}] {text.rsplit(chr(13), 1)[-1]}")
        except (OSError, ValueError):
            pass
        finally:
            if f:
                f.close()

    def running(self) -> bool:
        return self.proc.poll() is None

    def stop(self) -> None:
        stop_tree(self.proc, self.job)


class StepFailed(RuntimeError):
    pass


class Stop(Exception):
    """The terminal closed or this script was asked to end (SIGTERM, SIGHUP)."""


# ------------------------------------------------------------------ the state, the checks and the plan
@dataclass
class Check:
    status: str  # ok | warn | fail | skip
    title: str
    fix: str = ""
    said: str = ""  # a warning's or failure's plain words for the window, its title and fix going to start.log


@dataclass
class SetupState:
    data: Path
    python_env: str | None
    web_env: str | None
    node: tuple | None = None
    npm: str | None = None
    npm_version: str | None = None
    venv_made_with: tuple | None = None


def inspect(args, environ=os.environ):
    return team_launcher().inspect_platform(sys.modules[__name__], args, environ)


def ask_installation(st, environ=os.environ, run=None) -> None:
    team_launcher().ask_installation(sys.modules[__name__], st, environ, run)


def run_checks(st, *, fetch: bool = False, setup_only: bool = False, update: bool = False,
               moved_ok: bool = False, trial: bool = False) -> list[Check]:
    out: list[Check] = []
    py, exe, S = sys.version_info, sys.executable, _trial if trial else updater("shared_services")
    need = f"{MIN_PYTHON[0]}.{MIN_PYTHON[1]}"
    if py[:2] < MIN_PYTHON:
        out.append(Check("fail", f"Python {py[0]}.{py[1]}", python_hint(tuple(py)), S.setup_said("Orrery", "python", need=need)))
    elif os_kind() == "windows" and "WindowsApps" in exe:
        out.append(Check("warn", f"Python {py[0]}.{py[1]}.{py[2]} from the Microsoft Store ({exe})",
                         "It usually works. If creating .venv fails, install Python from https://www.python.org/downloads/ "
                         "and run again with: py start.py", "This Python comes from the Microsoft Store: it usually works. "
                         "If setting up fails, install Python from python.org and start Orrery with it (start.log says how)."))
    else:
        out.append(Check("ok", f"Python {py[0]}.{py[1]}.{py[2]} ({exe})"))
    if st.venv_made_with and st.venv_made_with < MIN_PYTHON:
        out.append(Check("fail", f".venv was made with Python {st.venv_made_with[0]}.{st.venv_made_with[1]}",
                         f"Orrery needs {need}+: delete .venv and run again (it is made anew).", S.setup_said("Orrery", "venv_old")))
    elif not venv_python(REPO).exists() and not can_make_venv():
        out.append(Check("fail", "this Python cannot create .venv", local_report.venv_module_hint(os_kind()),
                         S.setup_said("Orrery", "venv_cannot")))

    if trial:
        out.append(_trial.node_check(sys.modules[__name__], st))
    elif not node_ok(st.node) or not st.npm:
        out.append(Check("fail", "Node.js " + (".".join(map(str, st.node)) if st.node else "not found"),
                         local_report.node_hint(".".join(map(str, st.node)) if st.node and not node_ok(st.node) else None,
                                            os_kind(), NODE_TEXT), S.setup_said("Orrery", "node", need=NODE_TEXT)))
    else:
        out.append(Check("ok", f"Node.js {'.'.join(map(str, st.node))}, npm {st.npm_version or '?'}"))

    if trial:
        return out  # the local trial needs only Orrery's Python and web dependencies
    out += team_launcher().platform_checks(sys.modules[__name__], st, fetch=fetch, setup_only=setup_only,
                                           update=update, moved_ok=moved_ok)
    return out


def report():
    """Load the integration's startup report."""
    return _platform_script("report")


def make_plan(st, **options):
    return team_launcher().make_plan(sys.modules[__name__], st, **options)


def ready_block(data: Path, st=None, **details):
    return team_launcher().ready_block(sys.modules[__name__], data, st, **details)


# ------------------------------------------------------------------ doing it
class Launcher:
    def __init__(self, st, console: Console, *, platform=None) -> None:
        self.st, self.console, self.platform = st, console, platform
        self.children: list[Child] = []  # only what this script started; nothing else is ever stopped
        self.logs = st.data / "logs"
        self.vpy = str(venv_python(REPO))
        # The children use the data folder this launcher chose, by the same rule (data_dir), whichever it is.
        self.env = {**os.environ, "PYTHONUNBUFFERED": "1", "PYTHONIOENCODING": "utf-8", "ORRERY_DATA_DIR": str(st.data)}
        if self.platform:
            self.platform.init_runtime(sys.modules[__name__], self)

    def say(self, text: str) -> None:  # in this window, in plain words, fitted to it
        self.console.say(_console.fit(text))

    def note(self, text: str) -> None:  # in start.log alone
        self.console.note(f"[start] {text}")

    def call(self, name: str, cmd: list[str], *, cwd: Path | str = REPO, env: dict | None = None) -> int:
        """Run ``cmd`` to its end, its output in start.log with [name] in front; its exit code."""
        c = Child(name, cmd, cwd=cwd, env=env or self.env, console=self.console, log=None)
        try:
            rc = c.proc.wait()
            c.thread.join(timeout=5)
        finally:
            c.stop()  # also whatever it left behind
        return rc

    def step(self, name: str, cmd: list[str], fail: str, cwd: Path = REPO, doing: str = "") -> None:
        """Run a step, saying ``doing`` here, if anything; its command and output go to start.log. ``fail``: what to
        say here when it fails, which the log's place follows."""
        if doing:
            self.say(doing)
        self.note(f"{name}: {' '.join(_short(c) for c in cmd)}")
        if (rc := self.call(name, cmd, cwd=cwd)) != 0:
            self.note(f"{name} ended with exit code {exit_code(rc)}")
            raise StepFailed(f"{fail} The details are in {self.logs / 'start.log'}.")

    def setup(self, *, setup_only: bool) -> None:
        self.platform.setup_runtime(sys.modules[__name__], self, setup_only=setup_only)

    def packages(self, st) -> None:
        """Orrery's Python packages and its web app's, when they changed."""
        if st.python_env:
            if not venv_python(REPO).exists():
                self.step("venv", [sys.executable, "-m", "venv", str(REPO / ".venv")], local_report.venv_module_hint(
                          os_kind()), doing="Preparing Orrery's Python environment ...")
            self.step("pip", [self.vpy, "-m", "pip", "install", "--progress-bar", "off", "-e", ".[demo,test]"],
                      "Installing Orrery's Python packages failed. Check the network, then start Orrery again.",
                      doing="Installing Orrery's Python packages; this takes a few minutes ...")
            write_stamp("python-env", {"pyproject_sha256": sha256_file(REPO / "pyproject.toml"),
                                       "python": ".".join(map(str, venv_version() or ()))})
        if st.web_env:
            self.step("npm", [st.npm, "install", "--no-audit", "--no-fund", *local_report.npm_platform()],
                      "Installing the web app's packages failed. Check the network, then start Orrery again.",
                      cwd=WEB_DIR, doing="Installing the web app's packages; this takes a few minutes ...")
            write_stamp("web-env", {"package_lock_sha256": sha256_file(WEB_DIR / "package-lock.json"),
                                    "node": ".".join(map(str, st.node or ()))})

    def sign_in_setup(self, setup_only: bool) -> None:
        self.platform.sign_in_setup(sys.modules[__name__], self, setup_only)

    def start(self, name: str, cmd: list[str], env: dict | None = None, cwd: Path = REPO) -> Child:
        self.note(f"starting {name}: {' '.join(_short(c) for c in cmd)}")
        c = Child(name, cmd, cwd=cwd, env=env or self.env, console=self.console, log=self.logs / f"{name}.log")
        self.children.append(c)
        return c

    def service_name(self, name: str) -> str:
        return PLAIN[name] if name in PLAIN else self.platform.service_name(name)

    def wait_ready(self, svc: Service, timeout: float) -> None:
        label = self.service_name(svc.name)
        t0 = time.monotonic()
        note = t0 + 30
        while not ready(svc):
            if ended := self.ended():
                raise StepFailed(f"{ended}, so Orrery did not start.")
            now = time.monotonic()
            if now - t0 > timeout:
                log = self.platform.service_log(self, svc) if self.platform else self.logs / f"{svc.name}.log"
                raise StepFailed(f"{label[0].upper()}{label[1:]} did not start within "
                                 f"{int(timeout) // 60} minutes. The details are in {log or self.logs}.")
            if now > note:
                doing = self.platform.starting_details(sys.modules[__name__], svc) if self.platform and svc.starting else None
                self.note(f"still waiting for {svc.label} ({int(now - t0)} s)" + (f": it is starting{doing}" if doing
                                                                                else ""))
                self.say(f"Still waiting for {label} ({int(now - t0)} s) ...")
                note = now + 30
            time.sleep(1)
        self.note(f"{svc.label} answers at {svc.url}")

    def ended(self) -> str | None:
        """Describe any stopped child and name its log."""
        c = next((c for c in self.running_children() if not c.running()), None)
        if c in self.children:
            self.note(f"{c.name} ended with exit code {exit_code(c.proc.returncode)}")
        if c:
            name = self.service_name(c.name)
            return f"{name[0].upper()}{name[1:]} has stopped" + (f" (the details are in {c.log})" if c.log else "")
        return None

    def use_gateway(self, svc: Service) -> None:
        self.platform.use_gateway(sys.modules[__name__], self, svc)

    def run(self, *, browser: bool) -> int:
        return self.platform.run_platform(sys.modules[__name__], self, browser=browser)

    def running_children(self):
        return [*self.children, *self.platform.shared_children(self)] if self.platform else self.children

    def wait_for_stop(self, launched=None) -> int:
        """Keep the owned services up until the launcher is asked to stop or a service exits."""
        if launched is None:
            launched = self.platform.recorded_launcher(sys.modules[__name__], self)
        while not launched.stop_asked(self.running_children()):
            if ended := self.ended():
                self.say(f"{ended}, so Orrery stops too.")
                return 1
            time.sleep(0.5)
        self.note("Asked to stop (start.py --stop, as Update and restart and Restart do).")
        return 0

    def stop_all(self) -> None:
        stopping = list(reversed(self.children))
        self.children.clear()
        if stopping:
            self.say("Stopping Orrery ...")
            self.note("stopping " + ", ".join(c.name for c in stopping))
            for c in stopping:
                try:
                    c.stop()
                except Exception as e:  # noqa: BLE001 - stop the others anyway
                    self.note(f"could not stop {c.name}: {e}")
            self.say("Orrery has stopped.")
        if self.platform:
            self.platform.stop_runtime(sys.modules[__name__], self, stopped_children=bool(stopping))


def _short(arg: str) -> str:
    p = Path(arg)
    if p.is_absolute():
        try:
            return p.relative_to(REPO).as_posix()
        except ValueError:
            return p.name if arg == sys.executable or p.name.lower().startswith(("python", "npm")) else arg
    return arg


def updater(name: str | None = None):
    """Load the integration updater or a shared service helper when the launcher needs it."""
    for plain in ("team_updates", "shared_services"):  # which they import by name
        _platform_script(plain)
    return _platform_script(name or "update")


def local():
    """Load the integration's local Gateway launcher."""
    return _platform_script("local")


def team_launcher():
    integration = _platform.find_integration(REPO)
    if integration is None:
        raise ValueError(_trial.NO_INTEGRATION)
    return integration.launcher()


def run_update(args, console: Console, *, include_app: bool, check_only: bool = False) -> tuple[int, bool]:
    launcher = team_launcher()

    @updater().command_mode
    def update(args, console):
        return launcher.run_update(sys.modules[__name__], args, console, include_app=include_app, check_only=check_only)

    return update(args, console)


def run_team_update(args, say, *, include_app=True, check_only=False):
    return team_launcher().run_team_update(sys.modules[__name__], args, say, include_app=include_app, check_only=check_only)


def parse_args(argv=None):
    integration = _platform.find_integration(REPO)
    launch = integration.launcher() if integration else None
    ap = argparse.ArgumentParser(prog="start.py", description=launch.help_text() if launch else __doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    _trial.add_arguments(ap, platform_included=launch is not None)
    ap.add_argument("--check", action="store_true", help="only run the checks and say what would be done; change nothing")
    ap.add_argument("--setup-only", action="store_true", help="prepare this copy for its first start, then exit")
    ap.add_argument("--no-browser", action="store_true", help="do not open a browser (the address is printed)")
    ap.add_argument("--yes", action="store_true", help="do not ask before installing or updating")
    ap.add_argument("--stop", action="store_true", help="stop the Orrery running from this folder")
    ap.add_argument("--now", action="store_true", help="with --stop: at once, what runs storing what it has so far")
    ap.add_argument("--restart", action="store_true", help="start Orrery again as its last start did, without a browser: "
                    "in a minimized window (Windows) or in the background (macOS, Linux); with --stop, once it stopped")
    if launch:
        launch.add_arguments(ap)
    args = ap.parse_args(argv)
    args.platform_options = launch.selected_options(args) if launch else ()
    return args


def run_managed(launcher: Launcher, launch) -> int:
    """Both start paths use the same signal handling and stop only their own children."""
    console = launcher.console

    def _stop(signum, frame):  # noqa: ARG001
        raise Stop()

    for name in ("SIGTERM", "SIGHUP"):
        if hasattr(signal, name):
            try:
                signal.signal(getattr(signal, name), _stop)
            except (OSError, ValueError):
                pass
    rc = 1
    try:
        rc = launch()
    except (StepFailed, OSError, ValueError) as e:
        console.say(_console.fit(str(e)))
        rc = 1
    except KeyboardInterrupt:
        console.note("[start] Ctrl+C")
        rc = 0
    except Stop:
        console.note("[start] Asked to end (the terminal closed or SIGTERM)")
        rc = 0
    finally:
        try:
            signal.signal(signal.SIGINT, signal.SIG_IGN)  # a second Ctrl+C must not cut the stopping short
        except (OSError, ValueError):
            pass
        launcher.stop_all()
    return rc


def main(argv=None) -> int:
    values = list(sys.argv[1:] if argv is None else argv)
    args = parse_args(values)
    if sys.version_info[:2] < MIN_PYTHON:
        Console().say(python_hint(tuple(sys.version_info)))
        return 1
    start = sys.modules[__name__]
    try:
        selection = _trial.select(start, args)
        if not selection.trial:
            return team_launcher().main(start, values, args, selection)
        if args.stop or args.restart:
            return _trial.stop_or_restart(start, args, selection)
        if args.platform_options:
            team_launcher().refuse_trial_options(args.platform_options)
        return _trial.run(start, args, selection)
    except (OSError, ValueError) as error:
        print(str(error), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
