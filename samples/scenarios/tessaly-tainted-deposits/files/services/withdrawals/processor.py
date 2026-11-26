"""Crypto withdrawal processor (Ethereum and Lyrae).

Started by cron on crypto.processor_cron (every even minute). Each run:
  - releases PENDING_DELAY withdrawals whose new-address delay has passed,
  - checks QUEUED withdrawals against account controls, account status and limits,
  - hands eligible withdrawals to the signer, which signs and broadcasts in the same run.

A withdrawal in SIGNING or BROADCAST cannot be cancelled.
"""

from __future__ import annotations

import logging
from datetime import timedelta

log = logging.getLogger("withdrawals")


def run_once(now, cfg, repo, controls, accounts, signer, prices) -> None:
    delay = timedelta(minutes=cfg.crypto.new_address_delay_minutes)

    for w in repo.crypto_withdrawals(states=("PENDING_DELAY", "QUEUED")):
        if w.state == "PENDING_DELAY":
            if now < w.address_added_at + delay:
                continue
            w.state = "QUEUED"
            repo.save(w)

        if controls.withdrawal_lock_active(w.account_id, now):
            # Held back, not cancelled: the withdrawal stays QUEUED and is processed on the
            # first run after the lock is removed or expires.
            log.info("withdrawal %s skipped: account %s has a withdrawal lock", w.id, w.account_id)
            continue

        acct = accounts.get(w.account_id)
        if acct.status != "ACTIVE":
            continue

        usd = prices.usd(w.asset, w.amount, now)
        if (
            usd > cfg.crypto.auto_approve_max_usd
            or repo.withdrawn_today_usd(w.account_id, now) + usd > cfg.crypto.auto_approve_daily_usd
        ):
            w.state = "PENDING_REVIEW"       # treasury_ops approves or cancels
            repo.save(w)
            continue

        w.state = "SIGNING"
        repo.save(w)
        txid = signer.sign_and_broadcast(
            chain=w.chain,
            hot_wallet=cfg.crypto.chains[w.chain].hot_wallet,
            to=w.destination,
            asset=w.asset,
            amount=w.amount,
            ref=w.id,
        )
        w.state = "BROADCAST"
        w.txid = txid
        repo.save(w)
