"""Push from sources that offer it: GitHub's security advisory webhooks feed the same fast path as the polled
sources, the moment GitHub sends them.

``POST /api/hooks/github`` is off unless the sources registry has its source on (format ``github-advisory``) and
``ORRERY_GITHUB_WEBHOOK_SECRET`` is set (it answers 404 meanwhile, saying which). With them,
a delivery is accepted only when its ``X-Hub-Signature-256`` is the HMAC-SHA256 of the exact body under that secret
(compared in constant time); anything else is refused with 401 before the body is read as JSON. A delivery over
2 MiB (``body_limits.MAX_HOOK``) is refused with 413 as it arrives, before the rest of it is read and before its
signature is checked; one that has not arrived within 10 seconds is refused with 408; and what deliveries hold while
they are received is bounded in bytes, in all (``body_limits``). A delivery id seen before (``X-GitHub-Delivery``) is
acknowledged and not processed again, so a replay changes nothing. The route needs no sign-in: the signature is its
authentication (``access.HOOKS``).

Events: ``security_advisory`` (GitHub's reviewed global advisories, delivered to a GitHub App that subscribes to
them) and ``repository_advisory`` (a repository's own advisories, from a repository or organization webhook), each
when ``published`` or ``updated``; ``ping`` is answered; any other event is acknowledged and ignored. A withdrawn
advisory is recorded and matched against nothing.
"""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import os
from collections import OrderedDict

from fastapi import APIRouter, HTTPException, Request

from risk_triage.sources import from_github_advisory, now_iso

from .. import feeds
from ..state import S, log

router = APIRouter()
EVENTS = {"security_advisory": "security_advisory", "repository_advisory": "repository_advisory"}
ACTIONS = ("published", "updated", "reviewed")
_SEEN: OrderedDict[str, float] = OrderedDict()  # delivery ids processed (the last 2,000)


def secret(env: dict | None = None) -> str | None:
    return ((env if env is not None else os.environ).get("ORRERY_GITHUB_WEBHOOK_SECRET") or "").strip() or None


def signature_ok(key: str, body: bytes, header: str | None) -> bool:
    """Whether ``header`` (``sha256=<hex>``) is the HMAC-SHA256 of ``body`` under ``key``, in constant time."""
    if not key or not header or not header.startswith("sha256="):
        return False
    want = "sha256=" + hmac.new(key.encode("utf-8"), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(want, header.strip())


@router.post("/api/hooks/github")
async def github_hook(request: Request):
    if not feeds.of_format("github-advisory"):
        raise HTTPException(404, "the GitHub webhook is off in the sources registry")
    key = secret()
    if not key:
        raise HTTPException(404, "the GitHub webhook is off; set ORRERY_GITHUB_WEBHOOK_SECRET to turn it on")
    body = await request.body()  # at most MAX_HOOK: a larger one was refused as it arrived (``body_limits``)
    if not signature_ok(key, body, request.headers.get("x-hub-signature-256")):
        log.warning("GitHub webhook: a delivery with a missing or wrong signature was refused")
        raise HTTPException(401, "missing or wrong X-Hub-Signature-256")
    delivery = request.headers.get("x-github-delivery") or ""
    if delivery and delivery in _SEEN:
        return {"duplicate": delivery}
    event = request.headers.get("x-github-event") or ""
    if event == "ping":
        return {"ok": True}
    try:
        payload = json.loads(body)
    except ValueError as e:
        raise HTTPException(400, "the body is not JSON") from e
    if delivery:
        _SEEN[delivery] = 1
        while len(_SEEN) > 2000:
            _SEEN.popitem(last=False)
    if event not in EVENTS or payload.get("action") not in ACTIONS:
        return {"ignored": f"{event or 'unknown event'} {payload.get('action') or ''}".strip()}
    adv = payload.get(EVENTS[event]) or {}
    try:
        it = from_github_advisory(adv, fetched_at=now_iso())
    except (ValueError, TypeError, AttributeError) as e:
        raise HTTPException(400, f"not an advisory: {e}") from e
    S.intel.add(it)  # an advisory-db record: each organization reads it only when it is about its own packages
    S.save_report(it)  # kept across restarts with the other received records
    if it.stats.get("withdrawn"):
        return {"accepted": it.id, "withdrawn": True}
    from .. import fast_path

    await asyncio.to_thread(fast_path.on_items, [it], "github-webhook")
    # the sender learns the advisory was taken, not whom it touched
    return {"accepted": it.id}
