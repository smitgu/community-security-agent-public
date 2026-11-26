# Architecture

Last reviewed: 2026-08-14 (Payments Platform, SRE, Treasury Ops)

## 1. Components

| Component | Runtime | Exposure | Holds value? | Owner |
|---|---|---|---|---|
| gateway | Node 20, Express 4, `x402-express` | **Internet-facing**, host port 443 → container 8443 (TLS terminated in-process) | No (payments settle directly to the Base receiving address) | Payments Platform |
| deposit-monitor | Node 20, viem, pg | Internal only (`internal` network, no ports) | No, but it decides what customers are credited | Payments Platform |
| payout-worker | Node 20, `@solana/web3.js` | No inbound; outbound HTTPS to Helius only (`egress` network) | Yes, signs for the Solana payout wallet | Payments Platform / Treasury Ops |
| SettlementVault | Solidity contract on Ethereum | Public chain; privileged functions restricted to owner/keeper | Yes, $1.5–3M float | Smart Contracts |
| eth-node | geth v1.14.12 | Internal only; HTTP RPC with `eth,net,web3` only; no published ports | No | SRE |
| postgres | Postgres 16 | Internal only | No (ledger of record) | SRE |
| Treasury Safe | Safe 2-of-3 on Ethereum | Public chain | Yes, ~$40M | Treasury Ops |
| kairos-treasury-ops (separate repo) | scripts, AWS KMS signer | Operator laptops + CI | Signs for hot wallets | Treasury Ops |

## 2. Where value sits

| Holder | Chain | Control | Typical balance |
|---|---|---|---|
| Treasury Safe `0x4b41…0001` | Ethereum | Safe 2-of-3, hardware signers | ~$40M |
| SettlementVault `0x4b41…0003` | Ethereum | owner = Treasury Safe; keeper = hot wallet | $1.5–3M float |
| Customer deposit addresses | Ethereum | CREATE2 forwarders that approve the vault; swept every 30 min | < $250k in aggregate |
| Ethereum hot wallet `0x4b41…0002` | Ethereum | AWS KMS key; also the vault keeper | outflows capped at **$50k/day** |
| Base receiving address `0x4b41…0004` | Base | AWS KMS key | $20–100k; moved to Ethereum when above $100k |
| Base payout wallet `0x4b41…0005` | Base | AWS KMS key; Across recipient | intraday up to ~$1M, near zero overnight |
| Solana payout wallet `KairosPayout1111…` | Solana | keypair loaded by payout-worker | topped up each morning; $150–400k |

Full addresses: `config/addresses.json`.

## 3. Flows

**F1 Customer deposit (Ethereum).** A merchant's customer sends USDC or USDT to a per-customer
deposit address. deposit-monitor reads each new block from `eth-node`, finds token transfers
to known deposit addresses and credits the customer in the ledger after 2 confirmations. The
keeper sweeps deposit addresses into SettlementVault every 30 minutes (`sweep`).

**F2 x402 API payment (Base).** A buyer calls a paid route on the gateway and receives `402`
with payment requirements (USDC on Base, `payTo` = Base receiving address). The buyer retries
with a signed `X-PAYMENT` header. The gateway's x402 middleware asks the hosted facilitator to
`/verify` the payment, runs the route (which proxies the seller's upstream API), and then asks
the facilitator to `/settle`. The facilitator submits the USDC transfer on Base. Seller revenue
is reconciled daily from gateway logs against receipts at the Base receiving address.

**F3 ETH conversion.** Some merchants settle in ETH. ETH sent to SettlementVault is converted
to USDC by the keeper (`convertEthToUsdc`) through the Uniswap V3 WETH/USDC 0.05% pool.
`amountOutMinimum` is derived from the Chainlink ETH/USD feed minus `slippageBps` (default
50 bps).

**F4 Rebalancing (Ethereum ⇄ Base).** ~$2M/day. Ethereum → Base: the keeper calls
`bridgeToBase(amount)`, which deposits USDC into the Across SpokePool (`depositV3`) with the
Base payout wallet as recipient. A relayer fills on Base, usually within 1–5 minutes, and is
repaid by Across after the UMA optimistic-oracle challenge period. Base → Ethereum: Treasury Ops
bridges excess Base balance back to the treasury from the Base wallets (treasury-ops tooling).

**F5 Merchant payouts.**
- Ethereum: from the hot wallet (≤ $50k/day); larger Ethereum payouts go out weekly from the
  Treasury Safe.
- Base: from the Base payout wallet (treasury-ops tooling).
- Solana: payout-worker reads approved batch files and sends USDC (SPL) transfers via Helius.

**F6 Treasury.** The keeper moves vault balance above $3M to the Treasury Safe
(`sendToTreasury`). The Safe tops up the hot wallet weekly.

## 4. Trust boundaries

| ID | Boundary | Notes |
|---|---|---|
| TB1 | Internet → gateway | Only public ingress. TLS on 443. Paid routes gated by x402. |
| TB2 | gateway → hosted x402 facilitator | Third party, unauthenticated HTTPS. Decides whether a payment is valid and submits settlement. |
| TB3 | SettlementVault → Across | Funds leave our control on `depositV3`; delivery depends on relayers and Across's settlement. |
| TB4 | SettlementVault → Uniswap V3 / Chainlink | On-chain dependencies for conversion and price bounds. |
| TB5 | payout-worker → Helius | Third-party RPC for reads and transaction submission. |
| TB6 | treasury-ops → AWS KMS | Signing for Ethereum hot wallet and Base wallets; key material stays in KMS. |
| TB7 | Treasury Safe signers → Safe{Wallet} | Proposals built in the hosted UI; signed on hardware devices. |
| TB8 | Build → npm registry | Service images install dependencies from the public npm registry at build time. |

Inside the app host, `deposit-monitor`, `eth-node` and `postgres` share the `internal` Docker
network (`internal: true`, no external routing). `gateway` is alone on `edge`. `payout-worker`
is alone on `egress`. See `infra/docker-compose.yml`.

## 5. Ownership

| Team | Owns | Lead |
|---|---|---|
| Payments Platform | gateway, deposit-monitor, payout-worker code; ledger schema | Head of Payments Platform |
| Treasury Ops | Treasury Safe operations, hot wallets, payout batch approval, rebalancing, reconciliation | Head of Treasury Ops |
| Smart Contracts | SettlementVault, deposit forwarders | Smart Contracts lead |
| SRE | app host, eth-node, postgres, KMS IAM, on-call | SRE lead |

Treasury Safe signers: CFO, CTO, Head of Treasury Ops.
