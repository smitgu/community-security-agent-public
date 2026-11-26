import { useEffect, useState } from 'react'
import { api } from '../api'
import { loadCommunity } from '../App'
import { type PendingApproval, type ShareSection, useStore } from '../store'
import type { Chokepoint, NeedDraft } from '../types'
import { CollapseButton } from './Collapse'
import { ShareDrafts } from './Sharing'
import { ContributionCard, Contributions } from './Contributions'
import { NeedWithdrawal } from './NeedWithdrawal'
import { RequestBanner } from './Request'
import { History } from './History'
import { MockReply } from './MockReply'
import { TLPS, tlpTitle } from './Tlp'
import { pressable } from './pressable'
import { isMockReply } from './MockReply'
import { loadIncidents } from './Incidents'
import { loadFailed } from '../loads'
import { backTo, openShare, originText } from '../navigate'
import { decideRequest, usePending } from '../requests'
import { reachText, useRelations } from '../relations'
import { Receipts, RelationshipsList } from './Relations'
import { TrustedList } from './Trusted'
import { Disclosures } from './roles/Disclosures'
import { Placed, ReplacedList } from './Outgoing'
import { FundBox, FundRule } from './FundRule'
import { restoreReview } from '../place'

const SECTIONS: [ShareSection, string][] = [
  ['drafts', 'Sharing drafts'],
  ['needs', 'Contributions to Needs'],
]

/** The Share screen: what the organization a member acts for publishes and contributes. It is open to every member
 *  acting for an organization, with or without a provider role. At the top, what its contributions are this quarter
 *  for the verification fund, under the fund's provisional rule (``FundBox``). **Sharing drafts**: what its agent
 *  drafted for others (an incident report, an advisory, an answer), the information needs it asks the community, each
 *  reviewed here (TLP, whom it reaches, what stays private, what it is recorded as) and published only on approval.
 *  **Contributions to Needs**: others' needs about what its profile says it operates, maintains or can verify,
 *  answered from its own files. Opening it prepares a review; nothing is published by opening it. */
export function SharePanel() {
  const auth = useStore((s) => s.auth)
  const oid = useStore((s) => s.orgId)
  const bundle = useStore((s) => s.bundle)
  const section = useStore((s) => s.shareSection)
  const review = useStore((s) => s.shareReview)
  const view = useStore((s) => s.verifierView)
  const set = useStore((s) => s.set)
  const incidents = useStore((s) => s.incidents)
  const fromIncident = review?.from?.kind === 'incident' ? review.from.id : null
  const known = !!fromIncident && !!incidents?.items.some((x) => x.id === fromIncident)
  // the incident a review came from is named by what is stored now: read it when the list holds no such incident
  useEffect(() => {
    if (oid && fromIncident && !known) loadIncidents(oid).catch(loadFailed('your incidents'))
  }, [oid, fromIncident, known])
  const ready = useStore((s) => (oid ? (s.shares[oid] ?? []).filter((x) => x.status === 'ready').length : 0))
  const name = bundle?.org?.name ?? bundle?.meta.name ?? auth?.orgName ?? auth?.org ?? null
  const counts: Record<ShareSection, number | null> = { drafts: ready || null, needs: view ? view.tasks.length : null }
  return (
    <>
      <div className="hud right glass slide-in share-screen">
        <div className="panel-top">
          <div className="org-title">
            <span className="mark share" />
            <div style={{ minWidth: 0 }}>
              <h2>{name ?? 'Share'}</h2>
              <div className="meta">What you publish and contribute to others, acting for {name ?? 'no organization'}</div>
            </div>
            <CollapseButton k="panel" />
          </div>
          {review?.from && (review.target.kind === 'task') === (section === 'needs') && (
            <div className="origin">
              Opened from {originText(review.from, incidents)} ·{' '}
              <a className="ref-link" {...pressable(() => backTo(review.from!))}>
                ← back
              </a>
            </div>
          )}
          <div className="tabs" role="tablist" aria-label="Share">
            {SECTIONS.map(([k, l]) => (
              <button key={k} role="tab" aria-selected={section === k} className={section === k ? 'on' : ''} onClick={() => set({ shareSection: k })}>
                {l}
                {counts[k] != null && <span className="n">{counts[k]}</span>}
              </button>
            ))}
          </div>
        </div>
        <div className="panel-body">
          {!oid ? (
            <div className="empty">
              You act for no organization now: choose one in your account menu (or on the first screen) to share for it.
            </div>
          ) : review?.restoring ? (
            <div className="empty" role="alert">
              <b>Restoring the original request for this review</b>
              <p>{review.restoring.error ?? 'Reading its current state from your private conversation. Nothing is published while this is checked.'}</p>
              {review.restoring.error && <button className="btn" onClick={() => auth && void restoreReview(auth)}>Read request again</button>}
              <button className="btn ghost" onClick={() => {
                const original = review.restoring!
                set({ shareReview: null })
                backTo({ kind: 'chat', key: original.key, conversation: original.conversation })
              }}>Return to the original conversation</button>
            </div>
          ) : section === 'drafts' ? (
            <>
              <FundBox />
              <Receipts />
              <Disclosures />
              <NeedReview />
              <ShareDrafts />
              <InformationNeeds />
              <RelationshipsList />
              <TrustedList />
            </>
          ) : (
            <>
              <FundBox />
              <Contributions />
            </>
          )}
        </div>
      </div>
      {oid && section === 'needs' && !review?.restoring && <ContributionCard />}
    </>
  )
}

/** The need this organization disclosed about one of its chokepoints, if any. */
function useMine(c: Chokepoint | undefined) {
  const oid = useStore((s) => s.orgId)
  const needs = useStore((s) => s.community?.needs)
  return c ? needs?.find((n) => n.target === c.target && n.requesters.some((d) => d.from === oid)) : undefined
}

/** The information need open for review: the chokepoint it is for, as the analysis left it, and its preparation. */
function NeedReview() {
  const review = useStore((s) => s.shareReview)
  const chokes = useStore((s) => s.bundle?.triage?.chokepoints)
  const request = usePending(review?.target.kind === 'need' && review.approval?.approval.action === 'disclose_need' ? review.approval : null)
  if (review?.target.kind !== 'need') return null
  const id = review.target.chokepoint
  const c = chokes?.find((x) => x.id === id)
  if (!c)
    return (
      <div className="share-card focus">
        {request ? (
          <RequestBanner p={request} approveWith="Disclose this need"
            problem={`The chokepoint it is about (${id}) is not in your current analysis: decline the request, or run the analysis in Use.`} />
        ) : (
          <div className="mp-err">The chokepoint {id} is not in your current analysis.</div>
        )}
      </div>
    )
  return <NeedPrep key={`${c.id}|${request?.approval.id ?? ''}`} c={c} request={request} />
}

/** Preparing an information need for one chokepoint: what would be disclosed (drafted from the analysis), what stays in
 *  the workspace, its TLP and whom it reaches, anonymity and the exposure band; then Disclose. When an open need this
 *  organization may see already asks the same (``joins``), it says so: that need's words are what those it reaches read,
 *  and the words drafted here are not published. A conversation's request to disclose it opens here with its TLP, and
 *  Disclose decides it. When what was shown no longer holds, the server refuses it and it is prepared again. */
function NeedPrep({ c, request }: { c: Chokepoint; request: PendingApproval | null }) {
  const oid = useStore((s) => s.orgId)!
  const community = useStore((s) => s.community)
  const cached = useStore((s) => s.needDrafts[c.id])
  const push = useStore((s) => s.pushToast)
  const rel = useRelations()
  const asked = String(request?.approval.args?.tlp ?? '').toUpperCase()
  const [tlp, setTlp] = useState(TLPS.includes(asked) ? asked : 'GREEN')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [includeBand, setIncludeBand] = useState(true)
  const [anonymous, setAnonymous] = useState(true)
  const mine = useMine(c)
  const others = community?.needs.filter((n) => n.target === c.target && !n.requesters.some((d) => d.from === oid)) ?? []
  // Prepare the disclosure again when the TLP changes. Publish only after the preview matches the selected TLP.
  const draft: NeedDraft | null = cached ?? null
  const ready = !!draft && draft.outgoing?.tlp === tlp
  const joins = draft?.joins ?? null
  // a need keeps the strictest TLP any asker chose (TLPS: the loosest first)
  const reached = joins && TLPS.indexOf(joins.tlp) > TLPS.indexOf(tlp) ? joins.tlp : tlp
  const approveWith = joins ? 'Add our signal to this need' : 'Disclose this need'
  const prepareAgain = () => {
    const { [c.id]: _stale, ...rest } = useStore.getState().needDrafts
    useStore.getState().set({ needDrafts: rest })
  }
  useEffect(() => {
    if (ready || mine) return
    let live = true
    // preparing it may have the agent draft the request (stored with the analysis); it discloses nothing
    api
      .post<NeedDraft>(`/orgs/${oid}/need-draft`, { chokepoint_id: c.id, tlp })
      .then((d) => live && useStore.getState().set({ needDrafts: { ...useStore.getState().needDrafts, [c.id]: d } }))
      .catch((e) => live && setError(String(e.message ?? e)))
    return () => {
      live = false
    }
  }, [oid, c.id, tlp, ready, mine])
  useEffect(() => {
    requestAnimationFrame(() => document.getElementById(`need-${c.id}`)?.scrollIntoView({ behavior: 'smooth', block: 'nearest' }))
  }, [c.id])
  const disclose = async () => {
    if (!draft || !ready) return
    setBusy(true)
    // Submit the digest of the reviewed disclosure for this TLP and the choices made here.
    const choice = { tlp, digest: draft.outgoing.digest, include_band: includeBand, anonymous }
    try {
      if (request) {
        // the conversation's request to disclose this need, approved with the choices made here
        const a = await decideRequest(request, 'approve', { target: c.id, ...choice })
        if (a?.status === 'done') await loadCommunity()
        else if (a?.status === 'error') prepareAgain()
        return
      }
      await api.post(`/orgs/${oid}/disclose`, { chokepoint_id: c.id, ...choice })
      await loadCommunity()
      push('Information need disclosed — it counts toward how many organizations need this answer', 'good')
    } catch (e: any) {
      push(e.message, 'bad')
      if (e.status === 409) prepareAgain() // what was reviewed no longer holds: shown again as it is now
    } finally {
      setBusy(false)
    }
  }
  return (
    <div className="share-card need-prep focus" id={`need-${c.id}`}>
      <MockReply model={draft?.llm} />
      <div className="sc-h">
        <span className="sc-st">{mine ? `disclosed · ${mine.status}` : 'information need'}</span>
        <b>{c.title}</b>
        <span className="muted">
          from your chokepoint ·{' '}
          <a className="ref-link" {...pressable(() => backTo({ kind: 'chokepoint', id: c.id, title: c.title }))}>open it in Use</a>
        </span>
      </div>
      {request && (
        <RequestBanner p={request} approveWith={approveWith}
          problem={mine ? `You already disclosed this need (${mine.status}): decline the request.` : undefined} />
      )}
      <div className="sc-body">
        <div className="sc-why">
          <b>Unknown, not low.</b> {c.question}
        </div>
        {mine ? (
          <>
            <div className="state-explain" style={{ ['--sc' as any]: '#5ef2d0' }}>
              <div>
                <b>Disclosed.</b> {mine.title} — now held by {mine.requesters.filter((d) => d.role === 'institution').length}{' '}
                institution(s), {mine.requesters.filter((d) => d.role === 'supervisor').length} supervisor(s) · {mine.status}
              </div>
            </div>
            <History oid={oid} subject="need" id={mine.id} version={mine.status} />
            <NeedWithdrawal id={mine.id} />
          </>
        ) : draft ? (
          <>
            <p className="muted sc-note">
              Drafted from your analysis. Only what you approve leaves your workspace. Disclosing it asks nothing of you, and
              is recorded as a contribution: sharing from your own risk analysis (the operator confirms it).
            </p>
            <FundRule rule={draft.fund_rule} />
            <div className="disclose">
              {joins && (
                <>
                  <div className="dh">Your signal joins this need · TLP:{reached}</div>
                  <div style={{ fontWeight: 600, fontSize: 12.5 }}>{joins.title}</div>
                  <div style={{ fontSize: 12, color: 'var(--text2)', margin: '3px 0 6px' }}>{joins.question}</div>
                  <div className="muted sc-note">
                    Those it reaches read this, in its first asker's words. What you add is your organization's signal: its
                    role, the TLP you choose below and, as you choose, its exposure band and its name.
                  </div>
                </>
              )}
              <div className="dh" style={joins ? { marginTop: 8 } : undefined}>
                {joins ? 'Your wording · not published' : `Would be shared · TLP:${draft.outgoing.tlp}`}
              </div>
              <div style={{ fontWeight: 600, fontSize: 12.5 }}>
                <Placed text={draft.outgoing.view.title} reps={draft.outgoing.replacements} />
              </div>
              <div style={{ fontSize: 12, color: 'var(--text2)', margin: '3px 0 6px' }}>
                <Placed text={draft.outgoing.view.question} reps={draft.outgoing.replacements} />
              </div>
              <div className="risk-sub">
                {draft.outgoing.view.evidence_needed.map((e, i) => (
                  <span key={i} className="tag">
                    <Placed text={e} reps={draft.outgoing.replacements} />
                  </span>
                ))}
              </div>
              {!joins && (
                <>
                  <div className="dh" style={{ marginTop: 8 }}>
                    Replaced before it leaves ({draft.outgoing.replacements.length}) · stays with you
                  </div>
                  <ReplacedList reps={draft.outgoing.replacements} />
                  {draft.outgoing.warning && <div className="sc-warn" role="status">{draft.outgoing.warning}</div>}
                  <div className="muted sc-note">
                    {draft.outgoing.note || `Replaced by ${draft.outgoing.engine}`}
                  </div>
                </>
              )}
              <div className="row" style={{ marginTop: 8, fontSize: 11.5, flexWrap: 'wrap' }}>
                <label className="row">
                  <input type="checkbox" checked={includeBand && !!draft.exposure_band} disabled={!draft.exposure_band} onChange={(e) => setIncludeBand(e.target.checked)} />
                  exposure band: <b>{draft.exposure_band ?? 'none grounded'}</b>
                </label>
                <label className="row">
                  <input type="checkbox" checked={anonymous} onChange={(e) => setAnonymous(e.target.checked)} /> anonymous
                </label>
                <select aria-label="TLP of the need" value={tlp} onChange={(e) => {
                    setTlp(e.target.value)
                    setError(null)
                  }} title={tlpTitle(tlp)}>
                  {TLPS.map((t) => (
                    <option key={t} value={t}>
                      TLP:{t}
                    </option>
                  ))}
                </select>
              </div>
              <div className="muted" style={{ fontSize: 11, marginTop: 4 }} title="as the relationships of this community say now">
                Reaches {reachText(rel, 'need', reached) ?? '… (reading the relationships)'}.
                {joins ? ' A need keeps the strictest TLP any asker chose.' : ''}
              </div>
            </div>
            <div className="disclose withheld">
              <div className="dh">Kept in your workspace</div>
              <ul className="because" style={{ ['--pc' as any]: '#8fa3c8', margin: 0 }}>
                {draft.withheld.map((w) => (
                  <li key={w}>{w}</li>
                ))}
              </ul>
            </div>
            <div className="row" style={{ marginTop: 8, flexWrap: 'wrap' }}>
              <span className="muted" style={{ fontSize: 11.5 }}>
                {joins
                  ? `Joins an existing need: ${joins.institutions} institution(s), ${joins.supervisors} supervisor(s) already hold this requirement.`
                  : 'Opens a new need.'}{' '}
                Providers that cover it: {draft.providers.length ? draft.providers.join(', ') : 'none declares this target yet'}.
              </span>
              {!ready && !error && (
                <span className="muted" style={{ fontSize: 11.5 }}>
                  <span className="spin" /> Preparing it for TLP:{tlp}…
                </span>
              )}
              {!ready && error && <div className="mp-err">It could not be prepared for TLP:{tlp}: {error}</div>}
              <button className="btn sm primary" style={{ marginLeft: 'auto' }} disabled={busy || !ready} onClick={disclose}>
                {busy ? <span className="spin" /> : null} {approveWith}
              </button>
            </div>
          </>
        ) : error ? (
          <div className="mp-err">The need could not be prepared: {error}</div>
        ) : (
          <div className="muted sc-note">
            <span className="spin" /> Preparing what would be disclosed…
          </div>
        )}
        {others.length > 0 && (
          <div className="muted" style={{ fontSize: 11.5, marginTop: 8 }}>
            Related needs on this target: {others.map((n) => `${n.title} (${n.requesters.length} organization${n.requesters.length === 1 ? '' : 's'})`).join('; ')}
          </div>
        )}
      </div>
    </div>
  )
}

/** The information needs this organization can ask the community: one per chokepoint of its analysis, disclosed or not. */
function InformationNeeds() {
  const tri = useStore((s) => s.bundle?.triage)
  const needs = useStore((s) => s.community?.needs)
  const oid = useStore((s) => s.orgId)
  const withdrawn = useStore((s) => s.community?.withdrawn_needs)
  const open = useStore((s) => (s.shareReview?.target.kind === 'need' ? s.shareReview.target.chokepoint : null))
  const mineOf = (c: Chokepoint) => needs?.find((n) => n.target === c.target && n.requesters.some((d) => d.from === oid))
  return (
    <div className="share-panel needs-list">
      <div className="sp-h">Information needs · what you ask the community</div>
      {!tri ? (
        <div className="empty">Your analysis lists the gaps you can ask the community about (its chokepoints); it runs in Use.</div>
      ) : isMockReply(tri.llm) ? (
        // what a scripted analysis lists is neither counted nor named outside its tagged block
        <div className="empty">No analysis yet: an agent is needed for one.</div>
      ) : !tri.chokepoints.length ? (
        <div className="empty">Your analysis found no chokepoint to ask about.</div>
      ) : (
        tri.chokepoints.map((c) => {
          const mine = mineOf(c)
          return (
            <div key={c.id} className={`share-card need-row ${open === c.id ? 'sel' : ''}`}
              {...pressable(() => openShare({ kind: 'need', chokepoint: c.id }), `${mine ? 'Open' : 'Prepare'} the information need for “${c.title}”`)}>
              <div className="sc-h">
                <span className={`sc-st ${mine ? 'published' : ''}`}>{mine ? `disclosed · ${mine.status}` : 'not disclosed'}</span>
                <b>{c.title}</b>
              </div>
              <span className="sc-open">{mine ? 'Open' : 'Prepare'} →</span>
            </div>
          )
        })
      )}
      {(withdrawn ?? []).map((n) => <div key={n.id} className="share-card">
        <b>Our disclosure withdrawn · {n.title}</b>
        <History oid={oid!} subject="need" id={n.id} version={n.at} />
      </div>)}
    </div>
  )
}
