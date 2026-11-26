"""Dead names: nothing defined that nothing uses.

A module-level Python name that is named nowhere else, not even in its own module, is a leftover of an earlier
attempt: delete it. A web export that no other file names (a test counts) needs no ``export``: drop it and keep the
function where it is used. TypeScript types (``interface``, ``type``) may stay exported.
"""
from __future__ import annotations

import os
import re
import subprocess
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PYTHON = ("app/server/", "app/launcher/scripts/", "app/core/", "samples/scenarios/", "start.py", "app/launcher/start.py")
EXPORTING = ("app/web/src/",)
TEXT = (".py", ".js", ".mjs", ".ts", ".tsx", ".json", ".html", ".md", ".css", ".toml", ".cfg", ".ini", ".yaml", ".yml",
        ".txt", ".sh", ".ps1")
WORD = re.compile(r"[A-Za-z_$][A-Za-z0-9_$]*")
ASSIGNED = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)\s*(?::[^=\n]+)?=(?!=)", re.M)
EXPORTED = re.compile(r"^export\s+(?:async\s+)?(?:function\*?|const|let|class)\s+([A-Za-z_$][A-Za-z0-9_$]*)", re.M)


def _sources() -> dict[str, str]:
    if (ROOT / ".git").exists():
        tracked = subprocess.run(["git", "ls-files"], cwd=ROOT, check=True, capture_output=True, text=True).stdout
        paths = tracked.splitlines()
    else:
        paths = []
        for folder, directories, files in os.walk(ROOT):
            directories[:] = [name for name in directories if not name.startswith(".")
                              and name not in {"node_modules", "__pycache__", "dist", "build"}
                              and not name.endswith(".egg-info")]
            paths.extend((Path(folder) / name).relative_to(ROOT).as_posix() for name in files)
    texts = {}
    for path in paths:
        if path.endswith(TEXT) and (ROOT / path).is_file():
            texts[path] = (ROOT / path).read_text(encoding="utf-8", errors="replace")
    return texts


def _line(text: str, match: re.Match) -> int:
    return text.count("\n", 0, match.start()) + 1


def test_no_module_level_python_name_is_left_unused():
    texts = _sources()
    uses = Counter(word for text in texts.values() for word in WORD.findall(text))
    unused = [f"{path}:{_line(text, m)} {m.group(1)}"
              for path, text in texts.items() if path.endswith(".py") and path.startswith(PYTHON)
              for m in ASSIGNED.finditer(text) if not m.group(1).startswith("__") and uses[m.group(1)] == 1]
    assert unused == [], "delete what nothing uses"


def test_every_web_export_is_imported_somewhere_else():
    texts = _sources()
    files_naming = defaultdict(set)
    for path, text in texts.items():
        for word in set(WORD.findall(text)):
            files_naming[word].add(path)
    alone = [f"{path}:{_line(text, m)} {m.group(1)}"
             for path, text in texts.items()
             if path.endswith((".js", ".ts", ".tsx")) and path.startswith(EXPORTING)
             for m in EXPORTED.finditer(text) if not files_naming[m.group(1)] - {path}]
    assert alone == [], "drop `export` from what only its own file uses"
