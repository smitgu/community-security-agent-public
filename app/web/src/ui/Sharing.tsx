import { useEffect, useState } from 'react'
import { api } from '../api'
import { useStore } from '../store'
import { isMockReply, MockReply } from './MockReply'
import { loadFailed } from '../loads'
import { LiveText } from './LiveText'
import { OutgoingPreview, type Outgoing } from './Outgoing'
import { BasisRow, RefChip, openRef, parseRef, type Basis } from './Refs'
import { pressable } from './pressable'
import { TLPS, TlpLegend, tlpTitle } from './Tlp'
import { History } from './History'
import { RequestBanner } from './Request'
import { byText, utc } from '../decided'
import { ago, loadShares, originOf, shareTitle, TRIGGER } from '../shares'
import { backTo, openShare } from '../navigate'
import { decideRequest, usePending } from '../requests'
import { type OrgRelations, reachText, useRelations } from '../relations'
import type { By, ContributionType, Delivery, Verification } from '../types'
import { DeliveryNote } from './Delivery'
import { VerifiedTag } from './Trusted'
import { FundRule } from './FundRule'

type ShareDraft = {
  worth_sharing?: boolean
  why_now?: string
  kind?: 'answer' | 'incident-report' | 'advisory'
  target?: string
  title?: string
  result?: string
  scope?: string
  summary?: string
  indicators?: { type?: string; value?: string; note?: string }[]
  what_stopped_it?: string
  impact?: string
  remedy?: string
  evidence?: string[]
  // each shared fact with the line of your files (and the words on it) or the record it comes from
  share?: { what?: string; answers?: string; source?: string; quote?: string }[]
  keep_private?: { what?: string; why?: string }[]
  // the sources as the server's source checker found them (null: the fact names none), and how many it could not find
  checked?: { share: (Basis | null)[]; evidence: Basis[] }
  unfound?: number
  tlp?: string
  tlp_set?: { by: By; at: string }
  keep?: string[]
  audience?: string
}
export type ShareItem = {
  llm?: string
  id: string
  at: string
  ts: number
  trigger: { kind: 'need' | 'incident' | 'alert' | 'disclosure'; title?: string; target?: string; need?: string; incident?: string;
    question?: string; drill?: boolean; relationship?: string; name?: string; release_at?: string }
  // publishing: an approval claimed it and is publishing it now (a draft is published once; another approval meanwhile
  // is refused)
  // waiting: the platform (or, on a local trial, the agent) did not answer when it was to be drafted; drafted once it
  // answers (``waiting`` says why, as the server worded it)
  status: 'waiting' | 'drafting' | 'ready' | 'publishing' | 'published' | 'dismissed' | 'nothing' | 'error'
  waiting?: string
  draft: ShareDraft | null
  seconds?: number
  error?: string
  // why a ready draft is ready again: its publication failed before anything reached others, or a restart interrupted it
  publish_error?: string | null
  interrupted?: string | null
  // why the team's rule that publishes GREEN items without approval did not publish it (some of its sources were not
  // found): it waits for a member's approval
  waits?: string
  // set aside ("Not now"): who, when, and what it was then, so that it can be brought back as it was
  dismissed?: { by: By; at: string; was: 'drafting' | 'ready' | 'nothing' | 'error' }
  // approved_by: the signed-in person, or the team's rule that publishes GREEN items without approval; with what its
  // record's delivery says (how many organizations it reached, never who; why they may not all have been told, and
  // when it is tried again)
  published?: Delivery & { finding?: string; report?: string; at: string; approved_by: By; replaced?: unknown[]
    // an answer to a need: verified or not, as the trusted verifier list said when it was published
    verification?: Verification
    // the record it is in the community
    record?: string }
}
const KIND: Record<string, string> = { answer: 'Answer', 'incident-report': 'Incident report', advisory: 'Advisory' }

/** What a report or advisory is recorded as for the verification fund, as its approver chooses it (never the agent):
 *  sharing from the organization's own risk analysis unless chosen otherwise; one an obligation or agreement requires
 *  names which. An answer to a need is recorded by its publication (a counted result verifies another's risk). */
const RECORDED: [ContributionType, string][] = [
  ['own-analysis', 'sharing from our own risk analysis'],
  ['verification', "verifying another organization's risk"],
  ['required', 'required by an obligation or agreement'],
]
type Kind = { type: ContributionType; basis: string }
const OWN: Kind = { type: 'own-analysis', basis: '' }
const kindReady = (k: Kind) => k.type !== 'required' || !!k.basis.trim()
const kindSent = (k: Kind) => (k.type === 'required' ? { type: k.type, basis: k.basis.trim() } : { type: k.type })

function RecordedAs({ value, onChange, disabled }: { value: Kind; onChange: (k: Kind) => void; disabled: boolean }) {
  return (
    <div className="recorded-as">
      <label className="row">
        Recorded as
        <select aria-label="Recorded as" value={value.type} disabled={disabled}
          onChange={(e) => onChange({ ...value, type: e.target.value as ContributionType })}>
          {RECORDED.map(([k, l]) => (
            <option key={k} value={k}>
              {l}
            </option>
          ))}
        </select>
      </label>
      {value.type === 'required' && (
        <label className="row">
          Which obligation or agreement
          <input type="text" aria-label="Which obligation or agreement" maxLength={300} value={value.basis} disabled={disabled}
            placeholder="e.g. the supervisor's incident-reporting order" onChange={(e) => onChange({ ...value, basis: e.target.value })} />
        </label>
      )}
      <FundRule />
    </div>
  )
}

const reachedCount = (r: number | undefined | null) => r ?? 0

function waitingSentence(reason?: string) {
  const text = (reason ?? '').trim().replace(/\.+$/, '').trimEnd()
  return text ? `${text}.` : ''
}

/** Whom a draft reaches once approved, as the relationships registry says now (the server's `relationships.reach`). A
 *  report or advisory addressed to those who depend on it is published AMBER+STRICT, to them by name. */
function reachOf(rel: OrgRelations | undefined, d: ShareDraft, trigger: string) {
  const need = trigger === 'need'
  const named = !need && d.audience === 'dependents' && ['CLEAR', 'GREEN', 'AMBER'].includes(String(d.tlp ?? '').toUpperCase())
  return reachText(rel, need ? 'answer' : 'report', named ? 'AMBER+STRICT' : d.tlp) ?? '… (reading the relationships)'
}

/** In Use: the sharing drafts waiting for review, each opening in Share (where it is reviewed and approved), and those
 *  the agent is still drafting. Nothing is published from here. */
export function ShareEntry() {
  const oid = useStore((s) => s.orgId)
  const items = useStore((s) => (oid ? s.shares[oid] : undefined))
  const platformName = useStore((s) => s.installation?.platform?.name)
  useEffect(() => {
    if (oid) loadShares(oid).catch(loadFailed('your sharing drafts'))
  }, [oid])
  const ready = (items ?? []).filter((x) => x.status === 'ready')
  const drafting = (items ?? []).filter((x) => x.status === 'drafting')
  const waiting = (items ?? []).filter((x) => x.status === 'waiting')
  const waitingReason = waitingSentence(waiting[0]?.waiting)
  if (!oid || (!ready.length && !drafting.length && !waiting.length)) return null
  return (
    <div className="share-panel share-entry">
      {ready.length > 0 && (
        <div className="sp-h">
          {ready.length === 1 ? 'A sharing draft is ready' : `${ready.length} sharing drafts are ready`} — review in Share
        </div>
      )}
      {ready.slice(0, 4).map((x) => (
        <div key={x.id} className={`share-card ready entry ${x.trigger.drill ? 'drill' : ''}`}
          {...pressable(() => openShare({ kind: 'draft', id: x.id }, originOf(x)), `Review “${shareTitle(x)}” in Share`)}>
          <MockReply model={x.llm} />
          <div className="sc-h">
            <span className="sc-st ready">ready</span>
            <b>{shareTitle(x)}</b>
            <span className="muted">
              {x.trigger.drill ? 'drill · ' : ''}from {TRIGGER[x.trigger.kind] ?? x.trigger.kind} · {ago(x.ts)}
            </span>
          </div>
          <span className="sc-open">Review in Share →</span>
        </div>
      ))}
      {ready.length > 4 && <div className="muted sc-note">and {ready.length - 4} more in Share</div>}
      {drafting.length > 0 && (
        <div className="muted sc-note">
          <span className="spin" /> Your agent is drafting what to share ({drafting.map(shareTitle).join('; ')}); it waits in Share
          for your review.
        </div>
      )}
      {waiting.length > 0 && (
        <div className="mp-err sc-note">
          Waiting for {platformName ?? 'the agent'}: {waiting.map(shareTitle).join('; ')}.{waitingReason && ` ${waitingReason}`}
        </div>
      )}
    </div>
  )
}

/** Share's sharing drafts: what this organization can give the others now, drafted by its agent the moment something
 *  happens (its incident, a need about what it operates or verifies, an alert about it), each reviewed here (the TLP,
 *  whom it reaches, what stays private, the text as it will leave, what a report or advisory is recorded as for the
 *  verification fund) and published only on approval. A draft a conversation asked to publish opens here with that
 *  request, which its approval decides with what was chosen here. */
export function ShareDrafts() {
  const oid = useStore((s) => s.orgId)
  const items = useStore((s) => (oid ? s.shares[oid] : undefined))
  const push = useStore((s) => s.pushToast)
  const review = useStore((s) => s.shareReview)
  const platformName = useStore((s) => s.installation?.platform?.name)
  const rel = useRelations()
  const [busy, setBusy] = useState<string | null>(null)
  // drafts stay short until opened, so the list stays in reach; a ready one shows why it matters now
  const [open, setOpen] = useState<string | null>(null)
  // the preview each draft's approval refers to (what will actually be shared), and a way to prepare it again
  const [previews, setPreviews] = useState<Record<string, Outgoing | null>>({})
  const [fresh, setFresh] = useState(0)
  const [asideOpen, setAsideOpen] = useState(false)
  // what each report or advisory is recorded as for the verification fund, as chosen here before approving it
  const [kinds, setKinds] = useState<Record<string, Kind>>({})
  const recordedFor = (x: ShareItem) => (x.trigger.kind === 'need' ? {} : { contribution: kindSent(kinds[x.id] ?? OWN) })
  useEffect(() => {
    if (oid) loadShares(oid).catch(loadFailed('your sharing drafts'))
  }, [oid])
  // the draft a review opened (from Use, a conversation or the standards view) opens here
  const target = review?.target.kind === 'draft' ? review.target.id : null
  const request = usePending(target && review?.approval?.approval.action === 'publish_share' ? review.approval : null)
  // each time a review is opened (even again on the same draft), its draft opens
  const [shownFor, setShownFor] = useState<typeof review>(null)
  if (target && review !== shownFor) {
    setShownFor(review)
    setOpen(target)
  }
  useEffect(() => {
    if (target) requestAnimationFrame(() => document.getElementById(`share-${target}`)?.scrollIntoView({ behavior: 'smooth', block: 'nearest' }))
  }, [target])
  if (!oid) return null
  const live = (items ?? []).filter((x) => x.status !== 'dismissed' || x.id === target).slice(0, 20)
  // the drafts set aside with Not now, each to bring back as it was
  const aside = (items ?? []).filter((x) => x.status === 'dismissed' && x.id !== target)
  const missing = !!target && !!items && !items.some((x) => x.id === target)
  const shown = open
  const setTlp = async (sid: string, tlp: string) => {
    setBusy(sid)
    try {
      await api.put(`/orgs/${oid}/shares/${sid}`, { tlp })
      await loadShares(oid)
    } catch (e: any) {
      push(e.message, 'bad')
    } finally {
      setBusy(null)
    }
  }
  const setKeep = async (x: ShareItem, value: string, on: boolean) => {
    const cur = x.draft?.keep ?? []
    const keep = on ? [...cur, value] : cur.filter((v) => v !== value)
    setBusy(x.id)
    try {
      await api.put(`/orgs/${oid}/shares/${x.id}`, { keep })
      await loadShares(oid)
    } catch (e: any) {
      push(e.message, 'bad')
    } finally {
      setBusy(null)
    }
  }
  const act = async (sid: string, what: 'publish' | 'dismiss' | 'restore', recorded: object = {}) => {
    setBusy(sid)
    try {
      // approving sends the digest of the preview shown: the server publishes exactly that, or refuses; and what it is
      // recorded as for the verification fund
      const body = what === 'publish' ? { digest: previews[sid]?.digest, ...recorded } : undefined
      const r = await api.post<any>(`/orgs/${oid}/shares/${sid}/${what}`, body)
      if (what === 'publish')
        push(r.undelivered ? `Shared · ${r.undelivered}` : `Shared · reached ${reachedCount(r.reached)} organization(s)`,
          r.undelivered ? 'warn' : 'good')
      if (what !== 'publish') push(what === 'restore' ? 'Brought back · it waits in your drafts again' : 'Draft set aside', 'good',
        { label: 'Undo', run: async () => {
          await api.post(`/orgs/${oid}/shares/${sid}/${what === 'restore' ? 'dismiss' : 'restore'}`)
          await loadShares(oid)
        } }, 15000)
      await loadShares(oid)
    } catch (e: any) {
      push(e.message, 'bad')
      setFresh((n) => n + 1) // what will be shared may have changed: show it again
    } finally {
      setBusy(null)
    }
  }
  // a published draft whose recipients were not all told: they are told now, its record as it was published
  const deliver = async (sid: string) => {
    setBusy(sid)
    try {
      const r = await api.post<{ reached: number }>(`/orgs/${oid}/shares/${sid}/deliver`)
      push(`Its recipients were told · reached ${reachedCount(r.reached)} organization(s)`, 'good')
    } catch (e: any) {
      push(e.message, 'bad')
    } finally {
      await loadShares(oid).catch(loadFailed('your sharing drafts'))
      setBusy(null)
    }
  }
  // the conversation's request to publish this draft, approved with the preview shown here (its digest): the server
  // checks it is the request's own draft and publishes exactly that, or refuses
  const approveRequest = async (x: ShareItem) => {
    if (!request) return
    const sid = x.id
    setBusy(sid)
    const r = await decideRequest(request, 'approve', { target: sid, digest: previews[sid]?.digest, ...recordedFor(x) })
    if (!r) setFresh((n) => n + 1)
    await loadShares(oid).catch(loadFailed('your sharing drafts'))
    setBusy(null)
  }
  return (
    <div className="share-panel">
      <div className="sp-h">
        What others need from you now <TlpLegend compact />
      </div>
      {request && missing && (
        <RequestBanner p={request} approveWith="Approve & share"
          problem={`The draft it asks to publish (${target}) is no longer among your drafts: decline it, or ask again.`} />
      )}
      {!live.length && (
        <div className="empty">
          No sharing draft now. Your agent drafts one when your incident, a need about something you operate, maintain or can
          verify, or an alert about it arrives; it waits here for your review.
        </div>
      )}
      {live.map((x) => {
        const d = x.draft
        const waitingReason = x.status === 'waiting' ? waitingSentence(x.waiting) : ''
        const req = request && x.id === target ? request : null
        const preview = previews[x.id]
        const changed = !!req && !!preview && !!req.approval.args?.digest && req.approval.args.digest !== preview.digest
        return (
          <div key={x.id} id={`share-${x.id}`} className={`share-card ${x.status} ${x.trigger.drill ? 'drill' : ''} ${x.id === target ? 'focus' : ''}`}>
            <MockReply model={x.llm} />
            <div className="sc-h" aria-expanded={shown === x.id} {...pressable(() => setOpen(shown === x.id ? null : x.id))}>
              <span className={`sc-st ${x.status}`}>
                {x.status === 'drafting' || x.status === 'publishing' ? <span className="spin" /> : null}
                {x.status === 'drafting'
                  ? 'drafting'
                  : x.status === 'waiting'
                    ? `waits for ${platformName ?? 'the agent'}`
                  : x.status === 'publishing'
                    ? 'being shared'
                    : x.status === 'ready'
                      ? 'ready'
                      : x.status === 'published'
                        ? 'shared'
                        : x.status === 'nothing'
                          ? 'nothing to share'
                          : x.status === 'dismissed'
                            ? 'set aside'
                            : x.status}
              </span>
              <b>{d?.title ?? x.trigger.title ?? x.trigger.question ?? x.trigger.target}</b>
              <span className="muted">
                {x.trigger.drill ? 'drill · ' : ''}from {TRIGGER[x.trigger.kind] ?? x.trigger.kind} · {ago(x.ts)}
                {x.seconds && !isMockReply(x.llm) ? ` · drafted in ${x.seconds}s` : ''}
              </span>
            </div>
            {req && (
              <RequestBanner
                p={req}
                approveWith="Approve & share"
                problem={x.status !== 'ready' ? `This draft is ${x.status === 'published' ? 'already shared' : x.status}: there is nothing to approve.` : undefined}
              />
            )}
            {x.status === 'drafting' && <LiveText k={`share:${x.id}`} label="drafting" waiting />}
            {x.status === 'nothing' && d?.why_now && <div className="sc-why muted">{d.why_now}</div>}
            {x.status === 'ready' && shown !== x.id && d?.why_now && (
              <div className="sc-why sc-peek" {...pressable(() => setOpen(x.id))}>
                <span className="sc-peek-t">{d.why_now}</span>
                <span className="sc-open">Review and share →</span>
              </div>
            )}
            {x.status === 'error' && <div className="mp-err">{x.error}</div>}
            {waitingReason && <div className="mp-err">{waitingReason}</div>}
            {x.status === 'ready' && (x.publish_error || x.interrupted) && <div className="mp-err">{x.publish_error || x.interrupted}</div>}
            {x.status === 'published' && (
              <DeliveryNote d={x.published} busy={busy === x.id} disabled={!!busy} onDeliver={() => deliver(x.id)} />
            )}
            {d && x.status !== 'nothing' && shown === x.id && (
              <div className="sc-body">
                <div className="sc-meta">
                  <span className="tag">{KIND[d.kind ?? ''] ?? d.kind}</span>
                  {d.target && (
                    <span className="tag" title="opens what it is about" {...pressable(() => useStore.getState().set({ selection: { kind: 'cluster', id: d.target! } }))}>
                      {useStore.getState().clusters.find((c) => c.id === d.target)?.name ?? d.target}
                    </span>
                  )}
                  {x.trigger.kind === 'need' && x.trigger.need && (
                    <span className="tag" title="the need this answers" {...pressable(() => openRef(parseRef(`NEED:${x.trigger.need}`)))}>need</span>
                  )}
                  {x.trigger.kind === 'incident' && x.trigger.incident && (
                    <span className="tag" title="opens the incident it comes from, in Use"
                      {...pressable(() => backTo({ kind: 'incident', id: x.trigger.incident! }))}>incident</span>
                  )}
                  {x.status === 'ready' ? (
                    <select
                      className={`tag tlp ${String(d.tlp).toLowerCase().replace('+', '-')}`}
                      title={`${tlpTitle(d.tlp)} Change it before you approve.`}
                      value={d.tlp}
                      disabled={!!busy}
                      onChange={(e) => setTlp(x.id, e.target.value)}
                    >
                      {TLPS.map((t) => (
                        <option key={t} value={t}>
                          TLP:{t}
                        </option>
                      ))}
                    </select>
                  ) : (
                    <span className={`tag tlp ${String(d.tlp).toLowerCase().replace('+', '-')}`} title={tlpTitle(d.tlp)}>
                      TLP:{d.tlp}
                    </span>
                  )}
                  <span className="tag" title="as the relationships of this community say now">to {reachOf(rel, d, x.trigger.kind)}</span>
                  {d.tlp_set && <span className="muted">TLP set by {byText(d.tlp_set.by)}</span>}
                </div>
                {d.why_now && <div className="sc-why">Why now: {d.why_now}</div>}
                {x.waits && x.status === 'ready' && <div className="unfound">This draft {x.waits}.</div>}
                {d.summary && <div className="sc-sum">{d.summary}</div>}
                {!!d.indicators?.length && (
                  <div className="sc-ind">
                    {d.indicators.map((i, j) => (
                      <code key={j} title={i.note}>
                        {i.type}: {i.value}
                      </code>
                    ))}
                  </div>
                )}
                {d.what_stopped_it && <div className="sc-line">What stopped it: {d.what_stopped_it}</div>}
                {d.remedy && <div className="sc-line">What others can do: {d.remedy}</div>}
                <div className="muted sc-note">Your draft, as your agent wrote it (it stays with you):</div>
                {!!d.unfound && (
                  <div className="unfound">
                    {d.unfound} of its sources could not be found in your files or the records (marked below): check them
                    before you approve.
                  </div>
                )}
                <div className="sc-cols">
                  <div>
                    <div className="k">Shared</div>
                    {(d.share ?? []).map((s, j) => {
                      const b = d.checked?.share?.[j]
                      return (
                        <div key={j} className="sc-item">
                          {s.what}
                          {s.answers ? <span className="muted"> — {s.answers}</span> : null}{' '}
                          {b ? <RefChip b={{ ...b, fact: undefined }} /> : <span className="unfound">no source given</span>}
                          {b && b.ok === false ? <span className="unfound"> {b.note ?? 'not found'}</span> : null}
                        </div>
                      )
                    })}
                  </div>
                  <div>
                    <div className="k">Kept private</div>
                    {(d.keep_private ?? []).map((s, j) => (
                      <div key={j} className="sc-item">
                        {s.what}
                        {s.why ? <span className="muted"> — {s.why}</span> : null}
                      </div>
                    ))}
                    {!!d.evidence?.length && (
                      <>
                        <div className="muted sc-note">{d.evidence.length} file reference(s): only their SHA-256 is published</div>
                        <BasisRow list={d.checked?.evidence ?? d.evidence} label="Rests on" facts={false} />
                      </>
                    )}
                  </div>
                </div>
                {x.status === 'ready' && (
                  <OutgoingPreview
                    oid={oid}
                    sid={x.id}
                    version={`${d.tlp}|${(d.keep ?? []).join(',')}|${fresh}`}
                    keep={d.keep ?? []}
                    onKeep={(v, on) => setKeep(x, v, on)}
                    onReady={(o) => setPreviews((p) => ({ ...p, [x.id]: o }))}
                  />
                )}
                {changed && (
                  <div className="unfound">
                    What will be shared changed since the request was prepared (now TLP:{preview!.tlp}): approving publishes what
                    is shown above.
                  </div>
                )}
                {x.status === 'ready' && !x.trigger.drill && x.trigger.kind !== 'need' && (
                  <RecordedAs value={kinds[x.id] ?? OWN} disabled={!!busy} onChange={(k) => setKinds((m) => ({ ...m, [x.id]: k }))} />
                )}
                {x.status === 'ready' && (
                  <div className="sc-act">
                    {x.trigger.drill ? (
                      <span className="muted">Drill: rehearsed here, never sent to the community.</span>
                    ) : (
                      <button
                        className="btn primary sm"
                        disabled={!!busy || !previews[x.id] || !kindReady(kinds[x.id] ?? OWN)}
                        title="Publishes exactly what is shown under “What will actually be shared”"
                        onClick={() => (req ? approveRequest(x) : act(x.id, 'publish', recordedFor(x)))}
                      >
                        {busy === x.id ? <span className="spin" /> : null} Approve &amp; share
                      </button>
                    )}
                    <button className="btn sm ghost" disabled={!!busy} onClick={() => act(x.id, 'dismiss')}>
                      Not now
                    </button>
                  </div>
                )}
                {x.status === 'published' && x.published && (
                  <div className="sc-done">
                    ✓ shared {x.published.at.slice(11, 16)}
                    {x.published.finding || x.published.report ? (
                      <>
                        {' '}as <RefChip b={{ ref: (x.published.finding || x.published.report)!, kind: 'record' }} />
                      </>
                    ) : null}{' '}
                    {x.published.finding && x.published.verification && <VerifiedTag v={x.published.verification} />}
                    · approved by {byText(x.published.approved_by)} ·{' '}
                    {x.published.undelivered
                      ? 'its recipients may not all have been told yet'
                      : `reached ${reachedCount(x.published.reached)} organization(s) that depend on it`}
                    {x.published.replaced ? ` · ${x.published.replaced.length} internal value(s) replaced before it left` : ''}
                    <Acknowledged id={x.published.finding || x.published.report} />
                  </div>
                )}
                <History oid={oid} subject="share" id={x.id} version={`${x.status}|${d.tlp}|${(d.keep ?? []).length}`} />
              </div>
            )}
          </div>
        )
      })}
      {aside.length > 0 && (
        <div className="sc-aside">
          <button className="btn sm ghost" aria-expanded={asideOpen} onClick={() => setAsideOpen((v) => !v)}>
            Set aside · {aside.length}
          </button>
          {asideOpen && aside.map((x) => (
            <div key={x.id} className="share-card dismissed">
              <div className="sc-h">
                <span className="sc-st dismissed">set aside</span>
                <b>{x.draft?.title ?? shareTitle(x)}</b>
                <span className="muted">
                  {x.dismissed ? `by ${byText(x.dismissed.by)}, ${utc(x.dismissed.at)}` : ''}
                </span>
              </div>
              {x.dismissed?.was === 'drafting' ? (
                <div className="muted sc-note">Set aside while your agent drafted it: no draft was kept.</div>
              ) : (
                <div className="sc-act">
                  <button className="btn sm" disabled={!!busy} onClick={() => act(x.id, 'restore')}
                    title={`Back in your drafts as it was (${x.dismissed?.was === 'nothing' ? 'nothing to share' : x.dismissed?.was})`}>
                    {busy === x.id ? <span className="spin" /> : null} Bring back
                  </button>
                </div>
              )}
            </div>
          ))}
        </div>
      )}
    </div>
  )
}

/** For a published record that went along a relationship asking for receipts: how many acknowledged it (never who). */
function Acknowledged({ id }: { id?: string }) {
  const sent = useRelations()?.sent.find((x) => !!id && (x.items ?? []).includes(id))
  if (!sent) return null
  return (
    <span>
      {' '}· receipt acknowledged by {sent.acknowledged} of {sent.acknowledged + sent.awaiting} recipient(s) asked for one
    </span>
  )
}
