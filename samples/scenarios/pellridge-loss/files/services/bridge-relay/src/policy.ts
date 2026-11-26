// Thin client for the internal policy engine (approvals, caps, MPC co-signing).
const BASE = process.env.POLICY_ENGINE_URL!

export interface Transfer {
  id: string
  amountUsd: number
  recipient: string // bytes32 Corvane account
}

export async function nextApprovedTransfer(): Promise<Transfer | null> {
  const r = await fetch(`${BASE}/v1/transfers/next?route=corvane`)
  return r.status === 204 ? null : ((await r.json()) as Transfer)
}

export async function inTransitToday(): Promise<number> {
  const r = await fetch(`${BASE}/v1/routes/corvane/in-transit?window=utc-day`)
  return ((await r.json()) as { usd: number }).usd
}

export async function markInTransit(id: string, hash: string, usd: number): Promise<void> {
  await fetch(`${BASE}/v1/transfers/${id}/in-transit`, {
    method: 'POST',
    headers: { 'content-type': 'application/json' },
    body: JSON.stringify({ hash, usd }),
  })
}

export async function coSign(tx: unknown): Promise<string> {
  const r = await fetch(`${BASE}/v1/sign`, {
    method: 'POST',
    headers: { 'content-type': 'application/json' },
    body: JSON.stringify({ tier: 'hot', tx }),
  })
  return ((await r.json()) as { signed: string }).signed
}
