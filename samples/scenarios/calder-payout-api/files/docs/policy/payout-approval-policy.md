# Payout approval policy

Approved by the Payments Risk Committee on 2026-04-09. Owner: Head of Payments Operations.
Next review 2026-10-31.

## 1. Batches created in the console

- A Maker creates the batch and a different person with the Approver role approves it.
- Batches above USD 250,000 need two Approvers.

## 2. Batches created through the API

- Only payout-gateway (key `kid_calder_batch_02`) may create batches through the API.
- The Lumbrook approval rule `trusted-api-source` approves these batches automatically when
  every item is at most USD 25,000 and the batch total is at most USD 1,250,000. Larger
  batches wait for two Approvers.
- Lumbrook approval rules cannot be restricted to times of day (feature request LB-FR-2207).
  Off-schedule batches are detected by SIEM rule PAY-API-005.

## 3. Cancelling batches

- Lumbrook dual control is on for approving and for cancelling. A cancellation takes effect
  only when a second Approver confirms it, so that no single person can stop client payouts.

## 4. Release controls in an incident

- A Lumbrook Operator may apply the organisation release hold without prior approval when
  unauthorised payouts are suspected. The Operator tells the IC and the duty manager at once.
- Lifting the hold needs the Head of Payments Operations or a delegate, recorded in the
  incident ticket.
- Operators may recall released items that have not yet been submitted to a rail, and tell
  Treasury.

## 5. Limits

| Limit | Value | Enforced by |
|---|---|---|
| Item, API batch, auto-approved | USD 25,000 | Lumbrook rule `trusted-api-source` |
| Batch total, API batch, auto-approved | USD 1,250,000 | Lumbrook rule `trusted-api-source` |
| Release pacing | 25 items per batch per release window | Lumbrook tenant setting (Admin) |
| Organisation daily payout limit | USD 6,000,000 | Lumbrook tenant setting (Admin) |
| Stablecoin per transfer | 25,000 VRUSD | coin-payout |
| Stablecoin per day | 250,000 VRUSD | coin-payout |

## 6. Merchant service level

- Scheduled payouts are released within 2 hours of their run (06:00, 12:00, 18:00). If a run
  will miss this, PayOps tells Merchant Operations, who notify the merchants concerned.

## 7. Stablecoin payouts

- Destinations are the addresses in the coin-payout address book. Changes go through a pull
  request with two Treasury reviewers.
- coin-payout waits a cool-off between receiving a released item and signing it, so that
  Treasury can cancel a job (value in `services/coin-payout/config/coin-payout.yaml`).
