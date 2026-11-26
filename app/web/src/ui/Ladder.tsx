import { useEffect, useState } from 'react'
import { api } from '../api'
import { loadFailed } from '../loads'
import { parseRef, RefChip } from './Refs'
import { pressable } from './pressable'

interface Rung {
  level: number
  name: string
  standard: string
  status: 'present' | 'absent' | 'generated' | 'n/a' | 'missing'
  detail: string
  // what the rung rests on: a URL, a record id, a file line, component:<id>, a chokepoint id,
  // action:vex / action:playbook (a document drafted for this assessment), export:vex (your whole CSAF VEX)
  refs: string[]
}

const STATUS: Record<string, { label: string; color: string }> = {
  present: { label: 'on record', color: '#7cc4ff' },
  generated: { label: 'generated for you', color: '#5ef2d0' },
  absent: { label: 'none exists', color: '#ffb547' },
  'n/a': { label: 'standard cannot say', color: '#8fa3c8' },
  missing: { label: 'no basis yet', color: '#ff4d7a' },
}

const DRAFT: Record<string, { label: string; title: string }> = {
  vex: { label: 'draft VEX for this', title: 'A CSAF VEX statement for this finding, drafted for your review' },
  playbook: { label: 'draft CACAO playbook', title: 'A CACAO 2.0 response playbook for this finding, drafted for your review' },
}

/** Where existing standards carry this item, and where they stop. ``onAct`` drafts a document for the item
 *  (its VEX, its playbook), shown where the item's other countermeasures are. */
export function Ladder({ oid, kind, id, onAct }: { oid: string; kind: 'assessment' | 'chokepoint'; id: string; onAct?: (type: string) => void }) {
  const [rungs, setRungs] = useState<Rung[] | null>(null)
  useEffect(() => {
    setRungs(null)
    api
      .get<{ rungs: Rung[] }>(`/orgs/${oid}/ladder?kind=${kind}&id=${encodeURIComponent(id)}`)
      .then((r) => setRungs(r.rungs))
      .catch(loadFailed('where the standards carry it'))
  }, [oid, kind, id])
  if (!rungs) return null
  const std = rungs.filter((r) => r.level < 6)
  const top = rungs.filter((r) => r.level === 6)
  return (
    <div className="section ladder">
      <div className="h">Where existing standards stop</div>
      <div className="ladder-band std">Existing standards — used as they are</div>
      {std.map((r) => (
        <LadderRung key={r.level} r={r} oid={oid} onAct={onAct} />
      ))}
      <div className="ladder-band above">Above the standards — what only your context and verified answers supply</div>
      {top.map((r) => (
        <LadderRung key={r.level} r={r} oid={oid} onAct={onAct} />
      ))}
    </div>
  )
}

function LadderRung({ r, oid, onAct }: { r: Rung; oid: string; onAct?: (type: string) => void }) {
  const st = STATUS[r.status] ?? STATUS.present
  const refs = (r.refs ?? []).filter((x) => x && (!x.startsWith('action:') || (onAct && DRAFT[x.slice(7)])))
  return (
    <div className={`rung ${r.level === 6 ? 'top' : ''}`} style={{ ['--rc' as any]: st.color }}>
      <span className="lv">{r.level}</span>
      <div style={{ minWidth: 0, flex: 1 }}>
        <div className="rh">
          <b>{r.name}</b>
          <span className="std">{r.standard}</span>
          <span className="st">{st.label}</span>
        </div>
        <div className="rd">{r.detail}</div>
        {refs.length > 0 && (
          <div className="basis-row rung-refs">
            {refs.map((x) => (
              <RungRef key={x} x={x} oid={oid} onAct={onAct} />
            ))}
          </div>
        )}
      </div>
    </div>
  )
}

function RungRef({ x, oid, onAct }: { x: string; oid: string; onAct?: (type: string) => void }) {
  if (x.startsWith('action:')) {
    const t = x.slice(7)
    return (
      <span className="ref-chip doc" title={DRAFT[t].title} {...pressable(onAct && (() => onAct(t)))}>
        {DRAFT[t].label}
      </span>
    )
  }
  if (x === 'export:vex')
    return (
      <span
        className="ref-chip doc"
        title="Your CSAF 2.0 VEX for every advisory Orrery assessed"
        {...pressable(async () => {
          const doc = await api.get(`/orgs/${oid}/export/vex`)
          const a = document.createElement('a')
          a.href = URL.createObjectURL(new Blob([JSON.stringify(doc, null, 2)], { type: 'application/json' }))
          a.download = 'vex.csaf.json'
          a.click()
        })}
      >
        your CSAF VEX
      </span>
    )
  // an id the screen does not know by its shape is a shared record (the server named it as one)
  return <RefChip b={{ ref: x, kind: parseRef(x).type === 'none' ? 'record' : undefined }} />
}
