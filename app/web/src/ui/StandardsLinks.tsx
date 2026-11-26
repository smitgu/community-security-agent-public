import { useState } from 'react'
import { useStore } from '../store'
import { realControls } from '../realControls'
import { openRef, parseRef } from './Refs'
import { pressable } from './pressable'

/** One of your own records behind a row of the standards map: where it opens (kind) and what (ref, else id). */
export type Link = { kind: string; id: string; title: string; ref?: string }

const MAX = 12
const SHOWN = 6
const short = (t: string) => t.split(' — ')[0]

function add(out: Record<string, Link[]>, row: string, l: Link) {
  const lst = (out[row] ??= [])
  if (lst.length < MAX && !lst.some((x) => x.kind === l.kind && x.id === l.id)) lst.push(l)
}

/** The rows the screen can fill from what it already holds: your files, controls, incidents, chokepoints,
 *  provenance graphs and share drafts. The server fills the others (``/orgs/<id>/standards``). */
export function useClientYours(): Record<string, Link[]> {
  const bundle = useStore((s) => s.bundle)
  const incidents = useStore((s) => s.incidents)
  const shares = useStore((s) => (s.orgId ? s.shares[s.orgId] : undefined))
  const out: Record<string, Link[]> = {}
  const org = bundle?.org
  const tri = bundle?.triage
  const comps = org?.components ?? []
  // SBOM: the files your configuration was read from, and where your knowledge is incomplete
  for (const c of comps)
    for (const p of c.packages) if (p.file) add(out, 'sbom', { kind: 'file', id: p.file, title: `${p.file} · ${c.name}` })
  const unknowns = (org?.unknowns.length ?? 0) + comps.reduce((n, c) => n + c.unknowns.length, 0)
  if (unknowns) add(out, 'sbom', { kind: 'tab', id: 'context', title: `${unknowns} unknown part(s) of your system · Context` })
  // OSCAL: your controls, per component, and your response controls
  for (const c of comps)
    if (c.controls.length)
      add(out, 'oscal', { kind: 'component', id: c.id, title: `${c.name}: ${c.controls.map((x) => x.name).slice(0, 3).join(', ')}` })
  // a scripted set is an example, not what the files say: it is neither counted nor named in a row
  const controls = realControls(incidents?.controls)
  for (const x of controls) add(out, 'oscal', { kind: 'control', id: x.id, title: `response control: ${x.name}` })
  // CACAO: incident plans, response controls, and the playbooks drafted for your top findings
  for (const x of incidents?.items ?? [])
    if (x.plan) add(out, 'cacao', { kind: 'incident', id: x.id, title: `incident plan: ${x.plan.headline ?? x.event.title}` })
  for (const x of controls) add(out, 'cacao', { kind: 'control', id: x.id, title: x.name })
  for (const a of tri?.assessments ?? [])
    if ((a.priority === 'P1' || a.priority === 'P2') && a.actions.some((x) => x.type === 'playbook'))
      add(out, 'cacao', { kind: 'assessment', id: a.id, title: `playbook for ${a.title}` })
  // STIX incident: your incidents
  for (const x of incidents?.items ?? [])
    add(out, 'incident', { kind: 'incident', id: x.id, title: `${x.plan?.headline ?? x.event.title} · ${x.status}` })
  // in-toto: verification results on record for your chokepoints
  for (const cp of tri?.chokepoints ?? [])
    for (const v of cp.verified_by ?? [])
      add(out, 'attestation', { kind: 'item', id: v.id, title: `${v.by}: ${v.result} · ${short(cp.title)}` })
  // W3C PROV: each component's graph of dependencies, controls, accounts and systems
  for (const c of comps)
    add(out, 'prov', { kind: 'component', id: c.id, title: `${c.name}: ${c.depends_on.length} dependencies, ${c.controls.length} controls` })
  // candidate: loss exposure through a dependency, and loss bounds
  for (const cp of tri?.chokepoints ?? []) {
    const lb = cp.loss_bound
    add(out, 'loss', {
      kind: 'chokepoint',
      id: cp.id,
      title: `${short(cp.title)} · loss bound ${lb?.status === 'verified' ? `${lb.value} by ${lb.by}` : 'has no basis'}`,
    })
    if (lb?.status === 'verified' && lb.item) add(out, 'loss', { kind: 'item', id: lb.item, title: `bound ${lb.value} · ${lb.by}` })
  }
  // TLP and relationship-scoped distribution: your share drafts, with their label and audience
  for (const x of shares ?? []) {
    const d = x.draft
    if (!d || x.status === 'dismissed' || x.status === 'nothing') continue
    const title = d.title ?? x.trigger.title ?? x.id
    if (d.tlp) add(out, 'tlp', { kind: 'share', id: x.id, title: `${title} · TLP:${d.tlp} · ${x.status}` })
    if (d.audience) add(out, 'distribution', { kind: 'share', id: x.id, title: `${title} · to ${d.audience}` })
  }
  if (bundle) add(out, 'tlp', { kind: 'tab', id: 'profile', title: 'your default TLP and approval · Profile' })
  return out
}

/** Server and screen links for one row, without repeats. */
export function merge(a: Link[] = [], b: Link[] = []): Link[] {
  const out: Link[] = []
  for (const l of [...a, ...b]) if (!out.some((x) => x.kind === l.kind && x.id === l.id)) out.push(l)
  return out
}

/** A row's links as chips; a click closes the standards view and opens the record where it lives. */
export function YoursRow({ links, onOpen, label = 'Yours' }: { links: Link[]; onOpen: () => void; label?: string }) {
  const [all, setAll] = useState(false)
  const shown = all ? links : links.slice(0, SHOWN)
  return (
    <div className="basis-row std-yours">
      <span className="br-k">{label}</span>
      {shown.map((l) => {
        const p = parseRef(l.ref ?? l.id, l.kind)
        return (
          <span
            key={`${l.kind}-${l.id}`}
            className={`ref-chip ${p.type}`}
            title={l.title}
            {...pressable(() => {
              onOpen()
              openRef(p)
            })}
          >
            {l.title}
          </span>
        )
      })}
      {links.length > SHOWN && (
        <span className="ref-chip none more" aria-expanded={all} {...pressable(() => setAll(!all))}>
          {all ? 'fewer' : `+${links.length - SHOWN} more`}
        </span>
      )}
    </div>
  )
}
