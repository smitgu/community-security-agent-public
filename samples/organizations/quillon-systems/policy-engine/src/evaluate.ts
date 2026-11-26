// Quillon policy engine: the decision on one withdrawal request (fictional sample).
import { getAddress } from 'viem'
import type { Policy, Request, Decision } from './types'

export function evaluate(policy: Policy, req: Request, now: Date): Decision {
  const to = getAddress(req.to)
  if (!policy.allowList.map(getAddress).includes(to)) return deny('destination not on the allow list')
  if (req.amount > policy.perTransferMax) return deny('above the per-transfer limit')
  const today = policy.spentToday(req.wallet) + req.amount
  if (today > policy.dailyMax) return deny('above the daily limit')
  if (req.amount >= policy.approvalAbove && req.approvals.length < policy.approvers) return hold('needs approvals')
  if (policy.timeLockMinutes && minutesSince(req.created, now) < policy.timeLockMinutes) return hold('time lock running')
  return { allow: true, reason: 'within policy' }
}

const deny = (reason: string): Decision => ({ allow: false, reason })
const hold = (reason: string): Decision => ({ allow: false, hold: true, reason })
const minutesSince = (t: Date, now: Date) => (now.getTime() - t.getTime()) / 60000
