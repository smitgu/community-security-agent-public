"""rate-ingest: subscribe to Vellum Rates and publish rates for quote-api and treasury.

The Vellum endpoint is chosen by the Flagwell flag ops.rates.source (feed-a | feed-b).
Every received message is appended to rates:stream before any check, then the latest
rate per pair is written to rates:<PAIR> unless the deviation guard trips.
"""
import asyncio
import json
import logging
import os

import redis.asyncio as redis
import websockets

from marlow.settings import load_yaml
from marlow.flagwell import Flags  # polls Flagwell every FLAGWELL_POLL_MS

log = logging.getLogger("rate-ingest")

CFG = load_yaml("/etc/marlow/rate-ingest.yaml")
SOURCES: dict[str, str] = CFG["vellum"]["endpoints"]  # {"feed-a": wss://..., "feed-b": wss://...}
STREAM = CFG["redis"]["stream"]
GUARD = CFG["deviation_guard"]
RATE_TTL = CFG["redis"]["rate_key_ttl_seconds"]

flags = Flags(os.environ["FLAGWELL_URL"], poll_ms=int(os.environ.get("FLAGWELL_POLL_MS", "2000")))
r = redis.from_url(CFG["redis"]["url"])


def current_source() -> str:
    src = flags.get(CFG["vellum"]["source_flag"], default="feed-a")
    if src not in SOURCES:
        # Only Vellum endpoints are valid sources; anything else is ignored.
        log.error("ops.rates.source=%r is not a Vellum endpoint, staying on feed-a", src)
        return "feed-a"
    return src


def guard_trips(msg: dict) -> bool:
    ref = msg[GUARD["reference"]]  # twap5m, computed by Vellum from the same composite
    dev_bps = abs(msg["mid"] / ref - 1) * 10_000
    return dev_bps > GUARD["max_bps"]


async def handle(msg: dict, source: str) -> None:
    pair = msg["pair"].replace("/", "-")  # EUR/USD -> EUR-USD

    await r.xadd(
        STREAM["key"],
        {"source": source, "raw": json.dumps(msg)},
        maxlen=STREAM["maxlen"],
        approximate=True,
    )

    if msg.get("type") == "status":
        if msg["status"] == "SUSPENDED":
            await r.delete(f"rates:{pair}")  # consumers stop pricing once the key is gone
        return

    if guard_trips(msg):
        await r.set(f"rates:{pair}:halted", "1", ex=300)
        log.warning("guard tripped %s mid=%s twap5m=%s", pair, msg["mid"], msg["twap5m"])
        return

    rate = {
        "pair": pair,
        "bid": msg["bid"],
        "ask": msg["ask"],
        "mid": msg["mid"],
        "seq": msg["seq"],
        "ts": msg["ts"],
        "method": msg["method"],
        "source": source,
    }
    await r.set(f"rates:{pair}", json.dumps(rate), ex=RATE_TTL)


async def run() -> None:
    api_key = os.environ["VELLUM_API_KEY"]
    while True:
        source = current_source()
        try:
            async with websockets.connect(SOURCES[source], extra_headers={"X-Api-Key": api_key}) as ws:
                await ws.send(json.dumps({"op": "subscribe", "pairs": CFG["vellum"]["pairs"]}))
                log.info("connected to %s", source)
                async for raw in ws:
                    if current_source() != source:
                        log.info("source changed to %s, reconnecting", current_source())
                        break
                    await handle(json.loads(raw), source)
        except Exception:
            log.exception("stream error on %s", source)
            await asyncio.sleep(1)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    asyncio.run(run())
