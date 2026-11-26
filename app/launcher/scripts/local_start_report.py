"""What the standalone Orrery launcher needs to recognise the web app's entry page, to ask npm for this machine's
packages, and to tell the person what to do about a missing part of their machine (a virtual environment module,
Node.js, a port another program holds), in the standard library only (the launcher runs before Orrery's packages
are installed).

* ``is_web``: whether an answer is Orrery's own built entry page (``_WebPage`` reads it).
* ``npm_platform``: npm's ``--os`` and ``--cpu`` for this machine.
* ``venv_module_hint``, ``node_hint``, ``port_hint``: plain words on what to do, for operating system ``k``.
"""
from __future__ import annotations

import sys
from html.parser import HTMLParser


class _WebPage(HTMLParser):
    """Identify the app's real entry page; a built release needs no development/HMR endpoint."""
    def __init__(self):
        super().__init__()
        self.title = []
        self.in_title = self.marker = self.root = self.module = self.dev = False

    def handle_starttag(self, tag, attributes):
        attrs = dict(attributes)
        if tag == "title":
            self.in_title = True
        elif tag == "meta" and attrs.get("name") == "orrery-app" and attrs.get("content") == "web":
            self.marker = True
        elif tag == "div" and attrs.get("id") == "root":
            self.root = True
        elif tag == "script" and attrs.get("type") == "module":
            src = attrs.get("src") or ""
            self.dev |= src == "/@vite/client"
            self.module |= src.startswith("/assets/") and src.endswith(".js")

    def handle_endtag(self, tag):
        if tag == "title":
            self.in_title = False

    def handle_data(self, data):
        if self.in_title:
            self.title.append(data)


def is_web(status: int, body: str) -> bool:
    if status != 200:
        return False
    page = _WebPage()
    page.feed(body)
    return "".join(page.title).strip() == "Orrery — Community Security Agent" and (
        page.dev or (page.marker and page.root and page.module))


def npm_platform(system: str | None = None, machine: str | None = None) -> list[str]:
    """npm's --os and --cpu for this machine: the web app's native bindings (Rolldown, LightningCSS) are optional
    packages per platform, and an ``os=`` or ``cpu=`` in a user's ~/.npmrc (set for WSL, say) would otherwise install
    another platform's and leave the web app unable to start."""
    import platform

    system, machine = system or platform.system(), (machine or platform.machine()).lower()
    node_os = {"Windows": "win32", "Darwin": "darwin"}.get(system, system.lower())
    node_cpu = {"amd64": "x64", "x86_64": "x64", "aarch64": "arm64", "arm64": "arm64"}.get(machine, machine)
    return [f"--os={node_os}", f"--cpu={node_cpu}"]


def venv_module_hint(k: str) -> str:
    """What to do when this Python cannot create a virtual environment, on operating system ``k``."""
    if k == "linux":
        v = f"{sys.version_info[0]}.{sys.version_info[1]}"
        return (f"This Python cannot create a virtual environment (its ensurepip module is missing). Install it: "
                f"sudo apt install python{v}-venv (or your distribution's python3-venv package), then run again.")
    return ("This Python cannot create a virtual environment (its ensurepip module is missing). Install Python from "
            "https://www.python.org/downloads/ and run again with it.")


def node_hint(found: str | None, k: str, need: str) -> str:
    """What to do when Node.js is missing, or ``found`` cannot be used (``need``: the versions that can), on ``k``."""
    what = f"Node.js {found} cannot be used" if found else "Node.js (node and npm) was not found"
    if k == "windows":
        how = "Install Node.js 22 LTS from https://nodejs.org/ (or: winget install OpenJS.NodeJS.LTS), then open a new terminal."
    elif k == "macos":
        how = "Install it with: brew install node@22 (or from https://nodejs.org/)."
    else:
        how = ("Install Node.js 22 from https://nodejs.org/en/download (distribution packages are often older; "
               "nvm or NodeSource work).")
    return f"{what}; the web app needs Node.js {need} with npm.\n{how}"


def port_hint(port: int, what: str, k: str) -> str:
    """How to find the program that holds ``port`` instead of ``what``, on ``k``."""
    if k == "windows":
        find = (f"netstat -ano | findstr :{port}    (the last number is the process id; "
                f'tasklist /FI "PID eq <id>" names it)')
    elif k == "macos":
        find = f"lsof -i :{port}"
    else:
        find = f"lsof -i :{port}    (or: sudo ss -ltnp 'sport = :{port}')"
    return (f"Port {port} is used by another program that does not answer as {what}. Find it with:\n  {find}\n"
            f"stop it, and run again.")
