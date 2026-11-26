"""The head-to-head runs: the recorded runs shipped with the repository, and why a run may not start now (one
at a time, a daily quota). ``race.install`` serves the runs themselves; a run starts only from the administration API
(``routes/admin.py``)."""
from __future__ import annotations

import json
import os
import time

from fastapi import APIRouter

from .. import race_records
from ..state import S, STATE_DIR

router = APIRouter()


@router.get("/api/race/shipped")
def race_shipped():
    """The ids of the recorded runs shipped with the repository (records/runs/)."""
    return {"ids": race_records.shipped_ids(), "where": "records/runs"}


# Each head-to-head run has two named agent Tasks and the judge. Their imported definitions own the limits
# (records/evaluation.md). Runs are the operator's to start (access.py), one at a time, and at most this
# many in any 24 hours (0: no limit).
RACE_RUNS_PER_DAY = int(os.environ.get("ORRERY_RACE_RUNS_PER_DAY") or 30)


def _runs_started_since(since: float) -> int:
    n = 0
    for f in (STATE_DIR / "race").glob("*.json"):
        try:  # a run's id starts with the local time it started (race.Run)
            started = time.mktime(time.strptime(f.name[:15], "%Y%m%d-%H%M%S"))
        except ValueError:
            continue
        if started >= since:
            try:
                record = json.loads(f.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                record = None  # The file name still records an attempt.
            if not race_records.is_scripted(record):
                n += 1
    return n


def quota() -> dict:
    """The daily quota of head-to-head runs: how many may start in any 24 hours (None: no limit), how many did."""
    used = _runs_started_since(time.time() - 86400)
    return {"perDay": RACE_RUNS_PER_DAY or None, "used": used,
            "left": max(0, RACE_RUNS_PER_DAY - used) if RACE_RUNS_PER_DAY > 0 else None}


def race_refusal() -> tuple[int, str] | None:
    """Why a head-to-head run may not start now, or None."""
    if S.trial and S.sys.ports is not None and S.sys.ports.choice.backend == "none":
        return 409, "A head-to-head run needs an agent: both sides and the judge are models."
    if S.race_busy():
        return 409, "a run is already in progress"
    if RACE_RUNS_PER_DAY > 0 and _runs_started_since(time.time() - 86400) >= RACE_RUNS_PER_DAY:
        return 429, (f"the daily quota of {RACE_RUNS_PER_DAY} head-to-head runs is used; recorded runs can still be "
                     "replayed")
    return None
