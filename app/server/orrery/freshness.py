"""The registered sources, each kept fresh on its own schedule while the server runs.

Every few seconds the scheduler (``feeds.Schedule``) looks at which sources are due: each source the sources registry
has on (``feeds.SOURCES``) has its own interval, suited to how fast it changes and to its publisher's terms (as
shipped: OSV's change lists and DeFiLlama's incidents every two minutes, CISA KEV and the OFAC list every half hour,
EPSS and MITRE AADAPT daily, the FBI notice weekly), asked with conditional requests and backed off after a failure or
a Retry-After. Each source is checked as its format says (``feeds.FORMATS``): its items read into the store
(``intel.py``), a catalog of exploited CVEs or the EPSS scores (``signals.py``), OSV's change lists and API
(``osv_watch.py``). A copy that cannot be fetched keeps the last good one, and its source entry says since when
(``stale``, ``error``, ``fetchedAt``). When an administrator changes the registry, the scheduler takes it up at its
next look (``registry_changed``): a source turned on is checked at once, one turned off gives its items no more.

What a check brings that was not there before goes to the fast path at once (``fast_path.py``): new incidents and
addresses newly listed, new and changed OSV advisories, CVEs newly exploited in the wild. When a feed changed, its
IoC addresses are watched again and the shared records are published again, so the agents read the new copy.
``ORRERY_FEED_REFRESH_MINUTES=0`` turns the polling off.
"""
from __future__ import annotations

import asyncio
import time

from . import fast_path, feeds
from .intel import entry, feed_names
from .state import S, log
from .watch import list_ioc

TICK = 5  # seconds between looks at what is due
OFF_PLATFORM = "off: a platform administrator turns it on"  # connected: a platform administrator holds the registry
OFF_TRIAL = "off: turn it on under Administration › Sources"  # the local trial has no platform administrator
POLLED = ("items", "signal", "osv", "local")  # the kinds of format the scheduler checks (push sources are not polled)


def interval_minutes(env: dict | None = None) -> float | None:
    """``ORRERY_FEED_REFRESH_MINUTES``: 0 when the polling is off, the floor it sets for every source in minutes, or
    None when unset (each source keeps its own interval)."""
    if feeds.polling_off(env):
        return 0
    floor = feeds.global_floor(env)
    return floor / 60 if floor else None


def refresh_once() -> list[str]:
    """One pass over the public feeds that are due by their interval (no scheduler): fetch what is due, and pass on
    what changed. Returns the names of the feeds that changed."""
    changed = S.intel.refresh()
    _after_feeds(changed)
    return changed


def _after_feeds(changed: list[str], *, notify: bool = True) -> None:
    if changed:
        for it in S.intel.all():
            if it.kind == "ioc":
                list_ioc(it, replace=True)
        S.request_sync()
        log.info("feeds refreshed: %s", ", ".join(changed))
    for ch in S.intel.take_changes():
        fast_path.on_items(ch.new + [S.intel.items[k] for k in ch.new_addresses if k in S.intel.items and
                                     all(x.id != k for x in ch.new)],
                           ch.feed, new_addresses=ch.new_addresses, fetched_at=ch.fetched_at)
    # the screen's source list shows each source's schedule, age and whether its last check failed
    if notify:
        S.emit({"type": "intel-sources", "sources": source_list(), "errors": S.intel.errors, "changed": changed})


def _push_entry(src: feeds.Source) -> dict:
    from .routes.hooks import secret

    on = src.enabled and bool(secret())
    return {**entry(src), "kind": "advisory", "fetchedAt": "", "checkedAt": "", "sha256": "", "count": 0,
            "conditional": None, "push": True, "enabled": on,
            "note": ("signed deliveries go to the fast path as they arrive" if on else
                     "off until Orrery's operator sets up GitHub's deliveries" if src.enabled else
                     "off in the sources registry")}


def source_list(schedule: feeds.Schedule | None = None) -> list[dict]:
    """Every registered source with its schedule and its last detection delay, for the sources list; a source that is
    off is listed as off."""
    schedule = schedule or _SCHEDULE.get("current")
    actors = [{**entry(s), "kind": "actor", "count": sum(1 for i in S.intel.items.values() if i.kind == "actor"),
               "fetchedAt": "", "checkedAt": "", "sha256": "", "conditional": None,
               "intervalSeconds": feeds.interval(s.name)} for s in feeds.of_format("curated-actors")]
    push = [_push_entry(s) for s in feeds.of_format("github-advisory")]
    out = [*S.intel.sources, *S.signals.source_entries(), *S.osv.source_entries(fast_path.ecosystems(cached_only=True)),
           *actors, *push]
    listed = {x.get("feed") for x in out}
    # every registered source is listed: one on that has not been checked yet says so, one off is listed as off
    off = OFF_TRIAL if S.trial else OFF_PLATFORM
    out += [{**entry(s), "kind": "", "fetchedAt": "", "checkedAt": "", "sha256": "", "count": 0, "conditional": None,
             "intervalSeconds": feeds.interval(s.name),
             "note": "not checked yet: checked at the scheduler's next look" if s.enabled else off}
            for s in feeds.SOURCES.values() if s.name not in listed]
    unread = fast_path.unread_count()
    refresh_off = feeds.polling_off()
    for x in out:
        if unread and feeds.SOURCES.get(x.get("feed") or "") and feeds.SOURCES[x["feed"]].kind == "osv":
            x["unread"] = {"organizations": unread}  # what these checks miss now, without names or why
        feed = x.get("feed")
        x["refreshOff"] = refresh_off and not x.get("push", False)
        if schedule and feed in schedule.next:
            st = schedule.state(feed)
            x["nextCheck"] = st["nextCheck"]
            x["failures"] = st["failures"]
        last = S.timings.last_for_source(feed) if feed else None
        if last:
            x["detection"] = {k: last.get(k) for k in ("item", "fetchedAfter", "basis", "published", "modified", "fetched")}
    return out


_SCHEDULE: dict[str, feeds.Schedule] = {}


def soon(fmt: str) -> None:
    """Check the sources of format ``fmt`` at the scheduler's next look (an organization's packages could not be read
    before)."""
    schedule = _SCHEDULE.get("current")
    if schedule is None:
        return
    for s in feeds.of_format(fmt):
        if s.name in schedule.next:
            schedule.next[s.name] = min(schedule.next[s.name], schedule.clock())


def registry_changed(changed: str | None = None) -> list[str]:
    """Take up a change of the sources registry: what a source no longer on gave leaves the store (and the shared
    records, at the publication this asks for); the source just ``changed`` is read again at once from its copy on disk,
    as its record now says (its TLP, the members it concerns), so the publication this asks for already carries that;
    and the scheduler checks the sources on now, one newly on, or the one just changed, at once. Returns the keys of the
    shared records withdrawn on purpose."""
    from .commons import records_from_items

    gone = S.intel.follow_registry()
    keys = [r.key for r in records_from_items([i for i in gone if i.provenance.source_kind != "advisory-db"])]
    S.retiring.update(keys)
    if changed:
        reread = S.intel.reread([changed])
        if reread:
            _after_feeds(reread)  # its records as the registry says now: published again, and what is new matched
    S.signals.follow_registry()  # a catalog turned off no longer lists anything
    schedule = _SCHEDULE.get("current")
    if schedule is not None:
        schedule.follow(feeds.enabled(POLLED))
        if changed in schedule.next:
            schedule.next[changed] = schedule.clock()
    S.request_sync()
    S.emit({"type": "intel-sources", "sources": source_list(), "errors": S.intel.errors, "changed": []})
    return keys


def poll(names: list[str], schedule: feeds.Schedule) -> dict:
    """Check the named sources (all due), each as its format says, and pass on what they brought. Returns what each
    check found."""
    found: dict[str, int] = {}
    changed: list[str] = []
    fmt = {n: feeds.SOURCES[n].format for n in names if n in feeds.SOURCES}
    intel = [n for n in names if n in feed_names()]
    if intel:
        changed = S.intel.refresh(only=intel, force=True)
        for n in intel:
            last = S.intel.cache.last.get(n) or {"ok": n not in S.intel.cache.failed and n not in S.intel._errors}
            schedule.done(n, last.get("ok", True), last.get("wait"), last.get("conditional"))
        _after_feeds(changed, notify=False)
        found["feeds"] = len(changed)
    for n in names:
        f = fmt.get(n)
        if f == "curated-actors":
            S.intel.refresh(only=[])  # the curated file: read again when it changed
            schedule.done(n, True)
        elif f == "osv-changes":
            items = S.osv.changes(fast_path.ecosystems())
            last = S.osv.last.get(n) or {}
            schedule.done(n, last.get("ok", True), last.get("wait"), last.get("conditional"))
            fast_path.on_items(items, n)  # each detection under the source's registry id
            found[n] = len(items)
        elif f == "osv-query":
            items = S.osv.reconcile(fast_path.packages())
            last = S.osv.last.get(n) or {}
            schedule.done(n, last.get("ok", True), last.get("wait"))
            fast_path.on_items(items, n)
            found[n] = len(items)
        elif f == "kev":
            new = S.signals.refresh_kev(n)
            last = S.signals.last.get(n) or {}
            schedule.done(n, last.get("ok", True), last.get("wait"), last.get("conditional"))
            fast_path.on_kev(new, n)
            found[n] = len(new)
        elif f == "epss":
            S.signals.refresh_epss(fast_path.cited_cves())
            last = S.signals.last.get(n) or {}
            schedule.done(n, last.get("ok", True), last.get("wait"))
    S.emit({"type": "intel-sources", "sources": source_list(schedule), "errors": S.intel.errors, "changed": changed})
    from . import targeted

    if not S.acp_trial:
        targeted.resume()  # retry targeted triage that waited for the backend
    return found


async def run(clock=time.time) -> None:
    """Check each source when it is due until cancelled; a failed pass is logged and the next one runs as usual."""
    if feeds.polling_off():
        log.info("feed refresh is off (ORRERY_FEED_REFRESH_MINUTES=0)")
        return
    schedule = _SCHEDULE["current"] = feeds.Schedule(feeds.enabled(POLLED), clock=clock)
    try:
        if not S.trial:
            # The connected startup has already checked feeds when their copies were due.
            now = clock()
            for n in schedule.names:
                if n in feed_names():
                    age = now - float(S.intel.cache.meta(n).get("ts") or 0)
                    schedule.next[n] = now + max(0.0, feeds.interval(n) - age)
            await asyncio.sleep(TICK)
        while True:
            due = schedule.due()
            if due:
                try:
                    await asyncio.to_thread(poll, due, schedule)
                except Exception as e:  # noqa: BLE001 - the last good copies stay
                    log.warning("source check failed: %s", e)
                    for n in due:
                        if schedule.next.get(n, 0) <= clock():
                            schedule.done(n, False)
            await asyncio.sleep(TICK)
    finally:
        if _SCHEDULE.get("current") is schedule:
            _SCHEDULE.pop("current")
