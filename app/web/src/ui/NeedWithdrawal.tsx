import { useState } from 'react'
import { api } from '../api'
import { loadCommunity, loadVerifier } from '../App'
import { useStore } from '../store'
import { draftKey, useSavedDraft } from '../drafts'

export function NeedWithdrawal({ id }: { id: string }) {
  const oid = useStore((s) => s.orgId)
  const subject = useStore((s) => s.auth?.subject)
  const push = useStore((s) => s.pushToast)
  const [draft, setDraft, discard] = useSavedDraft(draftKey(subject, oid, 'need-withdrawal', id), { open: false, why: '' })
  const { open, why } = draft
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  return open ? <form onSubmit={async (e) => {
    e.preventDefault(); setBusy(true); setError('')
    try {
      await api.post(`/orgs/${oid}/needs/${encodeURIComponent(id)}/withdraw`, { reason: why })
      discard()
      push('Your disclosure was withdrawn. Other requesters and received copies stay; the history keeps your reason.', 'good')
      await loadCommunity(); await loadVerifier()
    } catch (e: any) { setError(String(e.message ?? e)) } finally { setBusy(false) }
  }}>
    <p>Withdraw your organization's disclosure. Other organizations' requests, published results and received copies stay.
      If no requester remains, this need closes as withdrawn. Your original disclosure stays in history.</p>
    <label>Reason <textarea aria-label="Reason for withdrawing the need" required maxLength={2000} value={why}
      disabled={busy} onChange={(e) => setDraft({ ...draft, why: e.target.value })} /></label>
    <p className="muted">The reason stays in your organization's history.</p>
    <button className="btn sm" disabled={busy || !why.trim()}>{busy ? 'Withdrawing…' : 'Confirm withdrawal of our disclosure'}</button>
    <button type="button" className="btn sm ghost" disabled={busy} onClick={discard}>Cancel</button>
    {error && <div role="alert" className="mp-err">{error}</div>}
  </form> : <button className="btn sm ghost" onClick={() => setDraft({ ...draft, open: true })}>Withdraw our disclosure…</button>
}
