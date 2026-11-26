import { useEffect, useState, useSyncExternalStore } from 'react'
import { api } from '../api'
import { useStore } from '../store'
import { loadFailed } from '../loads'
import { LiveText } from './LiveText'
import { BasisRow, Linked, type Basis } from './Refs'
import { pressable } from './pressable'
import { Detected } from './Speed'
import { History } from './History'
import { SignOff, type SignOffInfo } from './SignOff'
import { approvalText, byText, utc } from '../decided'
import { openShare } from '../navigate'
import type { By, Timing } from '../types'
import { stepWords } from '../steps'
import { modelName } from '../modelNames'
import { isMockReply, MockReply } from './MockReply'
import { useAsk } from './Ask'
import { realControls } from '../realControls'

// stable empty values: a selector that returns a new [] every time re-renders forever
const NO_STEPS: any[] = []

export type Control = {
  id: string
  name: string
  kind?: string
  components?: string[]
  steps?: { where?: string; as?: string; do?: string; check?: string; basis?: Basis[] }[]
  who?: string
  approval?: string
  time_to_effect?: string
  reversible?: boolean
  undo?: string
  breaks?: string
  missing?: string[]
  evidence?: string[]
  evidence_checked?: Basis[]
  basis?: Partial<Record<'who' | 'approval' | 'time_to_effect' | 'reversible' | 'undo' | 'breaks', Basis[]>>
  // what its files say it needs before it runs, as the approval shows it
  signoff?: SignOffInfo
}
export type Incident = {
  id: string
  at: string
  ts: number
  event: {
    kind?: string
    title: string
    detail?: string
    target?: string
    drill?: boolean
    source?: string
    record?: string
    block?: number
    flow?: { tx?: string; asset?: string; usd?: number; to?: string }
    flows?: { tx?: string; asset?: string; usd?: number; to?: string; dst?: string }[]
    rule?: { outflow_usd?: number; recent_per_block_usd?: number; fires_when?: string }
    // a record matched against the organization's files without a model (the fast path), and how fast
    matches?: { kind: string; strength: string; what: string; ref?: string | null; component?: string | null; detail: string }[]
    timing?: Timing
  }
  status: 'analyzing' | 'ready' | 'error' | 'resolved'
  stage?: string | null
  plan?: {
    severity: 'act-now' | 'watch' | 'no-action'
    headline?: string
    situation?: string
    situation_basis?: Basis[]
    affects?: string[]
    actions?: {
      control: string | null
      order?: number
      what?: string
      where?: string
      as?: string
      do?: string
      check?: string
      by?: string
      why_now?: string
      effect?: string
      if_not?: string
      basis?: Basis[]
    }[]
    watch?: string[]
    not_now?: { control: string; why: string; what?: string; basis?: Basis[] }[]
  } | null
  // each with who approved it and the sign-off they confirmed
  executions?: { control: string; name?: string; at: string; status: string; artifact: any; note?: string; approved_by?: By;
    signoff?: Partial<SignOffInfo> }[]
  reported_by?: By
  // who resolved it and when (gone once it is reopened; the history keeps both)
  resolved_by?: By
  resolved_at?: string
  seconds?: number
  llm?: string
  // why its plan could not be decided, how many attempts failed, and when it is decided again by itself (none: a refusal,
  // or after the last automatic retry); a refusal the backend gave names its code, a pause its session
  error?: string | null
  attempts?: number
  retry?: { at: string; ts: number; attempt: number; of: number } | null
  code?: string
  session?: string | null
  resolveInPlatform?: boolean | null
}
export type IncidentData = {
  items: Incident[]
  controls: { at: string; llm?: string; controls: Control[] } | null
  // a drill's readable name (for its button) and the event it rehearses
  drills: Record<string, { title: string; name?: string }>
}
type Data = IncidentData

export async function loadIncidents(oid: string) {
  const d = await api.get<Data>(`/orgs/${oid}/incidents`)
  useStore.getState().set({ incidents: d })
  return d
}

/** For a plan that could not be decided: when it is decided again by itself, or that it is not. */
function nextTry(x: Incident, platform: string): string {
  if (x.retry) return `Orrery decides it again by itself at ${utc(x.retry.at)} (attempt ${x.retry.attempt} of ${x.retry.of}).`
  if (x.resolveInPlatform) return `Resolve it in ${platform}, signed in for this organization, then decide it again or resolve it.`
  return 'It is not decided again by itself: decide it again or resolve it.'
}

function ago(ts: number, now: number) {
  const s = Math.max(0, Math.round(now / 1000 - ts))
  return s < 60 ? `${s}s ago` : s < 3600 ? `${Math.floor(s / 60)}m ${s % 60}s ago` : `${Math.floor(s / 3600)}h ago`
}

// One one-second clock for every incident age on screen (the top-bar pill, the RIGHT NOW tile and the
// open incident's detail). They read the same instant, so they show the same elapsed time.
let clockNow = Date.now()
let clockTimer: ReturnType<typeof setInterval> | undefined
const clockListeners = new Set<() => void>()
function subscribeClock(listener: () => void) {
  if (!clockListeners.size) {
    clockNow = Date.now()
    clockTimer = setInterval(() => {
      clockNow = Date.now()
      clockListeners.forEach((l) => l())
    }, 1000)
  }
  clockListeners.add(listener)
  return () => {
    clockListeners.delete(listener)
    if (!clockListeners.size) clearInterval(clockTimer)
  }
}
function clockSnapshot() {
  // with no clock running the value is read afresh (kept stable within a render, as React requires)
  if (!clockListeners.size && Math.abs(Date.now() - clockNow) > 250) clockNow = Date.now()
  return clockNow
}
function useClock() {
  return useSyncExternalStore(subscribeClock, clockSnapshot)
}

/** The first line, in the top bar: an incident that may already be hurting the organization, or that
 *  none is open. It sits clear of the map; the panel on the right leads with the same incident. */
export function IncidentPill() {
  const mode = useStore((s) => s.mode)
  const oid = useStore((s) => s.orgId)
  const triage = useStore((s) => s.bundle?.triage)
  const data = useStore((s) => s.incidents)
  const set = useStore((s) => s.set)
  const now = useClock()
  if (mode !== 'use' || !oid || !triage) return null
  const open = (data?.items ?? []).filter((x) => x.status !== 'resolved')
  const top = open[0]
  if (!top)
    return (
      <span className="incident-pill idle">
        <span className="dot live" /> No open incident
      </span>
    )
  const plan = isMockReply(top.llm) ? null : top.plan
  return (
    <button
      className={`incident-pill ${plan?.severity ?? 'analyzing'} ${top.event.drill ? 'drill' : ''}`}
      onClick={() => set({ incidentOpen: top.id })}
      title={plan?.headline ?? top.event.title}
    >
      <span className="pulse" />
      <b>
        {top.status === 'analyzing'
          ? 'Responding…'
          : plan?.severity === 'act-now'
            ? 'ACT NOW'
            : plan?.severity === 'watch'
              ? 'WATCH'
              : top.status === 'error' && !plan
                ? 'NO PLAN YET'
                : 'INCIDENT'}
      </b>
      <span className="t">{plan?.headline ?? top.event.title}</span>
      <span className="muted">
        {ago(top.ts, now)}
        {open.length > 1 ? ` · +${open.length - 1} more` : ''}
      </span>
    </button>
  )
}

/** Loads the organization's incidents and shows the one opened. */
export function IncidentHost() {
  const mode = useStore((s) => s.mode)
  const oid = useStore((s) => s.orgId)
  const openId = useStore((s) => s.incidentOpen)
  const set = useStore((s) => s.set)
  useEffect(() => {
    if (oid && mode === 'use') loadIncidents(oid).catch(loadFailed('your incidents'))
  }, [oid, mode])
  if (!openId) return null
  return (
    <IncidentPanel
      id={openId}
      onClose={() => set({ incidentOpen: null })}
      onShow={() => set({ incidentOpen: null, selection: { kind: 'incident', id: openId } })}
    />
  )
}

/** The top of the organization's view: what is happening right now, and what the team can run
 *  in minutes. The findings, ordered by when to act, come after it. */
export function NowSection() {
  const platform = useStore((s) => s.installation?.platform?.name) || 'the platform'
  const chain = useStore((s) => s.status)
  const chainError = chain?.error
  const chainRead = Boolean(chain?.lastBlockTime) && !chainError
  const oid = useStore((s) => s.orgId)
  const data = useStore((s) => s.incidents)
  const set = useStore((s) => s.set)
  const push = useStore((s) => s.pushToast)
  const [ask, asking] = useAsk()
  const now = useClock()
  const open = (data?.items ?? []).filter((x) => x.status !== 'resolved')
  // only controls an agent read from the files: a scripted set is neither counted nor named here
  const controls = realControls(data?.controls)
  const ctl = new Map(controls.map((c) => [c.id, c]))
  // one form in the page, both questions in it: Cancel opens nothing
  const report = async () => {
    const answer = await ask({ question: 'Report an incident', action: 'Report', fields: [
      { name: 'title', label: 'What is happening? (one line)', required: true },
      { name: 'detail', label: 'What do you see? Times, addresses, systems (optional)' },
    ] })
    if (!answer) return
    const { title, detail } = answer
    try {
      await api.post(`/orgs/${oid}/incidents`, { title, detail })
      push('Incident opened: your agent is deciding what to do, and what to tell the others', 'warn')
    } catch (e: any) {
      push(e.message, 'bad')
    }
  }
  const top = open[0]
  if (top) {
    const first = top.plan?.actions?.[0]
    const c = first?.control ? ctl.get(first.control) : undefined
    // a step of the agent's own (not a prepared control) carries its own where / as / do
    const s = c?.steps?.[0] ?? (first && !first.control ? { where: first.where, as: first.as, do: first.do } : undefined)
    const sev = top.status === 'analyzing' ? 'analyzing' : top.status === 'error' && !top.plan ? 'error' : (top.plan?.severity ?? 'analyzing')
    return (
      <div className={`now-card ${sev} ${top.event.drill ? 'drill' : ''}`} {...pressable(() => set({ incidentOpen: top.id }))}>
        <MockReply model={top.llm} />
        <div className="nc-h">
          <span className="pulse" />
          <b>
            {sev === 'act-now' ? 'ACT NOW' : sev === 'watch' ? 'WATCH' : sev === 'no-action' ? 'NO ACTION' : sev === 'error' ? 'NO PLAN YET' : 'RESPONDING'}
          </b>
          <span className="muted">
            {top.event.drill ? 'drill · ' : ''}
            {ago(top.ts, now)}
            {open.length > 1 ? ` · +${open.length - 1} more` : ''}
          </span>
        </div>
        <div className="nc-t">{top.plan?.headline ?? top.event.title}</div>
        <Detected t={top.event.timing} className="block" />
        {top.status === 'analyzing' && (
          <div className="nc-s">
            <span className="spin" /> {top.stage ?? 'deciding'}…
          </div>
        )}
        {top.status === 'error' && !top.plan && (
          <div className="nc-s">
            No plan: {(top.error ?? 'its plan could not be decided').replace(/\.$/, '')}. {nextTry(top, platform)}
          </div>
        )}
        {first && (
          <div className="nc-first">
            <div className="k">First action{first.by ? ` · by ${first.by}` : ''}</div>
            <div className="v">
              {c?.name ?? first.what}
              {c?.time_to_effect && <span className="tte"> · {c.time_to_effect}</span>}
            </div>
            <BasisRow list={(first.basis ?? []).slice(0, 3)} facts={false} />
            {s && (
              <div className="nc-step">
                {s.as && <b>{s.as}</b>}
                {s.where && <> @ {s.where}</>}
                {s.do && (
                  <>
                    : <code>{s.do}</code>
                  </>
                )}
              </div>
            )}
          </div>
        )}
        {top.status === 'ready' && (
          <button className="btn sm nc-go">Open · {top.plan?.actions?.length ?? 0} action(s) ready to approve and run</button>
        )}
        <div className="nc-drills">
          <button className="linkish" onClick={(e) => (e.stopPropagation(), report())}>
            Report another incident
          </button>
          {asking}
        </div>
        <ResolvedIncidents />
      </div>
    )
  }
  const missing = controls.reduce((n, c) => n + (c.missing?.length ?? 0), 0)
  const ready = controls.filter((c) => !c.missing?.length).length
  const drill = async (k: string) => {
    try {
      await api.post(`/orgs/${oid}/drill`, { scenario: k })
      push('Drill started — labelled as a drill everywhere', 'warn')
    } catch (e: any) {
      push(e.message, 'bad')
    }
  }
  return (
    <div className="now-card idle">
      <div className="nc-h">
        <span className={`dot ${chainError ? 'bad' : chainRead ? 'live' : 'warn'}`} /> <b>RIGHT NOW</b>
        <span className="muted">
          {chainError
            ? `no open incident · the chain monitor reports an error: ${chainError.replace(/\.$/, '')}`
            : chainRead
              ? 'no open incident · watching the chain and the shared records'
              : 'no open incident · waiting for the chain monitor'}
        </span>
      </div>
      {controls.length ? (
        <div className="nc-ready">
          {/* ready to run: every detail its files must give is there; how fast each takes effect is on its chip, as stated */}
          <div>
            {!ready ? (
              <>
                <b>{controls.length}</b> response control{controls.length === 1 ? '' : 's'} on record · none can run yet:{' '}
                <b className="warn">{missing}</b> detail{missing === 1 ? '' : 's'} still missing
              </>
            ) : (
              <>
                <b>{ready === controls.length ? ready : `${ready} of ${controls.length}`}</b> response control
                {controls.length === 1 ? '' : 's'} ready to run
                {missing ? (
                  <>
                    {' '}
                    · <b className="warn">{missing}</b> detail{missing === 1 ? '' : 's'} still missing before the other
                    {controls.length - ready === 1 ? '' : 's'} can run
                  </>
                ) : null}
              </>
            )}
          </div>
          <div className="nc-list">
            {controls.slice(0, 4).map((c) => (
              <span
                key={c.id}
                className={`nc-chip ${c.missing?.length ? 'gap' : ''}`}
                title={(c.missing ?? []).join('\n') || 'open: what it does and the lines it comes from'}
                {...pressable((e) => {
                  e.stopPropagation()
                  set({ controlOpen: c.id })
                })}
              >
                {c.name}
                {c.time_to_effect ? ` · ${c.time_to_effect}` : ''}
              </span>
            ))}
          </div>
        </div>
      ) : (
        <div className="nc-ready muted">
          {data?.controls && isMockReply(data.controls.llm)
            ? 'No response controls on record: reading them from your files needs an agent.'
            : 'No response controls on record yet: the agent reads them from your runbook and contracts after the analysis.'}
        </div>
      )}
      <div className="nc-drills">
        <button className="btn sm" onClick={report}>
          Report an incident
        </button>
        {asking}
      </div>
      <ResolvedIncidents />
      {Object.keys(data?.drills ?? {}).length > 0 && (
        <div className="nc-drills">
          Rehearse:{' '}
          {Object.entries(data?.drills ?? {}).map(([k, d]) => (
            <button key={k} className="linkish" onClick={() => drill(k)} title={d.title}>
              {d.name ?? k.replace(/-/g, ' ')}
            </button>
          ))}
        </div>
      )}
    </div>
  )
}

/** The incidents the team resolved, each opening as it stood, where it can be reopened. */
function ResolvedIncidents() {
  const data = useStore((s) => s.incidents)
  const set = useStore((s) => s.set)
  const [open, setOpen] = useState(false)
  const done = (data?.items ?? []).filter((x) => x.status === 'resolved')
  if (!done.length) return null
  return (
    <div className="nc-drills" onClick={(e) => e.stopPropagation()}>
      <button className="linkish" aria-expanded={open} onClick={() => setOpen((v) => !v)}>
        Resolved · {done.length}
      </button>
      {open && (
        <ul className="ip-list">
          {done.map((x) => (
            <li key={x.id}>
              <button className="linkish" onClick={() => set({ incidentOpen: x.id })}>
                {x.event.drill ? 'drill · ' : ''}
                {x.plan?.headline ?? x.event.title}
              </button>
              <span className="muted">
                {' '}· resolved by {byText(x.resolved_by)}{x.resolved_at ? `, ${utc(x.resolved_at)}` : ''}
              </span>
            </li>
          ))}
        </ul>
      )}
    </div>
  )
}

/** Where a capability's parts come from, in one row (open the capability for each part's own sources). */
function CapabilitySources({ c }: { c: Control }) {
  const set = useStore((s) => s.set)
  const parts = Object.values(c.basis ?? {}).flat().filter(Boolean) as Basis[]
  const list = parts.length ? parts : (c.evidence_checked ?? c.evidence ?? [])
  if (!list.length) return null
  const seen = new Set<string>()
  const uniq = (list as (Basis | string)[]).filter((b) => {
    const r = typeof b === 'string' ? b : b.ref
    if (seen.has(r)) return false
    seen.add(r)
    return true
  })
  return (
    <div className="cap-src">
      <BasisRow list={uniq} label="Capability from" facts={false} />
      <button className="linkish" onClick={() => set({ controlOpen: c.id })}>
        each part's source
      </button>
    </div>
  )
}

/** The other open incidents, to switch between them. */
function OpenIncidents({ current }: { current: string }) {
  const data = useStore((s) => s.incidents)
  const set = useStore((s) => s.set)
  const open = (data?.items ?? []).filter((x) => x.status !== 'resolved')
  if (open.length < 2) return null
  return (
    <div className="ip-switch">
      {open.map((x) => {
        const plan = isMockReply(x.llm) ? null : x.plan
        const title = plan?.headline ?? x.event.title
        return (
          <button
            key={x.id}
            className={`ip-tab ${x.id === current ? 'on' : ''} ${plan?.severity ?? 'analyzing'} ${x.event.drill ? 'drill' : ''}`}
            onClick={() => set({ incidentOpen: x.id })}
            title={title}
          >
            {x.event.drill ? 'drill · ' : ''}
            {title.slice(0, 48)}
          </button>
        )
      })}
    </div>
  )
}

/** What fired: the chain event's transactions and block, and the rule, each opening its source. */
function EventGrounds({ ev }: { ev: Incident['event'] }) {
  const flows = [...(ev.flow ? [ev.flow] : []), ...(ev.flows ?? [])].filter((f) => f.tx)
  if (!flows.length && !ev.rule && !ev.block && !ev.record) return null
  const usd = (v?: number) => (v == null ? '?' : v >= 1e6 ? `$${(v / 1e6).toFixed(1)}M` : `$${Math.round(v).toLocaleString()}`)
  return (
    <div className="ev-grounds">
      <span className="br-k">What fired</span>
      {ev.rule && (
        <span className="muted">
          {usd(ev.rule.outflow_usd)} out in one block, against {usd(ev.rule.recent_per_block_usd)} per block recently ({ev.rule.fires_when})
        </span>
      )}
      <BasisRow
        label=""
        list={[
          ...(ev.block ? [{ ref: `block ${ev.block}`, kind: 'block' }] : []),
          ...flows.map((f) => ({ ref: f.tx!, kind: 'tx', fact: `${f.asset ?? ''} ${usd(f.usd)}`.trim() })),
          ...(ev.record ? [{ ref: ev.record, kind: 'record' }] : []),
        ]}
      />
    </div>
  )
}

function IncidentPanel({ id, onClose, onShow }: { id: string; onClose: () => void; onShow: () => void }) {
  const platform = useStore((s) => s.installation?.platform?.name) || 'the platform'
  const oid = useStore((s) => s.orgId)!
  const data = useStore((s) => s.incidents)
  const steps = useStore((s) => s.incidentSteps[id] ?? NO_STEPS)
  const set = useStore((s) => s.set)
  const push = useStore((s) => s.pushToast)
  const now = useClock()
  const [busy, setBusy] = useState<string | null>(null)
  // the step whose approval is open: its stated sign-off, confirmed before it runs
  const [confirming, setConfirming] = useState<string | null>(null)
  const inc = data?.items.find((x) => x.id === id)
  if (!inc) return null
  const controls = isMockReply(inc.llm) ? data?.controls?.controls ?? [] : realControls(data?.controls)
  const ctl = new Map(controls.map((c) => [c.id, c]))
  const done = new Map((inc.executions ?? []).map((e) => [e.control, e]))
  const run = async (control: string, digest: string) => {
    setBusy(control)
    try {
      await api.post(`/orgs/${oid}/incidents/${id}/execute`, { control, confirm: { digest } })
      setConfirming(null)
      await loadIncidents(oid)
    } catch (e: any) {
      push(e.message, 'bad')
    } finally {
      setBusy(null)
    }
  }
  const resolve = async () => {
    try {
      await api.post(`/orgs/${oid}/incidents/${id}/resolve`)
      await loadIncidents(oid)
      push('Incident resolved', 'good', { label: 'Undo', run: async () => {
        await api.post(`/orgs/${oid}/incidents/${id}/reopen`)
        await loadIncidents(oid); set({ incidentOpen: id })
      } }, 15000)
      onClose()
    } catch (e: any) {
      push(e.message, 'bad')
    }
  }
  // a resolved incident opens again as it stood (Resolve is the way back)
  const reopen = async () => {
    setBusy('reopen')
    try {
      await api.post(`/orgs/${oid}/incidents/${id}/reopen`)
      await loadIncidents(oid)
      push('Incident reopened', 'good', { label: 'Undo', run: async () => {
        await api.post(`/orgs/${oid}/incidents/${id}/resolve`); await loadIncidents(oid)
      } }, 15000)
    } catch (e: any) {
      push(e.message, 'bad')
    } finally {
      setBusy(null)
    }
  }
  const retry = async () => {
    setBusy('retry')
    try {
      await api.post(`/orgs/${oid}/incidents/${id}/retry`)
      await loadIncidents(oid)
    } catch (e: any) {
      push(e.message, 'bad')
    } finally {
      setBusy(null)
    }
  }
  const p = inc.plan
  return (
    <div className="scrim" onClick={onClose}>
      <div className={`incident-panel glass strong ${p?.severity ?? ''}`} onClick={(e) => e.stopPropagation()}>
        {p && <MockReply model={inc.llm} />}
        <div className="ip-head">
          <div>
            <div className="kicker">
              <IncidentSource inc={inc} /> · {ago(inc.ts, now)}
            </div>
            <h2>{p?.headline ?? inc.event.title}</h2>
            <Detected t={inc.event.timing} className="block" />
          </div>
          <span className="ip-close">
            <button className="btn sm ghost" onClick={onShow} title="Close this and keep the incident on the map">
              Show on map
            </button>
            <button className="btn sm ghost" onClick={onClose}>
              ✕
            </button>
          </span>
        </div>
        <OpenIncidents current={id} />
        {inc.status === 'resolved' && (
          <div className="row" style={{ justifyContent: 'space-between', gap: 6, margin: '8px 0', fontSize: 12 }}>
            <span className="muted">
              Resolved by {byText(inc.resolved_by)}{inc.resolved_at ? `, ${utc(inc.resolved_at)}` : ''}: it stays in the record.
            </span>
            <button className="btn sm" disabled={!!busy} onClick={reopen} title="Open it again as it stood">
              {busy === 'reopen' ? <span className="spin" /> : null} Reopen
            </button>
          </div>
        )}
        {inc.status === 'analyzing' && (
          <div className="ip-wait">
            <span className="spin" /> {inc.stage ?? 'deciding'}…
            {steps
              .filter((s: any) => s.kind === 'tool' && stepWords(s.tool))
              .slice(-4)
              .map((s: any, i: number) => (
                <div key={i} className="muted">
                  {stepWords(s.tool)} <span className="mono">{s.input}</span>
                </div>
              ))}
          </div>
        )}
        {inc.status === 'analyzing' && <LiveText k={`incident:${inc.stage?.startsWith('reading') ? 'controls' : id}`} label="deciding" waiting />}
        {inc.status === 'error' && (
          <div className="mp-err">
            {inc.error}
            {!p && <div>{nextTry(inc, platform)}</div>}
          </div>
        )}
        {!p && inc.status !== 'resolved' && (
          <div className="row" style={{ justifyContent: 'flex-end', gap: 6, marginTop: 10 }}>
            {inc.status === 'error' && (
              <button className="btn sm primary" disabled={!!busy} onClick={retry}>
                {busy === 'retry' ? <span className="spin" /> : null} Decide again now
              </button>
            )}
            <button className="btn sm" onClick={resolve} title="Close it: it stays in the record">
              Resolve
            </button>
          </div>
        )}
        {!p && <History oid={oid} subject="incident" id={inc.id} version={`${inc.status}|${inc.attempts ?? 0}`} />}
        {p && (
          <>
            <EventGrounds ev={inc.event} />
            <p className="ip-sit">
              <Linked text={p.situation} />
            </p>
            <BasisRow list={p.situation_basis} />
            {!!p.affects?.length && (
              <div className="risk-sub" style={{ marginBottom: 8 }}>
                {p.affects.map((c) => {
                  const comp = useStore.getState().bundle?.org?.components.find((x) => x.id === c || x.name === c)
                  return (
                    <span key={c} className="tag comp" {...pressable(comp && (() => set({ incidentOpen: null, selection: { kind: 'component', id: comp.id } })))}>
                      {comp?.name ?? c}
                    </span>
                  )
                })}
              </div>
            )}
            {(p.actions ?? []).map((a, i) => {
              const c = a.control ? ctl.get(a.control) : undefined
              const ex = a.control ? done.get(a.control) : undefined
              const own = !c && (a.do || a.where) ? [{ where: a.where, as: a.as, do: a.do, check: a.check }] : []
              return (
                <div key={a.control ?? `own-${i}`} className={`ip-action ${ex ? 'done' : ''}`}>
                  <div className="ip-a-head">
                    <span className="ord">{i + 1}</span>
                    {c ? (
                      <b className="cap-link" {...pressable(() => set({ controlOpen: c.id }))} title="open the capability and its sources">
                        {c.name}
                      </b>
                    ) : (
                      <b>{a.what ?? a.control}</b>
                    )}
                    {a.by && <span className="tag">by {a.by}</span>}
                    {!c && <span className="tag">from the files</span>}
                    {c?.reversible === false && <span className="tag bad">irreversible</span>}
                  </div>
                  <div className="ip-why">
                    <b>Why now:</b> <Linked text={a.why_now} />
                  </div>
                  <div className="ip-why muted">
                    Effect: <Linked text={a.effect} /> {a.if_not ? <> · If not: <Linked text={a.if_not} /></> : null}
                  </div>
                  <BasisRow list={a.basis} />
                  {c ? <CapabilitySources c={c} /> : null}
                  {!!(c?.steps?.length || own.length) && (
                    <ol className="ip-steps">
                      {(c?.steps ?? own).map((s, j) => (
                        <li key={j}>
                          <span className="muted">{s.where}</span>
                          {s.as ? <span className="muted"> · as {s.as}</span> : null}
                          <div className="mono">
                            <Linked text={s.do} />
                          </div>
                          {s.check && (
                            <div className="muted">
                              check: <Linked text={s.check} />
                            </div>
                          )}
                        </li>
                      ))}
                    </ol>
                  )}
                  <div className="ip-meta muted">
                    {c?.approval && <>approval: {c.approval} · </>}
                    {c?.time_to_effect && <>takes effect: {c.time_to_effect} · </>}
                    {c?.undo && <>undo: {c.undo}</>}
                  </div>
                  {!!c?.missing?.length && <div className="ip-missing">Missing for one-click preparation: {c.missing.join(' · ')}</div>}
                  {ex ? (
                    <div className="ip-done">
                      {ex.status} · {ex.at.slice(11, 19)} · {approvalText(ex)}
                      {ex.artifact?.safe_transaction && (
                        <div className="mono" style={{ fontSize: 10.5 }}>
                          Safe tx: {ex.artifact.safe_transaction.contract ?? 'contract'}.{ex.artifact.safe_transaction.method}(
                          {ex.artifact.safe_transaction.args}) → {ex.artifact.safe_transaction.to ?? 'address missing'} · from Safe{' '}
                          {ex.artifact.safe_transaction.safe ?? 'address missing'} · {ex.artifact.safe_transaction.signatures_required}
                        </div>
                      )}
                      <div className="muted" style={{ fontSize: 10.5 }}>{ex.note}</div>
                    </div>
                  ) : inc.status === 'resolved' ? null : a.control && confirming === a.control && c?.signoff ? (
                    <SignOff s={c.signoff} busy={busy === a.control} drill={inc.event.drill} onCancel={() => setConfirming(null)}
                      onConfirm={(digest) => run(a.control!, digest)} />
                  ) : a.control ? (
                    <button className="btn primary sm" disabled={!!busy || !c?.signoff} onClick={() => setConfirming(a.control)}
                      title="Shows the sign-off its files state, which you confirm before Orrery prepares what would run">
                      Approve &amp; prepare…
                    </button>
                  ) : (
                    <div className="muted" style={{ fontSize: 11 }}>
                      Run by the team as written (no one-click control covers this step yet).
                    </div>
                  )}
                </div>
              )
            })}
            {!p.actions?.length && p.severity !== 'act-now' && (
              <div className="muted" style={{ fontSize: 12 }}>No action needed now.</div>
            )}
            {!!p.watch?.length && (
              <div className="section">
                <div className="h">Watch for</div>
                <ul className="ip-list">
                  {p.watch.map((w) => (
                    <li key={w}>{w}</li>
                  ))}
                </ul>
              </div>
            )}
            {!!p.not_now?.length && (
              <div className="section">
                <div className="h">Not yet</div>
                <ul className="ip-list">
                  {p.not_now.map((n) => (
                    <li key={n.control ?? n.what}>
                      {n.control && ctl.get(n.control) ? (
                        <b className="cap-link" {...pressable(() => set({ controlOpen: n.control! }))}>{ctl.get(n.control)!.name}</b>
                      ) : (
                        n.what ?? n.control
                      )}{' '}
                      — <Linked text={n.why} />
                      <BasisRow list={n.basis} />
                    </li>
                  ))}
                </ul>
              </div>
            )}
            <TellOthers incident={inc.id} title={p.headline ?? inc.event.title} />
            <History oid={oid} subject="incident" id={inc.id} version={`${inc.status}|${(inc.executions ?? []).length}`} />
            <div className="row" style={{ justifyContent: 'space-between', marginTop: 10 }}>
              <span className="muted" style={{ fontSize: 10.5 }}>
                {!isMockReply(inc.llm) && <>decided in {inc.seconds}s · </>}{modelName(inc.llm)} · uses only this organization's controls
              </span>
              <span className="row" style={{ gap: 6 }}>
                <button className="btn sm ghost" onClick={() => set({ chatOpen: true, incidentOpen: null })}>
                  Ask Orrery
                </button>
                {inc.status !== 'resolved' && (
                  <button className="btn sm" onClick={resolve}>
                    Resolve
                  </button>
                )}
              </span>
            </div>
          </>
        )}
      </div>
    </div>
  )
}

/** What opened an incident, in words: a drill, the chain, a record matched to the files, a shared record, or a
 *  member's own report ("reported by you" for the signed-in member's; a shared record is named only for one). */
export function incidentSource(inc: Pick<Incident, 'event' | 'reported_by'>, me?: string | null): string {
  const e = inc.event
  if (e.drill) return 'drill (not a real event)'
  if (e.source === 'chain') return 'live chain alert'
  if (e.source === 'fast-path') return 'new record matched to your files'
  if (e.source === 'shared' || e.kind === 'shared-record') return 'shared record'
  if (e.source === 'team' || e.kind === 'team-report') {
    const by = inc.reported_by
    if (by?.sub && by.sub === me) return 'reported by you'
    return by?.name ? `reported by ${by.name}` : 'reported by your team'
  }
  return 'incident'
}

function IncidentSource({ inc }: { inc: Incident }) {
  const me = useStore((s) => s.auth?.subject ?? s.auth?.username)
  return <>{incidentSource(inc, me)}</>
}

/** What the incident's sharing draft says to the others, as a way into its review in Share (where it is approved). */
function TellOthers({ incident, title }: { incident: string; title?: string }) {
  const oid = useStore((s) => s.orgId)
  const all = useStore((s) => (oid ? s.shares[oid] : undefined))
  const drafts = (all ?? []).filter((x) => x.trigger.incident === incident && x.status !== 'dismissed')
  if (!drafts.length) return null
  return (
    <div className="section">
      <div className="h">What to tell the others</div>
      {drafts.map((x) => (
        <div key={x.id} className={`share-card ${x.status} entry`}
          {...pressable(() => openShare({ kind: 'draft', id: x.id }, { kind: 'incident', id: incident }), 'Review it in Share')}>
          <div className="sc-h">
            <span className={`sc-st ${x.status}`}>{x.status === 'published' ? 'shared' : x.status === 'nothing' ? 'nothing to share' : x.status}</span>
            <b>{x.draft?.title ?? title}</b>
          </div>
          <span className="sc-open">
            {x.status === 'ready' ? 'A sharing draft is ready — review in Share →' : x.status === 'drafting' ? 'Being drafted; it waits in Share for your review' : 'Open it in Share →'}
          </span>
        </div>
      ))}
    </div>
  )
}
