"""New and changed OSV advisories for the ecosystems the organizations use, within minutes of OSV publishing them.

Two checks, each a source of the sources registry with its own schedule (``feeds.SOURCES``: the source in format
``osv-changes`` names the bucket, the one in format ``osv-query`` the API):

* ``changes`` reads the head of each ecosystem's ``modified_id.csv`` in OSV's public bucket (newest first,
  ``<modified time>,<id>`` per line) with a byte range and the ETag of the last read, so an unchanged list costs
  a ``304``; the records modified since the last read are fetched one by one from the bucket. The first read
  only notes where the list stands: what was there before is what the analyses already looked at.
* ``reconcile`` asks OSV's batch query once for every package the organizations' files name, and fetches the
  advisories that are new or modified since the last answer, in case the change list moved past more records
  than its head holds. A package asked about for the first time is noted, not reported.

What either returns goes to the fast path (``fast_path.py``), which matches it against each organization's
packages and versions. The records stay with Orrery (``IntelStore.keep_osv``): they are not shared records.
"""
from __future__ import annotations

import json
import logging
import time
from datetime import datetime
from pathlib import Path

import httpx

from risk_triage import sources

from . import feeds
from .feeds import Busy

log = logging.getLogger("orrery.osv")

HEAD_BYTES = 64 * 1024
MAX_PER_PASS = 100  # records fetched per check; the rest come with the next check or the reconciliation


def _source(fmt: str) -> feeds.Source:
    """The source of format ``fmt`` that is on; raises when none is (the check says so)."""
    on = feeds.of_format(fmt)
    if not on:
        raise RuntimeError(f"no {fmt} source is on in the sources registry")
    return on[0]


def _when(ts: str) -> datetime | None:
    try:
        return datetime.fromisoformat(ts.strip().replace("Z", "+00:00"))
    except ValueError:
        return None


class OsvWatch:
    def __init__(self, root: Path, keep, clock=time.time):
        """``keep(record) -> Item``: stores a fetched record (``IntelStore.keep_osv``)."""
        self.path = root / "osv-watch.json"
        self.keep, self.clock = keep, clock
        try:
            self.state = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.state = {}
        self.state.setdefault("ecosystems", {})
        self.state.setdefault("known", {})  # advisory id -> its modified time, as the batch query gave it
        self.state.setdefault("queried", [])  # packages asked about before ("eco/name@version")
        self.errors: dict[str, str] = {}
        self.last: dict[str, dict] = {}

    def _save(self) -> None:
        try:
            self.path.write_text(json.dumps(self.state), encoding="utf-8")
        except OSError as e:
            log.warning("OSV watch state not written: %s", e)

    def _get(self, url: str, headers: dict | None = None, src: feeds.Source | None = None):
        r = httpx.get(url, timeout=20, headers={**(feeds.request_headers(src) if src else {"user-agent": feeds.USER_AGENT}),
                                                **(headers or {})})
        if r.status_code in (429, 503):
            raise Busy(r.status_code, feeds.retry_after(feeds.headers_of(r)))
        return r

    def _record(self, url: str, modified: str | None, src: feeds.Source | None = None) -> dict:
        r = self._get(url, src=src)
        r.raise_for_status()
        v = r.json()
        v["_fetched_at"] = sources.now_iso()
        if modified and not v.get("modified"):
            v["modified"] = modified
        return v

    # ------------------------------------------------------------ change list
    def changes(self, ecosystems) -> list:
        """The advisories modified since the last read of each ecosystem's change list, as items."""
        src = _source("osv-changes")
        bucket = src.url.rstrip("/")
        out, conditional, ok, wait = [], None, True, None
        for eco in sorted(set(ecosystems)):
            st = self.state["ecosystems"].setdefault(eco, {})
            try:
                h = {"Range": f"bytes=0-{HEAD_BYTES - 1}"}
                if st.get("etag"):
                    h["If-None-Match"] = st["etag"]
                r = self._get(f"{bucket}/{eco}/modified_id.csv", h, src)
                st["checked_at"] = sources.now_iso()
                st["checks"] = int(st.get("checks") or 0) + 1
                if r.status_code == 304:
                    st["not_modified"] = int(st.get("not_modified") or 0) + 1
                    conditional = True
                    continue
                r.raise_for_status()
                hd = feeds.headers_of(r)
                conditional = bool(hd.get("etag")) if conditional is None else conditional and bool(hd.get("etag"))
                text = r.text
                lines = text.splitlines()
                if r.status_code == 206 and not text.endswith("\n"):
                    lines = lines[:-1]  # the range cut the last line
                rows = []
                for ln in lines:
                    ts, _, vid = ln.partition(",")
                    w = _when(ts)
                    if w and vid.strip():
                        rows.append((w, ts.strip(), vid.strip().split("/")[-1]))
                st["etag"] = hd.get("etag")
                if not rows:
                    continue
                cursor = _when(st.get("cursor") or "")
                newest = max(rows)[1]
                if cursor is None:  # the first read: where the list stands now
                    st["cursor"] = newest
                    continue
                new = sorted((x for x in rows if x[0] > cursor), reverse=False)
                st["overflow"] = bool(len(new) == len(rows) and r.status_code == 206)  # the reconciliation catches up
                for w, ts, vid in new[:MAX_PER_PASS]:
                    v = self._record(f"{bucket}/{eco}/{vid}.json", ts, src)
                    out.append(self.keep(v))
                st["cursor"] = (new[:MAX_PER_PASS][-1][1] if len(new) > MAX_PER_PASS else newest) if new else st["cursor"]
                self.errors.pop(f"modified:{eco}", None)
            except Exception as e:  # noqa: BLE001 - the next check tries again
                ok, wait = False, max(wait or 0, getattr(e, "wait", None) or 0) or None
                self.errors[f"modified:{eco}"] = f"OSV {eco} changes: {type(e).__name__}: {e}"[:200]
        self.last[src.name] = {"ok": ok, "conditional": conditional, "wait": wait}
        self._save()
        return out

    # ------------------------------------------------------------ batch query
    def reconcile(self, packages) -> list:
        """Advisories new or modified since the last batch query for ``packages`` ((ecosystem, name, version))."""
        src = _source("osv-query")
        api = src.url.rstrip("/")
        pk = sorted({(e, n, v) for e, n, v in packages if e and n}, key=lambda x: (x[0], x[1], x[2] or ""))
        if not pk:
            self.last[src.name] = {"ok": True, "conditional": None}
            return []
        queried = set(self.state["queried"])
        known = self.state["known"]
        out = []
        try:
            fresh: dict[str, str] = {}
            first: set[str] = set()
            for i in range(0, len(pk), 100):
                chunk = pk[i:i + 100]
                qs = [{"package": {"ecosystem": e, "name": n}, **({"version": v} if v else {})} for e, n, v in chunk]
                r = httpx.post(f"{api}/querybatch", json={"queries": qs}, timeout=40, headers=feeds.request_headers(src))
                if r.status_code in (429, 503):
                    raise Busy(r.status_code, feeds.retry_after(feeds.headers_of(r)))
                r.raise_for_status()
                for (e, n, v), res in zip(chunk, r.json().get("results") or []):
                    key = f"{e}/{n}@{v or ''}"
                    for x in res.get("vulns") or []:
                        fresh[x["id"]] = x.get("modified") or ""
                        if key not in queried:
                            first.add(x["id"])
                    queried.add(key)
            for vid, mod in sorted(fresh.items()):
                if vid in first and vid not in known:
                    known[vid] = mod  # noted, not reported: the analysis of what it is about already looks at it
                    continue
                if known.get(vid) == mod:
                    continue
                v = self._record(f"{api}/vulns/{vid}", mod, src)
                known[vid] = mod
                out.append(self.keep(v))
            self.state["queried"] = sorted(queried)
            self.errors.pop("query", None)
            self.last[src.name] = {"ok": True, "conditional": None}
        except Exception as e:  # noqa: BLE001
            self.errors["query"] = f"{src.label}: {type(e).__name__}: {e}"[:200]
            self.last[src.name] = {"ok": False, "wait": getattr(e, "wait", None)}
        self._save()
        return out

    # -------------------------------------------------------------- sources
    def source_entries(self, ecosystems) -> list[dict]:
        from .intel import entry

        ecos = {e: self.state["ecosystems"].get(e, {}) for e in sorted(set(ecosystems))}
        checked = max((s.get("checked_at") or "" for s in ecos.values()), default="")
        errs = [v for k, v in self.errors.items() if k.startswith("modified:")]
        out = []
        for src in feeds.of_format("osv-changes"):
            out.append({**entry(src), "kind": "advisory", "fetchedAt": checked, "checkedAt": checked, "sha256": "",
                        "count": len(ecos),
                        "note": ("ecosystems in use: " + ", ".join(ecos)) if ecos else "no ecosystem in use yet",
                        "intervalSeconds": feeds.interval(src.name),
                        "conditional": True if any(s.get("etag") for s in ecos.values()) else None,
                        "notModified": sum(int(s.get("not_modified") or 0) for s in ecos.values()),
                        "checks": sum(int(s.get("checks") or 0) for s in ecos.values()),
                        **({"stale": True, "error": errs[0]} if errs else {})})
        for src in feeds.of_format("osv-query"):
            out.append({**entry(src), "kind": "advisory", "fetchedAt": "", "checkedAt": "", "sha256": "",
                        "count": len(self.state["known"]),
                        "note": "advisories for the packages the organizations' files name; each organization reads "
                                "only those about its own packages",
                        "intervalSeconds": feeds.interval(src.name), "conditional": None,
                        **({"stale": True, "error": self.errors["query"]} if "query" in self.errors else {})})
        return out
