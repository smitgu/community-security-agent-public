import type { ReactNode } from 'react'
import { useStore } from '../store'
import { pressable } from './pressable'
import { openShare } from '../navigate'
import { removedFile, removedText } from '../removed'

/** A cited source: a file line, a shared record, a finding or chokepoint, an incident, a control, a transaction or block,
 *  a component or target, a web page; and, given by kind only, a share draft, a tab of the right panel, a view. */
export type Basis = { ref: string; fact?: string; kind?: string; ok?: boolean; note?: string; quote?: string; quoted?: boolean }

type Parsed =
  | { type: 'file'; path: string; line?: number; end?: number }
  | { type: 'finding'; id: string }
  | { type: 'chokepoint'; id: string }
  | { type: 'incident'; id: string }
  | { type: 'tx'; hash: string }
  | { type: 'block'; n: number }
  | { type: 'record'; id: string }
  | { type: 'control'; id: string }
  | { type: 'component'; id: string }
  | { type: 'cluster'; id: string }
  | { type: 'member'; id: string }
  | { type: 'need'; id: string; target?: string }
  | { type: 'url'; href: string }
  | { type: 'share'; id: string }
  | { type: 'tab'; id: string }
  | { type: 'mode'; id: 'use' | 'share' | 'race' }
  | { type: 'event'; to?: Parsed }
  | { type: 'none' }

const FILE = /^([A-Za-z0-9_.\-/]+\.[A-Za-z0-9]+|[A-Za-z0-9_.\-]+\/[A-Za-z0-9_.\-/]+):(\d+)(?:[-–](\d+))?$/

export function parseRef(raw: string, kind?: string): Parsed {
  const r = raw.trim().replace(/^`|`$/g, '')
  const s = useStore.getState()
  // what only a kind can say (a link the server or the screen made, not text)
  if (kind === 'share') return { type: 'share', id: r }
  if (kind === 'tab') return { type: 'tab', id: r }
  if (kind === 'mode') return r === 'share' || r === 'race' ? { type: 'mode', id: r } : { type: 'mode', id: 'use' }
  if (kind === 'assessment') kind = 'finding'
  if (kind === 'item') kind = 'record'
  if (/^https?:\/\//.test(r)) return { type: 'url', href: r }
  if (kind === 'component' || r.startsWith('component:')) return { type: 'component', id: r.replace(/^component:/, '') }
  if (kind === 'cluster' || r.startsWith('cluster:') || r.startsWith('ext:')) return { type: 'cluster', id: r.replace(/^cluster:/, '') }
  if (kind === 'member' || r.startsWith('member:')) return { type: 'member', id: r.replace(/^member:/, '') }
  // a disclosed need is not an intel record: it opens what it asks about (your chokepoint there, or the target)
  if (kind === 'need' || r.startsWith('NEED:')) {
    const id = r.replace(/^NEED:/, '')
    return { type: 'need', id, target: s.community?.needs.find((n) => n.id === id)?.target }
  }
  const f = FILE.exec(r)
  if (f && kind !== 'record') return { type: 'file', path: f[1], line: +f[2], end: f[3] ? +f[3] : undefined }
  if (kind === 'file') return { type: 'file', path: r }
  if (/^0x[0-9a-fA-F]{64}$/.test(r)) return { type: 'tx', hash: r }
  const b = /^block\s+(\d+)$/i.exec(r)
  if (b) return { type: 'block', n: +b[1] }
  const fid = r.replace(/^finding:/, '')
  if (kind === 'finding' || s.bundle?.triage?.assessments.some((a) => a.id === fid)) return { type: 'finding', id: fid }
  if (kind === 'chokepoint' || r.startsWith('CP:')) return { type: 'chokepoint', id: r }
  const iid = r.replace(/^incident[:\s]+/, '')
  if (kind === 'incident' || (s.incidents?.items ?? []).some((x) => x.id === iid)) return { type: 'incident', id: iid }
  if (kind === 'control') return { type: 'control', id: r }
  if (kind === 'event' || r === 'event') return { type: 'event', to: alertSource() }
  if (kind === 'unknown') return { type: 'none' }
  // a shared record: one the store knows, or an id in a record format; anything else is text, not a link
  const known = s.items.some((i) => i.id === r) || s.classes.some((i) => i.id === r)
  if (kind === 'record' || known || REC.test(r)) return { type: 'record', id: r }
  return { type: 'none' }
}

/** What the open incident's alert rests on: its transaction, else its block, else its record. */
function alertSource(): Parsed | undefined {
  const s = useStore.getState()
  const ev = s.incidents?.items.find((x) => x.id === s.incidentOpen)?.event
  if (!ev) return undefined
  const tx = ev.flow?.tx ?? ev.flows?.find((f) => f.tx)?.tx
  if (tx) return { type: 'tx', hash: tx }
  if (ev.block) return { type: 'block', n: Number(ev.block) }
  if (ev.record) return { type: 'record', id: ev.record }
  return undefined
}

/** Whether opening a reference does anything (a plain id, or an alert with nothing behind it, does not). */
export const opens = (p: Parsed) => p.type !== 'none' && (p.type !== 'event' || !!p.to)

const REC = /^(?:GHSA-[a-z0-9]{4}-[a-z0-9]{4}-[a-z0-9]{4}|CVE-\d{4}-\d{4,}|MAL-\d{4}-\d+|(?:HACK|FND|REPORT|NEED|INC|CLS|ADT|VEX|STIX|RPT|IOC|ACTOR|ioc|incident|actor|technique):[A-Za-z0-9_.:\-]+|AADAPT-[A-Z0-9.]+|ADT[0-9.]+|T\d{4}(?:\.\d{3})?|JVNDB-\d{4}-\d{6}|RSS:[0-9a-f]{16})$/

export function openRef(p: Parsed) {
  const set = useStore.getState().set
  if (p.type === 'file') set({ fileView: { path: p.path, line: p.line, end: p.end } })
  else if (p.type === 'finding') set({ selection: { kind: 'assessment', id: p.id } })
  else if (p.type === 'chokepoint') set({ selection: { kind: 'chokepoint', id: p.id } })
  else if (p.type === 'record') set({ selection: { kind: 'item', id: p.id } })
  else if (p.type === 'incident') set({ incidentOpen: p.id })
  else if (p.type === 'control') set({ controlOpen: p.id })
  else if (p.type === 'component') set({ selection: { kind: 'component', id: p.id } })
  else if (p.type === 'cluster') set({ selection: { kind: 'cluster', id: p.id } })
  else if (p.type === 'member') set({ selection: { kind: 'member', id: p.id } })
  else if (p.type === 'need') openNeed(p.id, p.target)
  else if (p.type === 'event' && p.to) openRef(p.to)
  else if (p.type === 'share') openShare({ kind: 'draft', id: p.id })
  else if (p.type === 'tab') set({ mode: 'use', triageTab: p.id })
  else if (p.type === 'mode') set({ mode: p.id, selection: null })
  else if (p.type === 'url') window.open(p.href, '_blank', 'noopener')
  else if (p.type === 'tx') window.open(`https://etherscan.io/tx/${p.hash}`, '_blank', 'noopener')
  else if (p.type === 'block') window.open(`https://etherscan.io/block/${p.n}`, '_blank', 'noopener')
}

/** A need opens, in Share, the need it can contribute to; otherwise your chokepoint on its target (in Use), else the
 *  target. */
function openNeed(id: string, target?: string) {
  const s = useStore.getState()
  if (s.mode === 'share' && s.verifierView?.tasks.some((t) => t.need.id === id)) return openShare({ kind: 'task', need: id })
  const cp = target ? s.bundle?.triage?.chokepoints.find((c) => c.target === target) : undefined
  if (cp) return s.set({ mode: 'use', selection: { kind: 'chokepoint', id: cp.id } })
  if (target) s.set({ selection: { kind: 'cluster', id: target } })
}

// The identifiers people know a record by, kept as they are: a CVE, an advisory, a malware report, an ATT&CK technique
const PUBLIC_ID = /^(?:GHSA-|CVE-|MAL-|JVNDB-|AADAPT-|ADT|T\d{4})/
// How long a name stays in a sentence or a chip before it is shortened (the whole name in its tooltip)
const NAME_LENGTH = 48

const short = (name: string) => (name.length > NAME_LENGTH ? `${name.slice(0, NAME_LENGTH - 1).trimEnd()}…` : name)

/** A dependency or other target by its name on the globe, else its id in words ("ext:lab-maintainer": lab maintainer). */
function targetName(id: string) {
  return useStore.getState().clusters.find((c) => c.id === id)?.name ?? id.replace(/^ext:/, '').replace(/[-_]+/g, ' ')
}

/** What a reference is called where people read it, as the rest of the screen names it: a finding, a chokepoint, an
 *  incident or a need by its title, a component or a target by its name, a shared record by its title unless people
 *  know it by its public identifier (a CVE); a file line, a page, a transaction, a block as they are. Never Orrery's
 *  own id (A1, CP:ext:pypdf) where a name is known: a chokepoint the analysis no longer has reads as its target. */
function refName(p: Parsed, raw: string): string {
  const s = useStore.getState()
  if (p.type === 'file') return p.line ? `${p.path}:${p.line}${p.end && p.end !== p.line ? `–${p.end}` : ''}` : p.path
  if (p.type === 'url') return p.href.replace(/^https?:\/\/(www\.)?/, '').replace(/\/$/, '')
  if (p.type === 'component') return s.bundle?.org?.components.find((c) => c.id === p.id)?.name ?? p.id
  if (p.type === 'tx') return `tx ${p.hash.slice(0, 8)}…${p.hash.slice(-4)}`
  if (p.type === 'block') return `block ${p.n.toLocaleString()}`
  if (p.type === 'event') return 'the alert'
  if (p.type === 'finding') return s.bundle?.triage?.assessments.find((a) => a.id === p.id)?.title ?? raw
  if (p.type === 'chokepoint')
    return s.bundle?.triage?.chokepoints.find((c) => c.id === p.id)?.title ?? targetName(p.id.replace(/^CP:/, ''))
  if (p.type === 'cluster') return targetName(p.id)
  if (p.type === 'incident') return s.incidents?.items.find((x) => x.id === p.id)?.event.title ?? raw
  if (p.type === 'need') return s.community?.needs.find((n) => n.id === p.id)?.title ?? raw
  if (p.type === 'record' && !PUBLIC_ID.test(p.id)) return [...s.items, ...s.classes].find((i) => i.id === p.id)?.title ?? raw
  return raw
}

/** A reference as a sentence or a chip names it: ``refName``, shortened past ``NAME_LENGTH``. */
export const refLabel = (p: Parsed, raw: string) => short(refName(p, raw))

/** Text with each reference in it said by its name (``refName``), for text that is not a link (a question, a
 *  suggestion, what is not known yet). */
export function named(text: string): string {
  const findings = new Set((useStore.getState().bundle?.triage?.assessments ?? []).map((a) => a.id))
  return text.replace(RX, (m: string, ...rest: any[]) => {
    const groups = rest.at(-1) as Record<string, string | undefined>
    const raw = m.replace(/[.,;)]+$/, '')
    if (groups.fid && !findings.has(raw.replace(/^finding:/, ''))) return m
    return short(refName(parseRef(raw, groups.fid ? 'finding' : undefined), raw)) + m.slice(raw.length)
  })
}

const ORDER: Record<string, number> = {
  file: 0, tx: 1, block: 1, event: 1, component: 2, finding: 2, chokepoint: 3, cluster: 3, member: 3, need: 4, record: 4, incident: 5,
  control: 6, share: 6, tab: 6, mode: 6, url: 7, none: 8,
}

/** One source as a chip: click to open it where it is (the file at its line, the record, the finding, the chain). */
export function RefChip({ b }: { b: Basis | string }) {
  const x: Basis = typeof b === 'string' ? { ref: b } : b
  const p = parseRef(x.ref, x.kind)
  // a file a member removed: said, and opening it says when and by whom
  const gone = p.type === 'file' ? removedFile(p.path) : null
  const name = refName(p, x.ref)
  const title = [
    name.length > NAME_LENGTH ? name : '',
    gone ? removedText(gone) : '',
    x.fact,
    x.quote ? `“${x.quote}”` : '',
    x.quoted ? 'these words are on the cited lines' : x.quoted === false && x.ok !== false ? 'no quote: the line exists, the words were not checked' : '',
    x.ok === false ? x.note || 'not found' : x.note || '',
    p.type === 'tx' || p.type === 'block' ? 'opens Etherscan' : p.type === 'url' ? 'opens the page' : '',
  ]
    .filter(Boolean)
    .join(' · ')
  return (
    <span
      className={`ref-chip ${p.type} ${x.ok === false || gone ? 'bad' : ''} ${x.quoted ? 'quoted' : ''}`}
      title={title || x.ref}
      {...pressable(opens(p) && ((e) => {
        e.stopPropagation()
        openRef(p)
      }))}
    >
      {x.quoted && !gone ? <span className="rc-ok">✓ </span> : null}
      {short(name)}
      {gone ? <span className="rc-fact"> · source removed</span> : null}
      {x.fact ? <span className="rc-fact"> — {x.fact}</span> : null}
    </span>
  )
}

/** The sources a statement rests on, files first. */
export function BasisRow({ list, label: lb = 'Based on', facts = true }: { list?: (Basis | string)[]; label?: string; facts?: boolean }) {
  if (!list?.length) return null
  const items = list
    .map((b) => (typeof b === 'string' ? { ref: b.split(/\s[-–—]\s/)[0], fact: b.split(/\s[-–—]\s/).slice(1).join(' — ') || undefined } : b))
    .map((b) => (facts ? b : { ...b, fact: undefined }))
    .sort((a, c) => (ORDER[parseRef(a.ref, a.kind).type] ?? 9) - (ORDER[parseRef(c.ref, c.kind).type] ?? 9))
  return (
    <div className="basis-row">
      <span className="br-k">{lb}</span>
      {items.map((b, i) => (
        <RefChip key={`${b.ref}-${i}`} b={b} />
      ))}
    </div>
  )
}

// references inside running text
const RX = new RegExp(
  [
    '(?<file>(?<![\\w/.])[A-Za-z0-9_.\\-]+(?:/[A-Za-z0-9_.\\-]+)*\\.[A-Za-z0-9]+:\\d+(?:[-–]\\d+)?)',
    '(?<tx>0x[0-9a-fA-F]{64})',
    '(?<block>\\bblock\\s+\\d{6,}\\b)',
    '(?<cp>\\bCP:[a-z0-9][a-z0-9:\\-]*)',
    '(?<rec>\\b(?:GHSA-[a-z0-9]{4}-[a-z0-9]{4}-[a-z0-9]{4}|CVE-\\d{4}-\\d{4,}|MAL-\\d{4}-\\d+|(?:HACK|FND|REPORT|NEED|INC|CLS):[A-Za-z0-9_.:\\-]+))',
    '(?<fid>\\b(?:finding:)?A\\d{1,3}\\b)',
    '(?<inc>\\bincident[: ][0-9a-f]{10}\\b)',
  ].join('|'),
  'g',
)

/** Text with every reference in it made clickable. A finding id is linked only when the analysis has it. */
export function linkify(text: string, key = 'l'): ReactNode[] {
  const out: ReactNode[] = []
  const findings = new Set((useStore.getState().bundle?.triage?.assessments ?? []).map((a) => a.id))
  let last = 0
  let i = 0
  for (const m of text.matchAll(RX)) {
    const raw = m[0].replace(/[.,;)]+$/, '')
    if (m.groups?.fid && !findings.has(raw.replace(/^finding:/, ''))) continue
    if (m.index! > last) out.push(text.slice(last, m.index))
    const p = parseRef(raw, m.groups?.fid ? 'finding' : undefined)
    const gone = p.type === 'file' ? removedFile(p.path) : null
    const name = refName(p, raw)
    out.push(
      <a key={`${key}-${i++}`} className={`ref-link ${p.type}`}
        title={gone ? removedText(gone) : name.length > NAME_LENGTH ? `${name} · open it` : 'open the source'} {...pressable((e) => {
        e.stopPropagation()
        openRef(p)
      })}>
        {short(name)}
        {gone ? ' (source removed)' : ''}
      </a>,
    )
    last = m.index! + raw.length
  }
  if (last < text.length) out.push(text.slice(last))
  return out
}

export function Linked({ text }: { text?: string | null }) {
  return <>{text ? linkify(text) : null}</>
}
