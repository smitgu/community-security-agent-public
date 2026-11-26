"""In-process fan-out of server events to Server-Sent Events clients.

A stream holds up to ``LIMIT`` events its page has not taken yet. One that falls that far behind (a page that stalls
while a burst comes) is not left without the oldest of them: what it holds is given up for ``BEHIND``, on which the
stream ends (routes/live.py says so in the log), and the page connects again and fetches what it missed."""
from __future__ import annotations

import asyncio
import json

LIMIT = 500  # the events a stream holds that its page has not taken yet
BEHIND = {"type": "behind"}  # what a stream holds in place of the events it fell behind on: never sent


class Bus:
    def __init__(self) -> None:
        self._subs: set[asyncio.Queue] = set()

    def subscribe(self) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue(maxsize=LIMIT)
        self._subs.add(q)
        return q

    def unsubscribe(self, q: asyncio.Queue) -> None:
        self._subs.discard(q)

    async def publish(self, event: dict) -> None:
        for q in list(self._subs):
            offer(q, event)


def offer(q: asyncio.Queue, event: dict) -> None:
    """``event`` on a stream's queue (on the event loop); a queue already full gives up what it holds for ``BEHIND``."""
    try:
        q.put_nowait(event)
    except asyncio.QueueFull:
        while not q.empty():
            q.get_nowait()
        q.put_nowait(BEHIND)


def sse(event: dict) -> str:
    return f"event: {event.get('type', 'message')}\ndata: {json.dumps(event, separators=(',', ':'))}\n\n"
