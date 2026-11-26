# Incident 2026-08-14: settlement backlog (fictional sample)

- **Duration:** 42 minutes (09:12–09:54 UTC).
- **Cause:** both RPC providers rate-limited our submit calls during a Base congestion
  spike; `/settle` returned `rpc_unavailable` (retryable) for 1,930 payments.
- **Impact:** no funds lost. 1,911 payments settled on retry within the authorizations'
  validity; 19 expired (`authorization_expired`) and had to be re-requested from payers.
  Two merchants had released goods on `/verify` alone, for 3,140 USDC in total; they
  recovered 2,890 USDC from payers afterwards.
- **Follow-up:** a third provider was added to the pool; merchants were reminded that
  `/verify` is not a payment.
