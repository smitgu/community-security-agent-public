"""How fast Orrery acted on each item: when its source published or last modified it (when the source says, to
the second), when Orrery fetched or received it, when the fast match fired for an organization, and when that
organization's targeted triage finished.

Every event is appended to ``ORRERY_DATA_DIR/detections.jsonl`` (one JSON object per line), so the timings can
be evaluated later; the latest of each is kept in memory for the screens: "detected 42 s after publication" on
alerts, incidents and findings, and each source's last fetch delay in the sources list. A source that gives only
a date, or no time at all, is measured from the fetch ("after fetch").
"""
from __future__ import annotations

import json
import logging
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

log = logging.getLogger("orrery.timing")
KEEP = 20000  # items remembered in memory; the file keeps everything


def iso(ts: float | None) -> str | None:
    if ts is None:
        return None
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def epoch(s: str | None) -> float | None:
    """An ISO time with a time of day as seconds; None for a bare date or nothing (no second to measure from)."""
    if not s or "T" not in str(s):
        return None
    try:
        d = datetime.fromisoformat(str(s).strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    return (d if d.tzinfo else d.replace(tzinfo=timezone.utc)).timestamp()


class Timings:
    def __init__(self, path: Path, clock=time.time):
        self.path, self.clock = path, clock
        self.items: dict[str, dict] = {}  # item id -> {source, published, modified, fetched}
        self.orgs: dict[tuple[str, str], dict] = {}  # (item id, org) -> {matched, triaged, triage_seconds}
        self.sources: dict[str, dict] = {}  # source -> its last sighting's row
        self._lock = threading.Lock()
        self._load()

    def _load(self) -> None:
        try:
            lines = self.path.read_text(encoding="utf-8").splitlines() if self.path.exists() else []
        except OSError:
            return
        for ln in lines[-5 * KEEP:]:
            try:
                self._apply(json.loads(ln))
            except (ValueError, KeyError, TypeError):
                continue

    def _apply(self, ev: dict) -> None:
        iid = ev["item"]
        if ev["event"] == "seen":
            self.items[iid] = {k: ev.get(k) for k in ("source", "published", "modified", "fetched")}
            self.sources[ev.get("source") or "?"] = {"item": iid, **self.items[iid]}
            if len(self.items) > KEEP:
                self.items.pop(next(iter(self.items)))
        elif ev["event"] == "matched":
            self.orgs.setdefault((iid, ev["org"]), {})["matched"] = ev["at"]
        elif ev["event"] == "triaged":
            self.orgs.setdefault((iid, ev["org"]), {}).update(triaged=ev["at"], triage_seconds=ev.get("seconds"))

    def _write(self, ev: dict) -> None:
        with self._lock:
            self._apply(ev)
            try:
                with self.path.open("a", encoding="utf-8") as f:
                    f.write(json.dumps(ev) + "\n")
            except OSError as e:
                log.warning("detection timing not written: %s", e)

    # ------------------------------------------------------------- events
    def seen(self, item_id: str, source: str, *, published: str | None = None, modified: str | None = None,
             fetched: str | None = None) -> dict:
        """An item as it arrived. A second sighting of the same version (the same modified time) is not a new one."""
        prev = self.items.get(item_id)
        if prev and prev.get("modified") == modified and (modified or prev.get("published") == published):
            return self.row(item_id)
        self._write({"event": "seen", "item": item_id, "source": source, "published": published, "modified": modified,
                     "fetched": fetched or iso(self.clock()), "at": iso(self.clock())})
        return self.row(item_id)

    def matched(self, item_id: str, oid: str) -> dict:
        self._write({"event": "matched", "item": item_id, "org": oid, "at": iso(self.clock())})
        return self.row(item_id, oid)

    def triaged(self, item_id: str, oid: str, seconds: float | None = None) -> dict:
        self._write({"event": "triaged", "item": item_id, "org": oid, "at": iso(self.clock()),
                     "seconds": None if seconds is None else round(seconds, 1)})
        return self.row(item_id, oid)

    # --------------------------------------------------------------- rows
    def row(self, item_id: str, oid: str | None = None) -> dict:
        """The item's timings (and the organization's, with ``oid``), with the delays in seconds from the earliest
        time the source states to the second: its modification, its publication, else Orrery's fetch."""
        it = dict(self.items.get(item_id) or {})
        if oid:
            it.update(self.orgs.get((item_id, oid)) or {})
        return with_delays({"item": item_id, **it})

    def last_for_source(self, source: str) -> dict | None:
        r = self.sources.get(source)
        return with_delays(dict(r)) if r else None


def with_delays(r: dict) -> dict:
    origin, basis = None, "fetch"
    for k, b in (("modified", "modified"), ("published", "publication")):
        t = epoch(r.get(k))
        if t is not None:
            origin, basis = t, b
            break
    fetched = epoch(r.get("fetched"))
    if origin is None:
        origin = fetched
    r["basis"] = basis
    if origin is not None:
        for k, out in (("fetched", "fetchedAfter"), ("matched", "detectedAfter"), ("triaged", "triagedAfter")):
            t = epoch(r.get(k))
            if t is not None and not (k == "fetched" and basis == "fetch"):
                r[out] = round(max(0.0, t - origin), 1)
    return r
