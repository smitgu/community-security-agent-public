"""What failed for a passing reason and is tried again by itself while the server runs, looked at every few seconds.

* an incident whose plan could not be decided (the service did not answer, say), decided again after
  ``first_line.RETRY_AFTER`` (``first_line.retry_due``);
* an organization whose files could not be read, so that new records could not be matched against them, read again
  and the records that arrived meanwhile matched (``fast_path.retry_unread``);
* the publication of the shared records, when the last one failed or could not be made because the service did not
  answer (``State.retry_sync``);
* a draft an organization's agent was to write while the service did not answer (it waits, saying why), drafted once it
  answers (``first_line.retry_waiting``);
* a published record whose recipients were not all told (a report, or a result that answers a need), told again
  after ``delivery.AGAIN_AFTER`` (``delivery.retry_due``), and at once after a restart;
* an organization whose work no person starts is stopped (its service identity is not enabled, revoked or refused):
  the service is checked again every minute (``State.check_services``), and once it is admitted, what waited for it
  (its targeted triage, its files, its plans) is tried at once. While it is stopped, none of the above is tried for
  that organization: its screen says why, and nothing acts as a person in its place.

Each says on the screen what failed and when it is tried next; nothing here is only logged. Whether the service answers
is looked at here too, and the screens are told when that changes (``State.watch_health``). One more thing follows
time rather than a failure: when a relationship starts, ends or releases an embargo, the shared records are published
again so that what is shared follows (``State.follow_relationships``).
"""
from __future__ import annotations

import asyncio

from .state import S, log

TICK = 10  # seconds between looks at what is due


def once() -> None:
    from . import delivery, fast_path, first_line, result_changes

    S.watch_health()
    S.check_services()
    first_line.retry_due()
    first_line.retry_need_offers()
    first_line.retry_waiting()
    delivery.retry_due()
    result_changes.retry_due()
    fast_path.retry_unread()
    S.retry_sync()
    S.follow_relationships()


async def run() -> None:
    """Try again what is due until cancelled; a pass that fails is logged with its error and the next one runs."""
    while True:
        await asyncio.sleep(TICK)
        try:
            await asyncio.to_thread(once)
        except Exception:  # noqa: BLE001 - each item keeps its own reason on the screen
            log.exception("retry pass failed")
