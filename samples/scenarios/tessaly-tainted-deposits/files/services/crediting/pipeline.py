"""Deposit crediting pipeline.

One deployment per chain (crediting-eth, crediting-lyrae), configured from
config/crediting.yaml. Each cycle walks the deposits that are not final yet:

    DETECTED -> CONFIRMING -> screening -> CREDITED
                                        -> HELD_SCREENING   (screening hit)
                           -> PENDING_REVIEW                (amount at or above manual_review_min_usd)
    CONFIRMING -> CONFIRMED_PAUSED      while crediting is paused for the chain; screened and
                                        credited in arrival order after resume
    DETECTED / CONFIRMING / CONFIRMED_PAUSED -> PENDING_REVIEW
                                        when sent to review from the console (depositctl review)

CREDITED is final for this service: nothing here re-screens or reverses a credited deposit.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone

from . import ledger, notifier, pause
from .config import ChainConfig, CreditingConfig
from .screening import screen

log = logging.getLogger("crediting")

FINAL_STATES = {"CREDITED", "HELD_SCREENING", "PENDING_REVIEW", "REJECTED_DUST"}


def run_cycle(chain: str, cfg: CreditingConfig, repo) -> None:
    chain_cfg: ChainConfig = cfg.chains[chain]
    paused = pause.is_paused(chain)          # flag read every cfg.pause.check_seconds
    for dep in repo.open_deposits(chain):
        process(dep, chain_cfg, cfg, paused, repo)


def process(dep, chain_cfg: ChainConfig, cfg: CreditingConfig, paused: bool, repo) -> None:
    if dep.state in FINAL_STATES:
        return

    if dep.state == "DETECTED":
        _notify(dep, chain_cfg, "detected")
        dep.state = "CONFIRMING"

    if dep.confirmations < chain_cfg.confirmations:
        repo.save(dep)
        return

    if paused:
        dep.state = "CONFIRMED_PAUSED"
        repo.save(dep)
        return

    if dep.usd_value >= chain_cfg.manual_review_min_usd:
        dep.state = "PENDING_REVIEW"
        repo.save(dep)
        return

    result = screen(dep, chain_cfg, cfg)
    repo.save_screening(dep.id, result)      # retention.screening_decisions_days (14)

    if result.hold:
        dep.state = "HELD_SCREENING"
        dep.hold_reason = result.reason
        repo.save(dep)
        log.warning("deposit %s held: %s", dep.id, result.reason)
        return

    ledger.credit(
        account_id=dep.account_id,
        asset=dep.asset,
        amount=dep.amount,
        ref=dep.id,
        at=datetime.now(timezone.utc),
    )
    dep.state = "CREDITED"
    repo.save(dep)
    _notify(dep, chain_cfg, "credited")


def _notify(dep, chain_cfg: ChainConfig, event: str) -> None:
    n = chain_cfg.notify_large_deposit
    if not n or event not in n.on or dep.usd_value < n.min_usd:
        return
    # Notification only. A large deposit is never held because of this message.
    notifier.post(
        n.channel,
        f"[{event}] {dep.id} {dep.amount} {dep.asset} from {dep.source_address} "
        f"to {dep.account_id} ({dep.confirmations}/{chain_cfg.confirmations})",
    )
