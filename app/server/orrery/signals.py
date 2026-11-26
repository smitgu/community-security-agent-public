"""How soon a weakness is exploited, from the sources registry's signal sources, each checked on its own schedule
(``feeds.SOURCES``):

* catalogs of known exploited vulnerabilities (format ``kev``: CISA's, and any other catalog in its schema): a CVE
  listed there is exploited in the wild now;
* FIRST's EPSS (format ``epss``, one source at a time): the probability of exploitation activity against a CVE in the
  next 30 days, recomputed daily.

They set when a finding must be acted on (``urgency.py``, ``risk_triage.deadline``), never the model. EPSS is asked
only for the CVEs the organizations' findings and advisories cite, at most 100 per request, once a day per CVE.
"""
from __future__ import annotations

import json
import logging
import time
from pathlib import Path

import httpx

from risk_triage import sources

from . import feeds
from .feeds import Busy, FeedCache

log = logging.getLogger("orrery.signals")


def parse_kev(text: str) -> dict[str, dict]:
    doc = json.loads(text)
    out = {}
    for v in doc.get("vulnerabilities") or []:
        cve = str(v.get("cveID") or "").upper()
        if cve.startswith("CVE-"):
            out[cve] = {"added": v.get("dateAdded"), "due": v.get("dueDate"), "name": v.get("vulnerabilityName"),
                        "vendor": v.get("vendorProject"), "product": v.get("product"),
                        "ransomware": v.get("knownRansomwareCampaignUse"), "action": v.get("requiredAction")}
    if not out:
        raise ValueError("the KEV catalog lists nothing")
    return out


class Signals:
    def __init__(self, cache: FeedCache, root: Path, clock=time.time):
        self.cache, self.clock = cache, clock
        self.kev_by: dict[str, dict[str, dict]] = {}  # KEV source id -> CVE -> its listing
        self.kev: dict[str, dict] = {}  # CVE -> its listing in the first catalog that lists it (with that catalog)
        self.kev_at = ""  # when a catalog's copy last changed
        self.epss_path = root / "epss.json"
        try:
            self.epss: dict[str, dict] = json.loads(self.epss_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.epss = {}
        self.errors: dict[str, str] = {}
        self.last: dict[str, dict] = {}

    # ------------------------------------------------------------------ KEV
    def _merge(self) -> None:
        out: dict[str, dict] = {}
        for src in feeds.of_format("kev"):
            for cve, hit in (self.kev_by.get(src.name) or {}).items():
                out.setdefault(cve, {**hit, "source": src.label})
        self.kev = out

    def load(self) -> None:
        """Each KEV catalog's copy on disk, if any (no network)."""
        for src in feeds.of_format("kev"):
            body = self.cache.root / f"{src.name}.body"
            if body.exists() and self.cache.meta(src.name).get("url") in (None, src.url):
                try:
                    self.kev_by[src.name] = parse_kev(body.read_text(encoding="utf-8"))
                    self.kev_at = max(self.kev_at, self.cache.meta(src.name).get("fetched_at") or "")
                except ValueError as e:
                    self.errors[src.name] = f"{src.label}: {e}"
        self._merge()

    def refresh_kev(self, name: str | None = None, force: bool = True) -> list[str]:
        """Ask each KEV catalog (``name``: that one) whether it changed. Returns the CVEs listed since its last copy
        (none on a catalog's first)."""
        new: set[str] = set()
        for src in [s for s in feeds.of_format("kev") if name is None or s.name == name]:
            try:
                text, at = self.cache.get(src.name, src.url, feeds.interval(src.name), headers=feeds.request_headers(src),
                                          force=force, validate=parse_kev)
                got = parse_kev(text)
                self.errors.pop(src.name, None)
            except Exception as e:  # noqa: BLE001 - the last copy stays
                self.errors[src.name] = f"{src.label}: {e}"[:200]
                self.last[src.name] = self.cache.last.get(src.name, {"ok": False})
                continue
            before = self.kev_by.get(src.name)
            if before:
                new |= set(got) - set(before)
            self.kev_by[src.name] = got
            self.kev_at = max(self.kev_at, at or "")
            self.last[src.name] = self.cache.last.get(src.name, {"ok": True})
        self.follow_registry()
        return sorted(new)

    def follow_registry(self) -> None:
        """A catalog turned off in the registry lists nothing any more (no network: one turned on is read at the
        scheduler's next look)."""
        for gone in set(self.kev_by) - {s.name for s in feeds.of_format("kev")}:
            self.kev_by.pop(gone)
        self._merge()

    def kev_for(self, cves) -> dict | None:
        for c in cves:
            hit = self.kev.get(str(c).upper())
            if hit:
                return {"cve": str(c).upper(), **hit}
        return None

    # ----------------------------------------------------------------- EPSS
    def refresh_epss(self, cves, force: bool = False) -> int:
        """EPSS scores for ``cves`` not asked for today, from the EPSS source that is on. Returns how many came back."""
        api = feeds.of_format("epss")
        if not api:
            raise RuntimeError("no EPSS source is on in the sources registry")
        src = api[0]
        now = self.clock()
        day = feeds.interval(src.name)
        due = sorted({str(c).upper() for c in cves if str(c).upper().startswith("CVE-")
                      and (force or now - float((self.epss.get(str(c).upper()) or {}).get("ts") or 0) >= day)})
        got = 0
        try:
            for i in range(0, len(due), 100):
                chunk = due[i:i + 100]
                r = httpx.get(src.url, params={"cve": ",".join(chunk)}, timeout=30, headers=feeds.request_headers(src))
                if r.status_code in (429, 503):
                    raise Busy(r.status_code, feeds.retry_after(feeds.headers_of(r)))
                r.raise_for_status()
                rows = {str(x.get("cve")).upper(): x for x in (r.json().get("data") or [])}
                for c in chunk:  # a CVE EPSS does not score yet is remembered as asked, so it is not asked again today
                    x = rows.get(c)
                    self.epss[c] = {"ts": now, "fetched_at": sources.now_iso(),
                                    **({"epss": float(x.get("epss") or 0), "percentile": float(x.get("percentile") or 0),
                                        "date": x.get("date")} if x else {"epss": None})}
                    got += 1 if x else 0
            self.errors.pop(src.name, None)
            self.last[src.name] = {"ok": True, "conditional": None}
        except Exception as e:  # noqa: BLE001 - the scores already known stay
            self.errors[src.name] = f"{src.label}: {e}"[:200]
            self.last[src.name] = {"ok": False, "wait": getattr(e, "wait", None)}
        if due:
            try:
                self.epss_path.write_text(json.dumps(self.epss), encoding="utf-8")
            except OSError as e:
                log.warning("EPSS cache not written: %s", e)
        return got

    def epss_for(self, cves) -> dict | None:
        """The highest EPSS score among ``cves``, with the CVE it is for."""
        best = None
        for c in cves:
            x = self.epss.get(str(c).upper())
            if x and x.get("epss") is not None and (best is None or x["epss"] > best["epss"]):
                best = {"cve": str(c).upper(), **x}
        return best

    # -------------------------------------------------------------- sources
    def source_entries(self) -> list[dict]:
        from .intel import entry

        out = []
        for src in feeds.of_format("kev"):
            m = self.cache.meta(src.name)
            err = self.errors.get(src.name)
            out.append({**entry(src), "kind": "exploited", "fetchedAt": m.get("fetched_at") or "",
                        "checkedAt": m.get("checked_at") or m.get("fetched_at") or "", "sha256": (m.get("sha256") or "")[:16],
                        "count": len(self.kev_by.get(src.name) or {}),
                        "note": "CVEs exploited in the wild: a finding about one is acted on now",
                        "intervalSeconds": feeds.interval(src.name), "conditional": m.get("conditional"),
                        "notModified": int(m.get("not_modified") or 0), "checks": int(m.get("checks") or 0),
                        **({"stale": True, "error": err} if err else {})})
        for src in feeds.of_format("epss"):
            scored = [x for x in self.epss.values() if x.get("epss") is not None]
            last = max((x.get("fetched_at") or "" for x in self.epss.values()), default="")
            out.append({**entry(src), "kind": "probability", "fetchedAt": last, "checkedAt": last, "sha256": "",
                        "count": len(scored), "note": "30-day exploitation probability of the CVEs the organizations' "
                                                      "findings cite",
                        "intervalSeconds": feeds.interval(src.name), "conditional": None,
                        **({"stale": True, "error": self.errors[src.name]} if src.name in self.errors else {})})
        return out
