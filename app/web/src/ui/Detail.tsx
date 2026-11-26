import { useEffect, useMemo, useRef, useState } from 'react'
import { api, fmtUsd, short } from '../api'
import { getGlobe } from '../globe/GlobeView'
import { priorityColor, stateMeta, useStore } from '../store'
import { loadFailed } from '../loads'
import type { Assessment, Chokepoint, Evidence, ItemBrief } from '../types'
import { loadOrg } from '../App'
import { Bar, StateTag } from './TriagePanel'
import { Markdown } from './Markdown'
import { Basis } from './Basis'
import { Ladder } from './Ladder'
import { ChokeDetail } from './ChokeDetail'
import { CollapseButton } from './Collapse'
import { pressable } from './pressable'
import { ActByBasis, Detected } from './Speed'
import { Linked, openRef, parseRef } from './Refs'
import { DependencyDetail, ProviderDetail, StandardMapping } from './MoreDetails'
import { History } from './History'
import { byText, reviewedRuleOut, utc } from '../decided'
import { VerifiedTag } from './Trusted'
import { removedFile, removedText } from '../removed'
import { count } from '../count'
import { modelName } from '../modelNames'
import { MockReply } from './MockReply'

function nodeIdFor(sel: NonNullable<ReturnType<typeof useStore.getState>['selection']>, tri: any): string | null {
  switch (sel.kind) {
    case 'assessment': {
      const a = tri?.assessments.find((x: Assessment) => x.id === sel.id)
      return a ? `c:${a.component_id}` : null
    }
    case 'chokepoint':
      return tri?.chokepoints.find((x: Chokepoint) => x.id === sel.id)?.target ?? null
    case 'component':
      return sel.id === '__org' ? 'org' : `c:${sel.id}`
    case 'member':
      return `mem:${sel.id}`
    case 'request':
      return null
    default:
      return sel.id
  }
}

/** A thin line from the card to the selected node, following the rotation. */
function Leader({ target, card }: { target: string | null; card: React.RefObject<HTMLDivElement | null> }) {
  const path = useRef<SVGPathElement>(null)
  const dot = useRef<SVGCircleElement>(null)
  useEffect(() => {
    const g = getGlobe()
    if (!g || !target) return
    const prev = g.onFrame
    g.onFrame = () => {
      prev()
      const p = g.screenPosition(target)
      const r = card.current?.getBoundingClientRect()
      if (!p || !r || !path.current || !dot.current) return
      const visible = p.visible
      const x0 = r.right
      const y0 = Math.min(Math.max(p.y, r.top + 30), r.bottom - 30)
      const mx = (x0 + p.x) / 2
      path.current.setAttribute('d', `M${x0},${y0} C${mx},${y0} ${mx},${p.y} ${p.x},${p.y}`)
      path.current.style.opacity = visible && p.x > x0 + 20 ? '1' : '0'
      dot.current.setAttribute('cx', String(p.x))
      dot.current.setAttribute('cy', String(p.y))
      dot.current.style.opacity = visible ? '1' : '0'
    }
    return () => {
      g.onFrame = prev
    }
  }, [target, card])
  return (
    <svg style={{ position: 'fixed', inset: 0, pointerEvents: 'none', zIndex: 11 }} width="100%" height="100%">
      <path ref={path} fill="none" stroke="rgba(160,200,255,0.55)" strokeWidth="1" strokeDasharray="3 4" />
      <circle ref={dot} r="9" fill="none" stroke="rgba(190,225,255,0.9)" strokeWidth="1.2" />
    </svg>
  )
}

export function Detail() {
  const sel = useStore((s) => s.selection)
  const bundle = useStore((s) => s.bundle)
  const set = useStore((s) => s.set)
  const folded = useStore((s) => s.collapsed.detail)
  const card = useRef<HTMLDivElement>(null)
  if (!sel || sel.kind === 'request') return null
  const tri = bundle?.triage
  const target = nodeIdFor(sel, tri)
  let body: React.ReactNode = null
  if (sel.kind === 'assessment') {
    const a = tri?.assessments.find((x) => x.id === sel.id)
    if (a) body = <AssessmentDetail a={a} />
  } else if (sel.kind === 'chokepoint') {
    const c = tri?.chokepoints.find((x) => x.id === sel.id)
    if (c) body = <ChokeDetail c={c} />
  } else if (sel.kind === 'component') {
    body = <ComponentDetail id={sel.id} />
  } else if (sel.kind === 'cluster') {
    body = <ClusterDetail id={sel.id} />
  } else if (sel.kind === 'item') {
    body = <ItemDetail id={sel.id} />
  } else if (sel.kind === 'member') {
    body = <MemberDetail id={sel.id} />
  } else if (sel.kind === 'provider') {
    body = <ProviderDetail />
  }
  if (!body) return null
  return (
    <>
      <Leader target={target} card={card} />
      {/* folded, only its kicker and title show; the rest stays mounted, so a half-filled form survives */}
      <div className={`detail glass strong ${folded ? 'folded' : ''}`} ref={card} key={sel.kind + sel.id}>
        <CollapseButton k="detail" className="dfold" />
        <button className="btn sm ghost close" onClick={() => set({ selection: null })} aria-label="Close the detail card" title="Close">
          ✕
        </button>
        {body}
      </div>
    </>
  )
}

const ORIGIN_HINT: Record<string, string> = {
  quoted: 'The quoted words are on the cited line: checked against the file when the analysis was stored',
  inferred: 'Not found as quoted in the file, or no quote given: the model’s reading, not a checked fact',
  mechanical: 'Parsed from the files without a model (versions, addresses, hosts)',
  declared: 'Stated by a shared record or by your team',
}

function EvidenceList({ ev }: { ev: Evidence[] }) {
  const set = useStore((s) => s.set)
  if (!ev.length) return <div className="muted">No file evidence — see the reasons above.</div>
  return (
    <>
      {ev.map((e, i) => {
        const [path, line] = e.ref.split(':')
        const isFile = e.kind === 'file'
        const gone = isFile ? removedFile(path) : null
        const open = isFile
          ? () => set({ fileView: { path, line: Number(line) || undefined } })
          : e.kind === 'chain'
            ? () => window.open(`https://etherscan.io/address/${e.ref}`, '_blank', 'noopener')
            : e.kind === 'item' || e.kind === 'record'
              ? () => openRef(parseRef(e.ref, 'record'))
              : null
        return (
          <div key={i} className="ev" {...pressable(open)}>
            <div className="ref">
              <span>
                {e.kind === 'chain' ? short(e.ref) : e.ref}
                {isFile && e.origin === 'quoted' && !gone && (
                  <span className="rc-ok" title="The quoted words were found on this line of the file (checked mechanically, not by the model)">
                    {' '}✓
                  </span>
                )}
              </span>
              {gone ? (
                <span className="o unfound" title={removedText(gone)}>source removed</span>
              ) : (
                <span className="o" title={ORIGIN_HINT[e.origin]}>
                  {e.origin === 'quoted' ? 'quote checked' : e.origin}
                </span>
              )}
            </div>
            {e.excerpt && <pre>{e.excerpt}</pre>}
          </div>
        )
      })}
    </>
  )
}

const REL_LABEL: Record<string, [string, string]> = {
  // label: [shown when this item is the parent, shown when it is the child]
  drawn_from: ['source of', 'drawn from'],
  attributed_to: ['attributed to', 'attributed with'],
  related: ['related to', 'related to'],
  answered_by: ['answered by', 'answers'],
  revised_by: ['revised by', 'revises'],
}

function GraphRelations({ g }: { g: any }) {
  const set = useStore((s) => s.set)
  const name = useStore((s) => s.installation?.platform?.name)
  if (!g) return null
  if (g.error) return <div className="muted" style={{ fontSize: 11.5, marginTop: 8 }}>{name ?? 'Shared'} graph unavailable. {g.error}</div>
  if (!g.in_graph)
    return (
      <div className="muted" style={{ fontSize: 11.5, marginTop: 8 }}>
        Not in the shared provenance graph (restricted records are shared only with their readers).
      </div>
    )
  return (
    <div className="section">
      <div className="h">Relations · {name ?? 'shared'} provenance graph</div>
      {g.relations.length === 0 && <div className="muted" style={{ fontSize: 11.5 }}>No relations recorded.</div>}
      {g.relations.map((r: any, i: number) => {
        const lab = (r.labels?.[0] as string) ?? ''
        const how = (REL_LABEL[lab] ?? [lab || r.category, lab || r.category])[r.direction === 'out' ? 0 : 1]
        return (
          <div key={i} className="ev" {...pressable(r.item && (() => set({ selection: { kind: 'item', id: r.item } })))} title={`${r.category} edge · node ${r.node}`}>
            <div className="ref">
              <span className="muted" style={{ minWidth: 92, display: 'inline-block' }}>{how}</span>
              {r.record && !r.item ? (
                <span>
                  {r.publisher ?? 'source'} record <span className="mono muted">{r.record}</span>
                </span>
              ) : (
                <span>{r.name ?? r.item ?? r.record}</span>
              )}
            </div>
          </div>
        )
      })}
      <div className="muted mono" style={{ fontSize: 10.5, marginTop: 6 }}>
        node {String(g.node).slice(0, 8)}
        {g.content_hash ? ` · ${String(g.content_hash).slice(0, 23)}…` : ''}
      </div>
    </div>
  )
}

/** A finding that rests on the organization's files alone has no record id: the agent names it `agent:<title>`. */
const namesRecord = (id?: string | null) => !!id && !id.startsWith('agent:')

function Provenance({ id }: { id: string }) {
  const [it, setIt] = useState<any>(null)
  useEffect(() => {
    api.get(`/items/${encodeURIComponent(id)}`).then(setIt).catch((e) => {
      setIt(null)
      loadFailed(`the source and provenance of ${id}`)(e)
    })
  }, [id])
  if (!it) return null
  const p = it.provenance
  return (
    <div className="section">
      <MockReply model={p.extraction?.model} />
      <div className="h">Source & provenance</div>
      <dl className="prov">
        <dt>Item</dt>
        <dd>
          <b style={{ color: 'var(--text)' }}>{it.id}</b> · {it.kind}
        </dd>
        <dt>Publisher</dt>
        <dd>{p.publisher}</dd>
        {p.url && (
          <>
            <dt>Source</dt>
            <dd>
              <a href={p.url} target="_blank" rel="noreferrer">
                {p.url.replace(/^https?:\/\//, '').slice(0, 60)}
              </a>
            </dd>
          </>
        )}
        {p.published_at && (
          <>
            <dt>Published</dt>
            <dd>{p.published_at}</dd>
          </>
        )}
        <dt>Fetched</dt>
        <dd>{p.fetched_at}</dd>
        <dt>SHA-256</dt>
        <dd className="mono">{p.content_sha256.slice(0, 24)}…</dd>
        <dt>TLP</dt>
        <dd>{p.tlp}</dd>
        <dt>Extracted by</dt>
        <dd>{String(p.extraction?.method ?? 'mechanical')}{p.extraction?.model ? ` · ${modelName(String(p.extraction.model))}` : ''}</dd>
      </dl>
      <StandardMapping stats={it.stats} />
      <GraphRelations g={it.graph} />
      {it.summary && (
        <p className="muted" style={{ fontSize: 11.5, marginTop: 8, maxHeight: 120, overflow: 'auto' }}>
          {it.summary.slice(0, 700)}
        </p>
      )}
    </div>
  )
}

function Output({ out, onClose }: { out: any; onClose: () => void }) {
  const text = out.kind === 'patch' ? out.diff || '(no changes)' : JSON.stringify(out, null, 2)
  const name = out.kind === 'patch' ? 'orrery-fix.patch' : out.kind === 'watch' ? 'watch.json' : out.spec_version ? 'playbook.cacao.json' : out.document ? 'vex.csaf.json' : 'result.json'
  const download = () => {
    const a = document.createElement('a')
    a.href = URL.createObjectURL(new Blob([text], { type: 'text/plain' }))
    a.download = name
    a.click()
  }
  return (
    <div className="out">
      <div className="bar2">
        <span>{out.note ?? name}</span>
        <span className="row">
          <button className="btn sm" onClick={download}>
            Download
          </button>
          <button className="btn sm ghost" onClick={onClose}>
            ✕
          </button>
        </span>
      </div>
      <pre>
        {text.split('\n').map((l: string, i: number) => (
          <div key={i} className={out.kind === 'patch' ? (l.startsWith('+') && !l.startsWith('+++') ? 'diff-add' : l.startsWith('-') && !l.startsWith('---') ? 'diff-del' : l.startsWith('@@') ? 'diff-hdr' : '') : ''}>
            {l || ' '}
          </div>
        ))}
      </pre>
    </div>
  )
}

/** "a.ts:3", "a.ts:4", "a.ts:5" -> one chip "a.ts:3–5", per file. */
function citationRanges(cites: string[]): { label: string; path: string; line?: number }[] {
  const byFile = new Map<string, number[]>()
  const plain: string[] = []
  for (const c of cites) {
    const m = /^(.*?):(\d+)(?:-\d+)?$/.exec(c.trim())
    if (!m) {
      plain.push(c)
      continue
    }
    byFile.set(m[1], [...(byFile.get(m[1]) ?? []), Number(m[2])])
  }
  const out: { label: string; path: string; line?: number }[] = []
  for (const [path, lines] of byFile) {
    const sorted = [...new Set(lines)].sort((a, b) => a - b)
    let start = sorted[0]
    let prev = start
    for (const n of [...sorted.slice(1), Infinity]) {
      if (n - prev > 3) {
        out.push({ label: start === prev ? `${path}:${start}` : `${path}:${start}–${prev}`, path, line: start })
        start = n
      }
      prev = n
    }
  }
  return [...out, ...plain.map((p) => ({ label: p, path: p }))].slice(0, 8)
}

function AskBox({ oid, aid }: { oid: string; aid: string }) {
  const [q, setQ] = useState('')
  const [busy, setBusy] = useState(false)
  const [ans, setAns] = useState<any>(null)
  const set = useStore((s) => s.set)
  const ask = async (question: string) => {
    if (busy) return
    setBusy(true)
    setQ(question)
    try {
      setAns(await api.post(`/orgs/${oid}/ask`, { assessment_id: aid, question }))
    } catch (e: any) {
      setAns({ answer: String(e.message ?? e), citations: [], missing: [] })
    } finally {
      setBusy(false)
    }
  }
  return (
    <div className="section">
      <div className="h">Ask about this</div>
      <div className="row">
        <input
          type="text"
          value={q}
          placeholder="e.g. Which payment flow is affected?"
          onChange={(e) => setQ(e.target.value)}
          onKeyDown={(e) => e.key === 'Enter' && !busy && !e.nativeEvent.isComposing && e.nativeEvent.keyCode !== 229 && q.trim() && ask(q.trim())}
          style={{ flex: 1 }}
        />
        <button className="btn sm" disabled={!q.trim() || busy} onClick={() => ask(q.trim())}>
          {busy ? <span className="spin" /> : 'Ask'}
        </button>
      </div>
      {!ans && !busy && (
        <div className="risk-sub" style={{ marginTop: 6 }}>
          {['Which payment flow is affected?', 'What is the worst case in dollars?', 'What exactly should we check first?'].map((x) => (
            <span key={x} className="tag" {...pressable(() => ask(x))}>
              {x}
            </span>
          ))}
        </div>
      )}
      {ans && (
        <div className="answer" style={{ marginTop: 8, maxHeight: 260 }}>
          <Markdown text={ans.answer ?? ''} />
          {ans.citations?.length > 0 && (
            <div className="risk-sub">
              {citationRanges(ans.citations).map((c) => (
                <span key={c.label} className="tag mono" style={{ color: 'var(--accent)' }} {...pressable(() => set({ fileView: { path: c.path, line: c.line } }))}>
                  {c.label}
                </span>
              ))}
            </div>
          )}
          {ans.missing?.length > 0 && <div className="muted" style={{ fontSize: 11, marginTop: 4 }}>Missing: {ans.missing.join('; ')}</div>}
        </div>
      )}
    </div>
  )
}

const REASONS = ['out-of-scope', 'control-covers', 'not-deployed', 'duplicate', 'unverified-source', 'accepted-risk']

function AssessmentDetail({ a }: { a: Assessment }) {
  const bundle = useStore((s) => s.bundle)!
  const push = useStore((s) => s.pushToast)
  const comp = bundle.org?.components.find((c) => c.id === a.component_id)
  const m = stateMeta[a.applicability]
  const reviewRuleOut = reviewedRuleOut(a)
  const [out, setOut] = useState<any>(null)
  const [busy, setBusy] = useState<string | null>(null)
  const [reason, setReason] = useState(REASONS[0])
  const oid = bundle.meta.id

  const act = async (type: string, extra: Record<string, any> = {}) => {
    setBusy(type)
    try {
      const r = await api.post<any>(`/orgs/${oid}/action`, { assessment_id: a.id, type, ...extra })
      setOut(r)
      if (type === 'watch') push('Live watch rules armed on the chain monitor', 'good')
    } catch (e: any) {
      push(e.message, 'bad')
    } finally {
      setBusy(null)
    }
  }
  const review = async (status: string) => {
    setBusy('review')
    try {
      // recorded under the signed-in person: the server knows who you are, the screen does not say it
      const changed = await api.post<{ undo_review?: number }>(`/orgs/${oid}/review`, { assessment_id: a.id, status, reason_code: status === 'ruled_out' ? reason : '' })
      await loadOrg(oid)
      push(status === 'clear' ? 'Review cleared' : `Recorded: ${stateMeta[status]?.label ?? status}`, 'good',
        changed.undo_review ? { label: 'Undo', run: async () => {
          await api.post(`/orgs/${oid}/review/undo`, { assessment_id: a.id, review: changed.undo_review })
          await loadOrg(oid)
        } } : undefined, 15000)
    } catch (e: any) {
      push(e.message, 'bad')
    } finally {
      setBusy(null)
    }
  }

  return (
    <>
      <div className="kicker">
        <span className="prio" style={{ ['--pc' as any]: priorityColor[a.priority], fontSize: 10 }}>
          {a.priority.toUpperCase()}
        </span>
        <a className="ref-link" {...pressable(() => openRef(parseRef(a.item_id, 'record')))}>{a.item_id}</a>{' '}
        {a.merged.length ? `+ ${a.merged.join(', ')}` : ''}
      </div>
      <h2>{a.title}</h2>
      <div className="risk-sub" style={{ marginBottom: 10 }}>
        <span className="tag comp" {...pressable(() => useStore.getState().set({ selection: { kind: 'component', id: a.component_id } }))}>
          {comp?.name ?? a.component_id}
        </span>
        {comp?.exposure && <span className="tag">{comp.exposure}</span>}
        <Detected t={a.timing} />
      </div>
      <div className="state-explain" style={{ ['--sc' as any]: m.color }}>
        <div>
          {reviewRuleOut ? <b>{reviewRuleOut}</b> : <><b>{m.label}.</b> {m.hint}</>}
          {a.downgrade_reason && !reviewRuleOut && <div style={{ marginTop: 4 }}>{a.downgrade_reason}</div>}
          {a.review && (
            <div style={{ marginTop: 4 }}>
              {reviewRuleOut
                ? <>Reviewed {utc(a.review.at)}</>
                : <>Reviewed by {byText(a.review.by)} · {a.review.reason_code || a.review.status} · {utc(a.review.at)}</>}
              {a.assessed && (a.assessed.applicability !== a.applicability || a.assessed.priority !== a.priority) && (
                <span className="muted">
                  {' '}
                  · the agent gave it {stateMeta[a.assessed.applicability]?.label ?? a.assessed.applicability} · {a.assessed.priority}
                </span>
              )}
            </div>
          )}
        </div>
      </div>
      <div className="axes" style={{ marginTop: 12 }}>
        <div className="axis">
          <div className="k">
            <span>NEEDS YOUR DECISION</span>
            <span className="mono">{a.user_need.toFixed(2)}</span>
          </div>
          <Bar v={a.user_need} color={priorityColor[a.priority]} />
        </div>
        <div className="axis">
          <div className="k">
            <span>IMPORTANT IN GENERAL</span>
            <span className="mono">{a.general_importance.toFixed(2)}</span>
          </div>
          <Bar v={a.general_importance} color="#8fa3c8" />
        </div>
      </div>
      {a.priority !== 'downgraded' && <ActByBasis a={a.act_by} />}
      <Ladder oid={oid} kind="assessment" id={a.id} onAct={act} />
      <div className="section">
        <div className="h">Why it applies to you</div>
        <ul className="because" style={{ ['--pc' as any]: priorityColor[a.priority] }}>
          {a.because.map((b, i) => (
            <li key={i}>
              <Linked text={b} />
            </li>
          ))}
        </ul>
      </div>
      <div className="section">
        <div className="h">Evidence</div>
        {!!a.sources_removed?.length && (
          <div className="unfound" role="note">
            Source removed: {a.sources_removed.join(', ')}. This finding stays as the last analysis gave it; analyze again
            to see it without {a.sources_removed.length === 1 ? 'that file' : 'those files'}.
          </div>
        )}
        <EvidenceList ev={a.evidence} />
      </div>
      {a.unconfirmed.length > 0 && (
        <div className="section">
          <div className="h">Still unconfirmed</div>
          <ul className="unknowns">
            {a.unconfirmed.map((u, i) => (
              <li key={i}>{u}</li>
            ))}
          </ul>
        </div>
      )}
      <div className="section">
        <div className="h">Decision</div>
        <div style={{ fontSize: 12.5 }}>
          <Linked text={a.decision} />
        </div>
        <div className="muted" style={{ fontSize: 11.5, marginTop: 3 }}>
          Ask: {a.whom_to_ask}
        </div>
      </div>
      <div className="section">
        <div className="h">Countermeasures</div>
        <div className="actions">
          {a.actions
            .filter((x) => x.type !== 'request')
            .map((x, i) => (
              <button key={i} className="btn sm" disabled={!!busy} onClick={() => act(x.type, { pin: x.pin })}>
                {busy === x.type ? <span className="spin" /> : null}
                {x.label}
              </button>
            ))}
        </div>
        {out && <Output out={out} onClose={() => setOut(null)} />}
      </div>
      <AskBox oid={oid} aid={a.id} />
      <div className="section">
        <div className="h">Your review</div>
        <div className="review">
          <button className="btn sm" disabled={!!busy} onClick={() => review('confirmed')}>
            Confirm applies
          </button>
          <select value={reason} onChange={(e) => setReason(e.target.value)} style={{ padding: '5px 8px', fontSize: 11.5 }}>
            {REASONS.map((r) => (
              <option key={r}>{r}</option>
            ))}
          </select>
          <button className="btn sm" disabled={!!busy} onClick={() => review('ruled_out')}>
            Rule out
          </button>
          <button className="btn sm" disabled={!!busy} onClick={() => review('insufficient')}>
            Need info
          </button>
          {a.review && (
            <button className="btn sm ghost" disabled={!!busy} onClick={() => review('clear')}>
              Clear
            </button>
          )}
        </div>
      </div>
      <History oid={oid} subject="finding" id={a.id} version={`${a.review?.at ?? ''}|${a.applicability}|${a.priority}|${a.act_by?.label ?? ''}`} />
      {namesRecord(a.item_id) && <Provenance id={a.item_id} />}
    </>
  )
}

function OrgGraph({ oid, cid }: { oid: string; cid: string }) {
  const set = useStore((s) => s.set)
  const name = useStore((s) => s.installation?.platform?.name)
  const graphLocation = name ? ` in ${name}` : ''
  const [g, setG] = useState<any>(null)
  useEffect(() => {
    setG(null)
    api.get(`/orgs/${oid}/graph/${encodeURIComponent(cid)}`).then(setG).catch((e) => setG({ error: String(e.message ?? e) }))
  }, [oid, cid])
  if (!g) return <div className="muted" style={{ fontSize: 11.5, marginTop: 8 }}>Reading your private graph{graphLocation}…</div>
  if (g.error) return <div className="mp-err">Relations · {g.error}</div>
  if (!g.in_graph)
    return <div className="muted" style={{ fontSize: 11.5, marginTop: 8 }}>The analysis that names this entry has yet to be written to your private graph{graphLocation}.</div>
  return (
    <div className="section">
      <div className="h">Relations · your private provenance graph{graphLocation}</div>
      {g.relations.map((r: any, i: number) => (
        <div key={i} className="ev" {...pressable(
          r.entity ? () => set({ selection: { kind: 'cluster', id: r.entity } })
            : r.control ? () => set({ controlOpen: r.control })
            : r.category === 'COMPONENT_OF' ? () => set({ selection: { kind: 'component', id: '__org' } }) : null)}>
          <div className="ref">
            <span className="muted" style={{ minWidth: 92, display: 'inline-block' }}>
              {r.category === 'COMPONENT_OF' ? 'part of' : (r.labels ?? []).join(' · ')}
            </span>
            <span>{r.name}</span>
          </div>
          {!!r.evidence?.length && (
            <div className="cites" style={{ display: 'flex', flexWrap: 'wrap', gap: 4, marginTop: 3 }}>
              {r.evidence.slice(0, 3).map((e: string) => {
                const m = /^(.*?):(\d+)/.exec(e)
                const gone = m ? removedFile(m[1]) : null
                return (
                  <span key={e} className="tag mono" style={{ fontSize: 10.5 }} title={gone ? removedText(gone) : undefined}
                    {...pressable(m && ((ev) => (ev.stopPropagation(), set({ fileView: { path: m[1], line: Number(m[2]) } }))))}>
                    {e}
                    {gone ? ' · source removed' : ''}
                  </span>
                )
              })}
            </div>
          )}
        </div>
      ))}
      <div className="muted mono" style={{ fontSize: 10.5, marginTop: 6 }}>
        {g.graph} · shared with no one
      </div>
    </div>
  )
}

function ComponentDetail({ id }: { id: string }) {
  const bundle = useStore((s) => s.bundle)
  const set = useStore((s) => s.set)
  const clusters = useStore((s) => s.clusters)
  if (!bundle?.org) return null
  if (id === '__org') {
    const o = bundle.org
    return (
      <>
        <div className="kicker">Your organization</div>
        <h2>{o.name}</h2>
        <div className="muted" style={{ fontSize: 12 }}>
          version {o.version} · {count(o.files.length, 'file')} · {count(o.components.length, 'component')} · {count(o.dependencies.length, 'dependency', 'dependencies')}
        </div>
        <div className="section">
          <div className="h">Components</div>
          {o.components.map((c) => (
            <div key={c.id} className="ev" {...pressable(() => set({ selection: { kind: 'component', id: c.id } }))}>
              <div className="ref">
                <span>{c.name}</span>
                <span className="o">{c.exposure}</span>
              </div>
            </div>
          ))}
        </div>
      </>
    )
  }
  const c = bundle.org.components.find((x) => x.id === id)
  if (!c) return null
  const nm = (t: string) => clusters.find((x) => x.id === t)?.name ?? t.replace('ext:', '')
  const its = bundle.triage?.assessments.filter((a) => a.component_id === id) ?? []
  return (
    <>
      <div className="kicker">Component · {c.kind} · origin {c.origin}</div>
      <h2>{c.name}</h2>
      {c.description && <p style={{ color: 'var(--text2)', fontSize: 12.5, margin: '4px 0 8px' }}>{c.description}</p>}
      <div className="risk-sub">
        <span className="tag">{c.exposure}</span>
        {c.value_at_risk_usd ? <span className="tag comp">{fmtUsd(c.value_at_risk_usd)}</span> : null}
        {c.value_basis && <Basis s={c.value_basis.status} title={c.value_basis.ref ?? c.value_basis.note} />}
        {c.irreversible && <span className="tag">irreversible</span>}
        {c.owner && <span className="tag">owner: {c.owner}</span>}
      </div>
      {its.length > 0 && (
        <div className="section">
          <div className="h">Risks on this component</div>
          {its.map((a) => (
            <div key={a.id} className="ev" {...pressable(() => set({ selection: { kind: 'assessment', id: a.id } }))}>
              <div className="ref">
                <span style={{ color: priorityColor[a.priority] }}>
                  {a.priority} · {a.title.slice(0, 54)}
                </span>
                <StateTag s={a.applicability} />
              </div>
            </div>
          ))}
        </div>
      )}
      <OrgGraph oid={bundle.meta.id} cid={c.id} />
      <div className="section">
        <div className="h">Depends on, and how we know</div>
        {bundle.org.dependencies
          .filter((d) => d.component === c.id)
          .map((d) => (
            <div key={d.target} className="ev" {...pressable(() => set({ selection: { kind: 'cluster', id: d.target } }))}>
              <div className="ref" style={{ alignItems: 'center' }}>
                <span>
                  {nm(d.target)} · {d.relation}
                </span>
                <Basis s={d.support ?? 'inferred'} title={d.support_note} />
              </div>
              {d.support_note && <pre>{d.support_note}</pre>}
            </div>
          ))}
        {!c.depends_on.length && <span className="muted">none found</span>}
      </div>
      {c.controls.length > 0 && (
        <div className="section">
          <div className="h">Controls on record</div>
          {c.controls.map((x, i) => (
            <div key={i} style={{ marginBottom: 6 }}>
              <div style={{ fontSize: 12, color: 'var(--good)' }}>✓ {x.name}</div>
              <EvidenceList ev={x.evidence.slice(0, 1)} />
            </div>
          ))}
        </div>
      )}
      {c.packages.length > 0 && (
        <div className="section">
          <div className="h">Packages</div>
          <div className="mono" style={{ fontSize: 11, color: 'var(--text2)', columns: 2 }}>
            {c.packages.map((p, i) => (
              <div key={i} className={p.file ? 'pkg-link' : undefined} title={p.file ? `read from ${p.file}` : undefined}
                {...pressable(p.file && (() => set({ fileView: { path: p.file! } })))}>
                {p.name}@{p.version ?? p.spec}
                {p.locked ? ' 🔒' : ''}
              </div>
            ))}
          </div>
        </div>
      )}
      {c.unknowns.length > 0 && (
        <div className="section">
          <div className="h">Unknowns</div>
          <ul className="unknowns">
            {c.unknowns.map((u, i) => (
              <li key={i}>{u}</li>
            ))}
          </ul>
        </div>
      )}
      {c.evidence.length > 0 && (
        <div className="section">
          <div className="h">Facts with evidence</div>
          <EvidenceList ev={c.evidence.slice(0, 6)} />
        </div>
      )}
    </>
  )
}

function ClusterDetail({ id }: { id: string }) {
  const clusters = useStore((s) => s.clusters)
  const categories = useStore((s) => s.categories)
  const flows = useStore((s) => s.flows)
  const items = useStore((s) => s.items)
  const bundle = useStore((s) => s.bundle)
  const community = useStore((s) => s.community)
  const set = useStore((s) => s.set)
  const c = clusters.find((x) => x.id === id)
  const stats = useMemo(() => {
    const mine = flows.filter((f) => f.src === id || f.dst === id)
    const inn = mine.filter((f) => f.dst === id && f.src !== id).reduce((a, f) => a + f.usd, 0)
    const out = mine.filter((f) => f.src === id && f.dst !== id).reduce((a, f) => a + f.usd, 0)
    return { n: mine.length, inn, out, top: mine.slice().sort((a, b) => b.usd - a.usd).slice(0, 5) }
  }, [flows, id])
  // a dependency outside the catalog (ext:...) or one the catalog no longer lists has a card of its own
  if (!c) return <DependencyDetail id={id} />
  const cat = categories[c.category]
  const nm = (t: string) => clusters.find((x) => x.id === t)?.name ?? t
  const threats = items.filter((i) => i.targets.includes(id))
  const deps = bundle?.org?.components.filter((x) => x.depends_on.includes(id)) ?? []
  const members = community?.members.filter((m) => m.depends_on.includes(id)) ?? []
  return (
    <>
      <div className="kicker" style={{ color: cat?.color }}>
        {cat?.name} · {c.layer === 'orbit' ? 'off-chain service' : `${c.addressCount} labelled addresses`}
      </div>
      <h2>{c.name}</h2>
      {c.layer === 'chain' && (
        <div className="stats" style={{ marginTop: 8 }}>
          <div className="stat">
            <div className="v">{fmtUsd(stats.inn)}</div>
            <div className="k">in · 15 min</div>
          </div>
          <div className="stat">
            <div className="v">{fmtUsd(stats.out)}</div>
            <div className="k">out · 15 min</div>
          </div>
        </div>
      )}
      {stats.top.length > 0 && (
        <div className="section">
          <div className="h">Largest flows</div>
          {stats.top.map((f) => (
            <a key={f.id} className="ev" style={{ display: 'block' }} href={`https://etherscan.io/tx/${f.tx}`} target="_blank" rel="noreferrer">
              <div className="ref">
                <span>
                  {fmtUsd(f.usd)} {f.asset} · {nm(f.src)} → {nm(f.dst)}
                </span>
                <span className="o">#{f.block}</span>
              </div>
            </a>
          ))}
        </div>
      )}
      {deps.length > 0 && (
        <div className="section">
          <div className="h">Your components that depend on it</div>
          <div className="risk-sub">
            {deps.map((d) => (
              <span key={d.id} className="tag comp" {...pressable(() => set({ selection: { kind: 'component', id: d.id } }))}>
                {d.name}
              </span>
            ))}
          </div>
        </div>
      )}
      {threats.length > 0 && (
        <div className="section">
          <div className="h">Known incidents & intel</div>
          {threats.slice(0, 6).map((t) => (
            <div key={t.id} className="ev" {...pressable(() => set({ selection: { kind: 'item', id: t.id } }))}>
              <div className="ref">
                <span style={{ color: '#ffb3c6' }}>{t.title}</span>
                <span className="o">{t.date ?? ''}</span>
              </div>
            </div>
          ))}
        </div>
      )}
      {members.length > 0 && (
        <div className="section">
          <div className="h">Community members depending on it</div>
          <div className="risk-sub">
            {members.map((m) => (
              <span key={m.id} className="tag" style={{ color: 'var(--community)' }} {...pressable(() => set({ selection: { kind: 'member', id: m.id } }))}>
                {m.name} {m.sample && <span className="sample-badge">sample</span>}
              </span>
            ))}
          </div>
        </div>
      )}
    </>
  )
}

function ItemDetail({ id }: { id: string }) {
  const items = useStore((s) => s.items)
  const classes = useStore((s) => s.classes)
  const set = useStore((s) => s.set)
  // incident classes (INC:...) are listed apart from the records
  const it: ItemBrief | undefined = items.find((x) => x.id === id) ?? classes.find((x) => x.id === id)
  if (!it)
    return (
      <>
        <div className="kicker">Item</div>
        <h2>{id}</h2>
        <Provenance id={id} />
      </>
    )
  return (
    <>
      <div className="kicker" style={{ color: '#ff8fae' }}>
        {it.kind} {it.date ? `· ${it.date}` : ''} {it.lossUsd ? `· ${fmtUsd(it.lossUsd)} lost` : ''}
      </div>
      <h2>{it.title}</h2>
      <p style={{ color: 'var(--text2)', fontSize: 12.5 }}>{it.summary}</p>
      {it.kind === 'finding' && (
        <div className="section">
          <div className="h">Verification</div>
          <div style={{ fontSize: 12 }}>
            {it.stats?.withdrawal ? <b>{it.stats.withdrawal.superseded_by ? 'Superseded' : 'Withdrawn'} — kept for history, no longer an answer.</b> : <VerifiedTag v={it.stats?.verification} />}{' '}
            <span className="muted">
              {it.stats?.verification?.status === 'verified'
                ? `its verifier was on the community's trusted verifier list for it when it was published${it.stats.verification.basis ? ` (${it.stats.verification.basis})` : ''}`
                : `${it.stats?.verification?.why ?? 'no verdict was kept with it'}: not counted by the community's list; read it as its provider's own result`}
            </span>
          </div>
        </div>
      )}
      {it.stats?.attributions && (
        <div className="section">
          <div className="h">Attributions</div>
          {it.stats.attributions.map((a: any, i: number) => (
            <div key={i} style={{ fontSize: 12, marginBottom: 4 }}>
              {a.incident}:{' '}
              <a href={a.url} target="_blank" rel="noreferrer">
                {a.source}
              </a>
            </div>
          ))}
        </div>
      )}
      {it.kind === 'actor' && it.related.length > 0 && (
        <div className="section">
          <div className="h">Linked incidents</div>
          {it.related.map((r) => (
            <div key={r} className="ev" {...pressable(() => set({ selection: { kind: 'item', id: r } }))}>
              <div className="ref">
                <span>{items.find((x) => x.id === r)?.title ?? r}</span>
              </div>
            </div>
          ))}
        </div>
      )}
      {it.addressCount > 0 && <div className="muted" style={{ fontSize: 11.5, marginTop: 8 }}>{it.addressCount} addresses are watched live on the chain monitor.</div>}
      <Provenance id={id} />
    </>
  )
}

function MemberDetail({ id }: { id: string }) {
  const community = useStore((s) => s.community)
  const clusters = useStore((s) => s.clusters)
  const set = useStore((s) => s.set)
  const m = community?.members.find((x) => x.id === id)
  if (!m) return null
  const reqs = community?.needs.filter((n) => n.requesters.some((d) => d.from === id) || (m?.interests ?? []).includes(n.target)) ?? []
  const nm = (t: string) => clusters.find((x) => x.id === t)?.name ?? t
  return (
    <>
      <div className="kicker" style={{ color: 'var(--community)' }}>
        Community member · TLP:{m.tlp} {m.sample && <span className="sample-badge">sample</span>}
      </div>
      <h2>{m.name}</h2>
      <div className="muted">{m.kind}</div>
      <div className="section">
        <div className="h">Shared dependency summary</div>
        <div className="risk-sub">
          {m.depends_on.map((t) => (
            <span key={t} className="tag" {...pressable(() => set({ selection: { kind: 'cluster', id: t } }))}>
              {nm(t)}
            </span>
          ))}
        </div>
      </div>
      {reqs.length > 0 && (
        <div className="section">
          <div className="h">{m.role === 'supervisor' ? 'Needs it has signalled' : 'Information needs disclosed'}</div>
          {reqs.map((r) => (
            <div key={r.id} style={{ fontSize: 12, marginBottom: 4 }}>
              <a className="ref-link" {...pressable(() => openRef(parseRef(`NEED:${r.id}`)))}>{r.title}</a> ·{' '}
              <span className="mono">{r.requesters.length} organization(s) need it</span> · {r.status}
            </div>
          ))}
        </div>
      )}
    </>
  )
}
