"""The fast path: a new or changed item is matched against every organization's inventory, without a model, and
a match raises the alert and opens the incident for the organizations it touches within seconds; the agent's
targeted triage of that item for those organizations follows (``targeted.py``).

Items come from the feeds' refreshes (new incidents, addresses newly on a sanctions or actor list), the OSV
watch (new and changed advisories for the ecosystems in use), CISA's KEV catalog (a CVE newly exploited in the
wild), uploaded reports, and the GitHub advisory webhook. The match (``risk_triage.match``) uses what can be
parsed from each organization's files (``risk_triage.extract_org``: the packages and versions of npm, PyPI, Go and
crates.io manifests and lockfiles, and of CycloneDX SBOM components by their package URL; addresses; hosts) and
what its analysis established (its components, their addresses and dependencies). An SBOM component of another
ecosystem, or without a package URL or a version, is not matched: the ``inventory`` tool lists it with why. An
organization is matched only against items it may read (their TLP), and its alert goes to it alone: what matched
would tell the others what it runs.

Each step is timed (``timing.py``): when the source published or modified the item, when Orrery fetched it, when
the match fired; the alert, the incident and later the findings carry those timings.

An organization's files are read from its storage namespace, as its service identity when no person's request is
behind the read (``State.actor``). When they cannot be read (the backend refuses or fails, its work no person starts is
stopped), nothing is matched for it as if it had no files: its screen says what failed and when its files are read
again, as each person reads it (``unread_of``, ``unread_for``), the source list counts the organizations whose
packages are missing from the OSV query, the records that arrived meanwhile wait, and ``retry_unread``
(``retries.py``) reads the files again (once its service identity acts again, when that was why), then matches those
records and asks OSV about its packages at once.
"""
from __future__ import annotations

import json
import threading
import time

from risk_triage import extract_org
from risk_triage import match as M
from risk_triage.model import Item

from .state import S, log
from .trial_results import uses_harness, workspace_analysis
from .viewer import Viewer, is_restricted

_INV: dict[str, tuple[str, M.Inventory]] = {}  # org -> (what it was built from, inventory)
_ALERTED: set[tuple] = set()  # (item, org, what matched): one alert per thing
_TRIAGE_REQUESTED: set[tuple] = set()  # a file save can alert before the source finishes processing the record
_INV_LOCK = threading.Lock()
# org -> its files could not be read: {"error", "since", "tries", "next", "items": {record id: source}} (the records
# that wait to be matched against them)
_UNREAD: dict[str, dict] = {}
UNREAD_AFTER = (30, 60, 120, 300)  # seconds before an organization's files are read again; then every 5 minutes


def _inv_key(oid: str) -> str:
    meta = S.orgs.meta(oid).read() or {}
    org = S.orgs.root / oid / "org.json"
    try:
        mtime = org.stat().st_mtime
    except OSError:
        mtime = 0
    return json.dumps([meta.get("files"), meta.get("storage"), mtime], sort_keys=True, default=str)


def inventory(oid: str) -> M.Inventory | None:
    """What can be matched for ``oid``: rebuilt when its files or its analysis change, kept in memory otherwise."""
    key = _inv_key(oid)
    with _INV_LOCK:
        hit = _INV.get(oid)
        if hit and hit[0] == key:
            return hit[1]
    files = S.orgs.read_files(oid)
    org = workspace_analysis(S, oid)[0] if uses_harness(S) else S.orgs.doc(oid, "org").read() or None
    if not files and not org:
        return None
    inv = M.inventory(oid, extract_org.extract(files), org)
    with _INV_LOCK:
        _INV[oid] = (key, inv)
    return inv


def _reason(e: Exception) -> str:
    from .identity import NoActor
    from .backend import BackendError

    if isinstance(e, BackendError):
        return f"{S.platform_name or 'Storage'} answered {e.status}: {e.message}"[:300]
    if isinstance(e, NoActor):
        return str(e)[:400]
    return f"{type(e).__name__}: {e}"[:300]


def _cannot_read(oid: str, e: Exception, waiting: list[tuple[Item, str | None]] = (), *, check_osv: bool = True) -> None:
    """``oid``'s files could not be read: said on its screen and counted in the source list, the records ``waiting``
    kept to be matched once they can be read, and the next read scheduled (``UNREAD_AFTER``)."""
    now = time.time()
    with _INV_LOCK:
        u = _UNREAD.setdefault(oid, {"since": now, "tries": 0, "items": {}})
        u["tries"] += 1
        u["error"] = _reason(e)
        u["next"] = now + UNREAD_AFTER[min(u["tries"], len(UNREAD_AFTER)) - 1]
        u["check_osv"] = u.get("check_osv", False) or check_osv
        for it, source in waiting:
            if u["items"].get(it.id) is None:
                u["items"][it.id] = source
    log.warning("files of %s could not be read (try %s; again in %ss): %s", oid, u["tries"], round(u["next"] - now),
                u["error"])
    S.emit({"type": "files-unread", "org": oid, "unread": unread_of(oid)})


def unread_of(oid: str) -> dict | None:
    """For ``oid``'s screen: why its files could not be read, since when, how often, when they are read again (None
    while its work no person starts is ``stopped``: once its service identity acts again, ``read_again``), and how
    many new records wait to be matched against them; None when they were read. Each person reads it as
    ``unread_for`` shapes it."""
    from .timing import iso

    with _INV_LOCK:
        u = _UNREAD.get(oid)
        if u is None:
            return None
        u = {"error": u["error"], "since": iso(u["since"]), "tries": u["tries"], "next": iso(u["next"]),
             "waiting": len(u["items"])}
    stopped = not S.trial and S.work_stopped(oid)
    return {**u, "next": None if stopped else u["next"], "stopped": stopped}


def unread_for(u: dict | None, reader: str | None) -> dict | None:
    """``unread_of`` as ``reader`` (``identity.reader_of``) reads it: an administrator whole; a member nothing while
    the organization's work no person starts is stopped (they read that it is off: ``identity.background_for``), and
    otherwise with the retry status."""
    if not u or reader == "administrator":
        return u
    return None if u.get("stopped") else {**u, "error": None}


def unread_count() -> int:
    """How many organizations' files could not be read (for the source list, which every member sees: no organization
    is named, nor why, which would name it)."""
    with _INV_LOCK:
        return len(_UNREAD)


def retry_unread(now: float | None = None) -> list[str]:
    """Read again the files of each organization whose read failed and is due; once read, the records that waited are
    matched against them and OSV is asked about its packages at its next look. Returns the organizations read."""
    from . import freshness

    now = time.time() if now is None else now
    with _INV_LOCK:
        # A connected organization waits for its identity to act again. The trial can retry local file reads.
        due = [oid for oid, u in _UNREAD.items() if u["next"] <= now and (S.trial or not S.work_stopped(oid))]
    read = []
    for oid in due:
        try:
            inventory(oid)
        except Exception as e:  # noqa: BLE001 - said on its screen again, with the next try
            _cannot_read(oid, e, check_osv=False)
            continue
        with _INV_LOCK:
            u = _UNREAD.pop(oid, None) or {"items": {}}
        S.emit({"type": "files-unread", "org": oid, "unread": None})
        by_source: dict[str | None, list[Item]] = {}
        for iid, source in u["items"].items():
            if iid in S.intel.items:
                by_source.setdefault(source, []).append(S.intel.items[iid])
        for source, items in by_source.items():
            on_items(items, source, only=oid)
        if u.get("check_osv"):
            freshness.soon("osv-query")  # its packages were missing from the last OSV query
        read.append(oid)
    return read


def read_again(oid: str) -> None:
    """``oid``'s service identity acts again: its files are read at the next look, not after the wait."""
    with _INV_LOCK:
        if oid in _UNREAD:
            _UNREAD[oid]["next"] = time.time()


def packages() -> set[tuple[str, str, str | None]]:
    """Every (ecosystem, name, version) the organizations' files name: what the OSV watch asks about. An organization
    whose files cannot be read is said so on its screen and in the source list (``_cannot_read``)."""
    out = set()
    for m in S.orgs.list():
        try:
            inv = inventory(m["id"])
        except Exception as e:  # noqa: BLE001 - shown, and read again (``retry_unread``)
            _cannot_read(m["id"], e)
            continue
        for p in (inv.packages if inv else []):
            out.add((p.ecosystem, p.name, p.version))
    return out


def ecosystems(cached_only: bool = False) -> set[str]:
    """The ecosystems the organizations' files use (``cached_only``: from the inventories already built, no read)."""
    if cached_only:
        with _INV_LOCK:
            return {p.ecosystem for _, inv in _INV.values() for p in inv.packages if p.ecosystem}
    return {e for e, _, _ in packages()}


def _label(it: Item) -> str:
    return {"advisory": "Advisory", "incident": "Incident", "ioc": "Indicator list", "report": "Report",
            "finding": "Result"}.get(it.kind, it.kind.capitalize())


def match_stored(oid: str) -> None:
    """Match the records already read against the organization's newly saved files."""
    try:
        on_items(S.intel.all(), None, only=oid)
    except Exception:  # noqa: BLE001 - keep the storage result
        log.exception("could not match existing records after storing files for %s", oid)


def _claim_once(seen: set[tuple], signature: tuple) -> bool:
    with _INV_LOCK:
        if signature in seen:
            return False
        seen.add(signature)
        return True


def on_items(items: list[Item], source: str | None, *, new_addresses: dict[str, list[str]] | None = None,
             fetched_at: str | None = None, triage: bool = True, extra_orgs=None, only: str | None = None) -> list[dict]:
    """Match each item against every organization (``only``: that one); alert, open incidents and queue targeted
    triage for the matches. ``new_addresses``: for a list that grew, only the addresses added (item id -> addresses).
    ``extra_orgs(item) -> [org]``: organizations to triage the item for although nothing matched mechanically (an
    uploaded report about what they depend on). An organization whose files cannot be read keeps the items it may
    read waiting (``_cannot_read``). When ``source`` is None, match stored records without recording a new arrival
    or queuing targeted triage. Returns one row per (item, organization) matched."""
    out = []
    orgs = [m for m in S.orgs.list() if only is None or m["id"] == only]
    audience: dict = {}  # item id -> (record key, principals or None for every member): once per batch, when needed

    def may(member: str | None, it: Item) -> bool:
        """Use one reading of the published policy to decide what each organization sees."""
        if it.provenance.source_kind == "advisory-db":  # never a shared record: by its own TLP
            return not is_restricted(it.provenance.tlp)
        if "map" not in audience:
            audience["map"] = Viewer(S, None).published()
        ent = audience["map"].get(it.id)
        if ent is None:
            return not is_restricted(it.provenance.tlp)
        return ent[1] is None or (bool(member) and member in ent[1])

    triage = triage and source is not None
    if source is not None:
        for it in items:
            p = it.provenance
            S.timings.seen(it.id, source, published=p.published_at, modified=(it.stats or {}).get("modified"),
                           fetched=fetched_at or p.fetched_at)
    hit: dict[str, set] = {it.id: set() for it in items}
    for m in orgs:
        oid = m["id"]
        mine = [it for it in items if may(f"organization:{oid}", it)]
        if not mine:
            continue
        try:
            inv = inventory(oid)
        except Exception as e:  # noqa: BLE001 - shown on its screen; the items wait until its files can be read
            _cannot_read(oid, e, [(it, source) for it in mine], check_osv=source is not None)
            continue
        if inv is None:
            continue
        for it in mine:
            found = M.match(it, inv, (new_addresses or {}).get(it.id))
            if not found:
                continue
            sig = (it.id, oid, tuple(sorted((x["kind"], x["what"], x["strength"]) for x in found)))
            hit[it.id].add(oid)
            if _claim_once(_ALERTED, sig):
                from_source = (source or S.timings.row(it.id).get("source")
                               or (it.provenance.extraction or {}).get("source") or it.provenance.publisher)
                out.append(_raise(oid, it, found, from_source))
            if triage and _claim_once(_TRIAGE_REQUESTED, sig):
                S.triage_item(oid, it.id, f"Orrery matched {it.id} against your files mechanically: "
                              + "; ".join(x["detail"] for x in found[:4]), found)
    for it in items:
        for oid in (extra_orgs(it) if extra_orgs else []):
            if oid not in hit[it.id] and triage and (only is None or oid == only):
                S.triage_item(oid, it.id, f"{_label(it)} {it.id} arrived ({it.title}); it may concern what you depend on.")
    return out


def _raise(oid: str, it: Item, found: list[dict], source: str) -> dict:
    """Raise the alert and, when warranted, open an incident for the matched organization."""
    row = S.timings.matched(it.id, oid)
    first = found[0]
    sev = it.severity or ("high" if first["strength"] in ("installed", "listed", "depends", "host") else "medium")
    if first["strength"] in ("declared", "unknown") and sev in ("critical", "high"):
        sev = "medium"  # nothing pins the version, or it could not be compared: the affected one may not be installed
    title = f"{_label(it)} {it.id}: {first['detail']}"[:240]
    alert = {"kind": "record-match", "org": oid, "record": it.id, "title": title, "severity": sev, "source": source,
             "matches": found[:8], "timing": row, "ts": time.time(), "block": None}
    S.alerts.append(alert)
    S.alerts = S.alerts[-200:]
    S.emit({"type": "alert", **alert})
    incident = M.worth_an_incident(it, found)
    if incident:
        from .first_line import _open_incident

        target = next((x["what"] for x in found if x["kind"] == "target"), None)
        ev = {"kind": "record-match", "source": "fast-path", "record": it.id, "target": target, "title": title,
              "detail": "; ".join(x["detail"] for x in found)[:1500] + (f"\n\n{it.summary[:600]}" if it.summary else ""),
              "severity": sev, "matches": found[:8], "timing": row}
        threading.Thread(target=_open_incident, args=(oid, ev), daemon=True).start()
    return {"org": oid, "item": it.id, "matches": found, "incident": incident, "timing": row}


def on_kev(cves: list[str], source: str) -> list[dict]:
    """CVEs newly listed as exploited in the wild by the catalog ``source`` (its id in the sources registry, under which
    the detection is timed and the alert says where it came from): each organization whose findings or advisories cite
    one is alerted now, and its findings about it move to the top (``urgency.py``)."""
    if not cves:
        return []
    new = {c.upper() for c in cves}
    out = []
    for m in S.orgs.list():
        oid = m["id"]
        tri = S.orgs.doc(oid, "triage").read() or {}
        for a in tri.get("assessments") or []:
            it = S.intel.items.get(a.get("item_id") or "")
            if it is None or a.get("applicability") == "ruled_out":
                continue
            hit = sorted(new & {x.upper() for x in cves_of(it)})
            if not hit:
                continue
            sig = (f"KEV:{hit[0]}", oid, a.get("component_id"))
            if not _claim_once(_ALERTED, sig):
                continue
            k = S.signals.kev.get(hit[0]) or {}
            S.timings.seen(f"KEV:{hit[0]}", source, published=k.get("added"), fetched=S.signals.kev_at or None)
            row = S.timings.matched(f"KEV:{hit[0]}", oid)
            found = [{"kind": "exploited", "strength": "listed", "what": hit[0], "ref": a["id"], "component": a.get("component_id"),
                      "detail": f"{hit[0]} ({it.id}, finding {a['id']} on {a.get('component_id')}) is now listed by "
                                f"{k.get('source') or 'a known exploited vulnerabilities catalog'} as exploited in the "
                                f"wild (added {k.get('added') or 'now'})"}]
            title = f"Exploited in the wild: {found[0]['detail']}"[:240]
            alert = {"kind": "record-match", "org": oid, "record": it.id, "title": title, "severity": "critical",
                     "source": source, "matches": found, "timing": row, "ts": time.time(), "block": None}
            S.alerts.append(alert)
            S.emit({"type": "alert", **alert})
            from .first_line import _open_incident

            threading.Thread(target=_open_incident, args=(oid, {
                "kind": "record-match", "source": "fast-path", "record": it.id, "target": None, "title": title,
                "detail": f"{a.get('title')}. {k.get('name') or ''} {k.get('action') or ''}".strip()[:1500],
                "severity": "critical", "matches": found, "timing": row}), daemon=True).start()
            out.append({"org": oid, "item": it.id, "cve": hit[0], "timing": row})
        if any(x["org"] == oid for x in out):
            S.emit({"type": "triage", "org": oid})
    return out


def cves_of(it: Item) -> list[str]:
    """The CVE ids an item names: its own id, its aliases, the vulnerabilities a report cites."""
    ids = [it.id, *((it.stats or {}).get("aliases") or []), *((it.stats or {}).get("vulnerabilities") or []), *it.related]
    return sorted({str(x).upper() for x in ids if str(x).upper().startswith("CVE-")})


def cited_cves() -> set[str]:
    """The CVEs the organizations' findings and the advisories about their packages name: what EPSS is asked for."""
    out: set[str] = set()
    for m in S.orgs.list():
        for a in (S.orgs.doc(m["id"], "triage").read() or {}).get("assessments") or []:
            for iid in [a.get("item_id"), *(a.get("merged") or [])]:
                it = S.intel.items.get(iid or "")
                if it is not None:
                    out.update(cves_of(it))
    for it in S.intel.items.values():
        if it.provenance.source_kind == "advisory-db":
            out.update(cves_of(it))
    return out


def forget(oid: str | None = None) -> None:
    """Drop the kept inventories (an organization's files changed)."""
    with _INV_LOCK:
        if oid:
            _INV.pop(oid, None)
        else:
            _INV.clear()
