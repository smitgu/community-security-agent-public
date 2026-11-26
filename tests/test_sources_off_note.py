"""The note a source that is off carries in the sources list: a connected installation says whom to ask, a local
trial (which has no platform administrator) says where to turn it on."""
from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app" / "core"))
sys.path.insert(0, str(ROOT / "app" / "server"))


def _listed(monkeypatch, *, trial: bool) -> dict[str, dict]:
    from orrery import fast_path, feeds, freshness

    state = SimpleNamespace(
        trial=trial,
        intel=SimpleNamespace(sources=[], items={}),
        signals=SimpleNamespace(source_entries=lambda: []),
        osv=SimpleNamespace(source_entries=lambda ecosystems: []),
        timings=SimpleNamespace(last_for_source=lambda feed: None),
    )
    monkeypatch.setattr(freshness, "S", state)
    monkeypatch.setattr(fast_path, "ecosystems", lambda cached_only=False: [])
    monkeypatch.setattr(fast_path, "unread_count", lambda: 0)
    monkeypatch.setattr(freshness, "_SCHEDULE", {})
    template = next(source for source in feeds.shipped() if source["format"] == "rss")
    on, off = "enabled-source", "disabled-source"
    records = [{**template, "id": on, "enabled": True}, {**template, "id": off, "enabled": False}]
    monkeypatch.setattr(feeds, "SOURCES", {})
    feeds.load(records)
    monkeypatch.setattr(feeds, "SOURCES", dict(feeds.SOURCES))
    rows = {row["feed"]: row for row in freshness.source_list()}
    return {"on": rows[on], "off": rows[off]}


def test_a_source_that_is_off_says_where_a_trial_turns_it_on(monkeypatch):
    rows = _listed(monkeypatch, trial=True)
    assert rows["off"]["note"] == "off: turn it on under Administration › Sources"
    assert rows["off"]["enabled"] is False
    assert "platform administrator" not in rows["off"]["note"]
    # a source that is on keeps its own note
    assert rows["on"]["note"] == "not checked yet: checked at the scheduler's next look"


def test_a_source_that_is_off_keeps_the_connected_installation_text(monkeypatch):
    rows = _listed(monkeypatch, trial=False)
    assert rows["off"]["note"] == "off: a platform administrator turns it on"
    assert rows["on"]["note"] == "not checked yet: checked at the scheduler's next look"


@pytest.fixture(autouse=True)
def _restore_sources(monkeypatch):
    from orrery import feeds

    monkeypatch.setattr(feeds, "SOURCES", dict(feeds.SOURCES))
    yield
