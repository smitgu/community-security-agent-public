"""The live chain and the live event stream (SSE), as each signed-in session may see them."""
from __future__ import annotations

import asyncio
import logging

from fastapi import APIRouter, Request
from fastapi.responses import StreamingResponse

from .. import access, bus
from ..bus import BEHIND, offer, sse
from ..fast_path import unread_for
from ..identity import backend_event_for, background_for
from ..platform import find_integration
from ..state import REPO, S
from ..viewer import Viewer, anonymize, flow_view

router = APIRouter()
log = logging.getLogger("orrery.live")
KEEPALIVE = 15  # seconds a quiet stream waits before it checks its session again and says it is alive


@router.get("/api/chain")
def chain_snapshot(request: Request):
    """The live chain (public data), and the alerts this account may see: the shared ones and its own
    organization's, by the same rule as the live stream."""
    w = access.who(request) or {}
    v = Viewer(S, w)
    may = lambda iid, tlp: v.may_see(iid, tlp, check_share=False)  # noqa: E731 - an alert from a need-to-know record
    mine = [a for a in S.alerts if access.visible({"type": "alert", **a}, w, may)]
    snap = S.monitor.snapshot()
    snap["sanctionedHits"] = [flow_view(f, may) for f in snap.get("sanctionedHits") or []]
    return {**snap, "alerts": mine[-40:]}


ENDED = {"type": "session-ended"}  # put on a stream's own queue when its session ends: never sent


def _wake(q: asyncio.Queue) -> None:
    """Put ``ENDED`` on a stream's queue (on the event loop), as the bus puts an event (a full one ends anyway)."""
    offer(q, ENDED)


@router.get("/api/stream")
async def stream(request: Request):
    """The live events this session may see (``access.visible``), each shaped for it (``viewer.anonymize``). It ends
    when the session does: at once when the session ends here (signed out, expired, or its Keycloak session ended at
    Keycloak: ``access.when_ended``), and at each event and keep-alive (``KEEPALIVE``) it checks that the session is
    the one that opened it and that its sign-in still acts (``access.lasting``), and ends once either fails, or cannot
    be told; the screen then asks whether it is signed in (``/api/auth/session``), and why not. A stream that fell
    ``bus.LIMIT`` events behind (``BEHIND``) ends too, saying so in the log, and the screen connects again and fetches
    what it missed (``reconnected``)."""
    q = S.bus.subscribe()
    w = access.who(request) or {}
    ended = access.lasting(S, request)
    legacy_backend_event = None
    if not S.trial and request.query_params.get("backend_events") != "1":
        integration = find_integration(REPO)
        legacy_backend_event = getattr(integration, "legacy_backend_event", None)

    def may(iid, tlp):  # live events carry restricted items only to their audience (by the policy)
        return Viewer(S, w).may_see(iid, tlp, check_share=False)

    async def gen():
        loop = asyncio.get_running_loop()
        unwatch = access.when_ended(S, request, lambda: loop.call_soon_threadsafe(_wake, q))
        try:
            if await ended() is not None:
                return
            yield sse({"type": "hello", "status": S.monitor.status()})
            while not await request.is_disconnected():
                try:
                    ev = await asyncio.wait_for(q.get(), timeout=KEEPALIVE)
                except asyncio.TimeoutError:
                    ev = None
                if await ended() is not None:
                    break
                if ev is BEHIND:
                    log.warning("A live stream fell %d events behind its page: it ended, and the page connects again "
                                "and fetches what it missed", bus.LIMIT)
                    break
                if ev is None or ev is ENDED:
                    # a named event the page sees (a comment it would not): a page that hears nothing for longer than
                    # a few of these knows its stream is dead (a proxy holding it while the server restarts, say)
                    yield sse({"type": "alive"})
                    continue
                e = dict(ev)
                if e.get("type") == "background":  # as this person reads it
                    e["background"] = background_for(e.get("background"), w, S.platform_label)
                if e.get("type") == "files-unread":
                    e["unread"] = unread_for(e.get("unread"), w.get("reader"))
                if e.get("type") == "backend":
                    e = backend_event_for(e, bool(w.get("configures")))
                if access.visible(e, w, may):  # redacts what this session may not see
                    if e.get("type") in ("share", "share-step"):
                        from ..first_line import visible_share

                        sid = e["item"]["id"] if e["type"] == "share" else e["share"]
                        if await asyncio.to_thread(visible_share, e["org"], sid) is None:
                            continue
                    event = anonymize(e, w.get("org"))
                    if e.get("type") == "backend" and legacy_backend_event is not None:
                        event = legacy_backend_event(event)
                    yield sse(event)
        finally:
            unwatch()
            S.bus.unsubscribe(q)

    return StreamingResponse(gen(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})
