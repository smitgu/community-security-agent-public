# Address book and inventory

Owner: Treasury. Balances are approximate, taken at Friday close (2026-10-02 21:00 UTC).
All Marlow addresses are on Ethereum mainnet. Keys are never stored here.

## Marlow addresses

| Name | Address | Type | Control | Balance |
|---|---|---|---|---|
| Payout hot wallet | `0x4d61726c6f486f74000000000000000000000001` | EOA | key in AWS KMS `alias/mr-payout-hot-signer`, used only by payout-svc | 1,412,000 USDC (target 1,500,000) |
| Settlement vault | `0x4d61726c6f5661756c7400000000000000000002` | contract `MarlowSettlementVault` | owner: Treasury multisig; operator: rebalancer key; guardian: security on-call | 8,400,000 USDC |
| Treasury multisig | `0x4d61726c6f536166650000000000000000000003` | multisig, 2 of 3 | CFO, Head of Treasury, Treasury Operations Lead | — |
| Rebalancer operator | `0x4d61726c6f4f7073000000000000000000000004` | EOA | key in AWS KMS `alias/mr-rebalancer-operator`, used only by treasury-rebalancer | gas only |
| Vault guardian | `0x4d61726c6f477561726400000000000000000005` | EOA on a hardware signing device | held by the security on-call; handed over at rota change (Mondays 09:00 UK) | gas only |
| Cold vault | `0x4d61726c6f436f6c640000000000000000000006` | multisig, 3 of 5, with a 48 hour delay on every outgoing transfer | Treasury + two board members | 22,000,000 USDC |

## Counterparties

| Name | Address / account | Use |
|---|---|---|
| USDC token contract | `0x55534443546f6b656e000000000000000000000c` | the USDC token Marlow holds and pays out |
| Harrowgate OTC (fictional) settlement | `0x486172726f77676174650000000000000000000a` | OTC hedges settle here (USDC leg) |
| Pradera Pagos (fictional), MX payout partner | `0x507261646572610000000000000000000000000b` | weekly corridor settlement in USDC |
| Kessling Bank AG (fictional) | EUR safeguarding account; SEPA Instant 24/7 | EUR deposits and payouts |
| Northfold Bank (fictional) | GBP safeguarding account; Faster Payments | GBP deposits and payouts |

Bank account numbers are held in the treasury management system, not here.

## Scheduled outflows

| When | What | From | Amount |
|---|---|---|---|
| Monday 2026-10-05 08:00 UTC | Pradera Pagos weekly settlement | hot wallet | about 2,100,000 USDC (the rebalancer tops the hot wallet up from the vault on Sunday night) |
| Daily | customer on-chain withdrawals | hot wallet | weekend average 380,000 USDC/day |
