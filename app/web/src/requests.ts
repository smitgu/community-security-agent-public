import { api } from './api'
import { type PendingApproval, type ShareTarget, useStore } from './store'
import type { Approval } from './ui/ChatDock'

/** The requests a conversation prepares that reach others: each is reviewed in Share, on the exact thing it is about
 *  (the draft, the chokepoint's need, the need it contributes to), and approved there. */
export const REVIEWED_IN_SHARE: Record<string, (args: Record<string, any>) => ShareTarget> = {
  publish_share: (a) => ({ kind: 'draft', id: String(a.share ?? '') }),
  disclose_need: (a) => ({ kind: 'need', chokepoint: String(a.chokepoint ?? '') }),
  claim_need: (a) => ({ kind: 'task', need: String(a.need ?? '') }),
  publish_result: (a) => ({ kind: 'task', need: String(a.need ?? '') }),
}

/** What the Share review sends back with an approval: the target it showed (the server checks it is the request's
 *  own) and what the approver saw or chose there. */
export type Confirm = { target: string; [k: string]: unknown }

/** Decide a request from a conversation in its Share review: approve with what the review shows, or decline. Once
 *  decided (or found decided elsewhere), the review stays open on its target without the request. */
export async function decideRequest(p: PendingApproval, decision: 'approve' | 'decline', confirm?: Confirm): Promise<Approval | null> {
  const st = useStore.getState()
  const drop = () => {
    const cur = useStore.getState().shareReview
    if (cur?.approval?.approval.id === p.approval.id) st.set({ shareReview: { ...cur, approval: undefined } })
  }
  try {
    const r = await api.post<Approval>('/chat/approve', {
      key: p.key,
      conversation: p.conversation,
      turn: p.turn,
      approval: p.approval.id,
      decision,
      ...(confirm ? { confirm } : {}),
    })
    drop()
    if (r.status === 'error') st.pushToast(`Not done: ${r.result?.error ?? 'error'}`, 'bad')
    else if (decision === 'approve') st.pushToast('Approved: done as you reviewed it', 'good')
    else st.pushToast('Declined: nothing was published', 'info')
    return r
  } catch (e: any) {
    const msg = String(e.message ?? e)
    st.pushToast(msg, 'bad')
    if (/^already /.test(msg) || /no such prepared action/.test(msg)) drop() // decided elsewhere meanwhile
    return null
  }
}

/** The request as the conversation holds it now: none once it was decided (here, in the conversation, or by another
 *  member), so a review never offers to approve what is no longer waiting. */
export function usePending(p?: PendingApproval | null): PendingApproval | null {
  const status = useStore((s) =>
    p ? s.chats[p.key]?.find((t) => t.id === p.turn)?.approvals?.find((a) => a.id === p.approval.id)?.status : undefined)
  if (!p) return null
  return status && status !== 'pending' ? null : p
}
