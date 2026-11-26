# Thornbury Trust Bank — digital asset treasury (sample)

> Fictional sample. Thornbury Trust Bank, its clients, balances, limits, procedures and
> people are invented for the Orrery demo. Public names (USDC, Base, Safe, Chainlink,
> Circle CCTP, Infura, Alchemy) refer to public software and services; nothing here is a
> statement about those projects or their operators.

Thornbury is a bank that holds USDC for its corporate clients and settles their transfers on
Ethereum and Base. This repository holds the treasury team's design, limits and controls.

## What we protect

- Client USDC reserves held in segregated MPC custody wallets (`docs/treasury-design.md`).
- The bank's own treasury Safe on Ethereum, a 3-of-5 multisig (`controls/signing-policy.md`).
- Settlement of client transfers between Ethereum and Base through Circle CCTP
  (`docs/treasury-design.md`, `config/limits.yaml`).
- The collateral valuation that sets client credit lines, read from Chainlink feeds
  (`docs/vendors.md`).

## What we depend on

- An MPC custody provider for client wallets and its signing API (`docs/vendors.md`).
- Signer keys for the treasury Safe kept in a cloud HSM (`controls/signing-policy.md`).
- Two RPC providers for Ethereum and Base (`config/limits.yaml`).

## Who does what

- Treasury operations approve and release transfers within `config/limits.yaml`.
- The security office owns the signing policy and runs key ceremonies.
- The bank's supervisor receives incident reports within 24 hours of detection
  (`controls/signing-policy.md`).
