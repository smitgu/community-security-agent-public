# Vendor review — Corvane bridge

Reviewer: third-party risk team. Date: 2026-08-20. Status: **open**.

## What Corvane told us (not verified by Pellridge)

- Lock-and-mint design: USDC is locked in the Ethereum bridge contract and minted on
  Corvane L2. Messages are attested by a guardian set of 5, threshold 3.
- "Per-route rate limits are in place." The parameters were not disclosed to us.
- Contracts are upgradeable behind a 3-of-5 admin multisig. Signers were not disclosed,
  and we were not told whether upgrades go through a timelock.
- The sales deck says an insurance fund "covers bridge losses up to 1% of TVL". We have
  not received the policy or its terms.
- Two audits (2025) were mentioned; reports were offered under NDA but have not arrived.

## Open items

1. Rate-limit parameters per route, and whether they are enforced on-chain.
2. Admin multisig signers, upgrade timelock, pause authority.
3. Guardian set: operators, key management, rotation.
4. Insurance policy document and claims process.
5. Audit reports and remediation status.

Until these are answered, the Corvane exposure is treated as unbounded by vendor
controls and limited only by our own caps (see treasury policy).
