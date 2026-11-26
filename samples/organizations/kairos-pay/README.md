# Kairos Pay

> Fictional sample organization for the risk-triage demo. Not a real company; addresses are synthetic.

Kairos Pay is a stablecoin payment processor. Merchants use us to accept USDC and USDT on
Ethereum mainnet, and API sellers use our **x402 gateway** to charge per request in USDC on
Base (HTTP 402 "Payment Required" flow). We settle to merchants in USDC on Ethereum, Base or
Solana, depending on the merchant's payout preference.

Rough volumes (September 2026):

- ~$4–6M/day of customer deposits on Ethereum (USDC ~70%, USDT ~30%)
- ~$30k/day of x402 API payments on Base
- ~$2M/day moved between Ethereum and Base through Across for rebalancing
- Solana is payout-only: ~400 merchant payouts/day

## Components

| Component | Directory | What it does | Owner |
|---|---|---|---|
| gateway | `gateway/` | x402 payment gateway in front of seller APIs (Express + `x402-express`). Public on 443. | Payments Platform |
| deposit-monitor | `deposit-monitor/` | Watches customer deposit addresses on Ethereum for USDC/USDT and credits the ledger. | Payments Platform |
| payout-worker | `payout-worker/` | Sends approved USDC payouts to merchants on Solana. | Payments Platform (code), Treasury Ops (batches) |
| SettlementVault | `contracts/` | Ethereum settlement float: sweeps deposit addresses, converts ETH to USDC on Uniswap V3, bridges USDC to Base via Across. | Smart Contracts |
| eth-node | `infra/` | Self-hosted geth used by deposit-monitor for chain reads. | SRE |
| postgres | `infra/` | Ledger, deposit addresses, monitor cursor. | SRE |

Treasury Ops tooling (vault keeper calls, Ethereum payouts from the hot wallet, Base → Ethereum
transfers, Safe proposals) lives in a separate repository, `kairos-treasury-ops`, and is not
part of this repo.

## Repository layout

```
.
├── README.md
├── docs/
│   ├── architecture.md     components, value flows, trust boundaries, owners
│   ├── runbook.md          keys, confirmations, RPC policy, rebalancing, incidents, on-call
│   └── vendors.md          third parties we depend on and what we don't know about them
├── gateway/                x402 gateway (TypeScript, Express)
├── deposit-monitor/        Ethereum deposit crediting (TypeScript, viem, pg)
├── payout-worker/          Solana USDC payouts (TypeScript, @solana/web3.js)
├── contracts/              SettlementVault (Foundry, OpenZeppelin 4.7)
├── infra/
│   └── docker-compose.yml  production compose file for the app host
├── config/
│   ├── .env.example        env var names per service (placeholders only)
│   └── addresses.json      our addresses and the counterparty contracts we call
└── sbom/
    └── gateway.cdx.json    CycloneDX SBOM for the gateway
```

## Running locally

```sh
# one env file per service, from the sections in config/.env.example
cp config/.env.example config/gateway.env          # then keep only the gateway section
docker compose -f infra/docker-compose.yml up -d postgres eth-node
docker compose -f infra/docker-compose.yml up gateway deposit-monitor
```

`gateway` and `deposit-monitor` images are built and tagged by CI. `payout-worker` is built on
the payout host from `payout-worker/Dockerfile` (see `docs/runbook.md`, "Deploys").

Contracts:

```sh
cd contracts && npm install && forge build
```

## Contacts

- Payments Platform: #payments-platform
- Treasury Ops: #treasury-ops
- Smart Contracts: #smart-contracts
- SRE on-call: #sre-oncall (paging policy in `docs/runbook.md`)
