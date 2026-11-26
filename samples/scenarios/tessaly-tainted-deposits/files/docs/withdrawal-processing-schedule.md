# Withdrawal processing schedule

Treasury Operations. Updated 2026-08-11. Times are UTC. Values come from
`config/withdrawals.yaml`.

## Crypto withdrawals (Ethereum, Lyrae)

States: PENDING_DELAY → QUEUED → SIGNING → BROADCAST → CONFIRMED; also PENDING_REVIEW, CANCELLED.

- **New destination address.** A withdrawal to an address that was added less than 30 minutes
  earlier waits in PENDING_DELAY until 30 minutes after the address was added.
- **Processor.** Runs every two minutes, on even minutes (…, 21:58, 22:00, 22:02, …). A
  withdrawal whose delay has passed is released and processed in the same run; if it is
  eligible it is signed and broadcast in that run, usually within a minute.
- **Auto-approval.** Up to USD 500,000 per withdrawal and USD 1,000,000 per account per UTC day.
  Above that the withdrawal waits in PENDING_REVIEW for treasury_ops.
- **Finality.** Lyrae transactions are final within seconds, Ethereum transactions in about 13
  minutes. Tessaly cannot reverse a broadcast withdrawal.
- **Cancellation.** Possible in PENDING_DELAY, QUEUED and PENDING_REVIEW (ledger console).

## Fiat payouts (USD, Calderbank Instant)

States: QUEUED → IN_FILE → TRANSMITTED → SETTLED or RETURNED; also PENDING_REVIEW, CANCELLED.

- **Transmissions.** Six a day, every day including weekends and holidays: 02:00, 06:00, 10:00,
  14:00, 18:00, 22:00.
- **Build.** The file for each transmission is built 10 minutes before it (01:50, 05:50, 09:50,
  13:50, 17:50, 21:50). Every payout that is QUEUED at build time goes into the file and becomes
  IN_FILE. Payouts of frozen or closed accounts are left out.
- **Review.** Payouts above USD 300,000 wait in PENDING_REVIEW for treasury_ops and are queued
  only after approval.
- **After the build.** treasury_ops can hold the batch and rebuild it without a payout until 2
  minutes before transmission. Holding a batch delays all payouts in it to the next window.
- **After transmission.** Calderbank Instant usually credits the beneficiary bank within 5
  minutes. A recall goes through Calderbank's operations desk and succeeds only if the
  beneficiary bank agrees; it is not guaranteed.

## Examples

- Payout requested at 13:52: misses the 13:50 build, goes into the 17:50 build, transmitted 18:00.
- Withdrawal to an address added at 09:10, requested at 09:12: released at 09:40, broadcast in
  the 09:40 run.
