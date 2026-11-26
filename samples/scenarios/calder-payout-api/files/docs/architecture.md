# Payments architecture

Owner: Payments Engineering. Last updated 2026-09-16.

## Overview

```
                    +--------------------+   HTTPS (API)   +-----------------------------+
  ledger-db  -----> | payout-gateway     | --------------> | Lumbrook Payouts (SaaS)     | ---> Harrowgate Bank
  (Postgres)        |   scheduler        |                 |   beneficiaries, batches    |        instant rail
                    |   beneficiary-sync |                 |   approval rules            |        standard rail (bank files)
                    +--------------------+                 |   release windows           |
                     ns payments, prod-a                   |   audit log                 |
                                                           +-----------------------------+
                                                              | webhooks                 | audit log (polled)
                                                              | (stablecoin items)       v
                                                              v                    SIEM connector ---> Ebbmark SIEM
                                                   +---------------------+
                                                   | coin-payout         |
                                                   |   coin-webhook      | ---> HSM partition coin-hot-1
                                                   |   coin-signer       | ---> Ostra network (VRUSD)
                                                   +---------------------+
                                                     ns payments-coin, prod-a

  Tallyfen (reconciliation SaaS) ---- reads payouts from Lumbrook every hour with its own connector key
```

## Components

### payout-gateway (namespace `payments`, cluster prod-a; prod-b standby)

- **Scheduler.** One batch per run at 06:00, 12:00 and 18:00, built from ledger-db's pending
  payouts. Batches are created on hold and resumed once the ledger check passes
  (`services/payout-gateway/src/scheduler.py`). Reference format `SCHED-<date>-<hhmm>`.
- **Beneficiary sync.** Every 10 minutes: creates newly onboarded merchants as Lumbrook
  beneficiaries and updates their name and contact fields. Bank details of existing
  beneficiaries are changed by Merchant Operations in the Lumbrook console after a call-back,
  not by the sync.
- Calls the Lumbrook API as service user `svc-payout-batch` with key `kid_calder_batch_02`.

### Lumbrook Payouts

- Holds beneficiaries (bank details or wallet address), batches and items.
- Approves API batches automatically under the rule `trusted-api-source`
  (`docs/policy/payout-approval-policy.md`).
- Releases approved items itself, in release windows. payout-gateway makes no release call
  for an approved batch that is not on hold.
- Bank transfers go to Harrowgate Bank: the instant service, or the standard bank files.
- Stablecoin items: Lumbrook marks the item released and sends a `payout.item.released`
  webhook to coin-payout. Calder moves the funds and confirms the item back to Lumbrook.

### coin-payout (namespace `payments-coin`, cluster prod-a)

- **coin-webhook** (deployment `coin-webhook`): receives Lumbrook webhooks on
  `hooks.caldertrust.example/lumbrook/coin`, verifies the signature, resolves the destination
  address and writes a job to coin-db.
- **coin-signer** (deployment `coin-signer`): takes due jobs, screens the address, signs with
  HSM partition `coin-hot-1`, broadcasts the VRUSD transfer on the Ostra network (fictional EVM
  chain) and confirms the item as paid to Lumbrook with key `kid_calder_coin_01`.
- Operated with `coinctl` from the ops bastion (`docs/runbooks/payout-incident.md`, section 5).

### SIEM

- Ebbmark SIEM (fictional). Lumbrook audit events arrive through the SIEM connector, which
  polls the Lumbrook audit API every 5 minutes with key `kid_calder_report_03`. Rules:
  `siem/rules/payout-api.yaml`.

### Tallyfen

- Reconciliation SaaS. Its connector reads batches and items from Lumbrook every hour and
  matches them with Harrowgate statements. It uses key `kid_calder_recon_01`, entered in the
  connector settings in Tallyfen's web app in 2024.

## Environments and access

- prod-a is active. prod-b is a standby and runs payout-gateway only after a declared
  failover. Egress addresses: `docs/network/egress-allowlists.md`.
- Operator access to production goes through `ops-bastion-1.prod.caldertrust.example`
  (Calder SSO and hardware key).
- Secrets are kept in Vaultmere, Calder's internal secrets store. Services read them through
  their Kubernetes workload identity.
