# Architecture

Last updated 2026-09-08 by Platform. Production only; staging mirrors it at smaller scale.

```
 Vellum Rates                         Marlow prod (EKS mr-prod-euw1, eu-west-1)
 ┌────────────┐  ops.rates.source   ┌──────────────┐   rates:<PAIR> (TTL 60 s)   ┌────────────┐
 │ feed-a     │────────┐            │ rate-ingest  │──────────────────────────────▶│ quote-api  │──▶ app / business API
 │ (primary)  │        ├───────────▶│ ns: pricing  │   rates:stream (raw msgs)    └─────┬──────┘     POST /v2/quotes
 │ feed-b     │────────┘            └──────┬───────┘                                    │ quotes table (ledger-db)
 │ (secondary)│                            │ redis-rates                                 ▼
 └────────────┘                            │                                      ┌──────────────┐
                                           │                                      │convert-engine│──▶ ledger-db
                                           ▼                                      │ ns: pricing  │    POST /v2/conversions
                                  ┌──────────────────┐                            └──────────────┘
                                  │treasury-rebalancer│─ refillHot() ─▶ MarlowSettlementVault ──USDC──▶ hot wallet
                                  │ ns: treasury     │─ RFQ ─▶ Harrowgate OTC                              │
                                  └──────────────────┘                                                     ▼
                                                                                  ┌──────────────┐  on-chain USDC
                                                                                  │ payout-svc   │──▶ customer addresses
                                                                                  │ ns: payments │──▶ SEPA Instant / FPS
                                                                                  └──────────────┘
 Flagwell (flags) ── polled every 2 s by every service above
```

## Components

| Component | Namespace | Role | Notes |
|---|---|---|---|
| rate-ingest | pricing | Subscribes to Vellum (feed-a or feed-b), writes `rates:<PAIR>` and appends every received message to `rates:stream` in `redis-rates` | 1 replica (active/standby by lease) |
| quote-api | pricing | Prices quotes for the app and the business API from `rates:<PAIR>` plus spread; stores locked quotes in `ledger-db` | 4 replicas |
| convert-engine | pricing | Accepts locked quotes (`POST /v2/conversions`) and books conversions in the ledger | 3 replicas |
| payout-svc | payments | On-chain USDC withdrawals from the hot wallet; bank payouts | 2 replicas |
| treasury-rebalancer | treasury | CronJob every 2 min: hot wallet refills from the vault, FX hedging via Harrowgate OTC | operator key in AWS KMS |
| ledger-db | data | Postgres: balances, quotes, conversions, payouts | multi-AZ |
| redis-rates | pricing | Redis: live rates and the raw message stream | no persistence (cache) |
| Flagwell | platform | Operational flags (`config/flags.yaml`), `https://flagwell.mr-prod.internal` | writes audit-logged |
| ops-bastion | platform | `ops-bastion.mr-prod.internal`: SSO SSH, has `sbctl` and `marlowctl` | |

## Pricing

- Vellum pairs subscribed: EUR/USD, GBP/USD, USDC/USD.
- Customer pairs: EUR-USDC, GBP-USDC, USD-USDC, EUR-GBP. EUR-USDC is EUR/USD divided by
  USDC/USD; EUR-GBP is crossed via USD. quote-api refuses to price a pair whose rate key is
  missing, older than `rate_max_age_seconds`, or marked `halted`.
- Spread, lock periods and limits: `config/pricing.yaml`.
- rate-ingest runs a deviation guard (`config/rate-ingest.yaml`) and marks a pair `halted`
  when it trips.
- Planned, not built: RFC-112 "manual rate table" (Treasury-published rates as a third
  source). Target Q1 2027.

## Payouts

- On-chain withdrawals: USDC on Ethereum from the hot wallet. Small withdrawals are
  auto-approved within the limits in `config/payouts.yaml`; the rest wait in the
  payments-ops review queue. Every withdrawal is checked against the payout denylist and
  Tracemark address screening (fictional vendor) on request and again before broadcast.
- Bank payouts: SEPA Instant (EUR, Kessling Bank), Faster Payments (GBP, Northfold Bank).

## Treasury

- Working USDC inventory: `MarlowSettlementVault` (see `contracts/` and
  `docs/treasury/address-book.md`). Owner is the Treasury multisig (2 of 3).
- The rebalancer tops up the hot wallet from the vault with `refillHot()`, signed by the
  operator key, within the vault's on-chain daily refill limit.
- Net FX position is hedged with Harrowgate OTC (RFQ API), limits in `config/rebalancer.yaml`.
- Reserve inventory: cold vault (3 of 5 multisig with a 48 hour delay).

## Monitoring

Prometheus and Grafana (`https://grafana.mr-prod.internal`). Alert rules are in
`infra/k8s/prod.yaml`. Dashboards: `Pricing / Quotes`, `Pricing / Conversions`,
`Payments / On-chain`, `Treasury / Inventory`.
