"""The public feeds are fetched again as each one's time-to-live passes; what changed replaces the old copy, other
items stay, and a fetch that fails or returns nothing usable keeps the last good copy and says so."""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import httpx
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app" / "server"))

from risk_triage import sources  # noqa: E402
from risk_triage.model import Item, Provenance  # noqa: E402

from orrery import feeds, intel  # noqa: E402
from orrery.labels import LabelIndex  # noqa: E402

A1, A2 = "0x" + "1" * 40, "0x" + "2" * 40


def _cache(root: Path, name: str, url: str, text: str, age: float) -> None:
    root.mkdir(parents=True, exist_ok=True)
    (root / f"{name}.body").write_text(text, encoding="utf-8")
    (root / f"{name}.meta.json").write_text(json.dumps({"ts": time.time() - age, "fetched_at": "2026-10-01T00:00:00Z",
                                                        "url": url, "sha256": "x"}), encoding="utf-8")


class Resp:
    def __init__(self, text: str, status: int = 200):
        self.text, self.status_code = text, status

    def raise_for_status(self):
        if self.status_code >= 400:
            raise httpx.HTTPStatusError("bad", request=None, response=None)


@pytest.fixture
def store(tmp_path, monkeypatch):
    """A store whose feeds are all cached and fresh, except OFAC, which is a day and a half old."""
    cache = tmp_path / "cache"
    url = {k: s.url for k, s in feeds.SOURCES.items()}  # where the registry says each source is
    _cache(cache, "aadapt", url["aadapt"], "not: [a matrix", 0)  # unreadable: an error, no items
    _cache(cache, "defillama_hacks", url["defillama_hacks"], "[]", 0)
    _cache(cache, "ofac_eth", url["ofac_eth"], A1 + "\n", 1.5 * 86400)
    _cache(cache, "fbi_psa_bybit", url["fbi_psa_bybit"], f"addresses: {A1}", 0)
    actors = tmp_path / "actors.yaml"
    actors.write_text("actors: []\n", encoding="utf-8")
    calls = []
    monkeypatch.setattr(intel.httpx, "get", lambda url, **kw: calls.append(url) or Resp(f"{A1}\n{A2}\n"))
    s = intel.IntelStore(LabelIndex(), tmp_path, actors)
    s.calls = calls
    return s


def test_a_feed_past_its_ttl_is_fetched_again_and_replaces_its_items_only(store, monkeypatch):
    store.load()
    assert store.calls == [feeds.SOURCES["ofac_eth"].url]  # only the feed past its TTL; the others are fresh
    assert set(store.items["IOC:ofac-eth"].addresses) == {A1, A2}
    store.add(Item(id="RPT:mine", kind="report", title="uploaded", summary="",
                   provenance=Provenance("upload", "me", None, "2026-10-08T00:00:00Z", "h")))
    monkeypatch.setattr(intel.httpx, "get", lambda url, **kw: Resp(f"{A2}\n"))
    assert store.refresh() == []  # nothing is due yet: the copy just fetched is fresh
    cache = store.cache.root
    meta = json.loads((cache / "ofac_eth.meta.json").read_text(encoding="utf-8"))
    (cache / "ofac_eth.meta.json").write_text(json.dumps({**meta, "ts": time.time() - 2 * 86400}), encoding="utf-8")
    assert store.refresh() == ["OFAC SDN (ETH)"]
    assert store.items["IOC:ofac-eth"].addresses == [A2]
    assert "RPT:mine" in store.items  # an upload is not the feeds' to replace
    assert store.refreshed_at > 0


def test_a_failed_or_empty_fetch_keeps_the_last_good_copy_and_says_so(store, monkeypatch):
    monkeypatch.setattr(intel.httpx, "get", lambda url, **kw: Resp("", 503))
    store.load()
    src = next(x for x in store.sources if x["name"] == "OFAC SDN (ETH)")
    assert src["stale"] is True and "HTTPStatusError" in src["error"] and src["fetchedAt"] == "2026-10-01T00:00:00Z"
    assert store.items["IOC:ofac-eth"].addresses == [A1]  # the last good copy
    # a reply that does not read as the feed (an error page with status 200) does not replace the copy either
    monkeypatch.setattr(intel.httpx, "get", lambda url, **kw: Resp("<html>maintenance</html>"))
    store.refresh()
    assert store.items["IOC:ofac-eth"].addresses == [A1]
    assert (store.cache.root / "ofac_eth.body").read_text(encoding="utf-8") == A1 + "\n"
    assert next(x for x in store.sources if x["name"] == "OFAC SDN (ETH)")["stale"] is True
    # the next good fetch clears it
    monkeypatch.setattr(intel.httpx, "get", lambda url, **kw: Resp(f"{A2}\n"))
    store.refresh()
    src = next(x for x in store.sources if x["name"] == "OFAC SDN (ETH)")
    assert "stale" not in src and store.items["IOC:ofac-eth"].addresses == [A2]
    assert any(e.startswith("MITRE AADAPT") for e in store.errors)  # an unreadable cached feed is an error, not a crash
