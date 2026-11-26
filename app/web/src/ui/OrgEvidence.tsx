import { Fragment, useEffect, useState } from 'react'
import { api } from '../api'
import { useStore } from '../store'
import { pressable } from './pressable'
import { RefChip } from './Refs'

/** Where a decision opens: a finding or chokepoint in its card, a response step in its incident. */
function openDecision(kind: string, id: string) {
  const set = useStore.getState().set
  if (kind === 'finding') set({ selection: { kind: 'assessment', id } })
  else if (kind === 'chokepoint') set({ selection: { kind: 'chokepoint', id } })
  else if (kind === 'response') set({ incidentOpen: id.split(':')[0] })
}

type Row = {
  info: string
  label: string
  standard: string
  position: string
  decisions: number
  examples: {
    id: string
    kind: string
    title?: string
    state?: string
    priority?: string | null
    facts: { ref?: string; source_title?: string; fact?: string }[]
  }[]
}

/** For this organization's findings and chokepoints: which kinds of information their basis rests on. */
export function OrgEvidence() {
  const oid = useStore((s) => s.orgId)
  const triageAt = useStore((s) => (s.bundle?.triage as any)?.at)
  const [rows, setRows] = useState<Row[] | null>(null)
  const [total, setTotal] = useState(0)
  const [scripted, setScripted] = useState(false)
  // why it could not be loaded: said in place of the table, never as an organization with no analysis
  const [failed, setFailed] = useState<string | null>(null)
  const [open, setOpen] = useState<string | null>(null)
  useEffect(() => {
    if (!oid) return
    api
      .get<{ rows: Row[]; decisions: number; scripted?: boolean }>(`/orgs/${oid}/evidence`)
      .then((d) => {
        setRows(d.rows)
        setTotal(d.decisions)
        setScripted(Boolean(d.scripted))
        setFailed(null)
      })
      .catch((e) => setFailed(String(e?.message ?? e)))
  }, [oid, triageAt])
  if (failed) return <div className="empty">What informed your analysis could not be loaded: {failed}</div>
  if (!rows) return <div className="empty">…</div>
  // a scripted result is left out by the server and not counted: said as such only when one was left out; an
  // installation with no analysis at all keeps its earlier words
  if (!rows.length || !total)
    return <div className="empty">{scripted ? 'No decisions yet: an analysis needs an agent.' : 'No analysis yet.'}</div>
  return (
    <div className="org-evidence res-carried">
      <p className="muted">
        For each of your {total} decisions (findings, chokepoints, and the steps of your response plans), the kinds of
        information it rests on: your own files and analysis, your response capabilities, live chain data, and the shared
        records by kind. A decision resting on several kinds counts once for each.
      </p>
      <div className="scroll-x">
        <table>
          <thead>
            <tr>
              <th>Information</th>
              <th>Published as</th>
              <th className="c">Decisions</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <Fragment key={r.info}>
                <tr className={`rc-row ${open === r.info ? 'on' : ''}`} aria-expanded={open === r.info} {...pressable(() => setOpen(open === r.info ? null : r.info))}>
                  <td>
                    <b>{r.label}</b>
                  </td>
                  <td>
                    {r.standard && <span className="muted">{r.standard}</span>}
                    {r.position && <span className={`pos ${r.position.replace(/\s+/g, '-')}`}>{r.position}</span>}
                  </td>
                  <td className="c">{r.decisions}</td>
                </tr>
                {open === r.info && (
                  <tr className="rc-ex">
                    <td colSpan={3}>
                      {r.examples.map((e) => (
                        <div key={e.id} className="rc-e">
                          <span className="muted">
                            {e.kind === 'chokepoint' ? 'chokepoint' : e.kind === 'response' ? `response step${e.state === 'drill' ? ' (drill)' : ''}` : e.priority || e.state}
                          </span>{' '}
                          <a className="ref-link" {...pressable(() => openDecision(e.kind, e.id))}>
                            <b>{e.title}</b>
                          </a>
                          {(e.facts ?? []).map((f, i) => (
                            <div key={i} className="rc-f">
                              {f.fact ? <i>{f.fact}</i> : null}{' '}
                              {f.ref ? <RefChip b={{ ref: f.ref, fact: f.source_title && f.source_title !== f.ref ? f.source_title : undefined }} />
                                : f.source_title ? <span className="muted">({f.source_title})</span> : null}
                            </div>
                          ))}
                        </div>
                      ))}
                    </td>
                  </tr>
                )}
              </Fragment>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  )
}
