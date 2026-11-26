// Ashgrove hosted facilitator: /verify and /settle (fictional sample).
//
// /verify checks the signed payment authorization and reserves its nonce.
// /settle submits the transfer on Base and waits for confirmations.
// A successful /verify does NOT guarantee a successful /settle: see SettleFailure.

import { loadSettlementConfig } from "./config.js";

const cfg = loadSettlementConfig(); // facilitator/config/settlement.yaml

export type SettleFailure =
  // the payer moved the funds between /verify and /settle
  | "insufficient_balance"
  // the authorization's validBefore passed while the transfer was queued
  | "authorization_expired"
  // the same authorization was settled through another facilitator first
  | "nonce_already_used"
  // the RPC pool could not submit or confirm within the settle deadline
  | "rpc_unavailable"
  // the transfer was mined but reverted (token paused, blocklisted payer)
  | "reverted";

export interface SettleResult {
  ok: boolean;
  txHash?: string;
  failure?: SettleFailure;
  // the merchant must not release goods until ok === true
  retryable: boolean;
}

export async function settle(paymentId: string): Promise<SettleResult> {
  const reservation = await reservations.get(paymentId); // created by /verify
  if (!reservation) return { ok: false, failure: "authorization_expired", retryable: false };

  if (Date.now() / 1000 > reservation.validBefore - cfg.settle.min_validity_margin_s) {
    return { ok: false, failure: "authorization_expired", retryable: false };
  }

  for (let attempt = 1; attempt <= cfg.settle.max_attempts; attempt++) {
    const sent = await rpcPool.submit(reservation.tx, { timeoutMs: cfg.rpc.submit_timeout_ms });
    if (sent.kind === "nonce_used") return { ok: false, failure: "nonce_already_used", retryable: false };
    if (sent.kind === "insufficient") return { ok: false, failure: "insufficient_balance", retryable: false };
    if (sent.kind === "ok") {
      const receipt = await rpcPool.waitFor(sent.hash, cfg.settle.confirmations, cfg.settle.deadline_s);
      if (receipt?.status === "success") return { ok: true, txHash: sent.hash, retryable: false };
      if (receipt?.status === "reverted") return { ok: false, failure: "reverted", retryable: false };
    }
    await sleep(cfg.settle.backoff_ms * attempt);
  }
  // deadline reached: the reservation stays valid until validBefore, so the merchant may retry
  return { ok: false, failure: "rpc_unavailable", retryable: true };
}

// The facilitator never pays out of its own funds: a failed settle moves nothing, and the
// merchant's exposure is the value of goods released before ok === true.
