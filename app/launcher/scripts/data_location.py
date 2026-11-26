"""Where Orrery keeps its data: one rule for every launcher entry path.

Standard library only: start.py loads this file by its path before any package is installed, and each script in this
folder imports it by name.

1. ORRERY_DATA_DIR, when it is set and not empty.
2. Else the folder an earlier layout made, <repo>/demo/.data, when it exists. It is used where it is and is never moved.
3. Else <repo>/.data.
"""
from __future__ import annotations

import os
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
EARLIER = ("demo", ".data")


def data_dir(environ=os.environ, repo: Path | None = None) -> Path:
    given = environ.get("ORRERY_DATA_DIR")
    if given:
        return Path(given)
    root = Path(repo) if repo is not None else REPO
    earlier = root.joinpath(*EARLIER)
    return earlier if earlier.is_dir() else root / ".data"
