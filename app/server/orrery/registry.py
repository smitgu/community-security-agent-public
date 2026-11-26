"""The registries the deployment's operator edits through Orrery's administration API (``routes/admin.py``; never an
agent's tool): the relationships Orrery's shared records flow along (``relationships.py``), the sources Orrery reads
(``feeds.py``) and the trusted verifier list (``trusted.py``).

Each is a JSON file in Orrery's data directory (``registry/relationships.json``, ``registry/sources.json``,
``registry/verifiers.json``), made from the records Orrery ships (``app/data/relationships.yaml``,
``app/data/sources.yaml``; the trusted verifier list starts empty) the first time Orrery runs with that directory;
from then on it is the operator's. A change is checked first (a record that is refused changes nothing) and goes to the
platform's history (``history.platform``) with who made it, what the record was before and what it is now; a link of a
relationship granted or withdrawn is an entry of its own. The callbacks in ``on_change`` start the corresponding
record-share updates, source checks or verifier directory publication.
"""
from __future__ import annotations

import threading
from pathlib import Path

from . import feeds, relationships, trusted
from .store import JsonFile


class Conflict(Exception):
    """A change the registry refuses as it stands (an id already there, a record Orrery derives or ships)."""


class Registry:
    """One registry: its records, checked, in a JSON file of its own."""

    def __init__(self, path: Path, subject: str, shipped, check):
        """``shipped()``: the records Orrery ships, checked; ``check(rec, before, others)``: the record as kept, or the
        module's Invalid."""
        self.file = JsonFile(path, None)
        self.subject, self.shipped, self.check = subject, shipped, check
        self.log = lambda subject, ident, event, by, **details: None  # set by the server: the platform's history
        self.on_change: list = []  # called with (event, record) after each change
        self._lock = threading.RLock()

    def all(self) -> list[dict]:
        with self._lock:
            if not self.file.path.exists():
                self.file.write({"records": self.shipped()})
            return list(self.file.read()["records"])

    def get(self, rid: str) -> dict | None:
        return next((r for r in self.all() if r["id"] == rid), None)

    def _write(self, records: list[dict], event: str, rec: dict) -> None:
        self.file.write({"records": records})
        for fn in self.on_change:
            fn(event, rec)

    def add(self, rec: dict, by: dict) -> dict:
        with self._lock:
            recs = self.all()
            if isinstance(rec, dict) and any(r["id"] == rec.get("id") for r in recs):
                raise Conflict(f"{self.subject} {rec.get('id')} is in the registry already: change it instead")
            kept = self.check(rec, None, recs)
            if any(r["id"] == kept["id"] for r in recs):  # an id the record's fields give (a trusted verifier's)
                raise Conflict(f"{self.subject} {kept['id']} is in the registry already: change it instead")
            self._write([*recs, kept], "added", kept)
        self.log(self.subject, kept["id"], "added", by, after=kept)
        self._log_links(kept["id"], {}, kept, by)
        return kept

    def change(self, rid: str, rec: dict, by: dict) -> dict:
        return self.update(rid, lambda _before: rec, by)

    def update(self, rid: str, change, by: dict) -> dict:
        """Derive a change from the current record while holding the registry lock."""
        with self._lock:
            recs = self.all()
            before = next((r for r in recs if r["id"] == rid), None)
            if before is None:
                raise LookupError(f"no {self.subject} {rid} in the registry")
            kept = self.check({**change(before), "id": rid}, before, [r for r in recs if r["id"] != rid])
            if "built_in" in before:
                kept["built_in"] = before["built_in"]
            self._write([kept if r["id"] == rid else r for r in recs], "changed", kept)
            self.log(self.subject, rid, "changed", by, before=before, after=kept)
            self._log_links(rid, before, kept, by)
        return kept

    def remove(self, rid: str, by: dict) -> dict:
        with self._lock:
            recs = self.all()
            before = next((r for r in recs if r["id"] == rid), None)
            if before is None:
                raise LookupError(f"no {self.subject} {rid} in the registry")
            if before.get("derived"):
                raise Conflict("a derived relationship is how Orrery's own data connects members: narrow it instead "
                               "(fewer TLP levels, a validity)")
            if before.get("built_in"):
                raise Conflict("a source Orrery ships is turned off (enabled: false), not removed")
            self._write([r for r in recs if r["id"] != rid], "removed", before)
        self.log(self.subject, rid, "removed", by, before=before)
        self._log_links(rid, before, {}, by)
        return before

    def _log_links(self, rid: str, before: dict, after: dict, by: dict) -> None:
        """Each link granted or withdrawn by a change, as an entry of its own."""
        pair = lambda lk: (lk["from"], lk["to"])  # noqa: E731
        old = {pair(lk) for lk in before.get("links") or []}
        new = {pair(lk) for lk in after.get("links") or []}
        for a, b in sorted(new - old):
            self.log(self.subject, rid, "link granted", by, link={"from": a, "to": b})
        for a, b in sorted(old - new):
            self.log(self.subject, rid, "link withdrawn", by, link={"from": a, "to": b})


class Registries:
    """The relationships, sources and trusted verifier registries of one data directory. ``known(alias)``: whether an
    organization is a member (a link's party, a source's concerned member, a trusted verifier); ``known_target(id)``:
    whether Orrery knows a target (what a trusted verifier may answer for)."""

    def __init__(self, root: Path, known=lambda alias: True, known_target=lambda target: True):
        self.known, self.known_target = known, known_target
        self.relationships = Registry(root / "relationships.json", "relationship", relationships.shipped,
                                      self._check_relationship)
        self.sources = Registry(root / "sources.json", "source", feeds.shipped_checked, self._check_source)
        self.sources.on_change.append(lambda _event, _rec: feeds.load(self.sources.all()))
        self.verifiers = Registry(root / "verifiers.json", "trusted verifier", lambda: [], self._check_verifier)

    def _check_verifier(self, rec, before, others) -> dict:
        return trusted.check(rec, known=self.known, known_target=self.known_target, before=before)

    def _check_relationship(self, rec, before, others) -> dict:
        if before is None and isinstance(rec, dict) and rec.get("derived"):
            raise Conflict("derived relationships are Orrery's own (their parties are computed); add one that lists "
                           "its parties")
        if before is not None and isinstance(rec, dict) and before.get("derived"):
            rec = {**before, **{k: v for k, v in rec.items()}}  # what it may change, over what it is
        return relationships.check(rec, known=self.known, before=before)

    def _check_source(self, rec, before, others) -> dict:
        return feeds.check(rec, known=self.known, others=others)

    def load(self) -> None:
        """Make the registered sources the ones every reader uses."""
        feeds.load(self.sources.all())
