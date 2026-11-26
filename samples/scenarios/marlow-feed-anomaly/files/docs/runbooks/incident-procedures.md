# Incident procedures

Owner: SRE. Last reviewed: 2025-11-20. Next review due: 2026-05-20.

## 1. Severity and roles

| Severity | Definition | Examples |
|---|---|---|
| SEV-1 | Customer funds or Marlow funds at risk, or pricing wrong in production | wrong rates being executed, unauthorised payouts, key compromise |
| SEV-2 | A customer-facing service degraded, no funds at risk | quote latency, bank payout delays |
| SEV-3 | Internal impact only | dashboard outage |

- The SRE primary is incident commander (IC) until they hand over explicitly.
- Incident ID: `INC-YYYYMMDD-NN`. Open a channel `#inc-<id>` and post the ID, the time, and
  each action taken with its time.
- Every Flagwell change must carry `--reason "<incident id> <what>"`.

## 2. Paging

Pager schedules: `sre-primary`, `sre-secondary`, `security-oncall`, `payments-ops-weekend`
(Sat–Sun, 08:00–22:00 UK), `treasury` (weekdays 07:00–19:00 UK only).

For anything outside these schedules see `docs/access-and-approvals.md`.

## 3. FEED-01 Price feed anomaly

Use when Vellum rates differ from the market or from Harrowgate indicative by more than
1%, or a pair stops updating.

1. **Confirm.** On ops-bastion:
   `marlowctl rates show EUR-USDC` and `marlowctl rates ref EUR-USDC --source harrowgate`.
2. **Fail over to the secondary endpoint.**
   `sbctl set ops.rates.source feed-b --env prod --reason "<id> FEED-01 failover"`.
   Check: Grafana `Pricing / Quotes`, panel *Ingest source* shows `feed-b`; the
   `rate_ingest_source{source="feed-b"}` gauge is 1.
3. **If the rates are still wrong 2 minutes after failover, pause quoting.**
   `sbctl set ops.quotes.enabled false --env prod --reason "<id> FEED-01 pause quotes"`.
   Pausing quotes stops all customer pricing; outstanding quotes expire within a minute.
   Check: `POST /v2/quotes` returns `503 QUOTES_PAUSED`.
4. **Page Treasury** (`treasury` schedule, or the Head of Treasury by phone out of hours)
   and ask them to open a Vellum P1 ticket.
5. **Evidence.** Within 24 hours of containment, export the incident window:
   `marlowctl rates export --from <start> --to <end> --out s3://mr-incident-evidence/<id>/`.
6. **Recovery.** Re-enable in reverse order only after Vellum confirms the composite is
   correct and Treasury agrees: quotes, then `ops.rates.source feed-a`.

## 4. PAY-01 Suspicious on-chain withdrawals

1. Block the destination:
   `marlowctl payouts denylist add --chain ethereum --address <0x...> --reason "<id> ..."`.
   Check: `marlowctl payouts denylist show --address <0x...>`.
2. If more than one account or address is involved, stop auto-approval:
   `sbctl set ops.payouts.onchain_auto_approve false --env prod --reason "<id> PAY-01"`.
   Check: new withdrawals show `pending_review` in `marlowctl payouts queue --chain ethereum`.
3. Page payments-ops to hold the accounts (`marlowctl accounts hold`, payments-ops only).
4. To stop all on-chain sending, including already approved withdrawals:
   `sbctl set ops.payouts.onchain_enabled false --env prod --reason "<id> PAY-01 stop"`.

## 5. KEY-01 Signing key compromise

For a compromised hot wallet signer, rebalancer operator key or a Treasury multisig signer.

1. Stop the services that sign: `ops.payouts.onchain_enabled false`,
   `ops.rebalancer.enabled false`.
2. If the vault operator or a multisig signer is compromised, security on-call calls
   `freeze()` on `MarlowSettlementVault` with the guardian signer. **Freeze cannot be
   undone.** Funds then move only by migration (see the contract).
3. Security and Treasury rotate keys (AWS KMS) and the multisig re-points the vault.

## 6. Communications and notifications

- Customer communications: Comms lead, after IC approval. Status page:
  `status.marlowremit.example`.
- Regulatory notification: Compliance decides; give them the incident timeline and
  amounts.
- Vendors: Treasury holds the Vellum and Harrowgate relationships.

## Appendix A. Tools

Both CLIs authenticate with Marlow SSO (`sbctl login`, or SSH to
`ops-bastion.mr-prod.internal` with an SSO certificate). `marlowctl` runs on ops-bastion
only.

```
sbctl get <flag> --env prod
sbctl set <flag> <value> --env prod --reason "<text>"
sbctl audit --env prod --since 30m

marlowctl rates show <PAIR>
marlowctl rates ref <PAIR> --source harrowgate
marlowctl rates export --from <ISO8601> --to <ISO8601|now> --out s3://mr-incident-evidence/<id>/
marlowctl quotes list --pair <PAIR> --status open [--tier business]
marlowctl quotes void --pair <PAIR> --issued-after <ISO8601> --reason "<text>"
marlowctl conversions list --pair <PAIR> --since <ISO8601> [--account <id>]
marlowctl payouts queue --chain ethereum [--status pending_review]
marlowctl payouts list --chain ethereum --since <ISO8601> [--account <id>] [--to <0x...>]
marlowctl payouts denylist add --chain ethereum --address <0x...> --reason "<text>"
marlowctl payouts denylist show --address <0x...>
marlowctl accounts hold <account_id> --scope withdrawals|all --reason "<text>"
marlowctl ledger reverse <conversion_id> --approval <ticket>
```

Roles required for each command are in `docs/access-and-approvals.md`.
