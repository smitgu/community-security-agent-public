# Architecture

## Voucher flow

1. Finance issues a voucher off-chain: `(merchant, amount, expiry)` signed by the issuer
   key (AWS KMS, secp256k1). Vouchers are capped at 50,000 USDC each.
2. The merchant downloads the signature from the portal and calls
   `VoucherRedeemer.redeem(amount, expiry, signature, proof)` from its payout address.
3. The contract checks the merchant allowlist (Merkle root), the expiry and the issuer
   signature, then transfers USDC.

The redeemer is funded with a float of up to 400,000 USDC, topped up each morning from
the treasury Safe. Daily redemption volume is about 1.2M USDC.

## Portal

- Express app behind the edge network, port 443 published (see `infra/docker-compose.yml`).
- Sign-in links in merchant emails carry `returnTo` so merchants land on the voucher
  they clicked.
- Sessions are signed cookies (`vm_session`).

## Reconciliation worker

- Runs nightly on the internal network. Reads the bank's statement API with a pinned
  CA bundle, reads redemptions from Postgres, and emails an HTML summary to finance.
- The email template ships with the worker (`templates/statement.html.j2`); nothing in
  it is user-supplied.

## Owners

- Portal and worker: platform team.
- Contracts: protocol team. Owner of `VoucherRedeemer` is the treasury Safe (2-of-3).
