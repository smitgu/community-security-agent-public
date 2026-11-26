"""The event bus (app/server/orrery/bus.py): a stream whose page falls behind is told so, never left to miss events
silently."""
from __future__ import annotations

import asyncio
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app" / "server"))

from orrery import bus as B  # noqa: E402  (no server state: bus.py imports none)


def test_a_stream_that_falls_behind_holds_behind_in_place_of_what_it_missed():
    """Its page takes none of ``LIMIT`` + 2 events: the queue then holds ``BEHIND`` first, on which the stream ends and
    the page fetches what it missed, and what came after it; never the newest ``LIMIT`` with the oldest gone unsaid."""
    async def go():
        bus = B.Bus()
        q = bus.subscribe()
        for n in range(B.LIMIT + 2):
            await bus.publish({"type": "block", "n": n})
        return [q.get_nowait() for _ in range(q.qsize())]

    held = asyncio.run(go())
    assert held[0] is B.BEHIND and held[1:] == [{"type": "block", "n": B.LIMIT + 1}], held[:3]


def test_a_stream_that_keeps_up_is_sent_every_event():
    async def go():
        bus = B.Bus()
        q = bus.subscribe()
        for n in range(3):
            await bus.publish({"type": "block", "n": n})
        got = [q.get_nowait() for _ in range(q.qsize())]
        bus.unsubscribe(q)
        await bus.publish({"type": "block", "n": 3})
        return got, q.qsize()

    assert asyncio.run(go()) == ([{"type": "block", "n": n} for n in range(3)], 0)
