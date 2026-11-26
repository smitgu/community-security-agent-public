# Marlow Remit (fictional)

Marlow Remit is a cross-border payments company. Business and retail customers hold
balances in EUR, GBP, USD and USDC (on Ethereum), request quotes, convert between them,
and withdraw to bank accounts or to their own Ethereum addresses. Every quote is priced
from the Vellum Rates composite feed. USDC inventory sits in Marlow's settlement vault
contract and a payout hot wallet; the treasury rebalancer refills the hot wallet and hedges
the net currency position with Harrowgate OTC.

Production runs on Kubernetes (cluster `mr-prod-euw1`, AWS eu-west-1).

| Path | What it is | Owner |
|---|---|---|
| `docs/architecture.md` | components, data flows, hosts | Platform / SRE |
| `docs/runbooks/incident-procedures.md` | incident roles, paging, procedures, tool syntax | SRE |
| `docs/access-and-approvals.md` | who can do what, approvals, weekend response times | Security |
| `docs/vendor/vellum-rates-service.md` | Vellum Rates service description (client copy) with Marlow notes | Treasury |
| `docs/treasury/address-book.md` | on-chain addresses, keys, balances, counterparties | Treasury |
| `docs/customer-terms-extract.md` | business account terms, conversions section | Legal |
| `config/flags.yaml` | Flagwell operational flags (`ops.*`) | SRE |
| `config/pricing.yaml` | quote-api and convert-engine settings | Treasury pricing |
| `config/rate-ingest.yaml` | Vellum endpoints, rate cache, deviation guard | Platform |
| `config/payouts.yaml` | on-chain and bank payout rules | Payments Ops |
| `config/rebalancer.yaml` | hot wallet refills and FX hedging | Treasury |
| `services/rate-ingest/ingest.py` | Vellum subscriber | Platform |
| `services/convert-engine/app/accept.py` | quote acceptance and booking | Pricing engineering |
| `contracts/MarlowSettlementVault.sol` | settlement vault on Ethereum | Treasury engineering |
| `infra/k8s/prod.yaml` | prod workloads, RBAC, alert rules | Platform / SRE |

Secrets (Vellum API key, signing keys) are kept in AWS Secrets Manager and AWS KMS and are
never stored in this repository.
