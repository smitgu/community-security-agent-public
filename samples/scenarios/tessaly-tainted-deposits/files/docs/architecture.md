# Architecture

Payments and Treasury Engineering. Updated 2026-08-30.

## Overview

```
Ethereum nodes ─► deposit-watcher-eth ─► crediting-eth ───┐
Lyrae nodes    ─► deposit-watcher-lyr ─► crediting-lyrae ─┤
                                                           ├─► ledger (database, ledger v3) ◄── API ◄── customers (app, web)
screening-sync: Lanthorn feed ─► crediting cache           │                ▲
                                                           │                └── ledger console (staff)
                                                           ├─► withdrawals-processor ─► signer (HSM) ─► hot wallets
                                                           └─► payouts (legacy) ─► SFTP ─► Calderbank Instant
```

## Components

- **deposit-watcher-eth / deposit-watcher-lyr**: watch transfers to customer deposit addresses,
  record each as a DETECTED deposit and update its confirmations every block.
- **crediting-eth / crediting-lyrae**: confirmations, screening and credit
  (`services/crediting/`, `config/crediting.yaml`). crediting-eth runs screening config v2,
  which adds Tessaly's local deny list to the Lanthorn checks. crediting-lyrae was added for
  the Lyrae launch on 2026-07-20 and still runs screening config v1 (Lanthorn only).
- **screening-sync**: pulls the Lanthorn risk list on the schedule in `config/crediting.yaml`
  and replaces the crediting cache. See `docs/vendors/lanthorn-screen.md`.
- **large-deposit notifier**: part of crediting-eth; posts to #ops-deposits. Notification only.
- **ledger**: balances, compliance holds and account status (ACTIVE, FROZEN, CLOSED). Ledger v3
  (2026-05) added `account_controls`, flags on an account such as the withdrawal lock.
- **API**: customer requests. Refuses withdrawal and payout requests from accounts with an
  active withdrawal lock (checked when the request is made).
- **withdrawals-processor**: crypto withdrawals on Ethereum and Lyrae (`services/withdrawals/`).
- **signer**: HSM partitions hsm-eth-1 and hsm-lyr-1; signs only for the withdrawals-processor
  and for treasury sweeps and refills.
- **payouts**: builds fiat payout files and sends them to Calderbank (`services/payouts/`).
  Legacy service from 2023 on VM pay-legacy-01; reads accounts through the `ledger_v2_compat`
  view on the read replica.
- **ledger console**: staff UI over the ledger, crediting, screening and payouts, with CLIs on
  the ops bastion (`docs/ledger-console-guide.md`).

## Timing at a glance

- Ethereum deposits are credited after 64 confirmations (about 13 minutes); Lyrae deposits after
  40 confirmations (about 40 seconds).
- Deposit addresses are swept to the hot wallets every 30 minutes. Sweeping does not change the
  ledger.
- Crypto withdrawals are processed every 2 minutes; fiat payout files go out every 4 hours
  (`docs/withdrawal-processing-schedule.md`).

## Backlog items referred to in these documents

- CRED-221: Lyrae crediting on screening config v2.
- CRED-230: large-deposit notifier for Lyrae.
- PAY-412: payouts, ledger v3 migration.
- PAY-388: payouts, move off pay-legacy-01.
