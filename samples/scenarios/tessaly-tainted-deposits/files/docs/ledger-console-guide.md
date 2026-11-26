# Ledger console guide

Ledger console 4.8, https://ledger-console.tessaly.internal. Updated 2026-09-15 for release 4.8
(new in 4.8: cancellation reason code INC-HOLD; ops_oncall may add local deny list entries).
The role lists below were generated from the console role configuration on 2026-09-15.

## Access

Sign in with Tessaly SSO. Roles come from SSO groups.

| Role | SSO group | Who |
|---|---|---|
| support_l2 | grp-support-l2 | Support level 2 |
| ops_oncall | grp-ops-oncall | Operations on-call primary and secondary, for the shift |
| treasury_ops | grp-treasury | Treasury operations and the treasury on-call |
| compliance_analyst | grp-compliance | Compliance analysts and the compliance on-call |
| compliance_officer | grp-mlro | Compliance Officer (MLRO) and Deputy MLRO |
| ledger_admin | grp-ledger-admin | Payments Engineering, corrections only |
| head_of_ops | grp-ops-leads | Head of Operations |
| exec | grp-exec | CEO, COO, CTO |

Every action is written to the console audit log (kept 90 days) with user, time, reason code
and incident id. All roles can view accounts, deposits, withdrawals and payouts.

The CLIs run on ops-bastion.tessaly.internal and check the same roles: `ledgerctl`,
`depositctl`, `screenctl`, `payoutctl`. `--incident` takes the id created by `/incident open`
(format INC-YYYY-MMDD-NN).

## Account status and account controls

An account has one status: ACTIVE, FROZEN or CLOSED. Account controls (ledger v3) are flags on
an account, such as the withdrawal lock. Applying a control does not change the status.

## Accounts

### Lock withdrawals

- Console: Accounts → account → Controls → Lock withdrawals (reason code, incident id, duration)
- CLI: `ledgerctl account lock-withdrawals <account> --reason <code> --incident <INC> [--hours <n>]`
- Roles: ops_oncall (up to 72 hours, then it expires automatically; ops_oncall cannot renew),
  compliance_analyst, compliance_officer (no limit).
- Approval: none. Effect: immediate.
- What it does: the API refuses new withdrawal requests from the account, crypto and fiat.
  Crypto withdrawals that are already PENDING_DELAY or QUEUED are held back by the withdrawal
  processor while the lock is active and go out when the lock is removed or expires; cancel them
  if they must not go.
- The customer sees "Withdrawals are temporarily unavailable" in the app. No email is sent.
- Check: the account header shows WITHDRAWALS LOCKED with the expiry time;
  `ledgerctl account show <account> --controls` returns `withdrawal_lock: active` and `expires_at`.
- Remove: Controls → Unlock, or `ledgerctl account unlock-withdrawals <account>`
  (ops_oncall for its own locks, compliance_officer for any).

### Close account

- Console: Accounts → account → Close account
- Roles: support_l2, ops_oncall, compliance_officer. Approval: none.
- Starts the offboarding job, which runs within 24 hours: cancels open orders, removes account
  controls, and pays out the remaining balances (crypto to the account's most recently used
  withdrawal address, fiat to its verified bank account), unless the account is FROZEN.
- Status becomes CLOSED when the job has finished.

## Withdrawals and payouts

### Cancel a withdrawal or payout

- Console: Withdrawals → WD-… or PO-… → Cancel (reason code, incident id, Notify customer)
- CLI: `ledgerctl withdrawal cancel <id> --reason <code> [--incident <INC>] [--no-notify]`
- Roles: ops_oncall, treasury_ops, compliance_analyst.
- Approval: none. Effect: immediate. The amount goes back to the account's available balance;
  lock the account first if it must not be withdrawn again.
- Allowed states: crypto PENDING_DELAY, QUEUED, PENDING_REVIEW; fiat QUEUED, PENDING_REVIEW.
  Not possible once a crypto withdrawal is SIGNING or BROADCAST, or a payout is IN_FILE (see
  Payout files).
- Notify customer: checkbox, ticked by default. When ticked, the customer gets an email with the
  text of the reason code. On the CLI, notification is on unless `--no-notify` is given.
- Check: the withdrawal view shows CANCELLED; `ledgerctl withdrawal show <id>` returns
  `state: CANCELLED` and `notified: true|false`.

Reason codes for cancellations:

| Code | Use | Email text when the customer is notified |
|---|---|---|
| CUST-REQ | the customer asked | "Your withdrawal was cancelled at your request." |
| OPS-ERR | processing problem | "Your withdrawal could not be completed because of a processing issue. The amount is back in your balance." |
| RISK-REVIEW | fraud and risk cancellations | "Your withdrawal was cancelled following a risk review of your account." |
| INC-HOLD | incident or compliance interim measure (new in 4.8) | No email: the console greys out Notify customer for INC-HOLD and the CLI ignores notification. Requires an incident id. Roles: ops_oncall, compliance_analyst, compliance_officer. |

### Payout files (fiat)

- Console: Treasury → Payout files → batch (for example 2026-10-03 22:00)
- Preview: before the build, the payouts that would be included; after the build, the file.
  `payoutctl preview --batch <YYYY-MM-DDTHH:MMZ>`. Roles: treasury_ops; ops_oncall and the
  compliance roles read-only.
- Hold a built batch: `payoutctl batch hold --batch <...>`; rebuild it without a payout:
  `payoutctl batch rebuild --batch <...> --exclude <PO-…>`; release: `payoutctl batch release
  --batch <...>`. Role: treasury_ops. Possible until the transmit lock, 2 minutes before
  transmission. A held batch delays every payout in it.
- Recall after transmission: not in the console. Treasury with Calderbank.

## Deposits

### Search and view

- Console: Deposits → Search (chain, source address, account, time range)
- CLI: `depositctl search --chain <ethereum|lyrae> --from <address> [--since <ISO time>]`,
  `depositctl show <DEP-…>` (state, confirmations, screening result). All roles.

### Send a deposit to manual review

- Console: Deposits → deposit → Send to review
- CLI: `depositctl review <DEP-…> --reason <code> --incident <INC>`
- Roles: ops_oncall, compliance_analyst. Approval: none. Effect: immediate.
- Only for deposits not yet credited (DETECTED, CONFIRMING, CONFIRMED_PAUSED). The deposit goes to
  PENDING_REVIEW and is credited only if compliance releases it.

### Pause crediting on a chain

- Console: Deposits → Chains → chain → Pause crediting
- CLI: `depositctl pause --chain <ethereum|lyrae> --minutes <n> --incident <INC>`;
  `depositctl resume --chain <chain>`
- Roles: ops_oncall (up to 60 minutes, renewable once, 120 minutes in total), head_of_ops
  (longer). Approval: none. Effect: within 10 seconds.
- Deposits on the chain are still detected and confirmed, and wait as CONFIRMED_PAUSED. On resume
  they are screened and credited in arrival order.
- Check: `depositctl status --chain <chain>` returns `crediting: PAUSED until <time>`.

### Return to sender

- Console: Deposits → deposit → Return to sender
- Roles: treasury_ops initiates, compliance_officer approves.
- Sends the deposited amount, less the network fee, to the deposit's source address. Meant for
  deposits of unsupported assets or on the wrong network.

## Screening

### Local deny list

- Console: Screening → Local deny list → Add
- CLI: `screenctl denylist add <address> --chain <ethereum|lyrae> --reason <INCIDENT|SANCTIONS|FRAUD|OTHER> --incident <INC> [--ttl <hours>h]`
- Roles: ops_oncall (reason INCIDENT only, TTL up to 72 hours), compliance_analyst and
  compliance_officer (any reason, no expiry).
- Approval: none. Effect: crediting reloads the list within 60 seconds.
- What it does: a deposit whose sender matches an entry goes to HELD_SCREENING at the screening
  step instead of being credited. Deposits that are already credited are not affected.
  Entries can be added for any supported chain; whether they are applied depends on that chain's
  crediting configuration.
- Check: `screenctl denylist list --chain <chain>` shows the entry with `loaded_at`; a matching
  deposit shows HELD_SCREENING (reason `local_denylist`) when it reaches its confirmations.

### Lanthorn cache

- `screenctl cache status` shows the snapshot id and the time of the last pull.
- `screenctl cache refresh` pulls the Lanthorn feed now (billed as an extra pull). Roles:
  ops_oncall, compliance_analyst.

## Compliance actions (console only)

- **Place hold**: Accounts → account → Compliance → Place hold (asset, amount, case id).
  compliance_analyst initiates, compliance_officer approves (approval link to the officer's phone
  app). Effect on approval: the amount cannot be traded, transferred or withdrawn. The customer's
  balance shows it as "pending".
- **Freeze account**: Accounts → account → Compliance → Freeze. Same approvals. Status FROZEN: no
  trading, no withdrawals, payouts left out of payout files. The app shows "Your account is
  restricted. Please contact support."
- **Release hold, unfreeze**: compliance_officer.

## Platform

- **Halt all withdrawals**: Platform → Withdrawals → Halt all. Role: exec; needs two of CEO,
  COO, CTO (the second approves in the console). Stops all crypto withdrawals and payout
  transmissions for all customers until two execs resume them.

## Ledger corrections

- Ledger → Corrections. Role: ledger_admin. Needs a change ticket and the approval of the
  engineering manager and the finance controller. For booking errors only.
