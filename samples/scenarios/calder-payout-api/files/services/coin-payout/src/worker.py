"""coin-payout: Lumbrook webhook intake (coin-webhook) and signer loop (coin-signer)."""

from __future__ import annotations

import time
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import structlog
import yaml

from . import chain, db, hsm, screening
from .lumbrook import LumbrookConfirmClient, verify_signature
from .settings import CONFIG

log = structlog.get_logger()

COOL_OFF = timedelta(minutes=CONFIG["queue"]["cool_off_minutes"])
ADDRESS_BOOK = yaml.safe_load(open(CONFIG["address_book"]))["entries"]
lumbrook = LumbrookConfirmClient()


class UnknownBeneficiary(Exception):
    pass


def now() -> datetime:
    return datetime.now(timezone.utc)


# --- coin-webhook ------------------------------------------------------------------------

def on_webhook(request) -> tuple[int, str]:
    if not verify_signature(request.body, request.headers.get("Lumbrook-Signature")):
        return 401, "bad signature"
    event = request.json()
    if event["type"] != "payout.item.released" or event["data"]["rail"] != "stablecoin":
        return 204, ""

    item = event["data"]
    try:
        address = resolve_address(item["beneficiary"])
    except UnknownBeneficiary:
        log.error("unknown stablecoin beneficiary", item_id=item["id"],
                  beneficiary_id=item["beneficiary"]["id"])
        return 202, "rejected"

    received = now()
    db.insert_job(
        item_id=item["id"],
        batch_id=item["batch_id"],
        beneficiary_id=item["beneficiary"]["id"],
        address=address,
        amount=Decimal(item["amount"]),
        received_at=received,
        not_before=received + COOL_OFF,
        status="pending",
    )
    log.info("job queued", item_id=item["id"], not_before=(received + COOL_OFF).isoformat())
    return 202, "queued"


def resolve_address(beneficiary: dict) -> str:
    entry = ADDRESS_BOOK.get(beneficiary["id"])
    if entry:
        return entry["address"]
    # INT-512 (2026-07): merchants onboarded through the API between address-book updates.
    # Accept the wallet on the Lumbrook beneficiary if Lumbrook marks it verified.
    # TODO(INT-512): remove once onboarding updates the address book directly.
    if (CONFIG["address_fallback"]["lumbrook_verified_wallet"]
            and beneficiary.get("verification_status") == "verified"
            and beneficiary.get("wallet_address")):
        log.info("address from Lumbrook beneficiary", beneficiary_id=beneficiary["id"])
        return beneficiary["wallet_address"]
    raise UnknownBeneficiary(beneficiary["id"])


# --- coin-signer -------------------------------------------------------------------------

def signer_loop() -> None:
    limits = CONFIG["limits"]
    while True:
        if db.queue_paused():                      # set by `coinctl queue pause`
            time.sleep(CONFIG["queue"]["signer_poll_seconds"])
            continue

        for job in db.due_jobs(now()):             # status = pending AND not_before <= now
            if screening.is_blocked(job.address):
                db.set_status(job.id, "blocked")
                log.warning("address blocked by screening", job_id=job.id)
                continue
            if job.amount > limits["per_transfer_vrusd"]:
                db.set_status(job.id, "over_limit")
                continue
            if db.sent_today() + job.amount > limits["daily_vrusd"]:
                db.set_status(job.id, "over_daily_limit")
                continue

            db.set_status(job.id, "signing")
            tx = chain.build_transfer(
                token=CONFIG["token"]["contract"],
                sender=CONFIG["hot_wallet"]["address"],
                to=job.address,
                amount=job.amount,
            )
            signed = hsm.sign(CONFIG["hot_wallet"]["signer"], tx)
            tx_hash = chain.broadcast(signed)      # irreversible from here
            db.set_broadcast(job.id, tx_hash)
            lumbrook.confirm_paid(job.item_id, tx_hash)
            log.info("broadcast", job_id=job.id, tx_hash=tx_hash)

        time.sleep(CONFIG["queue"]["signer_poll_seconds"])
