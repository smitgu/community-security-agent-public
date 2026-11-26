# Treasury design (fictional sample)

## Client reserves

1. Each corporate client has a segregated deposit wallet at our MPC custody provider.
2. Client deposits arrive as USDC on Ethereum or Base; the custody provider reports them
   to our ledger through its webhook, which we confirm against our own RPC reads.
3. Every evening at 18:00 UTC a sweep moves balances above each client's float to the
   client's reserve wallet, also at the custody provider.
4. Withdrawals leave only from reserve wallets, after a maker-checker approval in our
   treasury console and the custody provider's policy check.

## Settlement between Ethereum and Base

5. When a client settles on the other chain, we burn USDC on the source chain and mint on
   the destination through Circle CCTP; no third-party bridge holds client funds.
6. A transfer waits for the CCTP attestation; if none arrives within 30 minutes the
   transfer is held and treasury operations are paged.
7. Per-transfer and daily limits are in `config/limits.yaml`.

## Treasury Safe

8. The bank's own liquidity sits in a 3-of-5 Safe on Ethereum. It funds client reserve
   wallets when they run short and receives the evening surplus.
9. Signers and their keys are described in `controls/signing-policy.md`.

## Valuation

10. Client credit lines are set from the USDC/USD and ETH/USD Chainlink feeds; a feed older
    than its heartbeat freezes new credit until treasury operations confirm the value.
