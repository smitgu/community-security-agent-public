"""The head-to-head runs shipped with the repository: the runs ``records/evaluation.md`` reports.

They are kept in ``records/runs/`` in the format ``race.py`` stores (one JSON file per run, named by its
id). The server lists and replays the runs in ``ORRERY_DATA_DIR/race``; at start it copies there each
shipped run that is not there yet, so a fresh install shows the results and replays them without a live
run. A run already there wins (the same id is never overwritten), new runs keep going there, and the
shipped folder is only ever read. Each run keeps the method version it was recorded with
(``race.method_version``); when the method changes later, the runs stay valid recordings and the screen
labels them as recorded with an earlier version of the method (they are not pooled with newer runs).

What was removed before the runs were shipped, and nothing else (answers, verdicts and scores are as
the judge gave them): the backend's session IDs and its tool-call context
(internal to the machine they ran on), and LinkedIn profiles of private individuals among the plain
agent's search hits.
"""
from __future__ import annotations

import os
import shutil
from pathlib import Path

from .paths import RUN_RECORDS

SHIPPED = RUN_RECORDS


def is_scripted(run: object) -> bool:
    """Recognize a saved run that names the scripted agent as its model or in a result."""
    if not isinstance(run, dict):
        return False
    arms = run.get("arms")
    rows = (run, run.get("judge"), *(arms.values() if isinstance(arms, dict) else ()))
    return any(isinstance(row, dict) and row.get("model") in ("mock", "default:mock") for row in rows)


def normalize_model(run: dict, model_key) -> dict:
    """Normalize a decoded run for display and matching, leaving the file as recorded."""
    arms = run.get("arms")
    arms = arms if isinstance(arms, dict) else {}
    events = run.get("events")
    events = events if isinstance(events, list) else ()
    for row in (run, run.get("judge"), *arms.values(), *events):
        if isinstance(row, dict) and "model" in row:
            row["model"] = model_key(row["model"])
    plain = arms.get("plain")
    if not run.get("model") and isinstance(plain, dict) and plain.get("model"):
        run["model"] = plain["model"]
    return run


def shipped_ids(root: Path = SHIPPED) -> list[str]:
    """The ids of the runs shipped with the repository."""
    return sorted(f.stem for f in root.glob("*.json")) if root.is_dir() else []


def seed(runs_dir: Path, root: Path = SHIPPED) -> list[str]:
    """Copy each shipped run that ``runs_dir`` does not have; returns the ids copied."""
    runs_dir.mkdir(parents=True, exist_ok=True)
    copied = []
    for rid in shipped_ids(root):
        dst = runs_dir / f"{rid}.json"
        if dst.exists():  # a local run of the same id wins
            continue
        part = runs_dir / f"{rid}.json.part"  # not listed while it is copied (the listing reads *.json)
        shutil.copyfile(root / f"{rid}.json", part)
        os.replace(part, dst)
        copied.append(rid)
    return copied
