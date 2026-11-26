import { useEffect, useRef, useState } from 'react'
import { NowSection } from './Incidents'
import { CapabilitiesTab } from './Capabilities'
import { OrgEvidence } from './OrgEvidence'
import { ProfileTab } from './Profile'
import { ShareEntry } from './Sharing'
import { Receipts } from './Relations'
import { api, fmtUsd } from '../api'
import { priorityColor, stateMeta, useStore } from '../store'
import type { Assessment, Chokepoint, Component, OrgBundle } from '../types'
import { Markdown } from './Markdown'
import { CollapseButton } from './Collapse'
import { pressable } from './pressable'
import { byText, reviewedRuleOut, utc } from '../decided'
import { ActByTag, Detected } from './Speed'
import { ViewSwitch } from './roles/RolePanel'
import { count } from '../count'
import { loadOrg } from '../App'
import { isMockReply, MockReply } from './MockReply'

type Tab = 'priorities' | 'chokepoints' | 'downgraded' | 'context' | 'capabilities' | 'sources' | 'profile'

export function StateTag({ s, hint }: { s: string; hint?: string | null }) {
  const m = stateMeta[s]
  return (
    <span className="tag state" style={{ ['--sc' as any]: m?.color }} title={hint ?? m?.hint}>
      {m?.label ?? s}
    </span>
  )
}

export function Bar({ v, color }: { v: number; color?: string }) {
  return (
    <div className="bar" style={{ ['--bc' as any]: color }}>
      <i style={{ width: `${Math.round(Math.max(0.03, Math.min(1, v)) * 100)}%` }} />
    </div>
  )
}

function RiskCard({ a, comp, sel }: { a: Assessment; comp?: Component; sel: boolean }) {
  const set = useStore((s) => s.set)
  const pc = priorityColor[a.priority]
  return (
    <div className={`risk ${sel ? 'sel' : ''}`} style={{ ['--pc' as any]: pc }} {...pressable(() => set({ selection: { kind: 'assessment', id: a.id } }))}>
      <div className="risk-head">
        <span className={`prio ${a.priority === 'downgraded' ? 'down' : ''}`}>{a.priority === 'downgraded' ? 'DOWN' : a.priority.toUpperCase()}</span>
        <div style={{ minWidth: 0 }}>
          <div className="risk-title">{a.title}</div>
          <div className="risk-sub">
            <StateTag s={a.applicability} hint={reviewedRuleOut(a)} />
            <span className="tag comp" {...pressable((e) => (e.stopPropagation(), set({ selection: { kind: 'component', id: a.component_id } })))}>
              {comp?.name ?? a.component_id}
            </span>
            {a.priority !== 'downgraded' && <ActByTag a={a.act_by} />}
            {a.merged.length > 0 && <span className="tag">+{a.merged.length} merged</span>}
            {a.review && <span className="tag" title={`reviewed by ${byText(a.review.by)}`}>reviewed</span>}
            {a.targeted && (
              <span className="tag" title={`triaged on its own when ${a.targeted.records.join(', ')} arrived, ${a.targeted.at}`}>
                new record
              </span>
            )}
          </div>
          <Detected t={a.timing} className="block" />
        </div>
      </div>
      {a.priority === 'downgraded' ? (
        <ul className="because">
          <li>{a.downgrade_reason}</li>
        </ul>
      ) : (
        <ul className="because">
          {a.because.slice(0, 3).map((b, i) => (
            <li key={i}>{b}</li>
          ))}
        </ul>
      )}
      {a.priority !== 'downgraded' && (
        <div className="axes">
          <div className="axis">
            <div className="k">
              <span>NEEDS YOUR DECISION</span>
              <span className="mono">{a.user_need.toFixed(2)}</span>
            </div>
            <Bar v={a.user_need} color={pc} />
          </div>
          <div className="axis">
            <div className="k">
              <span>IMPORTANT IN GENERAL</span>
              <span className="mono">{a.general_importance.toFixed(2)}</span>
            </div>
            <Bar v={a.general_importance} color="#8fa3c8" />
          </div>
        </div>
      )}
    </div>
  )
}

function ChokeCard({ c, sel }: { c: Chokepoint; sel: boolean }) {
  const set = useStore((s) => s.set)
  return (
    <div className={`choke ${sel ? 'sel' : ''}`} {...pressable(() => set({ selection: { kind: 'chokepoint', id: c.id } }))}>
      <div className="row">
        <span className="ring">?</span>
        <div style={{ minWidth: 0, flex: 1 }}>
          <div className="risk-title">{c.title}</div>
          <div className="risk-sub">
            <span className="tag" style={{ borderColor: 'rgba(255,210,122,.4)', color: '#ffe3a8' }}>
              blast {c.blast_radius.toFixed(2)}
            </span>
            {c.irreversible && <span className="tag">irreversible</span>}
            <span className="tag">{count(c.uncertainty.length, 'unknown')}</span>
            {c.verified_by.some((v) => v.verified) ? (
              <span className="tag" style={{ color: 'var(--community)' }}>counted by the community</span>
            ) : c.verified_by.length > 0 ? (
              <span className="tag unverified" title="results were published about it, none by a verifier on the community's trusted list">
                results not on the list only
              </span>
            ) : null}
          </div>
        </div>
      </div>
      <div className="q">{c.question}</div>
      <ul className="unknowns">
        {c.uncertainty.slice(0, 3).map((u, i) => (
          <li key={i}>{u}</li>
        ))}
      </ul>
    </div>
  )
}

/** Explain a failed file read, what it pauses, and when Orrery retries. */
function FilesUnread({ u }: { u: NonNullable<OrgBundle['filesUnread']> }) {
  const platformName = useStore((s) => s.installation?.platform?.name)
  return (
    <div className="mp-err">
      <b>Your files could not be read{platformName ? ` from ${platformName}` : ''}</b>
      {u.stopped ? ' while work no person starts is stopped' : u.error ? ` (${u.error})` : ''}. New advisories, incidents
      and listed addresses are not matched against them until they can be{u.waiting ? `; ${u.waiting} new record${u.waiting === 1 ? '' : 's'} wait to be matched` : ''}.
      {u.next ? ` Orrery reads them again at ${utc(u.next)}` : ' Orrery reads them again once that work acts again'}{' '}
      (failed {u.tries} time{u.tries === 1 ? '' : 's'} since {utc(u.since)}).
    </div>
  )
}

/** The organization's documents the reader refuses: left out of what its agents read, which ones and why. */
function FilesNotRead({ files }: { files: NonNullable<OrgBundle['filesNotRead']> }) {
  const set = useStore((s) => s.set)
  return (
    <div className="mp-err">
      <b>
        {files.length === 1 ? 'One of your documents is' : `${files.length} of your documents are`} left out of what your
        agents read
      </b>
      : their analysis, chat and matching go without {files.length === 1 ? 'it' : 'them'}.
      <ul>
        {files.map((f) => (
          <li key={f.path}>
            <span className="mono" {...pressable(() => set({ fileView: { path: f.path } }))}>{f.path}</span>: {f.why}
          </li>
        ))}
      </ul>
    </div>
  )
}

/** The organization's manifests, lockfiles and Compose files that could not be parsed: new records are matched without
 *  what could not be parsed of them, which ones and why. Its agents are told the same (``inventory``). */
function FilesNotParsed({ files }: { files: NonNullable<OrgBundle['filesNotParsed']> }) {
  const set = useStore((s) => s.set)
  const n = new Set(files.map((f) => f.file)).size
  return (
    <div className="mp-err">
      <b>
        {n === 1 ? 'One of your manifests, lockfiles or Compose files' : `${n} of your manifests, lockfiles or Compose files`}{' '}
        could not be parsed
      </b>
      : new advisories are matched without the packages and containers in what could not be parsed, and your agents are
      told so.
      <ul>
        {files.map((f, i) => (
          <li key={i}>
            <span className="mono" {...pressable(() => set({ fileView: { path: f.file } }))}>{f.file}</span>: {f.why}
          </li>
        ))}
      </ul>
    </div>
  )
}

/** The organization's work no person starts is stopped: why, what to do, and where; nothing acts as a person instead. */
function BackgroundStopped({ b }: { b: NonNullable<OrgBundle['background']> }) {
  const platformName = useStore((s) => s.installation?.platform?.name)
  return (
    <div className="mp-err">
      <b>Work no person starts is stopped</b> ({b.message ?? b.reason}). The triage of new advisories, exploited
      vulnerabilities and incidents that reach you, and the plans and share drafts no person asked for, wait until it acts
      again; nothing acts as a person in its place.{' '}
      {b.service ? `Orrery asks ${platformName ?? 'the platform'} again every minute. ` : null}
      {b.panel ? (
        <a href={b.panel} target="_blank" rel="noreferrer">
          {platformName ? `${platformName}'s Organization panel` : 'Organization panel'}
        </a>
      ) : null}
      {b.since ? <span className="muted"> · since {utc(b.since)}</span> : null}
      {b.unanswered ? <span className="muted"> · no answer when last asked: {b.unanswered}</span> : null}
    </div>
  )
}

/** Show the last check for background work when the platform or sign-in service gave no answer. */
function BackgroundUnanswered({ b }: { b: NonNullable<OrgBundle['background']> }) {
  return (
    <div className="mp-err">
      <b>No answer about work no person starts</b> ({b.unanswered}).{' '}
      {b.state === 'acting'
        ? 'It acted at the last answer; what it does meanwhile may fail, and is tried again. '
        : 'Whether it may act is not known yet: what it would do waits. '}
      Orrery asks again every minute; nothing acts as a person in its place.
      {b.checked ? <span className="muted"> · asked {utc(b.checked)}</span> : null}
    </div>
  )
}

function AnalysisFailed() {
  const bundle = useStore((s) => s.bundle)!
  const orgId = useStore((s) => s.orgId)
  const reason = useStore((s) => s.analysisError)
  const analyzing = useStore((s) => s.analyzing)
  const stopPending = useStore((s) => s.analysisStopPending)
  const startedAt = useStore((s) => s.analysisStartedAt)
  const dismissed = useStore((s) => s.dismissedAnalysisFailure)
  const set = useStore((s) => s.set)
  const [busy, setBusy] = useState(false)
  const oid = bundle.meta.id
  if (!reason || analyzing || stopPending || !bundle.triage) return null
  const key = JSON.stringify([orgId ?? oid, startedAt, reason])
  if (dismissed === key) return null
  // a time is written only when one is known: an older response carries none
  const began = utc(startedAt)
  const earlier = utc(bundle.triage.at)
  const retry = async () => {
    if (!oid || busy || useStore.getState().analysisStopPending) return
    const account = useStore.getState().auth
    const current = () => {
      const s = useStore.getState()
      return s.orgId === oid && s.auth?.subject === account?.subject && s.auth?.org === account?.org
    }
    setBusy(true)
    try {
      await api.post(`/orgs/${oid}/analyze`, {})
      if (current()) await loadOrg(oid)
    } catch (e: unknown) {
      if (current()) useStore.getState().pushToast(String((e as Error)?.message ?? e), 'bad')
    } finally {
      setBusy(false)
    }
  }
  return (
    <div className="mp-err" role="alert">
      <div>
        {began ? `The analysis started at ${began} did not finish: ` : 'The analysis did not finish: '}
        {/[.!?]$/.test(reason) ? reason : `${reason}.`} The result below is the earlier one{earlier ? `, from ${earlier}` : ''}.
      </div>
      <div style={{ display: 'flex', gap: 8, marginTop: 6 }}>
        <button className="btn sm" disabled={busy} onClick={retry}>
          Retry the analysis
        </button>
        <button className="btn sm ghost" aria-label="Dismiss analysis notice" onClick={() => set({ dismissedAnalysisFailure: key })}>
          Dismiss
        </button>
      </div>
    </div>
  )
}

export function TriagePanel() {
  const bundle = useStore((s) => s.bundle)!
  const platformName = useStore((s) => s.installation?.platform?.name)
  const selection = useStore((s) => s.selection)
  const set = useStore((s) => s.set)
  const tab = useStore((s) => s.triageTab) as Tab
  const draftWaiting = useStore((s) => (s.orgId && s.profileDrafts[s.orgId] !== undefined ? !!s.profileDrafts[s.orgId] : !!s.bundle?.profileDraft))
  const setTab = (t: Tab) => set({ triageTab: t })
  // the first line and the drafts waiting in Share come first; a chosen tab scrolls its own content into view
  const body = useRef<HTMLDivElement>(null)
  const content = useRef<HTMLDivElement>(null)
  const shown = useRef(false)
  useEffect(() => {
    if (!shown.current) {
      shown.current = true
      return
    }
    const b = body.current
    const c = content.current
    if (b && c) b.scrollTo({ top: b.scrollTop + c.getBoundingClientRect().top - b.getBoundingClientRect().top - 8, behavior: 'smooth' })
  }, [tab])
  const tri = bundle.triage!
  const mock = isMockReply(tri.llm)
  const org = bundle.org
  const comps = new Map(org?.components.map((c) => [c.id, c]) ?? [])
  // by urgency: "Now", then by when to act (from cited signals), then those with no deadline signal by priority
  const rank = (a: Assessment) => a.act_by?.rank ?? 1e13
  const active = tri.assessments.filter((a) => a.priority !== 'downgraded').sort((x, y) => rank(x) - rank(y))
  const now = active.filter((a) => a.act_by?.when === 'now').length
  const down = tri.assessments.filter((a) => a.priority === 'downgraded')
  const p = (k: string) => tri.assessments.filter((a) => a.priority === k).length
  const selId = selection?.kind === 'assessment' || selection?.kind === 'chokepoint' ? selection.id : null

  return (
    <div className="hud right glass slide-in">
      <div className="panel-top">
        <div className="org-title">
          <span className="mark" />
          <div style={{ minWidth: 0 }}>
            <h2>{org?.name ?? bundle.meta.name}</h2>
            <div className="meta">
              {count(bundle.meta.files.length, 'file')}{platformName ? ` in ${platformName}` : ''} · {mock ? 'mock' : count(org?.components.length ?? 0, 'component')}
              {platformName ? ` · ${platformName}'s agent with Orrery's triage skill` : ''}
              {!mock && tri.stats?.agentSteps ? ` · ${tri.stats.agentSteps} steps` : ''}
            </div>
          </div>
          <button
            className="btn sm"
            style={{ marginLeft: 'auto' }}
            title="Your CSAF 2.0 VEX for every advisory Orrery assessed"
            onClick={async () => {
              const doc = await api.get(`/orgs/${bundle.meta.id}/export/vex`)
              const a = document.createElement('a')
              a.href = URL.createObjectURL(new Blob([JSON.stringify(doc, null, 2)], { type: 'application/json' }))
              a.download = 'vex.csaf.json'
              a.click()
            }}
          >
            VEX
          </button>
          <button
            className="btn sm ghost"
            onClick={() => set({ diveOpen: true })}
            title="Add documents to the organization you act for, then analyze again"
          >
            ＋
          </button>
          <CollapseButton k="panel" />
        </div>
        <ViewSwitch />
        <div className="tabs">
          {(
            [
              ['priorities', 'Priorities', active.length],
              ['chokepoints', 'Chokepoints', tri.chokepoints.length],
              ['downgraded', 'Ruled out', down.length],
              ['context', 'Context', org?.components.length],
              ['capabilities', 'Can do', null],
              ['sources', 'What informed it', null],
              ['profile', 'Profile', null],
            ] as [Tab, string, number | null][]
          ).map(([k, l, n]) => (
            <button key={k} className={tab === k ? 'on' : ''} onClick={() => setTab(k)}>
              {l}
              {!mock && n != null && <span className="n">{n}</span>}
            </button>
          ))}
        </div>
        <AnalysisFailed />
      </div>
      <div className="panel-body" ref={body}>
        {draftWaiting && tab !== 'profile' && (
          <div className="pf-draft" {...pressable(() => setTab('profile'))}>
            <b>Your profile was drafted from your documents.</b> Review it and save it: its roles decide what your agents put
            first and how they word it. →
          </div>
        )}
        {bundle.background?.quiet ? (
          bundle.background.message && <p className="mp-quiet">{bundle.background.message}</p>
        ) : (
          <>
            {bundle.background?.state === 'stopped' && <BackgroundStopped b={bundle.background} />}
            {bundle.background?.unanswered && bundle.background.state !== 'stopped' && <BackgroundUnanswered b={bundle.background} />}
          </>
        )}
        {bundle.filesUnread && <FilesUnread u={bundle.filesUnread} />}
        {bundle.filesNotRead?.length ? <FilesNotRead files={bundle.filesNotRead} /> : null}
        {bundle.filesNotParsed?.length ? <FilesNotParsed files={bundle.filesNotParsed} /> : null}
        <Receipts />
        <NowSection />
        <ShareEntry />
        <div ref={content}>
        {tab === 'profile' && <ProfileTab />}
        {tab === 'sources' && <OrgEvidence />}
        {tab === 'capabilities' && <CapabilitiesTab />}
        {tab === 'priorities' && (
          <>
            {!mock && (<>
            <div className="horizon" title="Each finding's act-by comes from cited signals: CISA KEV, FIRST EPSS, a public exploit, related incidents, an open incident, your remediation targets. Without one: no deadline signal.">
              By urgency · now first, then by when to act, each with its basis
            </div>
            {/* the risks are listed below; the last two counts open their tabs */}
            <div className="summary-row five">
              <div className="sumbox" style={{ borderColor: 'rgba(255,79,122,.5)' }} title="exploited in the wild, happening now, or confirmed in your systems">
                <div className="v" style={{ color: '#ff8fab' }}>{now}</div>
                <div className="k">now</div>
              </div>
              <div className="sumbox" style={{ borderColor: 'rgba(255,79,122,.35)' }}>
                <div className="v" style={{ color: priorityColor.P1 }}>{p('P1')}</div>
                <div className="k">P1</div>
              </div>
              <div className="sumbox">
                <div className="v" style={{ color: priorityColor.P2 }}>{p('P2')}</div>
                <div className="k">P2</div>
              </div>
              <div className="sumbox" style={{ borderColor: 'rgba(255,210,122,.3)' }} {...pressable(() => setTab('chokepoints'), 'Open the chokepoints')}>
                <div className="v" style={{ color: 'var(--choke)' }}>{tri.chokepoints.length}</div>
                <div className="k">chokepoints</div>
              </div>
              <div className="sumbox" {...pressable(() => setTab('downgraded'), 'Open what was ruled out')}>
                <div className="v" style={{ color: 'var(--good)' }}>{down.length}</div>
                <div className="k">ruled out</div>
              </div>
            </div>
            </>)}
            {tri.answer && (
              <details className="agent-answer" open>
                <summary>{mock ? <MockReply model={tri.llm} /> : "The agent's answer"}</summary>
                <Markdown text={tri.answer} />
              </details>
            )}
            {!mock && tri.chokepoints.length > 0 && (
              <div className="agent-asks">
                <div className="h">Information the agent asks for</div>
                {/* one entry per need, as Share lists it: paraphrased requests for one need are not several entries */}
                {tri.chokepoints.map((n) => (
                  <div key={n.id} className="ask" data-need={n.id}>
                    <span className="ask-k">?</span> {n.title}
                  </div>
                ))}
              </div>
            )}
            {!mock && active.map((a) => (
              <RiskCard key={a.id} a={a} comp={comps.get(a.component_id)} sel={selId === a.id} />
            ))}
            {!mock && !active.length && <div className="empty">Nothing above the watch line.</div>}
          </>
        )}
        {tab === 'chokepoints' && !mock && (
          <>
            <p className="muted" style={{ margin: '2px 4px 10px', fontSize: 11.5 }}>
              Places where a failure would be severe and irreversible, but the information to judge them is missing. Not low
              risk — unknown. Open one to see what is missing; its information need is prepared in Share.
            </p>
            {tri.chokepoints.map((c) => (
              <ChokeCard key={c.id} c={c} sel={selId === c.id} />
            ))}
            {!tri.chokepoints.length && <div className="empty">No chokepoints found.</div>}
          </>
        )}
        {tab === 'downgraded' && !mock && (
          <>
            <p className="muted" style={{ margin: '2px 4px 10px', fontSize: 11.5 }}>
              Items a generic scan would raise, set aside with the evidence that rules them out for you.
            </p>
            {down.map((a) => (
              <RiskCard key={a.id} a={a} comp={comps.get(a.component_id)} sel={selId === a.id} />
            ))}
          </>
        )}
        {tab === 'context' && org && <ContextView />}
        </div>
      </div>
    </div>
  )
}

function ContextView() {
  const org = useStore((s) => s.bundle?.org)!
  const clusters = useStore((s) => s.clusters)
  const set = useStore((s) => s.set)
  const nm = (t: string) => clusters.find((c) => c.id === t)?.name ?? t.replace('ext:', '')
  return (
    <>
      <p className="muted" style={{ margin: '2px 4px 10px', fontSize: 11.5 }}>
        What Orrery learned about you, and how each fact is known. On the globe: solid = parsed from code or verified, dashed =
        a quote that names both sides, faint dots = a quote that does not connect them, or no quote at all.
      </p>
      {org.components.map((c) => (
        <div key={c.id} className="risk" style={{ ['--pc' as any]: '#ffb547' }} {...pressable(() => set({ selection: { kind: 'component', id: c.id } }))}>
          <div className="risk-title">{c.name}</div>
          <div className="risk-sub">
            <span className="tag">{c.kind}</span>
            <span className="tag">{c.exposure}</span>
            {c.value_at_risk_usd ? <span className="tag comp">{fmtUsd(c.value_at_risk_usd)} at risk</span> : null}
            {c.irreversible && <span className="tag">irreversible</span>}
            {c.owner && <span className="tag">{c.owner}</span>}
          </div>
          {c.depends_on.length > 0 && (
            <div className="muted" style={{ fontSize: 11, marginTop: 6 }}>
              depends on:{' '}
              {c.depends_on.map((t, i) => (
                <span key={t}>
                  {i > 0 && ' · '}
                  <a className="ref-link" {...pressable((e) => (e.stopPropagation(), set({ selection: { kind: 'cluster', id: t } })))}>{nm(t)}</a>
                </span>
              ))}
            </div>
          )}
        </div>
      ))}
      {org.unknowns.length > 0 && (
        <div className="section">
          <div className="h">Stated unknowns</div>
          <ul className="unknowns">
            {org.unknowns.map((u, i) => (
              <li key={i}>{u}</li>
            ))}
          </ul>
        </div>
      )}
    </>
  )
}
