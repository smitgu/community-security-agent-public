"""How much a request may send, and how long it may take to send it, enforced while it is received (``BodyLimit``,
outside every other layer).

Each request's body is counted as it arrives. One whose ``Content-Length`` says more than its route takes is refused
with 413 before any of it is read; one that sends more than that (with no length, or a wrong one) is refused with 413
as soon as it does, and what came after is never read. Either happens before a signature is checked or a sign-in is
looked at, so an anonymous sender to the GitHub webhook cannot make Orrery hold more than the webhook takes.

A body has to arrive in time too (``Rule.within`` seconds, and a second more for each ``Rule.rate`` bytes it has
sent): one that stops, or trickles, is refused with 408 then, and what it held is given back. Nothing else ends a slow
sender: neither the server nor the proxy in front of it has a deadline for a body.

What the requests of a kind hold while they are received is bounded, and only while they are received (once a body
is in, what it held is given back, whatever its route does next): the GitHub webhook's deliveries, and the identity
provider's back-channel logouts (one signed token each, 64 KiB at most, within 10 seconds), by the bytes they have
sent in all (``Rule.holds``), so senders that send little and stop hold little and turn no delivery away; an
organization's uploads per organization (``Rule.at_once``, ``Rule.per_org``), so one organization's uploads never hold
back another's; a platform administrator's shared reports and documents, two at a time. Past that, 503 says so and
when to try again (``Retry-After``). Every refusal (400, 408, 413, 503) is logged with the route and the sender, so the
operator sees what was turned away (GitHub does not deliver again by itself: its delivery log can).

What one upload of an organization's files may bring into memory once received (its files, its zips' members, in all)
is ``store.UploadBudget``'s: refused with 413 and why, before any zip member is read.

Everything here runs on the server's event loop, one request step at a time, so what is held is counted without a lock.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
from dataclasses import dataclass

from .store import MAX_UPLOAD

log = logging.getLogger("orrery.body_limits")

MiB = 1024 * 1024
MAX_HOOK = 2 * MiB  # a delivery to the GitHub webhook (``routes.hooks``)
MAX_DOCUMENT = 32 * MiB  # a shared report or document a platform administrator uploads
MAX_OTHER = 8 * MiB  # any other request (a JSON body: a note of up to 2,000,000 bytes is the largest)
MAX_LOGOUT = 64 * 1024  # a back-channel logout from the identity provider (``access.BACKCHANNEL``): one signed token
RATE = 256 * 1024  # bytes per second a body is given time for, past its first seconds (2 Mbit/s)


@dataclass(frozen=True)
class Rule:
    what: str  # what the route takes, as a refusal names it
    many: str  # the same, more than one
    method: str
    path: re.Pattern  # its group, with ``per_org``: the organization's alias
    max_bytes: int
    within: float = 30.0  # seconds its body has to arrive in, at the least
    rate: int | None = RATE  # and a second more for each this many bytes it has sent (None: no more)
    at_once: int | None = None  # how many such requests are received at once (per organization with ``per_org``)
    per_org: bool = False
    holds: int | None = None  # how many bytes such requests may hold at once while they are received, in all

    def deadline(self) -> str:
        more = f", and a second more for each {self.rate:,} bytes it has sent" if self.rate else ""
        return f"{self.within:g} seconds{more}"


RULES = (
    # GitHub waits 10 seconds for an answer to a delivery
    Rule("a delivery to the GitHub webhook", "deliveries to the GitHub webhook", "POST",
         re.compile(r"/api/hooks/github"), MAX_HOOK, within=10.0, rate=None, holds=8 * MAX_HOOK),
    Rule("an upload of an organization's files", "uploads of this organization's files", "POST",
         re.compile(r"/api/orgs/([^/]+)/files"), MAX_UPLOAD, at_once=2, per_org=True),
    Rule("a shared report or document", "shared reports or documents", "POST",
         re.compile(r"/api/intel/(?:reports|documents)"), MAX_DOCUMENT, at_once=2),
    # anyone may post here, before its token is verified: little, and soon (Keycloak sends it at once)
    Rule("a back-channel logout", "back-channel logouts", "POST", re.compile(r"/api/auth/backchannel-logout"),
         MAX_LOGOUT, within=10.0, rate=None, holds=16 * MAX_LOGOUT),
)
OTHER = Rule("a request", "requests", "*", re.compile(r".*"), MAX_OTHER)


def rule_for(method: str, path: str) -> tuple[Rule, str]:
    """The rule of a request, and what it is counted under: its organization's alias for a rule ``per_org``."""
    for r in RULES:
        m = r.path.fullmatch(path) if r.method == method else None
        if m:
            return r, (m.group(1) if r.per_org else "")
    return OTHER, ""


def _too_large(rule: Rule, says: int | None = None) -> str:
    said = f"; this one says it sends {says:,}" if says is not None else ""
    return (f"{rule.what} may send at most {rule.max_bytes:,} bytes{said}: nothing past that is read, and nothing of "
            "it is kept")


class _Held:
    """What the requests of one kind hold now while they are received, under each key (an organization, or ``""``
    for all): places, or bytes, up to ``most`` each."""

    def __init__(self, most: int):
        self.most, self.now = most, {}

    def take(self, key: str, n: int = 1) -> bool:
        had = self.now.get(key, 0)
        if had + n > self.most:
            return False
        self.now[key] = had + n
        return True

    def give(self, key: str, n: int = 1) -> None:
        left = self.now.get(key, 0) - n
        if left > 0:
            self.now[key] = left
        else:
            self.now.pop(key, None)


class BodyLimit:
    """The limits above, as an ASGI layer around the whole application."""

    def __init__(self, app) -> None:
        self.app = app
        self.places = {r.what: _Held(r.at_once) for r in RULES if r.at_once}
        self.bytes = {r.what: _Held(r.holds) for r in RULES if r.holds}

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        rule, key = rule_for(scope["method"], scope["path"])
        sender = (scope.get("client") or ("an unknown address",))[0]

        async def turned_away(status: int, error: str, headers: list | None = None) -> None:
            log.warning("%s %s from %s turned away with %s: %s", scope["method"], scope["path"], sender, status, error)
            await _answer(send, status, error, headers)

        length = dict(scope.get("headers") or []).get(b"content-length")
        if length is not None:
            try:
                says = int(length)
            except ValueError:
                return await turned_away(400, "the Content-Length header is not a number")
            if says > rule.max_bytes:
                return await turned_away(413, _too_large(rule, says))
        places, held_bytes = self.places.get(rule.what), self.bytes.get(rule.what)
        if places is not None and not places.take(key):
            for_one = " for one organization" if rule.per_org else ""
            return await turned_away(503, f"{places.most} {rule.many} are being received now, as many as Orrery takes "
                                          f"at once{for_one}: try again in a moment", [(b"retry-after", b"5")])
        loop = asyncio.get_running_loop()
        start = loop.time()
        received, held, started, refused, given = 0, 0, False, False, False

        def give_back() -> None:
            # the body is in, it was refused, or the request ended: what it held is given back, once
            nonlocal held, given
            if held:
                held_bytes.give(key, held)
                held = 0
            if not given:
                given = True
                if places is not None:
                    places.give(key)

        async def refuse(status: int, error: str, headers: list | None = None) -> dict:
            # the refusal is the answer, sent at once; the application reading the body is told the sender is gone
            # (as when one disconnects), and nothing more of it is read
            nonlocal refused
            refused = True
            give_back()
            if started:
                log.warning("%s %s from %s stopped with %s after its answer had started: %s", scope["method"],
                            scope["path"], sender, status, error)
            else:
                await turned_away(status, error, headers)
            return {"type": "http.disconnect"}

        async def counted():
            nonlocal received, held
            if refused:
                return {"type": "http.disconnect"}
            if given:  # the body is in: what comes next (the sender leaving) is waited for as long as it takes
                return await receive()
            left = start + rule.within + (received / rule.rate if rule.rate else 0) - loop.time()
            try:
                message = await asyncio.wait_for(receive(), max(left, 0))
            except TimeoutError:
                return await refuse(408, f"{rule.what} has to arrive within {rule.deadline()}: this one did not, so "
                                         "nothing more of it is read and nothing of it is kept; send it again")
            if message["type"] != "http.request":
                give_back()
                return message
            n = len(message.get("body") or b"")
            received += n
            if received > rule.max_bytes:
                return await refuse(413, _too_large(rule))
            if held_bytes is not None:
                if not held_bytes.take(key, n):
                    return await refuse(503, f"the {rule.many} being received now hold {held_bytes.most:,} bytes, as "
                                             "much as Orrery holds for them at once: try again in a moment",
                                        [(b"retry-after", b"5")])
                held += n
            if not message.get("more_body"):
                give_back()
            return message

        async def sending(message) -> None:
            nonlocal started
            if refused:
                return  # answered with the refusal: what the application says after it is not sent
            started = started or message["type"] == "http.response.start"
            await send(message)

        try:
            await self.app(scope, counted, sending)
        except Exception as e:  # noqa: BLE001 - after the refusal, the application stopped reading: that is all
            if not refused:
                raise
            log.info("%s %s: the application stopped reading after the refusal: %s", scope["method"], scope["path"],
                     type(e).__name__)
        finally:
            give_back()


async def _answer(send, status: int, error: str, headers: list | None = None) -> None:
    body = json.dumps({"error": error}).encode("utf-8")
    await send({"type": "http.response.start", "status": status,
                "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode()),
                            (b"connection", b"close"), *(headers or [])]})
    await send({"type": "http.response.body", "body": body, "more_body": False})
