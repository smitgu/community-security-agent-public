import { useState, type ReactNode } from 'react'
import type { PendingApproval } from '../store'
import { decideRequest } from '../requests'

/** The request a conversation prepared for what this review shows: what it asked for, how to approve it here, and
 *  Decline. ``problem``: why it cannot be approved here as it is (said, never hidden). */
export function RequestBanner({ p, approveWith, problem }: { p: PendingApproval; approveWith: string; problem?: ReactNode }) {
  const [busy, setBusy] = useState(false)
  return (
    <div className="request" role="note" aria-label="Request from the conversation">
      <div className="rq-h">Requested in the conversation · waiting for your approval</div>
      <div className="rq-s">{p.approval.summary}</div>
      {problem ? <div className="mp-err">{problem}</div> : <div className="muted rq-how">Review it here; <b>{approveWith}</b> approves it as you see it.</div>}
      <div className="rq-act">
        <button
          className="btn sm ghost"
          disabled={busy}
          onClick={async () => {
            setBusy(true)
            await decideRequest(p, 'decline')
            setBusy(false)
          }}
        >
          {busy ? <span className="spin" /> : null} Decline the request
        </button>
      </div>
    </div>
  )
}
