"""Source files stay small enough to read and review: a tracked .py, .ts or .tsx file under app/server, app/core
or app/web/src, or app/launcher/start.py, has at most 1,000 lines. A file split by role keeps to it.

The files that were longer when this rule came are recorded in file_sizes.json, next to this test, with
their line count then. They may not grow. When one shrinks, lower its record to its new count; once it is at
or under 1,000 lines, drop it from the record."""
from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
RECORD = Path(__file__).with_name("file_sizes.json")
LIMIT = 1000
WHERE = ("app/server", "app/core", "app/web/src", "app/launcher/start.py")
SUFFIXES = (".py", ".ts", ".tsx")


def line_count(path: Path) -> int:
    data = path.read_bytes()
    return data.count(b"\n") + (1 if data and not data.endswith(b"\n") else 0)


@pytest.fixture(scope="module")
def sizes() -> dict[str, int]:
    """The line count of each tracked source file in scope, by its path in the repository."""
    try:
        out = subprocess.run(["git", "ls-files", "-z", "--", *WHERE], cwd=ROOT, capture_output=True, check=True).stdout
    except (OSError, subprocess.CalledProcessError):
        pytest.skip("not a Git checkout: which files are tracked is not known")
    names = [n for n in out.decode("utf-8").split("\0") if n.endswith(SUFFIXES)]
    return {n: line_count(ROOT / n) for n in names if (ROOT / n).is_file()}


@pytest.fixture(scope="module")
def record() -> dict[str, int]:
    return json.loads(RECORD.read_text(encoding="utf-8"))


def test_source_files_stay_within_the_limit(sizes, record):
    over = {n: c for n, c in sizes.items() if c > LIMIT and n not in record}
    assert not over, f"over {LIMIT} lines; split them by role: {over}"


def test_a_recorded_file_does_not_grow(sizes, record):
    grown = {n: f"{record[n]} -> {sizes[n]}" for n in record if n in sizes and sizes[n] > record[n]}
    assert not grown, f"recorded files may not grow: {grown}"


def test_the_record_follows_the_files_down(sizes, record):
    gone = sorted(n for n in record if n not in sizes)
    assert not gone, f"no longer a tracked source file; drop it from {RECORD.name}: {gone}"
    small = sorted(n for n in record if sizes[n] <= LIMIT)
    assert not small, f"at or under {LIMIT} lines now; drop it from {RECORD.name}: {small}"
    shrunk = {n: sizes[n] for n in record if sizes[n] < record[n]}
    assert not shrunk, f"shorter than recorded; lower the record in {RECORD.name} to: {shrunk}"
