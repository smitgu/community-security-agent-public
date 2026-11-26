# Calder Trust: payments operations (extract)

Calder Trust (fictional) is a regulated payments and custody institution. It pays client and
merchant funds out through Lumbrook Payouts (a SaaS payout platform): bank transfers over
Harrowgate Bank's instant and standard rails, and a small share of stablecoin (VRUSD) payouts
that Calder sends from its own hot wallet.

All times in this repository are UTC.

| Path | Contents |
|---|---|
| `docs/architecture.md` | Components, data flows, environments |
| `docs/runbooks/payout-incident.md` | Payments incident procedures |
| `docs/oncall-escalation.md` | On-call rota for week 40 and escalation |
| `docs/access/iam-and-service-accounts.md` | Console roles, Calder roles, API keys, break-glass |
| `docs/network/egress-allowlists.md` | Egress addresses and Lumbrook allowlists |
| `docs/policy/payout-approval-policy.md` | Approvals, limits, release controls, service levels |
| `vendor/lumbrook/admin-guide.md` | Lumbrook administrator guide (extract) |
| `vendor/lumbrook/rails-recall-support.md` | Lumbrook rails, recalls and support (extract) |
| `services/payout-gateway/` | Scheduler and beneficiary sync that call the Lumbrook API |
| `services/coin-payout/` | Stablecoin payout worker, its configuration and address book |
| `siem/rules/payout-api.yaml` | SIEM rules and saved searches for payouts |
