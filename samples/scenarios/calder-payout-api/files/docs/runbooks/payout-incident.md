# Runbook: payments incidents

Owner: Payments Operations. Last full review: 2025-11-18. Section 5 added 2026-05-20.
Applies to Lumbrook Payouts, payout-gateway and coin-payout.

## 1. Roles

- **Incident commander (IC):** PayOps on-call primary, until the duty manager takes over.
- **SecOps on-call:** SIEM, evidence, credential questions.
- **SRE on-call:** Kubernetes, Vaultmere, deployments.
- **Duty manager:** decisions with client impact, the regulatory clock, communications.

Rota and phone numbers: `docs/oncall-escalation.md`.

## 2. Severity and opening the incident

- **SEV1:** money is leaving, or about to leave, without authorisation.
- **SEV2:** payouts delayed or failing; no unauthorised movement.
- Open the incident in the incident tool, start the call in `#inc-payments` and page the
  duty manager for any SEV1.

## 3. Suspicious or unscheduled Lumbrook batch

1. Check whether the batch came from our scheduler:

   ```
   kubectl -n payments logs deploy/payout-gateway --since=2h | grep <batch_id>
   ```

   Scheduler batches carry the reference `SCHED-<date>-<hhmm>` for 0600, 1200 or 1800 and
   appear in a `batch created` log line.
2. Page the Treasury Approvers (`lb-approvers`) to cancel the batch in the Lumbrook console:
   Batches → *batch* → Cancel. Dual control is on: a second Approver has to confirm.
3. If two Approvers cannot be reached within 15 minutes and items are being released, call
   Lumbrook Support P1 (`vendor/lumbrook/rails-recall-support.md`) and ask them to stop it.
4. Rotate the Lumbrook key the batch was created with (SRE on-call, role
   `payments-secrets-admin`):

   ```
   ssh ops-bastion-1.prod.caldertrust.example
   rotate-lumbrook-key batch
   ```

   The script creates a new secret, stores it in Vaultmere and restarts payout-gateway.
5. If payout-gateway itself is misbehaving, stop it (SRE):
   `kubectl -n payments scale deploy/payout-gateway --replicas=0`.
6. Evidence: an Operator exports the Lumbrook audit log (Audit → Export CSV, last 24 hours).
   SecOps opens a SIEM case and attaches the export.
7. Restore: once the batch is cancelled and the key rotated, return to normal operations.
   Scheduled payouts must be released within 2 hours of their run (merchant service level,
   `docs/policy/payout-approval-policy.md`).

## 4. Lumbrook console user compromise

1. Disable the user in Calder SSO. Console sign-in is SSO only, so access ends at the user's
   next request.
2. Ask a Lumbrook Admin to review the user's actions in the audit log (filter by actor).
3. Continue with section 3 for any batch the user created or approved.

## 5. Stablecoin payouts (added 2026-05-20)

Released stablecoin items wait in coin-db for the cool-off before coin-signer signs them
(`services/coin-payout/config/coin-payout.yaml`).

Pause signing (role `coin-operator`):

```
ssh ops-bastion-1.prod.caldertrust.example
calder-login --role coin-operator
coinctl queue pause --reason "<incident id>"
coinctl queue status        # paused: true/false, pending, due, signing, broadcast_last_hour
coinctl job list --status pending
```

- Resume: `coinctl queue resume` (coin-operator, when the IC agrees).
- Cancel a job: `coinctl job cancel <job_id>` (role `coin-approver`, Treasury).
- A broadcast transfer cannot be reversed. The VRUSD issuer, Verrin Digital, can freeze VRUSD
  held at an address on request to its compliance desk (`compliance@verrin.example`). It
  promises no response time.

## 6. Communications and regulation

- The duty manager decides whether the incident is a major incident. Initial notification to
  the Payments Authority is due within 4 hours of that classification.
- If scheduled payouts will miss the 2-hour service level, PayOps tells Merchant Operations,
  who notify merchants.
- Do not discuss the incident with vendors or clients outside the incident call until the
  duty manager agrees, except to request urgent vendor actions.
