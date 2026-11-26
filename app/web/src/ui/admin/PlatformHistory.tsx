import { useState } from 'react'
import { byText } from '../../decided'
import type { By } from '../../types'
import { Problem, Reading } from './common'
import { modelText, useAdmin, when } from './read'

type Entry = { at: string; subject: string; id: string; event: string; by: By; before?: any; after?: any; link?: { from: string; to: string };
  [k: string]: any }

const SUBJECTS: [string, string][] = [
  ['', 'everything'],
  ['relationship', 'relationships'],
  ['source', 'sources'],
  ['trusted verifier', 'trusted verifiers'],
  ['race', 'head-to-head runs'],
  ['report', 'shared reports'],
  ['document', 'standard documents'],
  ['fund', 'verification fund'],
]

const brief = (v: unknown) => {
  const s = typeof v === 'string' ? v : JSON.stringify(v)
  return s === undefined ? '—' : s.length > 80 ? `${s.slice(0, 80)}…` : s
}

/** What a change changed: each field whose value differs, before → after. */
function changes(before: any, after: any): string[] {
  if (!before || !after) return []
  const keys = [...new Set([...Object.keys(before), ...Object.keys(after)])].filter(
    (k) => !['links', 'approved_at'].includes(k) && JSON.stringify(before[k]) !== JSON.stringify(after[k]))
  return keys.map((k) => `${k}: ${brief(before[k])} → ${brief(after[k])}`)
}

/** One entry in words. The verification fund's: a review as the kind it counts as, its quarter, why and the obligation
 *  it names; a closing as the rule and how many contributions it paid (shares and amounts are on its own screen). */
function what(e: Entry): string {
  if (e.subject === 'race') return `${e.scenario ?? e.id} on ${modelText(e.model)}`
  if (e.subject === 'fund')
    return e.event === 'closed'
      ? `${e.rule} · ${e.contributions} contributions`
      : `${e.type} · ${e.quarter}${e.why ? `: ${e.why}` : ''}${e.basis ? ` · required by: ${e.basis}` : ''}`
  if (e.link) return `${e.link.from} → ${e.link.to}`
  const ch = changes(e.before, e.after)
  return ch.length ? ch.join('; ') : e.title ?? ''
}

/** The platform's history, newest first: each change of the registries (a relationship and each of its links, a source,
 *  a trusted verifier), each head-to-head run started, each shared report or standard document published, and each
 *  review of a contribution to the verification fund and closing of its quarters, with who made it. It is append-only on
 *  the server. */
export function PlatformHistory() {
  const [subject, setSubject] = useState('')
  const { data, error } = useAdmin<{ entries: Entry[] }>(`/admin/history?limit=300${subject ? `&subject=${encodeURIComponent(subject)}` : ''}`)
  return (
    <>
      <div className="admin-actions">
        <label className="row">
          <span className="muted">Show</span>
          <select aria-label="Which history" value={subject} onChange={(e) => setSubject(e.target.value)}>
            {SUBJECTS.map(([k, l]) => <option key={k} value={k}>{l}</option>)}
          </select>
        </label>
      </div>
      {error ? (
        <Problem text={`The history could not be read: ${error}`} />
      ) : !data ? (
        <Reading what="the history" />
      ) : !data.entries.length ? (
        <div className="muted admin-note">Nothing recorded yet.</div>
      ) : (
        <ol className="admin-history">
          {data.entries.map((e, i) => (
            <li key={`${e.at}-${i}`}>
              <span className="mono muted">{when(e.at)}</span>
              <span>
                <b>{e.subject} {e.id}</b> · {e.event} · {byText(e.by)}
                {what(e) && <div className="muted">{what(e)}</div>}
              </span>
            </li>
          ))}
        </ol>
      )}
    </>
  )
}
