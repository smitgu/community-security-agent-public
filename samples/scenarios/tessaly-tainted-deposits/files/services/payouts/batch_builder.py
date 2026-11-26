"""Fiat payout file builder (payouts service, legacy).

The scheduler starts build() fiat.build_minutes_before_transmit (10) minutes before each time
in fiat.transmit_times_utc. build() collects the QUEUED payouts, writes the Calderbank Instant
file and marks the payouts IN_FILE. transmitter.py sends the file at the transmit time unless
treasury has put the batch on hold.

Payouts above fiat.auto_include_max_usd are created in PENDING_REVIEW by the API and are not
QUEUED until treasury_ops approves them.

Accounts are read from the ledger read replica through the ledger_v2_compat view.
"""

from __future__ import annotations

import logging

log = logging.getLogger("payouts.build")

EXCLUDED_ACCOUNT_STATUSES = ("FROZEN", "CLOSED")


def build(batch_time, cfg, db, writer) -> int:
    rows = db.query(
        """
        SELECT p.id, p.account_id, p.amount_usd, p.beneficiary_ref
          FROM payouts p
          JOIN ledger_v2_compat.accounts a ON a.id = p.account_id
         WHERE p.state = 'QUEUED'
           AND p.amount_usd <= %(max_usd)s
           AND a.status NOT IN %(excluded)s
         ORDER BY p.requested_at
        """,
        {"max_usd": cfg.fiat.auto_include_max_usd, "excluded": EXCLUDED_ACCOUNT_STATUSES},
    )
    # TODO(PAY-412): ledger v3 migration

    if not rows:
        log.info("batch %s: nothing to pay", batch_time.isoformat())
        db.execute(
            "INSERT INTO payout_batches (batch_time, state, count) VALUES (%s, 'EMPTY', 0)",
            (batch_time,),
        )
        return 0

    with db.transaction():
        for r in rows:
            db.execute(
                "UPDATE payouts SET state = 'IN_FILE', batch_time = %s WHERE id = %s",
                (batch_time, r.id),
            )
        path = writer.write(batch_time, rows)   # Calderbank Instant format v4
        db.execute(
            "INSERT INTO payout_batches (batch_time, state, count, file_path) "
            "VALUES (%s, 'BUILT', %s, %s)",
            (batch_time, len(rows), path),
        )

    log.info("batch %s: %d payouts, %s", batch_time.isoformat(), len(rows), path)
    return len(rows)
