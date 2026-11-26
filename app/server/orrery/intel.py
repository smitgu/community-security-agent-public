"""Threat-intelligence store: the registered sources plus community and uploaded reports.

Which sources are read, from where and as what is the sources registry's (``feeds.SOURCES``, ``registry.py``): each
source that is on and whose format gives items (``feeds.ITEMS``) is read here, by its format's reader
(``readers.py``); a new source in a format Orrery reads is configuration only. Every item keeps its provenance and
the source it came from. Copies are cached on disk (``feeds.FeedCache``) so the demo stays usable offline after a
first successful fetch; the cache records when each payload was fetched, when it was last confirmed current, its
hash and the publisher's validators (ETag, Last-Modified). ``refresh`` asks a source again once its interval has
passed (the server's scheduler calls it per source, ``freshness.py``), with a conditional request; a source whose
copy did not change is not read again. A failed fetch keeps the last good copy, and the source says so and how old
that copy is. What a refresh brought that was not there before (new items, new addresses on a list) is kept in
``changes`` for the fast path (``fast_path.py``). A source turned off gives its items no more (``follow_registry``).
"""
from __future__ import annotations

import json
import logging
import re
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

import httpx
import yaml

from risk_triage import sources
from risk_triage.model import Item, sha256_text

from . import feeds, readers
from .feeds import FeedCache
from .labels import LabelIndex

log = logging.getLogger("orrery.intel")


@dataclass
class Change:
    """What one refresh of a feed brought: items that were not there, and addresses newly on a list."""
    feed: str
    fetched_at: str
    new: list[Item] = field(default_factory=list)
    new_addresses: dict[str, list[str]] = field(default_factory=dict)  # item id -> addresses not listed before


def feed_names() -> list[str]:
    """The sources read here: on, in a format whose items are shared records."""
    return feeds.enabled(("items",))


class IntelStore:
    def __init__(self, labels: LabelIndex, data_dir: Path, actors_path: Path):
        self.labels = labels
        self.cache = FeedCache(data_dir / "cache")
        self.osv_dir = data_dir / "cache" / "osv"
        self.osv_dir.mkdir(parents=True, exist_ok=True)
        self.actors_path = actors_path
        self.items: dict[str, Item] = {}
        self.sources: list[dict] = []
        self.errors: list[str] = []
        self.loaded_at: float = 0
        self.refreshed_at: float = 0
        self.feed_ids: set[str] = set()  # the items the feeds and the curated actors gave, replaced on refresh
        self.changes: list[Change] = []  # what refreshes brought, until the fast path takes it (``take_changes``)
        self._by_feed: dict[str, dict[str, Item]] = {}
        self._source_by_feed: dict[str, dict] = {}
        self._errors: dict[str, str] = {}
        self._actors_mtime: float | None = None
        self._lock = threading.RLock()

    # -------------------------------------------------------------- feeds
    def load(self, *, cached: bool = False) -> None:
        self.items = {k: v for k, v in self.items.items() if v.kind in ("finding", "advisory", "report")}
        self._by_feed, self.feed_ids = {}, set()
        self._read_feeds(feed_names(), baseline=True, cached=cached)
        # advisories fetched for earlier analyses (OSV responses are cached per id)
        for f in sorted(self.osv_dir.glob("*.json")):
            try:
                v = json.loads(f.read_text(encoding="utf-8"))
                it = sources.from_osv(v, v.get("_fetched_at"))
                self.items[it.id] = it
            except Exception as e:
                self._errors[f"osv:{f.name}"] = f"OSV cache {f.name}: {e}"
        self.errors = list(self._errors.values())
        self.loaded_at = time.time()

    def refresh(self, only=None, force: bool = False) -> list[str]:
        """Ask again each feed whose interval has passed (``only``: these feeds; ``force``: whether or not it has
        passed, as the scheduler does) and read again the feeds whose copy changed; the other items (uploaded
        reports and documents, results, advisories) stay as they are. Returns the names of the feeds whose
        content changed. A feed that cannot be fetched keeps its last good copy; its source entry says so."""
        names = [f for f in feed_names() if only is None or f in only]
        before = {x["feed"]: x["sha256"] for x in self.sources}
        self._read_feeds(names, force=force)
        self.refreshed_at = time.time()
        return [x["name"] for x in self.sources if x["feed"] in names and before.get(x["feed"]) != x["sha256"]]

    def reread(self, names) -> list[str]:
        """Read the named feeds again from their copies on disk, as the sources registry says now, without asking the
        publisher: what a change of a source's record (its TLP, the members it concerns, its options) does to its items
        takes effect at once, not at the source's next change. Returns the feeds read (one with no copy yet is read at
        the scheduler's next look)."""
        names = [n for n in names if n in feed_names()]
        done = [n for n in names if self.cache.copy(n, feeds.SOURCES[n].url) is not None]
        self._read_feeds(done, cached=True)
        return done

    def follow_registry(self) -> list[Item]:
        """Drop what the sources no longer on gave (an administrator turned one off or removed it): their items
        leave the store, and the shared records drawn from them are withdrawn at the next publication. Returns the
        items dropped. A source newly on is read at the scheduler's next look."""
        on = set(feed_names())
        gone: list[Item] = []
        for name in [n for n in self._by_feed if n != "actors" and n not in on]:
            gone += list(self._by_feed.get(name, {}).values())
            self._swap(name, {})
            self._by_feed.pop(name, None)
            self._source_by_feed.pop(name, None)
            self._errors.pop(name, None)
        if not feeds.enabled(("local",)) and "actors" in self._by_feed:
            gone += list(self._by_feed["actors"].values())
            self._swap("actors", {})
            self._by_feed.pop("actors", None)
        self.sources = [self._source_by_feed[f] for f in feed_names() if f in self._source_by_feed]
        self.errors = list(self._errors.values())
        return gone

    def take_changes(self) -> list[Change]:
        with self._lock:
            out, self.changes = self.changes, []
        return out

    def _read_feeds(self, names, *, force: bool = False, baseline: bool = False, cached: bool = False) -> None:
        """The named feeds, from the cache (fetched again when older than their interval, or ``force``; never with
        ``cached``), each swapped in at once: a reader on another thread sees a feed's items before or after, never half
        of them. The curated actors are read again when their file or the incidents they name changed."""
        changed_incidents = False
        for name in names:
            got = self._read_feed(name, force, cached)
            if got is None:
                continue
            at, new_items = got
            if not baseline:
                self._diff(name, at, self._by_feed.get(name, {}), new_items)
            self._swap(name, new_items)
            changed_incidents |= feeds.SOURCES[name].format == "defillama-hacks"
        if feeds.enabled(("local",)):
            try:
                mtime = self.actors_path.stat().st_mtime
            except OSError:
                mtime = None
            if changed_incidents or mtime != self._actors_mtime or "actors" not in self._by_feed:
                self._actors_mtime = mtime
                self._read_actors()
        self.sources = [self._source_by_feed[f] for f in feed_names() if f in self._source_by_feed]
        self.errors = list(self._errors.values())

    def _diff(self, name: str, at: str, old: dict[str, Item], new: dict[str, Item]) -> None:
        ch = Change(name, at)
        for k, it in new.items():
            if k not in old:
                ch.new.append(it)
            elif it.addresses:
                added = sorted(set(a.lower() for a in it.addresses) - set(a.lower() for a in old[k].addresses))
                if added:
                    ch.new_addresses[k] = added
        if ch.new or ch.new_addresses:
            with self._lock:
                self.changes.append(ch)

    def _swap(self, name: str, got: dict[str, Item]) -> None:
        with self._lock:
            mine = set(self._by_feed.get(name, {}))
            for k in mine - set(got):  # what the feed gave before and gives no more
                self.items.pop(k, None)
            own = {}
            for k, it in got.items():
                if k in self.items and k not in mine:  # someone else's (an upload, an item added by id): it stays
                    continue
                self.items[k] = it
                own[k] = it
            self._by_feed[name] = own
            self.feed_ids = {k for its in self._by_feed.values() for k in its}

    def _read_feed(self, name: str, force: bool, cached: bool = False) -> tuple[str, dict[str, Item]] | None:
        """One feed's items, by its format's reader (from the copy on disk alone with ``cached``), or None when it gave
        none this time (its error is kept)."""
        src = feeds.SOURCES[name]
        try:
            copy = self.cache.copy(name, src.url) if cached else None
            if cached and copy is None:
                return None
            text, at = copy or self.cache.get(name, src.url, feeds.interval(name), headers=feeds.request_headers(src),
                                              force=force, validate=lambda t: readers.read(src, t, "", self.labels))
            r = readers.read(src, text, at, self.labels)
            if r.cluster and r.addresses:
                self.labels.add_feed_addresses(r.cluster, r.addresses)
            self._errors.pop(name, None)
            self._source(src, r, at, text)
            return at, r.items
        except Exception as e:
            self._errors[name] = f"{src.label}: {e}"[:300]
            if name not in self._source_by_feed:  # never read yet: listed with why
                self._source(src, None, "", "")
            return None

    def _read_actors(self) -> None:
        """Curated actor attributions (each with a primary source), linked to the incidents they name."""
        try:
            raw = yaml.safe_load(self.actors_path.read_text(encoding="utf-8"))
            # curated here: "fetched" is when the file was last edited, not when it was read
            edited = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(self.actors_path.stat().st_mtime))
            incidents = [i for n, its in self._by_feed.items() if n in feeds.SOURCES
                         and feeds.SOURCES[n].format == "defillama-hacks" for i in its.values() if i.kind == "incident"]
            got = {}
            for a in raw.get("actors", []):
                inc = []
                for name in a.get("incident_names", []):
                    inc += [i.id for i in incidents if i.title.lower().startswith(name.lower())]
                it = sources.from_actor({**a, "incidents": inc}, edited)
                got[it.id] = it
            self._swap("actors", got)
            self._errors.pop("actors", None)
        except Exception as e:
            self._errors["actors"] = f"actors: {e}"

    def _source(self, src: feeds.Source, r: readers.Read | None, at: str, text: str) -> None:
        # a failed fetch: the copy shown is the last good one, fetched at ``fetchedAt``
        failed = self.cache.failed.get(src.name) or self._errors.get(src.name)
        m = self.cache.meta(src.name)
        self._source_by_feed[src.name] = {
            **entry(src), "kind": r.kind if r else FORMAT_KIND.get(src.format, ""), "fetchedAt": at,
            "sha256": sha256_text(text)[:16] if text else "", "count": r.count if r else 0, "note": r.note if r else "",
            "ttlHours": round(feeds.interval(src.name) / 3600, 2), "intervalSeconds": feeds.interval(src.name),
            "checkedAt": m.get("checked_at") or at, "conditional": m.get("conditional"),
            "notModified": int(m.get("not_modified") or 0), "checks": int(m.get("checks") or 0),
            **({"stale": True, "error": failed} if failed else {})}

    # ---------------------------------------------------------------- OSV
    def osv_for(self, packages: list[tuple[str, str, str | None]]) -> list[Item]:
        """Advisories for (ecosystem, name, version-or-None), from the OSV API source. Version None queries all
        advisories of the package. Raises when no OSV API source is on."""
        if not packages:
            return []
        api = feeds.of_format("osv-query")
        if not api:
            raise RuntimeError("no OSV API source is on in the sources registry")
        base = api[0].url.rstrip("/")
        queries = []
        for eco, name, ver in packages:
            q = {"package": {"ecosystem": eco, "name": name}}
            if ver:
                q["version"] = ver
            queries.append(q)
        ids: set[str] = set()
        for i in range(0, len(queries), 100):
            r = httpx.post(f"{base}/querybatch", json={"queries": queries[i : i + 100]}, timeout=40,
                           headers={"user-agent": feeds.USER_AGENT})
            r.raise_for_status()
            for res in r.json().get("results", []):
                for v in res.get("vulns") or []:
                    ids.add(v["id"])
        out = []
        for vid in sorted(ids):
            f = self.osv_dir / f"{vid}.json"
            if f.exists():
                v = json.loads(f.read_text(encoding="utf-8"))
                at = v.get("_fetched_at")
            else:
                v = httpx.get(f"{base}/vulns/{vid}", timeout=30, headers={"user-agent": feeds.USER_AGENT}).json()
                at = sources.now_iso()
                v["_fetched_at"] = at
                f.write_text(json.dumps(v), encoding="utf-8")
            it = sources.from_osv(v, at)
            self.add(it)
            out.append(it)
        return out

    def keep_osv(self, v: dict) -> Item:
        """An OSV record fetched by the watch (``osv_watch.py``): kept with the others, replacing an older copy."""
        v = {**v, "_fetched_at": v.get("_fetched_at") or sources.now_iso()}
        (self.osv_dir / f"{re.sub(r'[^A-Za-z0-9_.-]', '_', v['id'])}.json").write_text(json.dumps(v), encoding="utf-8")
        it = sources.from_osv(v, v["_fetched_at"])
        self.add(it)
        return it

    # ---------------------------------------- OSV advisories stay with whoever fetched them
    def shared(self) -> list[Item]:
        """The items published to the community: all but the advisories fetched from OSV for an organization's
        packages. Which advisories were fetched, and when, would tell the others what that organization runs
        (no name needs to be attached); they are public, and every member's agent fetches its own from OSV."""
        return [it for it in self.items.values() if it.provenance.source_kind != "advisory-db"]

    def advisories_affecting(self, packages: set[tuple[str, str]]) -> list[Item]:
        """The OSV advisories fetched so far that affect one of ``packages`` ((ecosystem, name), as an
        organization's files name them): what that organization's agent may read of them, and no more."""
        from risk_triage.tools import ECO

        out = []
        for it in self.items.values():
            if it.provenance.source_kind == "advisory-db" and any(
                    (ECO.get(str(p.get("ecosystem")).lower(), p.get("ecosystem")), p.get("name")) in packages
                    for p in it.packages):
                out.append(it)
        return out

    # ------------------------------------------------------------ queries
    def all(self) -> list[Item]:
        return list(self.items.values())

    def add(self, it: Item) -> None:
        with self._lock:
            self.items[it.id] = it
            self.feed_ids.discard(it.id)  # an item added by id is no longer the feed's to replace
            for its in self._by_feed.values():
                its.pop(it.id, None)

    def globe_items(self) -> list[dict]:
        """Items drawn on the globe: notable incidents, actors, IoC sets, findings."""
        out = []
        for it in self.items.values():
            if it.kind not in ("incident", "actor", "ioc", "finding", "report"):
                continue
            out.append(self.brief(it))
        return out

    def brief(self, it: Item) -> dict:
        return {
            "id": it.id, "kind": it.kind, "title": it.title, "summary": it.summary[:600], "severity": it.severity,
            "targets": it.targets, "date": it.date, "lossUsd": it.loss_usd, "stats": it.stats,
            "related": it.related[:8], "actors": it.actors, "addressCount": len(it.addresses),
            "provenance": it.provenance.__dict__,
        }


# what the sources list says a source of each format gives
FORMAT_KIND = {"aadapt": "technique", "attack-stix": "technique", "defillama-hacks": "incident", "addresses": "ioc",
               "rss": "advisory", "stix": "report", "csaf": "vex", "cyclonedx": "vex", "osv": "advisory",
               "kev": "exploited", "epss": "probability", "osv-changes": "advisory", "osv-query": "advisory",
               "curated-actors": "actor", "github-advisory": "advisory"}


def entry(src: feeds.Source) -> dict:
    """What every member's sources list says of a source, whatever its format: its name, where it is, its format, its
    schedule and why, its terms of use, whether it is on, and whom it concerns (a count of members, never who)."""
    return {"name": src.label, "feed": src.name, "url": src.page or src.url, "format": src.format,
            "formatTitle": feeds.FORMATS[src.format].title, "why": src.why, "terms": src.terms,
            "termsUrl": src.terms_url or None, "enabled": src.enabled, "builtIn": src.built_in,
            "declaredConditional": src.conditional, "tlp": src.tlp,
            "concerns": "all" if src.concerns is None else {"members": len(src.concerns)}}
