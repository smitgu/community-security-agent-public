"""This window and the logs of one start, for start.py: lines from any thread, one at a time (``Console``), and
each log holding that start alone (``set_aside``): start.log, the start's, and each child's [name].log, the last
start's kept as start.prev.log and [name].prev.log, so that none grows with every start.

The window stays quiet, as a dev server's terminal does (Vite and Next.js print where the app is and what fails) and as
a desktop program keeps its details in a log folder (Docker Desktop, VS Code): it says what the start does in short
plain lines (``say``), and the checks that fail or warn in plain words, with what to do, as a package manager says its
warnings (shared_services.show_checks). Once start.log is open, the details go there alone
(``note``): the checks that pass, what the others name (the model, startup command, location and port), the steps'
commands and what they print. What the servers and the Gateway print goes to their own logs.

Standard library only: app/launcher/start.py loads this file by its path, before any package is installed.
"""
from __future__ import annotations

import atexit
import os
import shutil
import sys
import textwrap
import threading
import time
from pathlib import Path


def set_aside(log: Path) -> str | None:
    """The last start's ``log`` kept as ``<name>.prev.log`` (the one before it gone), its folder made; why not, when it
    cannot be moved (another program holds it open)."""
    log.parent.mkdir(parents=True, exist_ok=True)
    try:
        if log.exists():
            log.replace(log.with_suffix(".prev.log"))
    except OSError as e:
        return f"{log.name} could not be set aside as {log.with_suffix('.prev.log').name} ({e.strerror or e})"
    return None


def fit(text: str, width: int | None = None) -> str:
    """``text`` with each line as wide as this window at most (100 characters at most, as a dev server's lines are):
    broken between words, under its own indent, and never inside a word, so that a path, an address or a command stays
    whole (a check's fix puts a command at the start of a line of its own); a notice's mark ("!! ") begins each line it
    is broken into. For what the start says in this window: its words (Launcher.say) and the checks it shows
    (shared_services.show_checks)."""
    width = width or min(shutil.get_terminal_size((102, 24)).columns - 2, 100)
    lines = []
    for line in str(text).split("\n"):
        body = line.lstrip()
        indent = line[:len(line) - len(body)] + ("!! " if body.startswith("!! ") else "")
        lines += textwrap.wrap(line[len(indent):], width, initial_indent=indent, subsequent_indent=indent,
                               break_long_words=False, break_on_hyphens=False) or [line] if len(line) > width else [line]
    return "\n".join(lines)


def trial_problems(count: int) -> str:
    """What the local trial's window says under its checks when ``count`` of them failed, and its start stops there."""
    return ("1 problem above: fix it, then start Orrery again." if count == 1 else
            f"{count} problems above: fix them, then start Orrery again.")


def show_trial_checks(console: Console, checks) -> None:
    """The local trial's checks, by the rule of shared_services.show_checks without loading it: one that fails or warns
    in the window in plain words (its ``said``, or its title and what to do, where those are plain already), its details
    in start.log (``Console.note``); one that passes or is skipped in start.log alone."""
    for c in checks:
        shown, said = c.status in ("fail", "warn"), getattr(c, "said", "")
        if shown and said:
            console.say(f"  {c.status:<5} " + fit(" " * 8 + said)[8:])
            if console.log is None:
                continue
        (console.note if said or not shown else console.say)(f"  {c.status:<5} " + fit(" " * 8 + c.title)[8:])
        if c.fix:
            (console.note if said or not shown else console.say)(fit("\n".join(" " * 8 + ln for ln in c.fix.split("\n"))))


class Console:
    """This window and the start log in the data folder's logs folder, one line at a time from any thread."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.log = None
        for stream in (sys.stdout, sys.stderr):
            try:
                stream.reconfigure(errors="replace")
            except (AttributeError, ValueError):
                pass
        self.before = _console_title()  # before any program this start asks (npm, cmd.exe) has retitled the window

    def open_log(self, path: Path) -> None:
        """start.log, this start's alone (``set_aside``); one another program holds open is added to, saying so."""
        held = set_aside(path)
        self.log = open(path, "a" if held else "w", encoding="utf-8", errors="replace")
        self.log.write(f"\n===== start.py {time.strftime('%Y-%m-%d %H:%M:%S')} =====\n")
        if held:
            self.note(f"[start] {held}: this start's lines are added to it.")

    def _write(self, text: str, *, shown: bool) -> None:
        with self.lock:
            for ln in str(text).split("\n"):
                if shown or not self.log:
                    try:
                        print(ln, flush=True)
                    except OSError:
                        pass
                if self.log:
                    self.log.write(ln + "\n")
                    self.log.flush()

    def say(self, text: str = "") -> None:
        """Lines for this window, kept in start.log too."""
        self._write(text, shown=True)

    def note(self, text: str) -> None:
        """Details for start.log alone, once it is open; until then for this window (``--check`` opens none)."""
        self._write(text, shown=False)

    def title(self, name: str) -> None:
        """This console window's title: the app's name (npm, for one, names the window after what it runs), and at the
        end the title it had when this start began (``before``), not one a program it asked gave it meanwhile. Windows
        only; nothing where there is no console."""
        if self.before is None:
            return
        import ctypes

        if ctypes.windll.kernel32.SetConsoleTitleW(name):
            atexit.register(ctypes.windll.kernel32.SetConsoleTitleW, self.before)


def _console_title() -> str | None:
    """This console window's title (None: not on Windows, or no console)."""
    if os.name != "nt":
        return None
    import ctypes

    title = ctypes.create_unicode_buffer(1024)
    return title.value if ctypes.windll.kernel32.GetConsoleTitleW(title, len(title)) else None
