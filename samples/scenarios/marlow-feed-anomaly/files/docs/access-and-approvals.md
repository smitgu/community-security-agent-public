# Access and approvals

Owner: Security. Last reviewed: 2026-09-15.

Identity is Marlow SSO. Group membership is the only source of permissions below; nobody
holds standing write access to production Kubernetes.

## Groups

| Group | Members | Notes |
|---|---|---|
| `oncall-sre` | whoever holds the `sre-primary` or `sre-secondary` pager shift | membership follows the pager rota automatically |
| `sre` | all SREs (7) | |
| `sre-approvers` | SRE leads (3) and the SRE secondary on shift | approve JIT elevation; cannot approve their own request |
| `security-oncall` | holder of the `security-oncall` shift | holds the vault guardian signer (see address book) |
| `payments-ops` | Payments Operations (9) | weekend shift on `payments-ops-weekend` |
| `payments-ops-lead` | 2 | |
| `pricing-admin` | Treasury dealers (4) | working hours only (weekdays 07:00–19:00 UK) |
| `treasury` | Treasury (6) | Vellum portal users: 3 named Treasury staff |
| `finance-controller` | 2 | |

## What each action needs

| Action | How | Who | Approval | Typical time (weekend) |
|---|---|---|---|---|
| Change any `ops.*` flag | `sbctl set` (laptop or ops-bastion) | `oncall-sre`, `sre`, `security-oncall` | none; audit-logged with reason | under 1 min; services apply on next poll (2 s) |
| Read rates, quotes, conversions, payouts | `marlowctl ... show/list/queue` | `oncall-sre`, `payments-ops`, `pricing-admin` | none | seconds |
| Export the rate stream to the evidence bucket | `marlowctl rates export` | `oncall-sre`, `sre` | none | 1–2 min |
| Add a payout denylist entry | `marlowctl payouts denylist add` | `oncall-sre`, `payments-ops` | none | under 1 min; applies to the next check |
| Remove a payout denylist entry | `marlowctl payouts denylist remove` | `payments-ops-lead` | none | |
| Void open quotes | `marlowctl quotes void` | `pricing-admin` | none | weekend cover not defined |
| Hold a customer account | `marlowctl accounts hold` or admin console | `payments-ops` | none | page `payments-ops-weekend`, ack within 15 min |
| Approve a queued withdrawal | admin console | `payments-ops`; second approver above 100,000 USDC | 4-eyes above 100,000 USDC | review SLA 30 min |
| Write to prod Kubernetes (scale, restart, exec, edit) | `keyway request prod-operator --cluster mr-prod-euw1 --duration 1h --reason "<id>"`, then `kubectl` | `sre` | one approver from `sre-approvers` | median 15 min, p90 35 min |
| Vault owner actions: `pause`, `unpause`, `setOperator`, `setHotWallet`, `setDailyRefillLimit`, `withdraw` | Treasury multisig UI | multisig signers, 2 of 3 | the second signature | weekdays ~15 min; weekends best effort 30–90 min |
| Vault `freeze()` | guardian signer (hardware device) | `security-oncall` | none | ~5 min; one-way, KEY-01 only |
| Vellum P1 ticket | Vellum client portal | `treasury` portal users | | Vellum responds within 30 min |
| Re-price or reverse an executed conversion | `marlowctl ledger reverse` | `finance-controller` | Legal sign-off ticket | business hours |
| Rotate KMS signing keys | AWS console via break-glass | Security + Treasury | two people | hours |

## Treasury multisig signers

Chief Financial Officer (Ines Carvalho), Head of Treasury (Tomasz Wierzbicki), Treasury
Operations Lead (Amara Okafor). Signers are not on a pager schedule. Their phone numbers are
in the Treasury contact sheet, which is kept by Treasury and is not in this repository.

## Notes

- `sbctl` writes are treated like break-glass: allowed without approval, reviewed in the
  post-incident review within 2 business days.
- The guardian `freeze()` exists for a compromised operator key or multisig signer. It is
  not a pause; see `contracts/MarlowSettlementVault.sol`.
- SRE has no Vellum portal account and no Harrowgate account.
