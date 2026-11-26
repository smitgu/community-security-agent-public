# Asset inventory (extract)

Security and Treasury. Updated 2026-09-28. Addresses and bank identifiers are synthetic.

## Wallets

| Name | Chain | Address | Control | Typical balance |
|---|---|---|---|---|
| ETH hot wallet | Ethereum | `0x54657373616c7948000000000000000000000001` | signer hsm-eth-1, withdrawals-processor | 1,500–3,000 ETH |
| Lyrae hot wallet | Lyrae | `0x54657373616c7948000000000000000000000002` | signer hsm-lyr-1, withdrawals-processor | 600–1,200 ETH |
| Cold vault | Ethereum | `0x54657373616c7943000000000000000000000001` | MPC 3 of 5 (Treasury, Security) | rest of customer ETH |
| Cold vault | Lyrae | `0x54657373616c7943000000000000000000000002` | MPC 3 of 5 (Treasury, Security) | rest of customer ETH on Lyrae |
| Deposit address factory | Ethereum | `0x54657373616c7946000000000000000000000001` | Payments Engineering | none |
| Deposit address factory | Lyrae | `0x54657373616c7946000000000000000000000002` | Payments Engineering | none |
| Sweeper | Ethereum, Lyrae | `0x54657373616c7953000000000000000000000001` | sweeps deposit addresses to the hot wallets every 30 min | gas only |

Hot wallets are refilled from the cold vaults by Treasury (MPC approval, business hours or
treasury on-call).

## Customer deposit addresses

One per account per chain, created by the factory. Format: Ethereum `0x54657373616c7944`
followed by the account number zero-padded to 24 digits; Lyrae `0x54657373616c794c` followed by
the same. Example: account TX-100001 has `0x54657373616c7944000000000000000000100001` on
Ethereum and `0x54657373616c794c000000000000000000100001` on Lyrae. The console shows them
under Accounts → account → Addresses.

## Bank

| Bank | Account | Identifier | Use |
|---|---|---|---|
| Calderbank Trust (fictional) | Client money account, USD | XX00 CALD 0000 0000 0000 0001 (sample) | source of fiat payouts, Calderbank Instant rail |
| Calderbank Trust (fictional) | Operating account, USD | XX00 CALD 0000 0000 0000 0002 (sample) | fees, vendor payments |

## Systems

| System | Where | Notes |
|---|---|---|
| Ledger console | https://ledger-console.tessaly.internal | SSO; roles from SSO groups |
| Ops bastion | ops-bastion.tessaly.internal | SSO and hardware key; `ledgerctl`, `depositctl`, `screenctl`, `payoutctl` |
| Crediting | crediting-eth, crediting-lyrae (cluster namespace `payments`) | |
| Withdrawal processor | withdrawals-processor (namespace `treasury`) | |
| Payouts | payouts on VM pay-legacy-01 | legacy |
| Screening sync | screening-sync (namespace `payments`) | |
| Incident tooling | `/incident` command in chat; tickets in the INC project | |
| Evidence store | evidence.tessaly.internal/incidents/<INC>/ | write-once, legal hold |
| Pager | Beacon | rotations in `docs/oncall-and-approvals.md` |

## Where credentials are kept (no values here)

- Lanthorn API key: `vault://payments/lanthorn/api-key`
- Calderbank SFTP key: `vault://treasury/calderbank/sftp-key`
- Calderbank operations desk contacts and recall form: `vault://treasury/contacts` (treasury_ops only)
- Signer credentials: HSM partitions, held by Security
