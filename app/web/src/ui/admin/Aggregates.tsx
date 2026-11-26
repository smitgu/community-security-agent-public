import { useState } from 'react'
import { useStore } from '../../store'
import type { Figures } from '../../roles'
import { FiguresView } from '../roles/Supervision'
import { RoleStep } from '../roles/RolePanel'
import { Problem, Reading } from './common'
import { useAdmin } from './read'

type Entry = {
  id: string
  standard: string
  candidate: boolean
  fit: string
  says: string
  cannot: string
  months: Record<string, number>
  undated?: number
  left_out: number
}
const KIND_LABELS = {
  'unmapped-fact': 'facts no field of the format carries',
  'untyped-indicator': 'indicators of no standard type',
  'question-bound-fact': 'facts disclosed with the part of the question each answers',
}
type Report = {
  format: 'standards-input-report'
  version: '0.1'
  generator?: { name: string; version?: string }
  generated: string
  tlp: 'GREEN'
  threshold: number
  about: string
  entries: Entry[]
  examples: { kind: keyof typeof KIND_LABELS; entry: string | null; format?: string; facts: Record<string, string>[] }[]
  notes: { entry: string; text: string; month: string }[]
}

/** The deployment's operator's figures and the standards input report: de-identified counts across the community (none
 *  below the threshold), and what operation says for the next standards (use of each row of the standards map over
 *  time, examples of what no standard could carry, members' notes on the candidates), for a standards assessment. No member is
 *  named in either. */
export function Aggregates() {
  const fig = useAdmin<Figures>('/admin/aggregates')
  const rep = useAdmin<Report>('/admin/standards-input')
  const push = useStore((s) => s.pushToast)
  const [busy, setBusy] = useState<string | null>(null)
  const download = async (format: 'json' | 'md') => {
    setBusy(format)
    try {
      const r = await fetch(`/api/admin/standards-input?format=${format}&download=1`)
      if (!r.ok) throw new Error(((await r.json().catch(() => null)) as any)?.detail ?? `${r.status} ${r.statusText}`)
      const a = document.createElement('a')
      a.href = URL.createObjectURL(await r.blob())
      a.download = `orrery-standards-input.${format}`
      a.click()
      push('Exported. See Administration → History for the record under your name.', 'good')
    } catch (e: any) {
      push(`The report could not be exported: ${e.message}`, 'bad')
    } finally {
      setBusy(null)
    }
  }
  return (
    <>
      <RoleStep screen="admin" section="aggregates">
        <button className="btn sm primary" disabled={!!busy || !rep.data} onClick={() => download('json')}>
          {busy === 'json' ? <span className="spin" /> : null} Export standards input (JSON)
        </button>
        <button className="btn sm" disabled={!!busy || !rep.data} onClick={() => download('md')}>
          {busy === 'md' ? <span className="spin" /> : null} Markdown
        </button>
      </RoleStep>
      <p className="admin-note">
        What the community's operation says, with no member named: counts of organizations, each with at least the threshold counted and at least the
        threshold not, and the standards input report, which provides evidence for the next assessment. Orrery records each export
        under your name in Administration → History.
      </p>
      {fig.error && <Problem text={`The figures could not be read: ${fig.error}`} />}
      {!fig.data && !fig.error && <Reading what="the figures" />}
      {fig.data && <FiguresView f={fig.data} across="the community" />}
      {rep.error && <Problem text={`The standards input report could not be read: ${rep.error}`} />}
      {!rep.data && !rep.error && <Reading what="the standards input report" />}
      {rep.data && <StandardsInput r={rep.data} />}
    </>
  )
}

// where the report counts a record with no month of its own (an uploaded report dated "2024" or "unknown")
const DATE_UNKNOWN = 'date unknown'

function StandardsInput({ r }: { r: Report }) {
  const all = [...new Set(r.entries.flatMap((x) => Object.keys(x.months)))]
  // the last six months, then the records no month could be given to
  const months = all.sort().slice(-6)
  if (r.entries.some((x) => x.undated)) months.push(DATE_UNKNOWN)
  const titles = new Map(r.entries.map((x) => [x.id, x.standard]))
  return (
    <div className="admin-sub">
      <h3>Standards input report</h3>
      <p className="admin-note muted">{r.about}</p>
      <div className="scroll-x">
        <table className="admin-table" aria-label="Use of each row">
          <thead>
            <tr>
              <th>Row of the standards map</th>
              <th>Fit</th>
              {months.map((m) => (
                <th key={m}>{m}</th>
              ))}
              <th>Left out (below {r.threshold} members)</th>
            </tr>
          </thead>
          <tbody>
            {r.entries.map((x) => (
              <tr key={x.id}>
                <td>
                  {x.candidate ? <span className="tag">candidate</span> : null} {x.standard}
                </td>
                <td className="muted">{x.fit}</td>
                {months.map((m) => (
                  <td key={m} className="mono">
                    {(m === DATE_UNKNOWN ? x.undated : x.months[m]) ?? ''}
                  </td>
                ))}
                <td className="mono">{x.left_out || ''}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="admin-sub">
        <b>What no standard could carry</b> <span className="muted">· from records every member reads, without who published them</span>
        {r.examples.map((e, i) => (
          <div key={i} className="admin-card">
            <div className="ac-h">
              <span className="tag">{KIND_LABELS[e.kind]}</span> <span className="muted">{e.entry ?? 'no row'}{e.format ? ` · ${e.format}` : ''}</span>
            </div>
            <div className="ac-b">
              {e.facts.map((f, j) => (
                <div key={j}>{Object.values(f).filter(Boolean).join(' — ')}</div>
              ))}
            </div>
          </div>
        ))}
        {!r.examples.length && <div className="muted">None in the records every member reads yet.</div>}
      </div>
      <div className="admin-sub">
        <b>Members' notes on the candidates</b> <span className="muted">· as each passed on, prepared for TLP:GREEN, without its member's name</span>
        {r.notes.map((n, i) => (
          <div key={i} className="admin-card">
            <div className="ac-h">
              <b>{titles.get(n.entry)}</b> <span className="muted">{n.month}</span>
            </div>
            <div className="ac-b">{n.text}</div>
          </div>
        ))}
        {!r.notes.length && <div className="muted">No member has written one (each writes its own on the standards view).</div>}
      </div>
    </div>
  )
}
