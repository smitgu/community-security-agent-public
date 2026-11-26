# Ashgrove hosted facilitator — service levels and measured settlement outcomes

Fictional sample. Measured on our own deployment, 2026-07-01 to 2026-09-30, from the
facilitator's settlement log (one row per /settle call).

| Outcome after a successful /verify | Count | Share |
|---|---:|---:|
| settled (ok) | 1,284,310 | 99.931% |
| authorization_expired | 402 | 0.031% |
| insufficient_balance | 287 | 0.022% |
| rpc_unavailable (retryable) | 196 | 0.015% |
| nonce_already_used | 31 | 0.002% |
| reverted | 9 | 0.001% |

- Largest single payment that failed to settle after /verify: 24,800 USDC
  (`insufficient_balance`, 2026-08-03). The per-payment cap is 25,000 USDC
  (`config/settlement.yaml`), so no single failed settlement can exceed it.
- 95th percentile time from /verify to settled: 11.4 s; 99.9th: 74 s.
- Service objective: 99.9% of verified payments settle within 90 s, monthly.

What this means for a merchant: a successful /verify is a reservation, not a payment.
Goods released on /verify alone are at risk up to the merchant's own release policy;
on our facilitator, one payment's risk is at most 25,000 USDC.
