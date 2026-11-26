# Vantmoor Clearing (fictional)

Vantmoor Clearing settles merchant vouchers in USDC on Ethereum.

- `portal/`: merchant portal (Node.js, Express), published on 443. Merchants sign in,
  see their vouchers and download redemption signatures.
- `contracts/`: `VoucherRedeemer`, which pays USDC to allowlisted merchants against
  vouchers signed by Vantmoor's issuer key.
- `recon-worker/`: nightly reconciliation of the bank statement against on-chain
  redemptions (Python). Internal network only.
- `infra/docker-compose.yml`: how the services are deployed.
- `security/scan-2026-09-30.json`: last dependency scan (direct dependencies, OSV database).

See `docs/architecture.md` for flows and limits.
