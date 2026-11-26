"""Select Orrery's saved backend and start a trial without the platform.

Keep the selection and the Python/Node checks usable before Orrery's venv exists.
The server owns the one-time browser link; the launcher asks as a local CLI.
"""
from __future__ import annotations

from dataclasses import dataclass
import http.client
import json
import os
from pathlib import Path
import platform
import shlex
import sys
from typing import TYPE_CHECKING
import urllib.error
import urllib.request
from urllib.parse import parse_qs, urlsplit

if TYPE_CHECKING:
    from agent_backend_switch.backend import BackendChoice

HOST = "127.0.0.1"
WARNING = "Not protected: do not enter real or confidential data."
NO_INTEGRATION = "This copy has no platform integration: use --backend none, or --backend acp with your own agent."
HARNESS_VERSION = "ORRERY_TRIAL_HARNESS_VERSION"

SETUP = {
    "python": "{app} needs Python {need} or newer, a newer one than this: install it (start.log says how), then start "
              "{app} again with it.",
    "venv_old": "{app}'s own environment was made with an older Python: delete its .venv folder, then start {app} again "
                "(it is made anew).",
    "venv_cannot": "This Python cannot make {app}'s own environment: install Python from python.org (start.log says "
                   "how), then start {app} again.",
    "node": "{app}'s page needs Node.js {need}, which this PC does not have: install it (start.log says how), then "
            "start {app} again.",
    "trial_node": "Node.js was not found. {app}'s web app needs Node.js {need} with npm. Install Node.js 22 from "
            "https://nodejs.org/en/download (distribution packages are often older; nvm or NodeSource work), then "
            "start {app} again.",
    "node_version": "{app}'s web app needs Node.js {need} with npm. This computer has Node.js {found}. Install "
                    "Node.js 22 from https://nodejs.org/en/download, then start {app} again.",
    "npm": "npm was not found. {app}'s web app needs Node.js {need} with npm: install Node.js 22 from "
           "https://nodejs.org/en/download (it includes npm), then start {app} again.",
}


def setup_said(app: str, check: str, **words) -> str:
    return SETUP[check].format(app=app, **words)


def os_kind() -> str:
    s = platform.system()
    return "windows" if s == "Windows" else "macos" if s == "Darwin" else "linux"


def _python_cmd(start) -> str:
    if os_kind() != "linux":
        return start.python_cmd()
    executable = Path(sys.executable)
    found = start.shutil.which(executable.name)
    # Compare launch directories so virtual environments stay distinct when they share an interpreter binary.
    if found and Path(found).parent.resolve() == executable.parent.resolve():
        return shlex.quote(executable.name)
    return shlex.quote(str(executable))


def browser_possible(environ=os.environ) -> bool:
    """Whether a browser window can open here: not over SSH, and not on Linux without a display (where
    webbrowser could start a text browser in this terminal)."""
    if environ.get("SSH_CONNECTION") or environ.get("SSH_TTY"):
        return False
    if os_kind() == "linux" and not (environ.get("DISPLAY") or environ.get("WAYLAND_DISPLAY")):
        return False
    return True


def add_arguments(parser, *, platform_included: bool) -> None:
    description = "start without an agent (none) or connect an ACP harness (acp). The default is none."
    if platform_included:
        description = ("start without an agent (none), connect an ACP harness (acp), or use the platform integration. "
                       "A new data folder uses the platform integration.")
    parser.add_argument("--backend", choices=("none", "acp", "platform"),
                        metavar=None if platform_included else "{none,acp}", help=description)
    parser.add_argument("--harness", metavar="NAME|PATH",
                        help="ACP harness profile name or JSON path (required if not already saved for ACP)")


@dataclass(frozen=True)
class Selection:
    data: Path
    saved: BackendChoice | None
    choice: BackendChoice

    @property
    def trial(self) -> bool:
        return self.choice.backend != "platform"


def select(start, args) -> Selection:
    # The bundled selection API is standard library only; use it even on the first run.
    source = str(start.REPO / "vendor" / "agent_backend_switch")
    if source not in sys.path:
        sys.path.insert(0, source)
    from agent_backend_switch import backend

    if (args.stop or args.restart) and (args.check or args.backend is not None or args.harness is not None):
        raise ValueError("Use --check, --backend and --harness when starting Orrery, not with --stop or --restart.")
    data = start.data_dir().resolve()
    saved = backend.read(data / "identity")
    if saved is None and os.path.lexists(data / "trial"):
        raise ValueError("This data folder holds trial data but has no saved backend. Restore identity/backend.json "
                         "or use a separate folder (ORRERY_DATA_DIR).")
    has_integration = any(start.REPO.glob("integrations/*/integration.toml"))
    name = args.backend or (saved.backend if saved else "platform" if has_integration else "none")
    if name == "platform" and not has_integration:
        raise ValueError(NO_INTEGRATION)
    harness = args.harness
    if harness is not None:
        harness = harness.strip()
        if name == "acp" and (harness.endswith(".json") or "/" in harness or "\\" in harness):
            harness = str(Path(harness).expanduser().resolve())
    elif saved is not None and name == saved.backend:
        harness = saved.harness
    choice = backend.BackendChoice(name, harness, saved.ports if saved and name != "platform" else {})
    if errors := backend.validate(choice):
        raise ValueError(" ".join(errors))
    previous = saved
    if previous is None and backend.is_trial(choice) and _has_unmarked_data(data):
        # The identity data step adopts old Orrery data as platform. Do not run it just to decide.
        previous = backend.BackendChoice("platform")
    backend._check_boundary(previous, choice, data_variable="ORRERY_DATA_DIR")
    return Selection(data, saved, choice)


def _is_profile_path(harness: str) -> bool:
    return harness.endswith(".json") or "/" in harness or "\\" in harness


def check_profile_file(choice, *, saved: bool) -> None:
    """Say a harness profile file that is not there: its path, and how to choose again. No path is mapped or guessed."""
    harness = choice.harness
    if choice.backend != "acp" or not isinstance(harness, str) or not _is_profile_path(harness):
        return
    if Path(harness).is_file():
        return
    which = "The saved harness profile file" if saved else "The harness profile file"
    raise ValueError(f"{which} was not found at {harness}. Run python start.py --backend acp --harness NAME. "
                     "Use a built-in profile name or the quoted path to your profile in place of NAME.")


def _has_unmarked_data(data: Path) -> bool:
    if not data.exists():
        return False
    for item in data.iterdir():
        if item.name in {"logs", "start", "updates", "data-steps"}:
            continue  # a failed check/setup may leave launcher files, but no application data
        if item.name == "identity" and item.is_dir() and not any(p.name != "backend.lock" for p in item.iterdir()):
            continue  # an empty identity folder is not a prior installation
        return True
    return False


def save(selection: Selection) -> str | None:
    """Do not rewrite an unchanged choice; reserve a new choice with the bundled lock and boundary check."""
    from agent_backend_switch import backend

    identity = selection.data / "identity"
    current = backend.read(identity)
    if current == selection.choice:
        return None
    if current != selection.saved:
        backend._check_boundary(current, selection.choice, data_variable="ORRERY_DATA_DIR")
        raise ValueError("Orrery's saved backend changed during startup; start it again.")
    chosen, said = backend.change(identity, selection.choice, data_variable="ORRERY_DATA_DIR")
    return said if current is not None and current.backend != chosen.backend else None


def node_tools(start):
    exe = start.shutil.which("node")
    node = start._run([exe, "--version"]) if exe else None
    npm = start.find_npm()
    npmv = start._run([npm, "--version"]) if npm else None
    return (start.parse_version(node.stdout) if node and node.returncode == 0 else None,
            npm, npmv.stdout.strip() if npmv and npmv.returncode == 0 else None)


def node_check(start, st):
    if not st.node:
        return start.Check("fail", "Node.js not found", said=setup_said("Orrery", "trial_node", need=start.NODE_TEXT))
    found = ".".join(map(str, st.node))
    if not start.node_ok(st.node):
        hint = start.local_report.node_hint(found, os_kind(), start.NODE_TEXT)
        return start.Check("fail", f"Node.js {found}", hint,
                           setup_said("Orrery", "node_version", need=start.NODE_TEXT, found=found))
    if not st.npm:
        hint = start.local_report.node_hint(None, os_kind(), start.NODE_TEXT)
        return start.Check("fail", "npm not found", hint, setup_said("Orrery", "npm", need=start.NODE_TEXT))
    return start.Check("ok", f"Node.js {found}, npm {st.npm_version or '?'}")


def _services(start):
    return (start.Service("orrery", "Orrery's server", start.ORRERY_URL + "/api/health",
                          lambda status, body: start.is_orrery(status, body, trial=True)),
            start.Service("web", "Orrery's web app", start.WEB_URL + "/", start.is_web))


def _harness_version(start, python, selection: Selection) -> str:
    probe = start._run([str(python), "-B", "-P", "-m", "risk_triage.trial_harness",
                        selection.choice.harness, str(selection.data)], timeout=30)
    return probe.stdout.strip() if probe is not None and probe.returncode == 0 else ""


def _say_start(console, label: str | None, version: str | None) -> None:
    agent = "no agent connected: agent replies are mock text"
    if label:
        agent = f"{label} {version}" if version else f"ACP harness: {label}"
    console.say(f"Orrery: local trial, no platform, {agent}")
    console.say(WARNING)
    if label is not None and version == "":
        console.say(f"{label} was not found: agent features say so until it is installed. Everything else works. "
                    "See docs/LOCAL_TRIAL.md.")


def run(start, args, selection: Selection) -> int:
    from agent_backend_switch.trial import listen_refusal

    if refusal := listen_refusal(os.environ.get("ORRERY_HOST") or HOST, variable="ORRERY_HOST"):
        raise ValueError(refusal)
    if not (args.check or args.setup_only) and selection.choice == selection.saved:
        if link := _running_trial_link(start, selection.data):
            say = start.Console().say
            say("Orrery is already running from this data folder.")
            _print_browser_link(say, link)
            say(f"To stop Orrery, press Ctrl+C in its terminal or run {_python_cmd(start)} start.py --stop.")
            return 0
    label = None
    if selection.choice.backend == "acp":
        from agent_backend_switch import backend as switch
        from agent_backend_switch.adapters.acp.profiles import load

        check_profile_file(selection.choice, saved=args.harness is None and selection.choice == selection.saved)
        label = load(selection.choice.harness, builtin_dir=Path(switch.__file__).parent / "profiles").label
    console = start.Console()
    data = selection.data
    st = start.SetupState(data=data, python_env=start.python_env_reason(), web_env=start.web_env_reason(),
                          venv_made_with=start.venv_version())
    version = None
    checked_start = label is not None and not (args.check or args.setup_only)
    st.node, st.npm, st.npm_version = node_tools(start)
    checks = start.run_checks(st, trial=True)
    if not args.setup_only:
        for svc in _services(start):
            if start.listening(svc.port):
                # The running trial must accept this folder's CLI request before its port can be reused.
                checks.append(start.Check("fail", f"Port {svc.port} is in use. Stop what is using it, then try again."))
    failures = sum(c.status == "fail" for c in checks)
    if checked_start and not failures and not st.python_env:
        version = _harness_version(start, start.venv_python(start.REPO), selection)
    if not checked_start or failures or version is not None:
        _say_start(console, label, version)
    console.title("Orrery")
    if not args.check and not failures:
        console.open_log(data / "logs" / "start.log")
    start._console.show_trial_checks(console, checks)
    if failures:
        console.say(start._console.trial_problems(failures))
        return 1
    if args.check:
        console.say(f"Data: {data}")
        doing = "and start the server and web app on loopback" if not args.setup_only else "without starting services"
        console.say(f"Would prepare Orrery's Python and web packages as needed {doing}. Nothing was changed.")
        return 0
    browser = not args.no_browser and start.browser_possible()
    launcher = start.Launcher(st, console)
    return start.run_managed(launcher, lambda: launch(start, launcher, args, selection, browser=browser,
                                                     label=label, version=version))


def launch(start, launcher, args, selection: Selection, *, browser: bool,
           label: str | None = None, version: str | None = None) -> int:
    say = launcher.console.say
    launcher.packages(launcher.st)
    if label is not None and version is None and not args.setup_only:
        version = _harness_version(start, launcher.vpy, selection)
        _say_start(launcher.console, label, version)
    if said := save(selection):
        say(said)
    say(f"Data: {selection.data}")
    if args.setup_only:
        say(f"Setup done. Start Orrery with: {_python_cmd(start)} start.py")
        return 0

    server, web = _services(start)
    # Ignore inherited proxy targets. Both children and the MCP client stay on loopback.
    env = {**launcher.env, "ORRERY_DATA_DIR": str(selection.data), "ORRERY_HOST": HOST,
           "ORRERY_MCP_URL": start.ORRERY_URL + "/mcp/", "ORRERY_API": start.ORRERY_URL, "LAB_LOCAL_UPDATES": "0"}
    env.pop(HARNESS_VERSION, None)
    if version is not None:
        env[HARNESS_VERSION] = version
    launcher.start("orrery", [launcher.vpy, str(start.SERVER / "run.py"),
                              "--host", HOST, "--port", str(server.port)], env=env)
    launcher.wait_ready(server, start.READY_TIMEOUT["orrery"])
    say(f"Server ready: {start.ORRERY_URL}")
    launcher.start("web", [launcher.st.npm, "run", "dev", "--", "--host", HOST, "--port", str(web.port),
                           "--strictPort"], cwd=start.WEB_DIR, env={**env, "NO_COLOR": "1"})
    launcher.wait_ready(web, start.READY_TIMEOUT["web"])
    say(f"Web ready: {start.WEB_URL}")
    if ended := launcher.ended():
        raise start.StepFailed(ended)
    try:
        link = _browser_link(selection.data, start.ORRERY_URL, start.WEB_URL)
    except ValueError as e:
        raise start.StepFailed(str(e)) from None
    running = start._trial_launcher.TrialLaunched(selection.data)
    _print_browser_link(say, link)
    if browser and not start._windows_processes.open_app_window(link):
        say("Could not open a browser here; use the link above.")
    say("Press Ctrl+C to stop Orrery.")
    return launcher.wait_for_stop(running)


def _running_trial_link(start, data: Path) -> str | None:
    launcher = start._trial_launcher
    folder = data / "start"
    pid = launcher.read_json(folder / "launcher.json").get("pid")
    if not pid or not launcher.runs_app(folder, pid):
        return None
    try:
        return _browser_link(data, start.ORRERY_URL, start.WEB_URL)
    except ValueError:
        return None  # The ordinary port checks explain why this launch cannot use the ports.


def _print_browser_link(say, link: str) -> None:
    say("Open this link to begin (it works once, in one browser):")
    print(link, flush=True)  # Console.say also writes to start.log; the unused key belongs only in the terminal.


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None  # the CLI bearer must not follow a redirect, even to another local origin


_LINK_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect)


def _browser_link(data: Path, server: str, web: str) -> str:
    """POST the web origin to the trial link route using the server-issued identity/cli-key."""
    error = "Orrery could not get a one-time trial link from its local server"
    try:
        key = (data / "identity/cli-key").read_text(encoding="utf-8").strip()
        if not key:
            raise ValueError("empty CLI key")
        request = urllib.request.Request(server + "/api/trial/link", method="POST",
                                         data=json.dumps({"web_url": web}).encode("utf-8"),
                                         headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"})
        with _LINK_OPENER.open(request, timeout=10) as answer:
            body = answer.read(8193)
        reply = json.loads(body) if len(body) <= 8192 else None
    except urllib.error.HTTPError as e:
        raise ValueError(f"{error} (HTTP {e.code}).") from None
    except (OSError, ValueError, http.client.HTTPException):
        raise ValueError(f"{error}. Check that the server supports issuing trial links.") from None

    link = reply.get("url") if isinstance(reply, dict) else None
    if isinstance(link, str) and link.isascii() and link.isprintable() and " " not in link and "\\" not in link:
        try:
            target, origin = urlsplit(link), urlsplit(web)
            keys = parse_qs(target.query, keep_blank_values=True)
            if ((target.scheme, target.netloc) == (origin.scheme, origin.netloc)
                    and target.path == "/api/trial/open" and not target.fragment
                    and set(keys) == {"key"} and len(keys["key"]) == 1 and keys["key"][0]):
                return link
        except ValueError:
            pass
    raise ValueError(f"{error}: it did not return a link on the local web origin.")


def stop(start, data: Path, say) -> int:
    """Ask the trial's recorded launcher to stop its children."""
    return start._trial_launcher.stop(data, say, server_busy=lambda: start.listening(urlsplit(start.ORRERY_URL).port))


def stop_or_restart(start, args, selection: Selection) -> int:
    launcher = start._trial_launcher

    def say(text: str) -> None:
        print(f"[start] {text}", flush=True)

    result = stop(start, selection.data, say) if args.stop else 0
    if result == 0 and args.restart:
        result = launcher.start_again(name="Orrery", data=selection.data, start_py=start.REPO / "start.py", say=say)
    return result
