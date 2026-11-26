import { useEffect, useState } from 'react'
import { api } from '../api'
import { stateMeta, useStore } from '../store'
import { byText, utc } from '../decided'
import type { By } from '../types'

export type HistoryEntry = {
  at: string
  subject: string
  id: string
  event: string
  by: By
  [k: string]: any
}

const state = (s?: string) => stateMeta[s ?? '']?.label ?? s ?? '—'

/** What one entry says happened. */
function what(e: HistoryEntry, platformName?: string): string {
  switch (`${e.subject}:${e.event}`) {
    case 'finding:assessed':
      return `${state(e.state)} · ${e.priority}${e.run === 'targeted' ? ' (triage of new records)' : ''}`
    case 'finding:gone':
      return 'no longer in the analysis'
    case 'finding:review': {
      const r = e.review ?? {}
      if (r.status === 'clear') return 'review cleared: the agent’s state applies again'
      return `reviewed: ${state(r.status)}${r.reason_code ? ` (${r.reason_code})` : ''}${r.note ? ` — ${r.note}` : ''}`
    }
    case 'finding:act-by':
      // a label that says it ("Act by ...") is not said twice
      return `${/^act by/i.test(e.label ?? '') ? e.label : `act-by: ${e.label || 'no deadline signal'}`}${
        e.signal ? ` (from ${e.signal})` : ''}`
    case 'incident:reported':
      return `reported: ${e.title ?? ''}`
    case 'incident:executed': {
      const s = e.signoff ?? {}
      const many = s.alone === false ? Math.max(s.people ?? 1, s.runs_as?.people ?? 1) : 0
      return `approved “${e.name ?? e.control}”${e.drill ? ' (drill)' : ''} · prepared what would run, not executed (Orrery is not connected) · sign-off confirmed: ${s.approval ?? 'none stated'}${
        many ? ` (needs ${many} people: confirmed by one)` : ''}`
    }
    case 'incident:resolved':
      return 'resolved'
    case 'incident:reopened':
      return 'reopened'
    case 'incident:decide again':
      return 'asked to decide its plan again'
    case 'share:drafted':
      return `drafted (${e.status === 'nothing' ? 'nothing worth sharing' : `TLP:${e.tlp}`})${e.unfound ? ` · ${e.unfound} source(s) not found` : ''}`
    case 'share:tlp':
      return `TLP set to ${e.tlp}`
    case 'share:kept as written':
      return `${e.values} value(s) kept as written`
    case 'share:published':
      // settled after a restart (no TLP on record then), and what followed its publication when it failed
      return `published${e.tlp ? ` as TLP:${e.tlp}` : ''}${e.record ? ` (${e.record})` : ''}${
        e.tlp ? ` · ${e.replaced ?? 0} value(s) replaced` : ''}${e.settled ? ` · ${e.settled}` : ''}${
        e.undelivered ? ` · ${e.undelivered}` : ''}${e.failed ? ` · then failed: ${e.failed}` : ''}`
    case 'share:recipients told':
    case 'need:recipients told':
      return `its recipients were told after an attempt had failed${e.reached != null ? ` · reached ${e.reached} organization(s)` : ''}`
    case 'share:set aside':
      return 'set aside'
    case 'share:brought back':
      return `brought back (${e.status === 'nothing' ? 'nothing to share' : e.status})`
    case 'need:disclosed':
      return `disclosed as TLP:${e.tlp}${e.anonymous ? ', anonymously' : ', signed'}`
    case 'need:claimed':
      return 'claimed: others see you work on it'
    case 'need:unclaimed':
      return 'unclaimed: others see you no longer work on it'
    case 'file:removed':
      return `removed${e.record === 'not found' ? ` (its record was no longer in ${platformName ?? 'storage'})` : ''}`
    case 'need:result published':
      return `result published (${e.result}, TLP:${e.tlp})${
        e.verification === 'unverified' ? ` · not on the list: ${e.why ?? 'not on the trusted verifier list'}` : e.verification === 'verified' ? ' · counted' : ''}`
    case 'approval:prepared':
      return `prepared: ${e.summary}`
    case 'rule:switched on':
      return 'GREEN items are published without approval'
    case 'rule:switched off':
      return 'every share waits for approval'
    case 'profile:saved':
      return `profile saved (${e.source})`
    default:
      return `${e.event}${e.summary ? `: ${e.summary}` : ''}${e.error ? ` — ${e.error}` : ''}`
  }
}

/** The history of one finding, incident, share draft, need or file: who decided what, and when, newest first. It is kept
 *  append-only by the server; what the screen shows now is derived from it. */
export function History({ oid, subject, id, version, title = 'History' }: {
  oid: string
  subject: string
  id: string
  version?: string
  title?: string
}) {
  const platformName = useStore((s) => s.installation?.platform?.name)
  const [entries, setEntries] = useState<HistoryEntry[] | null>(null)
  const [error, setError] = useState<string | null>(null)
  useEffect(() => {
    let live = true
    api
      .get<{ entries: HistoryEntry[] }>(`/orgs/${oid}/history?subject=${encodeURIComponent(subject)}&id=${encodeURIComponent(id)}`)
      .then((d) => live && (setEntries(d.entries), setError(null)))
      .catch((e) => live && setError(String(e.message ?? e)))
    return () => {
      live = false
    }
  }, [oid, subject, id, version])
  return (
    <div className="section">
      <div className="h">{title}</div>
      {error ? (
        <div className="mp-err">History · {error}</div>
      ) : !entries ? (
        <div className="muted" style={{ fontSize: 11.5 }}>Reading the history…</div>
      ) : !entries.length ? (
        <div className="muted" style={{ fontSize: 11.5 }}>Nothing recorded yet.</div>
      ) : (
        <ol className="history">
          {entries.map((e, i) => (
            <li key={`${e.at}-${i}`}>
              <span className="hi-at mono">{utc(e.at)}</span>
              <span className="hi-what">{what(e, platformName)}</span>
              <span className="hi-by muted"> · {byText(e.by)}</span>
            </li>
          ))}
        </ol>
      )}
    </div>
  )
}
