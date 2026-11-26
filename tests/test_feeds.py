"""Each public source on its own schedule, asked politely: intervals per source, conditional requests that cost
an unchanged source a 304, backoff after failures and Retry-After, the OSV change list read by its head, KEV and
EPSS, and what a refresh brought for the fast path. Every HTTP call goes to a stand-in."""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app" / "server"))

from risk_triage import sources  # noqa: E402

from orrery import feeds, intel, osv_watch, signals, timing  # noqa: E402
from orrery.labels import LabelIndex  # noqa: E402

A1, A2, A3 = "0x" + "1" * 40, "0x" + "2" * 40, "0x" + "3" * 40


class Resp:
    def __init__(self, text: str = "", status: int = 200, headers: dict | None = None, data=None):
        self.text, self.status_code, self.headers, self._data = text, status, headers or {}, data

    def raise_for_status(self):
        if self.status_code >= 400:
            import httpx

            raise httpx.HTTPStatusError(f"HTTP {self.status_code}", request=None, response=None)

    def json(self):
        return self._data if self._data is not None else json.loads(self.text)


class Web:
    """A stand-in HTTP layer: answers by URL, and records each request with its headers."""

    def __init__(self, routes):
        self.routes, self.calls = routes, []

    def get(self, url, **kw):
        self.calls.append((url, dict(kw.get("headers") or {}), kw.get("params")))
        r = self.routes(url, kw.get("headers") or {}, kw.get("params"))
        return r

    def post(self, url, **kw):
        self.calls.append((url, kw.get("json"), None))
        return self.routes(url, kw.get("json") or {}, None)


# ------------------------------------------------------------------ intervals per source
def test_each_source_has_its_own_interval_and_reason_and_can_be_set_per_source():
    assert feeds.interval("defillama_hacks", {}) == 120 and feeds.interval("osv_modified", {}) == 120
    assert feeds.interval("ofac_eth", {}) == 1800 and feeds.interval("kev", {}) == 1800
    assert feeds.interval("aadapt", {}) == 86400 and feeds.interval("epss", {}) == 86400
    assert feeds.interval("fbi_psa_bybit", {}) == 7 * 86400
    assert all(s.why for s in feeds.SOURCES.values())
    assert feeds.interval("defillama_hacks", {"ORRERY_FEED_DEFILLAMA_HACKS_SECONDS": "300"}) == 300
    assert feeds.interval("defillama_hacks", {"ORRERY_FEED_DEFILLAMA_HACKS_SECONDS": "5"}) == 60  # never below its floor
    # the old single knob: a floor for every source (slower, never faster), and 0 turns the polling off
    assert feeds.interval("defillama_hacks", {"ORRERY_FEED_REFRESH_MINUTES": "10"}) == 600
    assert feeds.interval("aadapt", {"ORRERY_FEED_REFRESH_MINUTES": "10"}) == 86400
    assert feeds.polling_off({"ORRERY_FEED_REFRESH_MINUTES": "0"}) and not feeds.polling_off({})


def test_the_schedule_backs_off_after_failures_honours_retry_after_and_slows_a_source_without_validators():
    now = [1000.0]
    s = feeds.Schedule(["defillama_hacks", "aadapt"], clock=lambda: now[0], env={})
    assert s.due() == ["defillama_hacks", "aadapt"]  # every source once at start
    assert s.done("defillama_hacks", True, conditional=True) == 120
    assert s.done("aadapt", True, conditional=True) == 86400
    now[0] += 121
    assert s.due() == ["defillama_hacks"]
    # failures: the first is tried again soon, then each wait doubles, up to six hours
    assert [s.done("defillama_hacks", False) for _ in range(3)] == [120, 240, 480]
    assert s.done("aadapt", False) == 300 and s.done("aadapt", False) == 600
    for _ in range(20):
        s.done("aadapt", False)
    assert s.state("aadapt")["failures"] == 22 and s.done("aadapt", False) == feeds.MAX_BACKOFF
    assert s.done("defillama_hacks", True, conditional=True) == 120  # a success resets it
    # the publisher asks to wait: its Retry-After wins over a shorter backoff
    assert s.done("defillama_hacks", False, wait=900) == 900
    assert s.done("defillama_hacks", True, conditional=True) == 120
    # a source that answers without ETag or Last-Modified downloads everything: its slower plain interval
    assert s.done("defillama_hacks", True, conditional=False) == feeds.SOURCES["defillama_hacks"].plain == 600


def test_retry_after_reads_seconds_and_http_dates():
    assert feeds.retry_after({"retry-after": "120"}) == 120
    assert 0 < feeds.retry_after({"retry-after": time.strftime("%a, %d %b %Y %H:%M:%S GMT",
                                                                time.gmtime(time.time() + 600))}) <= 601
    assert feeds.retry_after({}) is None


# ------------------------------------------------------------------ conditional requests
def test_a_check_sends_the_validators_and_a_304_costs_no_body(tmp_path, monkeypatch):
    sent = []

    def routes(url, headers, params):
        sent.append(dict(headers))
        if headers.get("If-None-Match") == '"v1"':
            return Resp("", 304)
        return Resp(f"{A1}\n", 200, {"ETag": '"v1"', "Last-Modified": "Wed, 07 Oct 2026 10:00:00 GMT"})

    web = Web(routes)
    monkeypatch.setattr(feeds.httpx, "get", web.get)
    c = feeds.FeedCache(tmp_path)
    text, at = c.get("ofac_eth", "https://example.test/ofac", 1800)
    assert text == f"{A1}\n" and c.last["ofac_eth"] == {"ok": True, "changed": True, "conditional": True, "status": 200}
    assert "If-None-Match" not in sent[0]
    assert c.get("ofac_eth", "https://example.test/ofac", 1800) == (text, at) and len(sent) == 1  # fresh: not asked
    text2, at2 = c.get("ofac_eth", "https://example.test/ofac", 1800, force=True)
    assert sent[1]["If-None-Match"] == '"v1"' and sent[1]["If-Modified-Since"] == "Wed, 07 Oct 2026 10:00:00 GMT"
    assert (text2, at2) == (text, at)  # unchanged: the same copy, fetched when it was
    m = c.meta("ofac_eth")
    assert m["not_modified"] == 1 and m["checks"] == 2 and c.last["ofac_eth"]["status"] == 304


def test_a_429_with_retry_after_keeps_the_copy_and_says_how_long_to_wait(tmp_path, monkeypatch):
    c = feeds.FeedCache(tmp_path)
    monkeypatch.setattr(feeds.httpx, "get", lambda url, **kw: Resp("[1]", 200))
    c.get("defillama_hacks", "https://example.test/hacks", 120)
    monkeypatch.setattr(feeds.httpx, "get", lambda url, **kw: Resp("slow down", 429, {"Retry-After": "300"}))
    assert c.get("defillama_hacks", "https://example.test/hacks", 120, force=True)[0] == "[1]"
    assert c.last["defillama_hacks"]["ok"] is False and c.last["defillama_hacks"]["wait"] == 300
    assert "429" in c.failed["defillama_hacks"]


# ------------------------------------------------------------------ what a refresh brings, for the fast path
def _hack(name, date, amount=5e6):
    return {"name": name, "date": date, "amount": amount, "technique": "Private key compromised",
            "classification": "Infrastructure", "chain": ["Ethereum"], "targetType": "CeFi"}


def test_a_refresh_keeps_what_is_new_for_the_fast_path(tmp_path, monkeypatch):
    actors = tmp_path / "actors.yaml"
    actors.write_text("actors: []\n", encoding="utf-8")
    labels = LabelIndex()
    target = next(iter(labels.clusters))  # an entity on the globe: an incident naming it is drawn whatever its size
    name = labels.clusters[target].name
    now = int(time.time())
    feed = {"hacks": [_hack("Old Protocol", now - 400 * 86400, 200e6)], "ofac": f"{A1}\n"}

    def routes(url, headers, params):
        if "llama" in url:
            return Resp(json.dumps(feed["hacks"]), 200, {"ETag": f'"{len(feed["hacks"])}"'})
        if "ofac" in url or "sanctioned" in url:
            return Resp(feed["ofac"], 200)
        return Resp("", 503)

    monkeypatch.setattr(feeds.httpx, "get", Web(routes).get)
    s = intel.IntelStore(labels, tmp_path, actors)
    s.load()
    assert s.take_changes() == []  # the first copy is the baseline, not news
    feed["hacks"].append(_hack(name, now - 3600, 2e5))
    feed["ofac"] = f"{A1}\n{A2}\n"
    assert set(s.refresh(only=["defillama_hacks", "ofac_eth"], force=True)) == {"DeFiLlama hacks", "OFAC SDN (ETH)"}
    ch = {c.feed: c for c in s.take_changes()}
    new = [i for i in ch["defillama_hacks"].new if i.kind == "incident"]
    assert len(new) == 1 and target in new[0].targets
    assert ch["ofac_eth"].new_addresses == {"IOC:ofac-eth": [A2]} and ch["ofac_eth"].new == []
    src = next(x for x in s.sources if x["feed"] == "defillama_hacks")
    assert src["intervalSeconds"] == 120 and src["conditional"] is True and src["why"]
    assert s.take_changes() == []


# ------------------------------------------------------------------ OSV: the change list, by its head
def test_the_osv_change_list_is_read_by_its_head_with_an_etag_and_only_what_is_new_is_fetched(tmp_path, monkeypatch):
    lines = ["2026-10-08T09:00:00Z,GHSA-old1-0000-0000"]
    etag = ['"a"']
    fetched = []

    def routes(url, headers, params):
        if url.endswith("modified_id.csv"):
            if headers.get("If-None-Match") == etag[0]:
                return Resp("", 304)
            return Resp("\n".join(reversed(lines)) + "\n", 206, {"ETag": etag[0]})
        vid = url.rsplit("/", 1)[-1].removesuffix(".json")
        fetched.append(vid)
        return Resp(data={"id": vid, "modified": "x", "summary": f"advisory {vid}",
                          "affected": [{"package": {"ecosystem": "npm", "name": "left-pad"}}]})

    web = Web(routes)
    monkeypatch.setattr(osv_watch.httpx, "get", web.get)
    kept = []
    w = osv_watch.OsvWatch(tmp_path, lambda v: kept.append(v) or sources.from_osv(v))
    assert w.changes({"npm"}) == [] and fetched == []  # the first read notes where the list stands
    assert web.calls[0][1]["Range"] == f"bytes=0-{osv_watch.HEAD_BYTES - 1}"
    assert w.changes({"npm"}) == [] and web.calls[-1][1]["If-None-Match"] == '"a"'  # unchanged: a 304
    lines += ["2026-10-08T09:01:00.5Z,GHSA-new1-0000-0000", "2026-10-08T09:02:00Z,GHSA-new2-0000-0000"]
    etag[0] = '"b"'
    got = w.changes({"npm"})
    assert [i.id for i in got] == ["GHSA-new1-0000-0000", "GHSA-new2-0000-0000"] and fetched == [i.id for i in got]
    assert w.state["ecosystems"]["npm"]["cursor"] == "2026-10-08T09:02:00Z"
    assert w.last["osv_modified"]["ok"] is True
    entry = w.source_entries({"npm"})[0]
    assert entry["notModified"] == 1 and entry["checks"] == 3 and "npm" in entry["note"]


def test_the_osv_batch_query_reports_only_what_changed_since_it_last_asked(tmp_path, monkeypatch):
    answer = {"vulns": [{"id": "GHSA-aaaa", "modified": "2026-10-01T00:00:00Z"}]}

    def routes(url, body, params):
        if url == f"{feeds.SOURCES['osv_query'].url}/querybatch":
            return Resp(data={"results": [answer for _ in body["queries"]]})
        return Resp(data={"id": url.rsplit("/", 1)[-1], "affected": []})

    web = Web(routes)
    monkeypatch.setattr(osv_watch.httpx, "post", web.post)
    monkeypatch.setattr(osv_watch.httpx, "get", web.get)
    w = osv_watch.OsvWatch(tmp_path, lambda v: sources.from_osv(v))
    pk = {("npm", "left-pad", "1.0.0")}
    assert w.reconcile(pk) == []  # the first answer for a package: noted, not reported
    assert w.reconcile(pk) == []  # nothing modified
    answer["vulns"] = [{"id": "GHSA-aaaa", "modified": "2026-10-08T10:00:00Z"}, {"id": "MAL-2026-1", "modified": "z"}]
    assert sorted(i.id for i in w.reconcile(pk)) == ["GHSA-aaaa", "MAL-2026-1"]
    assert w.reconcile(pk) == []


# ------------------------------------------------------------------ KEV and EPSS
def test_kev_reports_newly_listed_cves_and_epss_is_asked_once_a_day_in_batches(tmp_path, monkeypatch):
    kev = {"vulnerabilities": [{"cveID": "CVE-2026-0001", "dateAdded": "2026-10-01", "dueDate": "2026-10-22"}]}
    asked = []

    def routes(url, headers, params):
        if "known_exploited" in url:
            return Resp(json.dumps(kev), 200, {"ETag": f'"{len(kev["vulnerabilities"])}"'})
        asked.append(params["cve"].split(","))
        return Resp(data={"data": [{"cve": c, "epss": "0.42", "percentile": "0.97", "date": "2026-10-08"}
                                   for c in params["cve"].split(",") if c != "CVE-2026-9999"]})

    monkeypatch.setattr(feeds.httpx, "get", Web(routes).get)
    monkeypatch.setattr(signals.httpx, "get", Web(routes).get)
    sig = signals.Signals(feeds.FeedCache(tmp_path / "cache"), tmp_path)
    assert sig.refresh_kev() == []  # the first copy
    kev["vulnerabilities"].append({"cveID": "CVE-2026-0002", "dateAdded": "2026-10-08"})
    assert sig.refresh_kev() == ["CVE-2026-0002"]
    assert sig.kev_for(["cve-2026-0002"])["added"] == "2026-10-08"
    cves = [f"CVE-2026-{i:04d}" for i in range(150)] + ["CVE-2026-9999"]
    assert sig.refresh_epss(cves) == 150
    assert [len(x) for x in asked] == [100, 51]  # at most 100 per request
    assert sig.refresh_epss(cves) == 0 and len(asked) == 2  # asked today: not again
    assert sig.epss_for(["CVE-2026-0003"])["epss"] == 0.42 and sig.epss["CVE-2026-9999"]["epss"] is None
    assert json.loads((tmp_path / "epss.json").read_text(encoding="utf-8"))["CVE-2026-0003"]["percentile"] == 0.97


# ------------------------------------------------------------------ timings
def test_timings_measure_from_the_sources_own_time_to_the_second_else_from_the_fetch(tmp_path):
    now = [timing.epoch("2026-10-08T10:00:00Z")]
    t = timing.Timings(tmp_path / "detections.jsonl", clock=lambda: now[0])
    t.seen("GHSA-x", "osv", published="2026-10-08T09:59:18Z", modified="2026-10-08T09:59:18Z",
           fetched="2026-10-08T09:59:58Z")
    now[0] += 0.4
    row = t.matched("GHSA-x", "org1")
    assert row["basis"] == "modified" and row["fetchedAfter"] == 40.0 and row["detectedAfter"] == 42.4
    now[0] += 95
    assert t.triaged("GHSA-x", "org1", 95)["triagedAfter"] == 137.4
    # a date with no time of day (DeFiLlama, KEV): measured from the fetch
    t.seen("HACK:x", "defillama_hacks", published="2026-10-08", fetched="2026-10-08T10:01:00Z")
    now[0] = timing.epoch("2026-10-08T10:01:01.5Z")
    r = t.matched("HACK:x", "org1")
    assert r["basis"] == "fetch" and r["detectedAfter"] == 1.5 and "fetchedAfter" not in r
    # kept for later evaluation: read back from the file
    t2 = timing.Timings(tmp_path / "detections.jsonl")
    assert t2.row("GHSA-x", "org1")["triagedAfter"] == 137.4 and t2.last_for_source("defillama_hacks")["item"] == "HACK:x"
    assert len((tmp_path / "detections.jsonl").read_text(encoding="utf-8").splitlines()) == 5


@pytest.mark.parametrize("value", ["", "2026-10-08", "not a time"])
def test_a_time_without_a_time_of_day_is_not_measured_from(value):
    assert timing.epoch(value) is None
