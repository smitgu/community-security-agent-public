import { useMemo, useState } from 'react'
import { api, fmtUsd } from '../api'
import { loadCommunity, loadOrg, loadVerifier } from '../App'
import { type PendingApproval, useStore } from '../store'
import { loadFailed } from '../loads'
import type { Task } from '../types'
import { LiveText } from './LiveText'
import { ResultChanges } from './ResultChanges'
import { ReplacedList } from './Outgoing'
import { TLPS } from './Tlp'
import { pressable } from './pressable'
import { BasisRow, RefChip } from './Refs'
import { History } from './History'
import { MockReply } from './MockReply'
import { RequestBanner } from './Request'
import { decideRequest, usePending } from '../requests'
import { backTo } from '../navigate'
import { TrustedList, VerifiedTag } from './Trusted'
import { DeliveryNote } from './Delivery'
import { utc } from '../decided'
import { FundRule } from './FundRule'
import { PublishConfirm } from './PublishConfirm'

type Tab = 'queue' | 'usage' | 'findings'

/** Share's contributions to others' needs: the organization on its provider side, for what its profile says it
 *  operates, maintains or can verify. The needs that reach it (the open ones by how many organizations ask, then the
 *  oldest, unless the agent ranked them; after them, those another provider answered that it may still verify), who
 *  depends on what it maintains, and its published results; answering one keeps the provider checks (its profile must
 *  cover the need's target). No need carries a share of the verification fund: a counted result is recorded as a
 *  contribution, under the fund's provisional rule. */
export function Contributions() {
  const view = useStore((s) => s.verifierView)
  const set = useStore((s) => s.set)
  const verifierId = useStore((s) => s.verifierId)
  const push = useStore((s) => s.pushToast)
  const [tab, setTab] = useState<Tab>('queue')
  // the open need lives in the store's Share review: a need linked from elsewhere, or a conversation's request, opens it
  const sel = useStore((s) => (s.shareReview?.target.kind === 'task' ? s.shareReview.target.need : null))
  const setSel = (id: string) => set({ shareReview: { target: { kind: 'task', need: id } } })
  const members = useStore((s) => s.community?.members)
  const isMember = (id: string) => !!members?.some((m) => m.id === id)
  const [recommending, setRecommending] = useState(false)
  const [delivering, setDelivering] = useState<string | null>(null)
  const unloaded = useStore((s) => s.verifierError)
  const platformName = useStore((s) => s.installation?.platform?.name)
  if (!view) return unloaded ? <ProviderNotLoaded why={unloaded} /> : <NoProviderRole />
  const v = view.verifier
  const open = view.tasks.filter((t) => t.need.status !== 'answered')
  const totalInst = open.reduce((a, t) => a + t.institutions, 0)
  const totalSup = open.reduce((a, t) => a + t.supervisors, 0)
  const answered = view.tasks.length - open.length

  const recommend = async () => {
    setRecommending(true)
    try {
      await api.post(`/verifiers/${verifierId}/recommend`)
      await loadVerifier()
      push('The agent ranked the open needs for you', 'good')
    } catch (e: any) {
      push(e.message, 'bad')
    } finally {
      setRecommending(false)
    }
  }

  // a result whose recipients were not all told: they are told now, the result as it was published
  const deliver = async (fid: string) => {
    setDelivering(fid)
    try {
      const r = await api.post<{ reached: number }>(`/verifiers/${verifierId}/findings/${encodeURIComponent(fid)}/deliver`)
      push(`Its recipients were told · ${r.reached ?? 0} organization(s) look again`, 'good')
    } catch (e: any) {
      push(e.message, 'bad')
    } finally {
      await loadVerifier().catch(loadFailed('your provider side'))
      setDelivering(null)
    }
  }

  return (
    <>
      <div className="meta contrib-meta">
        {open.length} open needs reach you · held by {totalInst} institution(s) and {totalSup} supervisor(s)
        {answered ? ` · ${answered} answered by another provider that you may still verify` : ''} · as a provider, from your
        profile
      </div>
      <OwnStanding />
      <TrustedList />
      <div className="section">
        <div className="h">What you operate, maintain or can verify for others</div>
        <div className="modchips">
          {v.modules.map((m, i) => (
            <span key={i} className="modchip" title={`opens ${m.target}`} {...pressable(() => set({ selection: { kind: 'cluster', id: m.target } }))}>
              {m.name}
            </span>
          ))}
        </div>
        <div className="muted" style={{ fontSize: 10.5, marginTop: 4 }}>
          Your profile supplies these modules and matches them to verification requests. The agent prepares answers in
          Sharing drafts, where each waiting draft shows its status.
        </div>
      </div>
      <MockReply model={view.recommendation?.llm} />
      <div className="rec-bar">
        <div className="muted" style={{ fontSize: 11.5 }}>
          {view.recommendation
            ? `Ranked by ${platformName ? `${platformName}'s agent` : 'the verification agent'} with Orrery's verification skill · ${utc(view.recommendation.at)}`
            : 'Listed by how many organizations ask, then the oldest. Ask the agent which ones fit you and how to verify them.'}
        </div>
        <button className="btn sm primary" disabled={recommending} onClick={recommend}>
          {recommending ? <span className="spin" /> : null} {view.recommendation ? 'Re-rank with agent' : 'Recommend with agent'}
        </button>
      </div>
      {view.recommendation?.summary && <div className="rec-summary">{view.recommendation.summary}</div>}
      <div className="tabs">
        {(
          [
            ['queue', 'Needs to verify', view.tasks.length],
            ['usage', 'Where your modules run', view.usage.length],
            ['findings', 'Your findings', view.findings.length],
          ] as [Tab, string, number][]
        ).map(([k, l, n]) => (
          <button key={k} className={tab === k ? 'on' : ''} onClick={() => setTab(k)}>
            {l} <span className="n">{n}</span>
          </button>
        ))}
      </div>
      {tab === 'queue' &&
        view.tasks.map((t, i) => (
          <div
            key={t.need.id}
            className={`task ${sel === t.need.id ? 'sel' : ''}`}
            {...pressable(() => {
              setSel(t.need.id)
              set({ selection: { kind: 'request', id: t.need.id } })
            }, `Open the need “${t.need.title}”`)}
          >
            <div className="top">
              <span className="rankno">{i + 1}</span>
              <div style={{ flex: 1, minWidth: 0 }}>
                <div className="risk-title">{t.need.title}</div>
                <div className="risk-sub">
                  <span className="tag" style={{ color: '#c8fbff' }}>
                    {t.targetName}
                  </span>
                  <span className="tag">{t.need.status}</span>
                  {t.orgChokepoints.length > 0 && <span className="tag" style={{ color: '#ffd9a0' }}>chokepoint for {t.orgChokepoints.length} uploaded org</span>}
                  {t.covers && <span className="tag" style={{ color: 'var(--good)' }}>your module</span>}
                  {t.covers && (t.trusted.status === 'verified'
                    ? <span className="tag verified" title="you are on the community's trusted verifier list for it">your answer counts</span>
                    : <span className="tag unverified" title={t.trusted.why}>your answer: not on the list</span>)}
                  {t.firstParty && <span className="tag" title={firstPartyLine(t.targetName)}>your declaration</span>}
                  {t.unverified > 0 && <span className="tag">{t.unverified} result{t.unverified === 1 ? '' : 's'} not on the list</span>}
                  {t.agent && <span className={`tag fit-${t.agent.fit}`}>agent: {t.agent.fit}{t.agent.effort_days ? ` · ~${t.agent.effort_days}d` : ''}</span>}
                </div>
              </div>
              <div className="need-facts">
                <div className="v">{t.institutions + t.supervisors} ask</div>
                <div className="k">{whoNeedsIt(t)}</div>
              </div>
            </div>
            {t.need.status === 'answered' && <div className="agent-why">{ANSWERED}</div>}
            {t.agent?.why?.[0] && <div className="agent-why">{t.agent.why[0]}</div>}
          </div>
        ))}
      {tab === 'queue' && !view.tasks.length && <div className="empty">No open needs.</div>}
      {tab === 'queue' && !!view.tasks.length && (
        <>
          <div className="note">{COUNTED_NOTE}</div>
          <FundRule rule={view.fund_rule} />
        </>
      )}
      {tab === 'usage' &&
        view.usage.map((u) => (
          <div key={u.module.target} className="usage-row">
            <div className="row">
              <b style={{ color: '#c8fbff' }}>{u.module.name}</b>
              <a className="ref-link" {...pressable(() => set({ selection: { kind: 'cluster', id: u.module.target } }))}>
                {u.targetName}
              </a>
              <span className="mono muted" style={{ marginLeft: 'auto', fontSize: 11 }}>
                {u.flowUsd ? `${fmtUsd(u.flowUsd)} / 15m` : 'no live flow'}
              </span>
            </div>
            <div className="dep-list">
              {u.dependents.map((d) => (
                <span key={d.id} className="tag" style={{ color: d.uploaded ? '#ffd9a0' : 'var(--community)' }} title={d.components?.join(', ')}
                  {...pressable(isMember(d.id) && (() => set({ selection: { kind: 'member', id: d.id } })))}>
                  {d.name} {d.sample && <span className="sample-badge">sample</span>} {d.tlp && <span className="muted">TLP:{d.tlp}</span>}
                </span>
              ))}
              {!u.dependents.length && <span className="muted">no community member depends on it yet</span>}
            </div>
            {u.incidents.length > 0 && (
              <div style={{ marginTop: 6 }}>
                {u.incidents.slice(0, 3).map((it) => (
                  <div key={it.id} className="usage-inc" style={{ fontSize: 11.5, color: it.kind === 'finding' ? 'var(--community)' : '#ffb3c6' }} {...pressable(() => set({ selection: { kind: 'item', id: it.id } }))}>
                    ● {it.title} {it.date ? <span className="muted">· {it.date}</span> : null} {it.lossUsd ? <span className="muted mono">· {fmtUsd(it.lossUsd)}</span> : null}
                  </div>
                ))}
                <div className="muted" style={{ fontSize: 11, marginTop: 3 }}>Attacks seen here — worth checking your own deployments too.</div>
              </div>
            )}
          </div>
        ))}
      {tab === 'findings' &&
        (view.findings.length ? (
          view.findings.map((f) => (
            <div key={f.id} className="task" {...pressable(() => set({ selection: { kind: 'item', id: f.id } }))}>
              <div className="risk-title">{f.title}</div>
              <div className="risk-sub">
                <span className="tag">{f.result}</span>
                {f.withdrawal ? <span className="tag">{f.withdrawal.superseded_by ? 'superseded' : 'withdrawn'}</span> : <VerifiedTag v={f.verification} />}
                <span className="tag">TLP:{f.tlp}</span>
                <span className="tag">{f.at.slice(0, 10)}</span>
              </div>
              <p className="muted" style={{ fontSize: 11.5 }}>{f.summary}</p>
              <ResultChanges finding={f} />
              <div onClick={(e) => e.stopPropagation()}>
                <DeliveryNote d={f.delivery} busy={delivering === f.id} disabled={!!delivering} onDeliver={() => deliver(f.id)} />
              </div>
              {(f as any).bound && (
                <div style={{ fontSize: 11.5, color: 'var(--community)' }}>
                  bound: {(f as any).bound.value} — {(f as any).bound.method}
                </div>
              )}
              <button
                className="btn sm"
                style={{ marginTop: 6 }}
                onClick={async (e) => {
                  e.stopPropagation()
                  const st = await api.get(`/community/findings/${encodeURIComponent(f.id)}/attestation`)
                  const a = document.createElement('a')
                  a.href = URL.createObjectURL(new Blob([JSON.stringify(st, null, 2)], { type: 'application/json' }))
                  a.download = 'verification.intoto.json'
                  a.click()
                }}
              >
                Download as in-toto statement
              </button>
            </div>
          ))
        ) : (
          <div className="empty">Publish a result for a need to see it here.</div>
        ))}
    </>
  )
}

/** The need open for review in Share, as a card beside the panel: from the list, a link elsewhere, or a conversation's
 *  request to claim it or publish a result for it (decided here). A need that no longer reaches the organization is
 *  said to be so, with the request still to decline. */
export function ContributionCard() {
  const view = useStore((s) => s.verifierView)
  const unloaded = useStore((s) => s.verifierError)
  const review = useStore((s) => s.shareReview)
  const selection = useStore((s) => s.selection)
  const set = useStore((s) => s.set)
  const need = review?.target.kind === 'task' ? review.target.need : null
  const request = usePending(need && review?.approval && ['claim_need', 'publish_result'].includes(review.approval.approval.action) ? review.approval : null)
  if (!need) return null
  const task = view?.tasks.find((t) => t.need.id === need) ?? null
  const close = () => set({ shareReview: null })
  if (!task) {
    if (!request) return null
    return (
      <div className="detail glass strong" style={{ width: 470 }}>
        <button className="btn sm ghost close" onClick={close} aria-label="Close the need" title="Close">
          ✕
        </button>
        <div className="kicker" style={{ color: '#7cf7ff' }}>Verification need · {need}</div>
        <RequestBanner p={request} approveWith={request.approval.action === 'claim_need' ? 'Claim task' : 'Publish result'}
          problem={view
            ? 'This need is not among the needs that reach you now (it was answered, or your profile does not cover its target): decline the request.'
            : unloaded
              ? `What reaches you as a provider could not be loaded (${unloaded}): whether this need reaches you is not known until it loads.`
              : 'Your profile names nothing you operate, maintain or can verify, so no need reaches you: decline the request, or save a profile that covers it first.'} />
      </div>
    )
  }
  // a card opened from the task (a member, a target) takes its place until it is closed
  if (selection && selection.kind !== 'request') return null
  return <TaskDetail key={`${task.need.id}|${request?.approval.id ?? ''}`} t={task} request={request} onClose={close} />
}

/** What a provider's result about what it operates or maintains is, before it publishes it. */
const firstPartyLine = (target: string) =>
  `You operate or maintain ${target}: your result is your own declaration (first party), counted or not.`

/** Who needs a need, as facts: how many institutions and supervisors ask, the strongest exposure band, how many
 *  providers could answer. No share of a fund: no need carries one. */
const whoNeedsIt = (t: Task) =>
  `${t.institutions} institution(s) · ${t.supervisors} supervisor(s)${t.band ? ` · strongest band ${t.band}` : ''} · ` +
  `${t.providers.length} provider(s) could answer`

/** A need another provider's counted result answered, still listed while this provider's would count. */
const ANSWERED = 'Answered by a counted result. Yours, if counted, is recorded as a verification contribution too.'

/** What a result is for the verification fund. */
const COUNTED_NOTE =
  "A counted result is recorded as a contribution: verifying another organization's risk, when another organization asked the " +
  'need, once per provider and need. A result not on the list is not a contribution.'

/** Whether this provider's answers count: the targets the community's trusted verifier list has it for (an answer about
 *  what it operates or maintains is its own declaration, counted all the same), or that it is not on it (its results
 *  are then published as not on the list, are not contributions and leave the needs open). */
function OwnStanding() {
  const view = useStore((s) => s.verifierView)
  if (!view) return null
  const entries = view.trusted // the server lists only entries in effect or starting later
  if (!entries.length)
    return (
      <div className="standing unverified" role="note">
        <b>Your results are not counted yet.</b> You are not on the community's trusted verifier list, which the
        deployment's operator keeps: a result you publish reaches whom its TLP allows, marked not on the list for its
        target, is not a contribution and leaves the need open for a verifier on the list.
      </div>
    )
  return (
    <div className="standing verified" role="note">
      <b>Your answers count</b> for{' '}
      {entries.map((e) => `${e.targets.map((t) => t.name).join(', ')} (${e.inEffect ? 'since' : 'from'} ${e.since.slice(0, 10)}${
        e.until ? `, until ${e.until.slice(0, 10)}` : ''})`).join('; ')}
      : the community's trusted verifier list. An answer about what you operate or maintain is your own declaration (first
      party), counted all the same. An answer about anything else is published as not on the list.
    </div>
  )
}

/** The provider side not loaded (anything but the server's answer that the profile names no provider role): said as
 *  such, never as having no role. Opening Share loads it again. */
function ProviderNotLoaded({ why }: { why: string }) {
  return (
    <div className="empty">
      What reaches you as a provider could not be loaded: {why}. Whether your profile names something you operate, maintain
      or can verify is not known until it loads; it is asked again each time you open Share.
    </div>
  )
}

/** The organization plays no provider role yet: its profile names nothing it operates, maintains or can verify. */
function NoProviderRole() {
  const oid = useStore((s) => s.orgId)
  const name = useStore((s) => s.bundle?.meta.name)
  const job = useStore((s) => (oid ? s.profileJobs[oid] : undefined))
  const waiting = useStore((s) => (oid && s.profileDrafts[oid] !== undefined ? !!s.profileDrafts[oid] : !!s.bundle?.profileDraft))
  const push = useStore((s) => s.pushToast)
  // a sample organization's first step on this screen: its own files, with the profile its sample gives
  const sample = useStore((s) => (s.bundle?.sample && !s.bundle.meta.files.length ? s.bundle.sample : null))
  const [loading, setLoading] = useState(false)
  const loadSample = async () => {
    if (!oid || !sample) return
    setLoading(true)
    try {
      await api.post(`/orgs/${oid}/sample/${sample}`)
      await loadOrg(oid)
      await loadVerifier()
    } catch (e: any) {
      push(e.message, 'bad')
    } finally {
      setLoading(false)
    }
  }
  const draft = async () => {
    if (!oid) return
    try {
      useStore.getState().set({ profileJobs: { ...useStore.getState().profileJobs, [oid]: 'running' } })
      await api.post(`/orgs/${oid}/profile/draft`)
    } catch (e: any) {
      push(e.message, 'bad')
    }
  }
  return (
    <div className="no-provider">
      <p className="muted" style={{ fontSize: 12, lineHeight: 1.5 }}>
        Being a verifier is a role, not a kind of organization. For what {name ?? 'your organization'} operates, maintains or
        can verify, others' needs reach you and you can answer them from your own files. Your profile says which those are; it
        names none yet. Your sharing drafts and information needs do not depend on it.
      </p>
      {oid && sample ? (
        <button className="btn sm primary" onClick={loadSample} disabled={loading}>
          {loading ? <span className="spin" /> : null} Load {name ?? 'the organization'}'s sample files and the profile they give
        </button>
      ) : oid && waiting ? (
        <button className="btn sm primary" onClick={() => useStore.getState().set({ mode: 'use', triageTab: 'profile', selection: null })}>
          A drafted profile is waiting: review and save it in Use
        </button>
      ) : oid ? (
        <button className="btn sm primary" onClick={draft} disabled={job === 'running'}>
          {job === 'running' ? <span className="spin" /> : null} Draft the profile from your files
        </button>
      ) : null}
      {oid && job === 'running' && <LiveText k={`profile:${oid}`} label="reading your files" waiting />}
    </div>
  )
}

/** A drafted result as the form shows it (the draft route's answer, or the one a conversation's request carries). */
type Drafted = { llm?: string; draft?: any; outgoing?: any; checked?: any; unfound?: number; commitments?: any[] }

const EMPTY_FORM = { result: 'no-issue-found', summary: '', scope: '', evidence: '', addresses: '', tlp: 'GREEN', boundValue: '',
  boundMethod: '', boundInputs: '' }

/** The form and what it discloses, from a drafted result: the text with what is internal replaced as its TLP requires,
 *  each shared fact with its source as Orrery checked it, what stays private, and the replacements. */
function filled(r: Drafted) {
  const raw = r.draft ?? {}
  const out = r.outgoing?.view ?? {}
  const d = { ...raw, ...out, bound: raw.bound ? { ...raw.bound, ...(out.bound ?? {}) } : raw.bound, evidence: raw.evidence }
  const form = {
    ...EMPTY_FORM,
    result: ['no-issue-found', 'issue-found', 'partial'].includes(d.result) ? d.result : 'partial',
    summary: [d.summary, d.impact && `Impact: ${d.impact}`, d.remedy && `Remedy: ${d.remedy}`].filter(Boolean).join('\n\n'),
    scope: d.scope ?? '',
    // public links only: the files and lines it cites stay with you (their SHA-256 is published)
    evidence: (d.evidence ?? []).filter((e: string) => /^https?:\/\//i.test(String(e).trim())).join('\n'),
    tlp: TLPS.includes(String(d.tlp ?? '').toUpperCase()) ? String(d.tlp).toUpperCase() : 'GREEN',
    boundValue: d.bound?.value ?? '',
    boundMethod: d.bound?.method ?? '',
    boundInputs: d.bound?.inputs ?? '',
  }
  const disclosure = {
    llm: r.llm,
    share: d.share ?? [],
    // each shared fact's source and quote as the server's source checker found them, and how many it could not
    checked: r.checked?.share ?? [],
    evidence: r.checked?.evidence ?? [],
    unfound: r.unfound ?? 0,
    keep_private: raw.keep_private ?? [],
    commitments: out.commitments ?? r.commitments ?? [],
    refs: (raw.evidence ?? []).filter((e: string) => !/^https?:\/\//i.test(String(e).trim())).length,
    replaced: r.outgoing?.replacements ?? [],
  }
  return { form, disclosure }
}

function TaskDetail({ t, onClose, request }: { t: Task; onClose: () => void; request: PendingApproval | null }) {
  const verifierId = useStore((s) => s.verifierId)
  const fundRule = useStore((s) => s.verifierView?.fund_rule)
  const orgId = useStore((s) => s.orgId)
  const items = useStore((s) => s.items)
  const classes = useStore((s) => s.classes)
  const push = useStore((s) => s.pushToast)
  const set = useStore((s) => s.set)
  const members = useStore((s) => s.community?.members)
  // your own organization's chokepoint of the same title opens in its card
  const ownCp = (o: Task['orgChokepoints'][number]) => {
    const s = useStore.getState()
    return o.orgId && o.orgId === s.orgId ? s.bundle?.triage?.chokepoints.find((c) => c.title === o.title) : undefined
  }
  const [plan, setPlan] = useState<any>(null)
  const [planModel, setPlanModel] = useState<string | null>(null)
  const [busy, setBusy] = useState<string | null>(null)
  // a conversation's request to publish a result opens with the result it drafted, ready for review
  const asked = request?.approval.action === 'publish_result'
    ? filled({ draft: request.approval.args?.draft, outgoing: request.approval.outgoing, checked: request.approval.checked,
               unfound: request.approval.unfound, commitments: request.approval.args?.commitments })
    : null
  const [form, setForm] = useState({ ...(asked?.form ?? EMPTY_FORM), addresses: '' })
  const [showForm, setShowForm] = useState(!!asked)
  const [disclosure, setDisclosure] = useState<any>(asked?.disclosure ?? null)
  // Publish result first shows what will be published and whom it reaches; only its confirm step publishes
  const [confirming, setConfirming] = useState(false)
  const names = useMemo(() => new Map([...items, ...classes].map((i) => [i.id, i.title])), [items, classes])

  const draft = async () => {
    setBusy('draft')
    try {
      const r = await api.post<any>(`/verifiers/${verifierId}/draft`, { need_id: t.need.id })
      // the form shows what would be published: the draft with what is internal replaced as its TLP requires
      const f = filled(r)
      setForm((cur) => ({ ...f.form, addresses: cur.addresses }))
      setDisclosure(f.disclosure)
      setShowForm(true)
      push('Draft written from your own files. Review it before you submit.', 'good')
    } catch (e: any) {
      push(e.message, 'bad')
    } finally {
      setBusy(null)
    }
  }
  const genPlan = async () => {
    setBusy('plan')
    try {
      const r = await api.post<any>(`/verifiers/${verifierId}/plan`, { need_id: t.need.id })
      setPlan(r.plan)
      setPlanModel(r.llm ?? null)
    } catch (e: any) {
      push(e.message, 'bad')
    } finally {
      setBusy(null)
    }
  }
  const claim = async () => {
    if (request?.approval.action === 'claim_need') {
      // the conversation's request to claim this need, approved here
      if (await decideRequest(request, 'approve', { target: t.need.id })) {
        await loadCommunity()
        await loadVerifier()
      }
      return
    }
    try {
      await api.post(`/community/needs/${t.need.id}/claim`, { verifier: verifierId })
      await loadCommunity()
      await loadVerifier()
      push('Claimed — institutions and supervisors can see it is in progress', 'good', { label: 'Undo', run: async () => {
        await api.post(`/community/needs/${t.need.id}/unclaim`, { verifier: verifierId })
        await loadCommunity(); await loadVerifier()
      } }, 15000)
    } catch (e: any) {
      push(e.message, 'bad') // an answered need, or one your profile does not cover
    }
  }
  // this provider works on the need: it can tell the community it no longer does (Claim task takes it again)
  const mine = !!verifierId && (t.need.claims ?? []).includes(verifierId)
  const unclaim = async () => {
    try {
      await api.post(`/community/needs/${t.need.id}/unclaim`, { verifier: verifierId })
      await loadCommunity()
      await loadVerifier()
      push('Unclaimed — others see that you no longer work on it', 'good', { label: 'Undo', run: async () => {
        await api.post(`/community/needs/${t.need.id}/claim`, { verifier: verifierId })
        await loadCommunity(); await loadVerifier()
      } }, 15000)
    } catch (e: any) {
      push(e.message, 'bad')
    }
  }
  const submit = async () => {
    setBusy('submit')
    const finding = {
      need_id: t.need.id,
      verifier_id: verifierId,
      result: form.result,
      summary: form.summary,
      scope: form.scope,
      evidence: form.evidence.split('\n').filter(Boolean),
      addresses: form.addresses.split(/[\s,]+/).filter((a) => /^0x[0-9a-fA-F]{40}$/.test(a)),
      methods: plan?.steps?.map((s: any) => s.method) ?? [],
      tlp: form.tlp,
      bound: form.boundValue ? { value: form.boundValue, method: form.boundMethod, inputs: form.boundInputs } : undefined,
      disclosure: disclosure ?? undefined,
    }
    if (request?.approval.action === 'publish_result') {
      // the conversation's request to publish this result, approved as reviewed here
      const a = await decideRequest(request, 'approve', { target: t.need.id, finding })
      setBusy(null)
      setConfirming(false)
      if (a?.status === 'done') {
        await loadCommunity()
        await loadVerifier()
        onClose()
      }
      return
    }
    try {
      const r = await api.post<any>('/community/findings', finding)
      const asked = Array.isArray(r.answers) ? r.answers.length : (r.answers ?? 0)
      const replaced = Array.isArray(r.replaced) ? r.replaced.length : 0
      const counted = r.verification?.status === 'verified'
      const first = r.verification?.first_party === true
      push(
        (counted
          ? `Result published, counted${first ? ' (your declaration, first party)' : ''} · ` +
            (t.need.status === 'answered'
              ? 'the need stays answered by the first counted result'
              : `it answers ${asked} organization(s)' need` +
                (r.finding?.result === 'partial' ? ' for the part it covers: the need stays open for the rest' : '')) +
            (r.contribution
              ? " · recorded as a contribution: verifying another organization's risk (the operator confirms it)"
              : ` · not a contribution: ${r.why_not_a_contribution}`)
          : `Result published as not on the list: ${r.verification?.why ?? 'not on the trusted verifier list'}. It is not a contribution; the need stays open`) +
          (replaced ? ` · ${replaced} internal value(s) replaced before it left` : '') +
          // published all the same when what follows failed: it is told again by itself, or from Your findings
          (r.delivery?.undelivered ? `. ${r.delivery.undelivered}: see Your findings` : ''),
        counted && !r.delivery?.undelivered ? 'good' : 'warn',
      )
      await loadCommunity()
      await loadVerifier()
      onClose()
    } catch (e: any) {
      push(e.message, 'bad')
    } finally {
      setBusy(null)
      setConfirming(false)
    }
  }
  return (
    <div className="detail glass strong" style={{ width: 470 }}>
      <button className="btn sm ghost close" onClick={onClose}>
        ✕
      </button>
      <div className="kicker" style={{ color: '#7cf7ff' }}>
        Verification need · {t.need.status}
        {t.agent ? ` · agent rank ${t.agent.rank}${t.agent.effort_days ? ` · ~${t.agent.effort_days} days` : ''}` : ''}
      </div>
      <h2>{t.need.title}</h2>
      {request && <RequestBanner p={request} approveWith={request.approval.action === 'claim_need' ? 'Claim task' : 'Publish result'} />}
      <div className="state-explain" style={{ ['--sc' as any]: '#7cf7ff' }}>
        <div>
          <b>Question.</b> {t.need.question}
        </div>
      </div>
      <div className="section">
        <div className="h">{t.agent ? `Why the agent ranks it ${t.agent.rank} for you (${t.agent.fit})` : 'Why it is listed here'}</div>
        {t.agent ? (
          <ul className="because" style={{ ['--pc' as any]: '#7cf7ff' }}>
            {t.agent.why.map((w, i) => (
              <li key={i}>{w}</li>
            ))}
          </ul>
        ) : (
          <div className="muted" style={{ fontSize: 11.5 }}>
            {t.need.status === 'answered' ? 'Need answered by another provider' : 'Open need'}, with {t.institutions} institution and {t.supervisors} supervisor signal(s); {t.covers ? 'you declare this target.' : 'not one of your declared modules.'} Use
            “Recommend with agent” for a judgment of fit, value and method.
          </div>
        )}
      </div>
      <div className="section">
        <div className="h">Who needs it</div>
        <div className="need-facts-box">{whoNeedsIt(t)}</div>
        {t.signals.map((m, i) => (
          <div key={i} className="row" style={{ fontSize: 12, marginBottom: 4 }}>
            <span className="tag" style={{ color: m.role === 'supervisor' ? '#d9ccff' : 'var(--community)' }}
              {...pressable(members?.some((x) => x.id === m.from) && (() => set({ selection: { kind: 'member', id: m.from } })))}>
              {m.name} {m.sample && <span className="sample-badge">sample</span>}
            </span>
            <span className="muted">
              {m.role}
              {m.exposure_band ? ` · exposure ${m.exposure_band}` : ''}
              {m.scope ? ` · ${m.scope}` : ''}
            </span>
          </div>
        ))}
        {t.orgChokepoints.map((o, i) => {
          const cp = ownCp(o)
          return (
            <div key={`${o.org}-${i}`} className="muted" style={{ fontSize: 11.5 }}>
              also an open chokepoint for {o.org}:{' '}
              {cp ? (
                <a className="ref-link" {...pressable(() => backTo({ kind: 'chokepoint', id: cp.id, title: o.title }))}>
                  {o.title}
                </a>
              ) : (
                o.title
              )}
            </div>
          )
        })}
        <div className="muted" style={{ fontSize: 11.5, marginTop: 4 }}>
          Providers that cover it: {t.providers.length ? t.providers.join(', ') : 'none declares this target yet'}.
        </div>
      </div>
      <div className="section">
        <div className="h">Answers that count</div>
        <div className="need-facts-box">
          {t.need.status === 'answered' && <div style={{ fontSize: 11.5, marginBottom: 4 }}>{ANSWERED}</div>}
          <div className="muted" style={{ fontSize: 11.5 }}>
            {t.countsFrom.length ? t.countsFrom.join(', ') : 'No verifier is on the list for it yet'}.{' '}
            {t.trusted.status === 'verified'
              ? `Yours does${t.contribution ? ", and is recorded as a contribution: verifying another organization's risk (the operator confirms it)" : ''}.`
              : `Yours would be published as not on the list (${t.trusted.why}): not a contribution, and the need stays open.`}
            {t.unverified > 0 ? ` ${t.unverified} result${t.unverified === 1 ? '' : 's'} not on the list ${t.unverified === 1 ? 'was' : 'were'} published for it.` : ''}
          </div>
          {!!t.need.partly?.length && (
            <div className="muted" style={{ fontSize: 11.5, marginTop: 4 }}>
              Partly answered by {t.need.partly.length === 1 ? 'a counted result' : `${t.need.partly.length} counted results`}{' '}
              ({t.need.partly.map((id) => names.get(id) ?? id).join(', ')}); it stays open for the rest.
            </div>
          )}
        </div>
      </div>
      {t.related.length > 0 && (
        <div className="section">
          <div className="h">Related records</div>
          {t.related.slice(0, 5).map((p) => (
            <div key={p} className="pressure-row" style={{ fontSize: 11.5, color: 'var(--text2)' }} {...pressable(() => set({ selection: { kind: 'item', id: p } }))}>
              <span style={{ color: 'var(--threat)' }}>●</span> {names.get(p) ?? p}
            </div>
          ))}
        </div>
      )}
      <div className="section">
        <div className="h">Recommended methods</div>
        {(t.agent?.methods ?? []).map((m, i) => (
          <div key={i} className="method">
            <div className="nm">
              <span>{m.name}</span>
              <span className="tl">{m.tool}</span>
            </div>
            <p>{m.why}</p>
            {m.declared === false && <p style={{ color: 'var(--choke)' }}>not in your declared methods</p>}
          </div>
        ))}
        {!t.agent && <div className="muted" style={{ fontSize: 11.5 }}>The agent proposes methods when it ranks the needs, and in the plan below.</div>}
        <div className="muted" style={{ fontSize: 11.5 }}>Evidence requested: {t.need.evidence_needed.join(' · ')}</div>
      </div>
      <div className="section">
        <div className="h">Automation</div>
        <div className="actions">
          <button className="btn sm primary" disabled={!!busy || !!asked} onClick={draft}
            title={asked ? 'This review is of the result the conversation drafted: decline the request to draft another'
              : 'Answer from your own records (the files you uploaded in Use)'}>
            {busy === 'draft' ? <span className="spin" /> : null} Draft from our files
          </button>
          <button className="btn sm" disabled={!!busy} onClick={genPlan}>
            {busy === 'plan' ? <span className="spin" /> : null} Draft verification plan & scaffold
          </button>
          {t.need.status === 'open' && t.covers && (
            <button className={`btn sm ${request?.approval.action === 'claim_need' ? 'primary' : ''}`} onClick={claim}>
              Claim task
            </button>
          )}
          {mine && t.need.status !== 'answered' && (
            <button className="btn sm ghost" onClick={unclaim} title="Tell the community you no longer work on it">
              Unclaim task
            </button>
          )}
          {t.covers ? (
            <button className="btn sm gold" onClick={() => setShowForm((x) => !x)}>
              Submit finding
            </button>
          ) : (
            <span className="muted" style={{ fontSize: 11 }} title="Add it to what you operate, maintain or can verify in your profile">
              Your profile does not cover {t.targetName}: you can answer once it does.
            </span>
          )}
        </div>
        {orgId && <History oid={orgId} subject="need" id={t.need.id} version={`${t.need.status}|${mine}|${busy ?? ''}`} />}
        {plan && (
          <div style={{ marginTop: 10 }}>
            <MockReply model={planModel} />
            <div style={{ fontSize: 12, color: 'var(--text2)' }}>
              <b style={{ color: 'var(--text)' }}>Scope.</b> {plan.scope}
            </div>
            <ol style={{ paddingLeft: 18, fontSize: 12, color: 'var(--text2)' }}>
              {(plan.steps ?? []).map((s: any, i: number) => (
                <li key={i} style={{ marginBottom: 5 }}>
                  <b style={{ color: 'var(--text)' }}>{s.title}</b> <span className="mono" style={{ fontSize: 10, color: 'var(--accent)' }}>{s.method}</span>
                  <div>{s.detail}</div>
                  <div className="muted">→ {s.evidence_produced}</div>
                </li>
              ))}
            </ol>
            {plan.scaffold?.code && (
              <div className="out">
                <div className="bar2">
                  <span>{plan.scaffold.filename}</span>
                  <button
                    className="btn sm"
                    onClick={() => {
                      const a = document.createElement('a')
                      a.href = URL.createObjectURL(new Blob([plan.scaffold.code], { type: 'text/plain' }))
                      a.download = plan.scaffold.filename || 'scaffold.txt'
                      a.click()
                    }}
                  >
                    Download
                  </button>
                </div>
                <pre>{plan.scaffold.code}</pre>
              </div>
            )}
            {plan.exit_criteria && <div className="muted" style={{ fontSize: 11.5, marginTop: 6 }}>Exit criteria: {plan.exit_criteria.join(' · ')}</div>}
          </div>
        )}
        {showForm && (
          <div style={{ marginTop: 12 }}>
            <MockReply model={disclosure?.llm} />
            <div className="field">
              {disclosure && (
                <div className="ledger" style={{ marginBottom: 10 }}>
                  <div className="ledger-grid">
                    <div className="lcol">
                      <div className="lh">Shared in this result</div>
                      <ul>
                        {disclosure.share.map((x: any, i: number) => {
                          const b = disclosure.checked?.[i]
                          return (
                            <li key={i}>
                              {x.what} <span className="muted">— answers: {x.answers}</span>{' '}
                              {b ? <RefChip b={{ ...b, fact: undefined }} /> : <span className="unfound">no source given</span>}
                              {b && b.ok === false ? <span className="unfound"> {b.note ?? 'not found'}</span> : null}
                            </li>
                          )
                        })}
                      </ul>
                      {!!disclosure.commitments.length && (
                        <div className="muted" style={{ fontSize: 11 }}>
                          + SHA-256 of {disclosure.commitments.length} cited file(s), not their content
                        </div>
                      )}
                      {!!disclosure.refs && (
                        <div className="muted" style={{ fontSize: 11 }}>
                          {disclosure.refs} file and line reference(s) stay with you
                        </div>
                      )}
                      <BasisRow list={disclosure.evidence} label="Rests on" facts={false} />
                      {!!disclosure.unfound && (
                        <div className="unfound">
                          {disclosure.unfound} of its sources could not be found in your files or the records: check them
                          before you publish.
                        </div>
                      )}
                    </div>
                    <div className="lcol">
                      <div className="lh">Stays with you</div>
                      <ul className="priv">
                        {disclosure.keep_private.map((x: any, i: number) => (
                          <li key={i}>
                            {x.what} <span className="muted">— {x.why}</span>
                          </li>
                        ))}
                      </ul>
                      {!!disclosure.replaced?.length && (
                        <>
                          <div className="lh" title="Submitting replaces again as the TLP you choose requires">
                            Replaced in the text below before it leaves
                          </div>
                          <ReplacedList reps={disclosure.replaced} />
                        </>
                      )}
                    </div>
                  </div>
                </div>
              )}
              <label>Result</label>
              <select value={form.result} onChange={(e) => setForm({ ...form, result: e.target.value })}>
                <option value="no-issue-found">No issue found within scope</option>
                <option value="issue-found">Issue found</option>
                <option value="partial">Partially verified</option>
              </select>
            </div>
            <div className="field">
              <label>Scope (versions, addresses, commit)</label>
              <input type="text" value={form.scope} onChange={(e) => setForm({ ...form, scope: e.target.value })} placeholder="e.g. SpokePool 0x5c7B…35C5 at block 26105000; relayer v3" />
            </div>
            <div className="field">
              <label>Summary</label>
              <textarea value={form.summary} onChange={(e) => setForm({ ...form, summary: e.target.value })} />
            </div>
            <div className="field">
              <label>Loss bound you verified (optional) — what can be lost through this target, at most</label>
              <input type="text" value={form.boundValue} onChange={(e) => setForm({ ...form, boundValue: e.target.value })} placeholder="e.g. ≤ $250k in flight per route, per 24h" />
            </div>
            <div className="field">
              <label>How the bound is computed (method and inputs others can re-run)</label>
              <textarea value={form.boundMethod} onChange={(e) => setForm({ ...form, boundMethod: e.target.value })} style={{ minHeight: 46 }}
                placeholder="e.g. route limit read from HubPool config at block N × max fills before the dispute window closes" />
              <input type="text" value={form.boundInputs} onChange={(e) => setForm({ ...form, boundInputs: e.target.value })} placeholder="inputs: contract, block, parameters" style={{ marginTop: 6 }} />
            </div>
            <div className="field">
              <label>Evidence links others can open (one per line; your own files are published as SHA-256 only)</label>
              <textarea value={form.evidence} onChange={(e) => setForm({ ...form, evidence: e.target.value })} style={{ minHeight: 46 }} />
            </div>
            <div className="field">
              <label>Affected contract addresses (optional — matched mechanically against members)</label>
              <input type="text" value={form.addresses} onChange={(e) => setForm({ ...form, addresses: e.target.value })} />
            </div>
            <div className="row">
              <select value={form.tlp} onChange={(e) => setForm({ ...form, tlp: e.target.value })}>
                {TLPS.map((x) => (
                  <option key={x} value={x}>TLP:{x}</option>
                ))}
              </select>
              <button className="btn gold" disabled={!form.summary || confirming || busy === 'submit' || (t.answeredUnverified && t.trusted.status !== 'verified')}
                onClick={() => setConfirming(true)} style={{ marginLeft: 'auto' }}
                title={t.answeredUnverified && t.trusted.status !== 'verified'
                  ? 'You published a result not on the list for this need: another counts once the operator lists you for it' : undefined}>
                {busy === 'submit' ? <span className="spin" /> : null}{' '}
                {t.trusted.status === 'verified'
                  ? `Publish result · counted${t.firstParty ? ' · your declaration' : ''}`
                  : 'Publish result · not on the list'}
              </button>
            </div>
            {confirming && (
              <PublishConfirm t={t} form={form} files={disclosure?.commitments?.length ?? 0} busy={busy === 'submit'}
                onConfirm={submit} onCancel={() => setConfirming(false)} />
            )}
            {t.firstParty && <div className="note">{firstPartyLine(t.targetName)}</div>}
            {t.trusted.status !== 'verified' && (
              <div className="note unverified">
                {t.trusted.why}: this result is published to whom its TLP allows, marked not on the list, is not a contribution
                and leaves the need open.{t.answeredUnverified ? ' You published one for this need already; another counts once the operator lists you for it.' : ''}
              </div>
            )}
            <div className="note">{COUNTED_NOTE}</div>
            <FundRule rule={fundRule} />
          </div>
        )}
      </div>
    </div>
  )
}
