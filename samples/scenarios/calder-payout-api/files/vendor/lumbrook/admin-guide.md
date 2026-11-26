# Lumbrook Payouts: administrator guide (extract)

Lumbrook Payouts Ltd (fictional). Guide version 2026.07. Console:
`https://console.lumbrook.example`. API: `https://api.lumbrook.example/v2`. Every API request
carries `Authorization: Bearer <secret>` and `Lumbrook-Org: <org id>`.

## 1. Console roles

| Action | Viewer | Maker | Approver | Operator | Admin |
|---|---|---|---|---|---|
| View batches, items, beneficiaries | yes | yes | yes | yes | yes |
| Create batches and beneficiaries | | yes | | | yes |
| Approve a batch | | | yes | | |
| Cancel a batch (queued items) | | | yes | | |
| Pause / resume one batch | | | yes | | |
| Apply / lift the organisation release hold | | | | yes | yes |
| Recall a released item not yet submitted | | | | yes | yes |
| Report fraud (funds recovery request) | | | | yes | yes |
| View and export the audit log | | | | yes | yes |
| Users, roles, SSO | | | | | yes |
| API keys and IP allowlists | | | | | yes |
| Approval rules, dual control, pacing, daily limit | | | | | yes |
| Webhooks | | | | | yes |

Dual control (optional, per tenant): when on, approving or cancelling needs a second Approver
to confirm before it takes effect.

Users who sign in with SSO are managed in your identity provider; disabling a user there ends
their console access. API keys are not linked to identity-provider users.

## 2. Batches and items

### Item states

`queued` → `released` → `submitted` → `paid`. Other end states: `cancelled`, `recalled`,
`failed`.

- `queued`: in an approved batch, waiting for a release window.
- `released`: released by Lumbrook. Instant items move to `submitted` within 60 seconds.
  Standard items wait for the next bank file. Stablecoin items are handed to your webhook.
- `submitted`: sent to the payment rail.

### Approval rules

Batches created through the API can be approved automatically by a rule (source key, item
limit, batch limit). Rules have no time-of-day condition.

### Release windows and pacing

Lumbrook releases approved items in release windows every 15 minutes, at :00, :15, :30 and
:45 UTC. In each window it releases the next items of each approved batch that is not paused,
up to the tenant's pacing (items per batch per window; default 50; Admin can set 5 to 200).
A batch created through the API with `"start_on_hold": true` is paused until resumed.

### Cancelling and deleting

- Cancelling a batch cancels its `queued` items. Items already `released` are not affected;
  standard items can be recalled (`vendor/lumbrook/rails-recall-support.md`).
- Approved batches cannot be deleted.

## 3. Organisation release hold (since release 2026.03)

Stops all releases for the tenant.

- **Console:** Settings → Release controls → **Hold all releases**, enter a reason, confirm.
  Operator or Admin. No second confirmation, also when dual control is on.
- **API:** `POST /v2/release-controls/hold` with `{"reason": "..."}`; scope `releases:manage`.
- **Effect:** within 30 seconds. While the hold is on, no item is released in any window;
  queued items stay `queued`. New batches can still be created and approved but are not
  released. Items already `released`, `submitted` or handed to a webhook are not affected.
- **Check:** a red banner "Releases on hold" on every console page;
  `GET /v2/release-controls` returns `{"hold": true, "applied_by": ..., "applied_at": ...}`;
  audit event `release_controls.hold_applied`.
- **Lift:** Settings → Release controls → **Lift hold** (Operator or Admin), or
  `DELETE /v2/release-controls/hold` with scope `releases:manage`. Audit event
  `release_controls.hold_lifted`, with the user or key ID and source IP. Queued items are
  released from the next window.

## 4. API keys

### Key types

- **v2 keys** have scopes and support IP allowlists.
- **v1 keys** (issued before 2025-01-15) have no scopes: they can call every endpoint,
  including release controls. They do not support IP allowlists. We recommend replacing them
  with v2 keys.

### v2 scopes

| Scope | Allows |
|---|---|
| `batches:write` | Create batches and items |
| `beneficiaries:write` | Create and update beneficiaries, including bank details and wallet addresses |
| `releases:manage` | Pause and resume batches; recall released items not yet submitted; apply and lift the organisation release hold |
| `payouts:read` | Read batches, items and beneficiaries |
| `payouts:confirm` | Confirm stablecoin and off-platform items as paid |
| `audit:read` | Read the audit log |

### Key actions (Admin → API keys; Admin role only)

| Action | Effect | Reversible |
|---|---|---|
| Suspend | All secrets of the key are rejected (`401 key_suspended`) within 10 seconds | Yes (Resume) |
| Revoke | All secrets of the key are rejected (`401 key_revoked`) within 10 seconds | No |
| Rotate | Issues a new secret. The previous secret stays valid for the grace period: default 24 hours, 0 to 72 hours; choose 0 to end it at once | n/a |

- Suspend and revoke act on the key ID and every secret it has, including secrets created by
  self-rotation.
- **Self-rotation:** a key can rotate itself with `POST /v2/api-keys/self/rotate`
  `{"grace_hours": n}`. The previous secret stays valid for the grace period.
- Keys cannot be suspended, revoked or created through the API.

### IP allowlists (v2 keys, Admin only)

| Mode | Behaviour |
|---|---|
| `enforce` | Requests from other addresses are rejected (`403 ip_not_allowed`) |
| `report` | Requests from other addresses are accepted; the audit event gets `allowlist_result: would_block` |
| `off` | No check |

Changes take effect within 60 seconds.

## 5. Beneficiaries

- Created and updated in the console (Maker, Admin) or the API (`beneficiaries:write`).
  Every change is audited as `beneficiary.created` or `beneficiary.updated` with
  `changed_fields`.
- **Verification status.** Bank accounts: Lumbrook runs Harrowgate's account-name check; a
  match sets `verified`. Wallet addresses: format check only; a well-formed address is set to
  `verified`.
- **Deleting** a beneficiary removes its bank details or wallet address permanently; Lumbrook
  cannot restore them. Items keep only a masked reference. Funds recovery requests need these
  details (`vendor/lumbrook/rails-recall-support.md`).

## 6. Audit log

- Events: `batch.created`, `batch.approved`, `batch.paused`, `batch.resumed`,
  `batch.cancelled`, `item.released`, `item.recalled`, `beneficiary.created`,
  `beneficiary.updated`, `beneficiary.deleted`, `release_controls.hold_applied`,
  `release_controls.hold_lifted`, `api_key.*`, `user.*`, `auth.denied`.
- Fields include `actor.user`, `actor.key_id`, `actor.service_user`, `ip`,
  `allowlist_result`, `changed_fields`.
- Events are available in the console and through `GET /v2/audit` (`audit:read`) within
  3 minutes. Retention 400 days. Export: Audit → Export CSV (Operator, Admin).

## 7. Webhooks

- Events `payout.item.released`, `payout.item.submitted`, `payout.item.paid`,
  `payout.item.failed`. Each request is signed with the endpoint's secret
  (`Lumbrook-Signature`, HMAC-SHA256). Failed deliveries are retried for 24 hours.
- Webhooks are sent from 192.0.2.150 and 192.0.2.151.
