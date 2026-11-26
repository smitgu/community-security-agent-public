"""Counterparty screening for deposits.

Checks, in order:
  1. Tessaly's local deny list, if the chain's screening config enables it
     (table ledger.screening_denylist, reloaded every local_denylist.reload_seconds).
  2. The local copy of the Lanthorn risk list. screening-sync replaces it on
     lanthorn.refresh_cron; between pulls it does not change.
  3. The Lanthorn real-time API, only for deposits at or above realtime_check_min_usd.

Only the immediate sender of the deposit transfer is checked. This service does not trace
earlier hops.
"""

from __future__ import annotations

from dataclasses import dataclass

from . import denylist, lanthorn_api, lanthorn_cache

RISK_ORDER = ["none", "low", "medium", "high", "severe"]


@dataclass
class ScreeningResult:
    hold: bool
    reason: str
    source: str                      # denylist | lanthorn_cache | lanthorn_api | none
    list_version: str | None = None  # Lanthorn snapshot id of the cache used


def _at_or_above(level: str, threshold: str) -> bool:
    return RISK_ORDER.index(level) >= RISK_ORDER.index(threshold)


def screen(dep, chain_cfg, cfg) -> ScreeningResult:
    src = dep.source_address.lower()
    s = chain_cfg.screening

    if s.local_denylist and denylist.contains(src):
        return ScreeningResult(True, "local_denylist", "denylist")

    entry = lanthorn_cache.lookup(src)
    if entry and _at_or_above(entry.risk, cfg.lanthorn.hold_at_or_above):
        return ScreeningResult(
            True, f"lanthorn:{entry.category}", "lanthorn_cache", lanthorn_cache.version()
        )

    if dep.usd_value >= s.realtime_check_min_usd:
        r = lanthorn_api.address_risk(src, chain=dep.chain)
        if _at_or_above(r.risk, cfg.lanthorn.hold_at_or_above):
            return ScreeningResult(True, f"lanthorn_rt:{r.category}", "lanthorn_api")

    return ScreeningResult(False, "pass", "none", lanthorn_cache.version())
