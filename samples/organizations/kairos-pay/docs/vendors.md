# Third-party dependencies

What we rely on outside our own code, and what we have not verified. Owners update their rows
when something changes. Last review: 2026-07-30.

## x402 facilitator (hosted)

- **Provider:** hosted facilitator operated by Coinbase (CDP). Endpoint set by `FACILITATOR_URL`;
  production value is `https://x402.org/facilitator`.
- **Used by:** gateway (`x402-express` middleware).
- **We rely on it for:** verifying `X-PAYMENT` payloads (`/verify`) and submitting the USDC
  transfer on Base (`/settle`). Our gateway does not hold a Base key and does not submit
  settlement itself.
- **Integration:** unauthenticated HTTPS; no API key, no contract with us.
- **We do not know:**
  - how the facilitator handles a settlement failure after `/verify` has succeeded, and whether
    the request has already been served by then;
  - whether this endpoint is intended for production traffic on Base mainnet, and what its
    rate limits or SLA are;
  - what it logs about payers and our `payTo` address, and for how long.
- **Owner:** Payments Platform.

## Across Protocol

- **Used by:** SettlementVault `bridgeToBase` (Ethereum SpokePool `depositV3`); Treasury Ops for
  Base → Ethereum via the Across app.
- **We rely on it for:** moving ~$2M/day of USDC between Ethereum and Base, normally filled in
  1–5 minutes.
- **We do not know:**
  - We have not reviewed Across relayer / UMA optimistic oracle dispute assumptions (who can
    dispute a bad root bundle, how long the window is, what happens to in-flight deposits).
  - Who can upgrade the SpokePool contracts, and with what delay.
  - How refunds behave in practice when a deposit is not filled before `fillDeadline`; we have
    never had one.
  - Whether our fixed `bridgeFeeBps` (10 bps) is enough in volatile periods, or whether
    deposits would simply sit unfilled.
- **Owner:** Treasury Ops (operations), Smart Contracts (vault integration).

## Uniswap V3

- **Used by:** SettlementVault `convertEthToUsdc` via SwapRouter, WETH/USDC 0.05% pool.
- **We rely on it for:** converting ETH settlements to USDC, typically $50–200k/week.
- **We do not know:** our MEV/sandwich exposure at the current `slippageBps` (50). Keeper
  transactions go through the public mempool.
- **Owner:** Smart Contracts.

## Chainlink ETH/USD (Ethereum)

- **Used by:** SettlementVault, to compute `amountOutMinimum` for ETH → USDC swaps.
- **We rely on it for:** a fair ETH/USD reference price. Published parameters: 0.5% deviation
  threshold, 1-hour heartbeat, 8 decimals.
- **We do not know:** what we would want the vault to do if the feed stops updating or the
  aggregator behind the proxy is changed; this has not been discussed.
- **Owner:** Smart Contracts.

## Helius (Solana RPC)

- **Used by:** payout-worker (`SOLANA_RPC_URL`).
- **We rely on it for:** reading account state and submitting/confirming payout transactions.
- **We do not know:** how long Helius retains request logs that include our API key (it is in
  the URL query string); whether their transaction forwarding changes landing guarantees under
  congestion.
- **Owner:** Payments Platform.

## AWS KMS

- **Used by:** kairos-treasury-ops for the Ethereum hot wallet / vault keeper and both Base
  wallets.
- **We rely on it for:** keeping secp256k1 key material non-exportable; IAM controls on
  `kms:Sign`.
- **We do not know:** whether the IAM policy has drifted since the last review (2025-11); CloudTrail
  alerts on `kms:Sign` volume are not configured.
- **Owner:** SRE (IAM), Treasury Ops (usage).

## Safe{Wallet}

- **Used by:** Treasury Ops and the three Treasury Safe signers.
- **We rely on it for:** building and collecting signatures for Treasury Safe transactions
  (hosted UI and transaction service); on-chain Safe contracts for the 2-of-3 threshold.
- **We do not know:** how we would sign if the hosted UI or transaction service were
  unavailable; we have not rehearsed signing through an alternative interface.
- **Owner:** Treasury Ops.
