"""Scheduled payout runs (06:00, 12:00, 18:00 UTC) and beneficiary sync for payout-gateway."""

from __future__ import annotations

from datetime import datetime, timezone

import structlog

from . import ledger
from .alerts import page_payops
from .lumbrook_client import LumbrookClient
from .settings import CONFIG

log = structlog.get_logger()
client = LumbrookClient()


def run(slot: str) -> None:
    """One scheduled run. slot is one of CONFIG['schedule']['runs'], e.g. '18:00'."""
    now = datetime.now(timezone.utc)
    reference = CONFIG["schedule"]["reference_format"].format(
        date=now.date().isoformat(), hhmm=slot.replace(":", "")
    )
    payouts = ledger.pending_payouts(cutoff=now)
    if not payouts:
        log.info("no payouts due", reference=reference)
        return

    # INT-410: we send the beneficiary ID only. Bank details and wallet addresses live in
    # Lumbrook and are read by Lumbrook when the item is released.
    items = [
        {
            "external_id": p.id,
            "beneficiary_id": p.lumbrook_beneficiary_id,
            "amount": str(p.amount),
            "currency": "USD",
            "rail": p.payout_method,  # instant | standard | stablecoin
        }
        for p in payouts
    ]
    batch = client.create_batch(reference, items, start_on_hold=CONFIG["schedule"]["start_on_hold"])
    log.info("batch created", batch_id=batch["id"], reference=reference,
             items=len(items), total=str(sum(p.amount for p in payouts)))

    ok = ledger.check_batch(batch["id"], timeout_minutes=CONFIG["schedule"]["ledger_check_timeout_minutes"])
    if ok:
        client.resume_batch(batch["id"])
        log.info("batch resumed", batch_id=batch["id"], reference=reference)
    else:
        log.error("ledger check failed, batch left paused", batch_id=batch["id"], reference=reference)
        page_payops(f"Scheduled batch {reference} left paused: ledger check failed")


def sync_beneficiaries() -> None:
    """Every 10 minutes: create new merchants, update contact fields of existing ones."""
    for m in ledger.new_merchants():
        payout = {"wallet_address": m.wallet_address} if m.payout_method == "stablecoin" else {"bank": m.bank}
        ben = client.create_beneficiary(m.id, m.legal_name, m.email, payout)
        ledger.set_lumbrook_beneficiary_id(m.id, ben["id"])
        log.info("beneficiary created", merchant=m.id, beneficiary_id=ben["id"])

    for m in ledger.changed_merchant_contacts():
        client.update_beneficiary_contact(
            m.lumbrook_beneficiary_id,
            {"name": m.legal_name, "email": m.email, "postal_address": m.postal_address},
        )
