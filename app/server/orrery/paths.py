"""Where Orrery's own files are: one place for every path the server derives from the checkout.

Layout (the checkout is ``REPO``): ``app/data`` (criteria and shipped data), ``app/agent/definitions``,
``app/agent/skills`` and ``app/agent/mock`` (agent definitions, their skills and scripted replies),
``app/core/risk_triage`` (the triage code), ``app/web`` (the web app), ``samples/organizations`` and
``samples/scenarios`` (the fictional organizations and the scripted review scenarios), ``records/runs``.

Orrery's data directory (what it stores while it runs) is, in this order: ``ORRERY_DATA_DIR`` when it is set; else
the legacy ``<checkout>/demo/.data`` when that folder exists (an earlier layout's data is used where it is, never
copied or moved); else ``<checkout>/.data``.
"""
from __future__ import annotations

import os
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
APP = REPO / "app"
APP_DATA = APP / "data"
DEFINITIONS = APP / "agent" / "definitions"
SKILLS = APP / "agent" / "skills"
REPLIES = APP / "agent" / "mock"
RISK_TRIAGE = APP / "core" / "risk_triage"
SERVER = APP / "server"
SAMPLES = REPO / "samples" / "organizations"
SCENARIOS = REPO / "samples" / "scenarios"
RUN_RECORDS = REPO / "records" / "runs"
LEGACY_DATA_DIR = REPO / "demo" / ".data"


def data_dir(environ=None) -> Path:
    """The data directory now: ``ORRERY_DATA_DIR``, else the legacy ``demo/.data`` when it exists, else ``.data``."""
    value = (os.environ if environ is None else environ).get("ORRERY_DATA_DIR")
    if value:
        return Path(value)
    return LEGACY_DATA_DIR if LEGACY_DATA_DIR.is_dir() else REPO / ".data"
