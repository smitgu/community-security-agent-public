import { useState } from 'react'
import { api } from '../api'
import { loadCommunity, loadOrg, loadVerifier } from '../App'
import { useStore } from '../store'
import type { Finding } from '../types'
import { draftKey, useSavedDraft } from '../drafts'

type ResultDraft = {
  action: 'withdraw' | 'replace' | null; why: string; title: string; summary: string; scope: string;
  result: Finding['result']; evidence: string; methods: string; boundValue: string; boundMethod: string; boundInputs: string
}

/** A published result is history. Withdrawal or replacement changes what may answer the need, with a notice to
 *  organizations already told; the old result, its sources, and copies already received are kept. */
export function ResultChanges({ finding: f }: { finding: Finding }) {
  const vid = useStore((s) => s.verifierId)
  const oid = useStore((s) => s.orgId)
  const subject = useStore((s) => s.auth?.subject)
  const [draft, setDraft, discard] = useSavedDraft<ResultDraft>(draftKey(subject, oid, 'result-change', vid, f.id), {
    action: null, why: '', title: f.title, summary: f.summary, scope: f.scope ?? '', result: f.result,
    evidence: (f.evidence ?? []).join('\n'), methods: (f.methods ?? []).join('\n'),
    boundValue: f.bound?.value ?? '', boundMethod: f.bound?.method ?? '', boundInputs: f.bound?.inputs ?? '',
  })
  const { action, why, title, summary, scope, result, evidence, methods, boundValue, boundMethod, boundInputs } = draft
  const update = <K extends keyof ResultDraft,>(key: K, value: ResultDraft[K]) => setDraft({ ...draft, [key]: value })
  const [review, setReview] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const refresh = async () => { await loadCommunity(); await loadVerifier(); if (oid) await loadOrg(oid) }
  const run = async () => {
    setBusy(true); setError('')
    try {
      if (action === 'replace') {
        await api.post('/community/findings', { verifier_id: vid, need_id: f.request_id, supersedes: f.id,
          reason: why, title, summary, scope, result, evidence: evidence.split('\n').filter(Boolean),
          methods: methods.split('\n').filter(Boolean), tlp: f.tlp,
          bound: boundValue ? { value: boundValue, method: boundMethod, inputs: boundInputs } : undefined })
      } else await api.post(`/verifiers/${vid}/findings/${encodeURIComponent(f.id)}/withdraw`, { reason: why })
      discard(); setReview(false); await refresh()
    } catch (e: any) {
      setError(String(e.message ?? e))
      if (e.status === 409 || e.status === 404) await refresh().catch(() => {})
    } finally { setBusy(false) }
  }
  const retry = async () => {
    setBusy(true); setError('')
    try { await api.post(`/verifiers/${vid}/findings/${encodeURIComponent(f.id)}/withdrawal-notice`); await refresh() }
    catch (e: any) { setError(String(e.message ?? e)) } finally { setBusy(false) }
  }
  return <div className="result-changes" onClick={(e) => e.stopPropagation()}>
    {f.withdrawal ? <p className="muted">
      <b>{f.withdrawal.superseded_by ? 'Superseded' : 'Withdrawn'}</b> · {f.withdrawal.at.slice(0, 10)}.
      {' '}This result stays in history and no longer answers the need.
      {f.withdrawal.superseded_by && <> <button className="btn sm ghost" onClick={() => useStore.getState().set({
        selection: { kind: 'item', id: f.withdrawal!.superseded_by! } })}>Open replacement</button></>}
      {f.withdrawal_reason && <> Reason: {f.withdrawal_reason}</>}
    </p> : !action ? <div className="row">
      <button className="btn sm ghost" onClick={() => { update('action', 'withdraw'); setReview(false) }}>Withdraw result…</button>
      <button className="btn sm ghost" onClick={() => { update('action', 'replace'); setReview(false) }}>Replace result…</button>
    </div> : <form onSubmit={(e) => { e.preventDefault(); review ? run() : setReview(true) }}>
      <p>{action === 'replace' ? 'Publish a replacement and supersede this result together.' : 'Withdraw this result.'}
        {' '}The old result and copies already received stay. Any part answered only by this result reopens.
        Organizations already told receive a withdrawal notice.</p>
      {action === 'replace' && <>
        <label>Title<input aria-label="Replacement title" required disabled={review || busy} value={title} onChange={(e) => update('title', e.target.value)} /></label>
        <label>Result <select aria-label="Replacement result" disabled={review || busy} value={result} onChange={(e) => update('result', e.target.value as Finding['result'])}>
          <option value="no-issue-found">No issue found</option><option value="issue-found">Issue found</option><option value="partial">Partial</option>
        </select></label>
        <label>Summary<textarea aria-label="Replacement summary" required disabled={review || busy} value={summary} onChange={(e) => update('summary', e.target.value)} /></label>
        <label>Scope<textarea aria-label="Replacement scope" disabled={review || busy} value={scope} onChange={(e) => update('scope', e.target.value)} /></label>
        <label>Public evidence links, one per line<textarea aria-label="Replacement evidence" disabled={review || busy} value={evidence} onChange={(e) => update('evidence', e.target.value)} /></label>
        <details open={review || undefined}>
          <summary>Methods and bound</summary>
          <label>Methods, one per line<textarea aria-label="Replacement methods" disabled={review || busy} value={methods} onChange={(e) => update('methods', e.target.value)} /></label>
          <label>Bound value<input aria-label="Replacement bound" disabled={review || busy} value={boundValue} onChange={(e) => update('boundValue', e.target.value)} /></label>
          <label>Bound method<textarea aria-label="Replacement bound method" disabled={review || busy} value={boundMethod} onChange={(e) => update('boundMethod', e.target.value)} /></label>
          <label>Bound inputs<textarea aria-label="Replacement bound inputs" disabled={review || busy} value={boundInputs} onChange={(e) => update('boundInputs', e.target.value)} /></label>
        </details>
        <p className="muted">The replacement shares these sources as TLP:{f.tlp}. Earlier evidence and commitments stay with the original.</p>
      </>}
      <label>Reason <textarea aria-label="Reason for changing the result" required maxLength={2000} disabled={review || busy}
        value={why} onChange={(e) => update('why', e.target.value)} /></label>
      <p className="muted">The reason stays in your organization's history. The notice says that the result was withdrawn or replaced.</p>
      {review && <p><b>Ready to {action === 'replace' ? 'publish the replacement' : 'withdraw'}.</b> The original will no longer count as an answer.</p>}
      <div className="row">
        <button className="btn sm" disabled={busy || !why.trim() || (action === 'replace' && (!summary.trim() || !title.trim()))}>
          {busy ? 'Saving…' : review ? action === 'replace' ? 'Publish replacement' : 'Confirm withdrawal' : 'Review change'}
        </button>
        {review && <button type="button" className="btn sm ghost" disabled={busy} onClick={() => setReview(false)}>Edit</button>}
        <button type="button" className="btn sm ghost" disabled={busy} onClick={() => { discard(); setReview(false) }}>Cancel</button>
      </div>
    </form>}
    {f.changes && (f.changes.error || f.changes.pending > 0) && <div role="status" className="mp-err">
      {f.changes.error ?? 'Withdrawal recorded; some recipients have not been told yet.'}
      {' '}It is retried automatically. <button className="btn sm" disabled={busy} onClick={retry}>Tell recipients now</button>
    </div>}
    {error && <div role="alert" className="mp-err">{error}</div>}
  </div>
}
