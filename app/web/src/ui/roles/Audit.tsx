import { useEffect, useState } from 'react'
import { api } from '../../api'
import { useStore } from '../../store'
import { loadFailed } from '../../loads'
import { type Criterion, type GapView, type Job, type Requests, jobKey, loadWork, useWork } from '../../roles'
import { JobLine, RoleStep } from './RolePanel'
import { utc } from '../../decided'
import { modelName } from '../../modelNames'
import { MockReply } from '../MockReply'

const STATUS: Record<Criterion['status'], { label: string; hint: string }> = {
  'on record': { label: 'on record', hint: 'every kind of evidence bearing on it is on record (not an opinion: the auditor judges)' },
  partly: { label: 'partly', hint: 'some of the evidence bearing on it is on record' },
  'none on record': { label: 'none on record', hint: 'none of the evidence bearing on it is on record' },
  outside: { label: 'outside', hint: 'no evidence Orrery keeps bears on it: for the on-site audit' },
}
const statusClass = (s: Criterion['status']) => `tag gap ${s.replace(/ /g, '-')}`
const day = (iso?: string | null) => (iso ? iso.slice(0, 10) : '')

/** The gap view: an institution's evidence on record against a criteria catalogue, control by control. The
 *  organization's own (what an auditor under an engagement sees), or an institution it audits under an engagement in
 *  force (each read is recorded in that institution's history). Its agent drafts the evidence requests for the gaps. */
export function AuditView() {
  const oid = useStore((s) => s.orgId)
  const own = useStore((s) => s.bundle?.org?.name ?? s.bundle?.meta.name ?? s.auth?.orgName ?? s.orgId)
  const work = useWork()
  const jobs = useStore((s) => s.roleJobs)
  const push = useStore((s) => s.pushToast)
  const engaged = (work?.audit.engagements ?? []).filter((e) => e.state === 'in force')
  const [inst, setInst] = useState<string | null>(null)
  const [cid, setCid] = useState('nist-csf-2.0')
  const [view, setView] = useState<GapView | null>(null)
  const [error, setError] = useState<string | null>(null)
  const institution = inst ?? engaged[0]?.institution ?? oid
  const key = `${institution}|${cid}`
  const live = jobs[jobKey('requests', key)] as Job<Requests> | undefined
  const job = live ?? view?.requests ?? null
  useEffect(() => {
    if (!oid || !institution) return
    let on = true
    api
      .get<GapView>(`/orgs/${oid}/audit/${institution}?catalogue=${encodeURIComponent(cid)}`)
      .then((v) => on && (setView(v), setError(null)))
      .catch((e) => on && (setView(null), setError(String(e.message ?? e))))
    return () => {
      on = false
    }
  }, [oid, institution, cid, live?.status])
  if (!oid) return null
  const draft = async () => {
    try {
      const started = await api.post<Job<Requests>>(`/orgs/${oid}/audit/${institution}/requests`, { catalogue: cid })
      useStore.getState().set({ roleJobs: { ...useStore.getState().roleJobs, [jobKey('requests', key)]: started } })
    } catch (e: any) {
      push(e.message, 'bad')
    }
  }
  const gaps = view ? view.counts.partly + view.counts['none on record'] : 0
  const other = (work?.audit.engagements ?? []).filter((e) => e.state !== 'in force')
  return (
    <div className="audit">
      <RoleStep screen="use" section="audit">
        <button className="btn sm primary" disabled={!view || !gaps || job?.status === 'drafting'} onClick={draft}>
          Draft the evidence requests for {view?.institution.name ?? 'the gaps'}
        </button>
      </RoleStep>
      <div className="audit-pick">
        <label>
          <span className="muted">Institution</span>
          <select aria-label="Institution" value={institution ?? ''} onChange={(e) => setInst(e.target.value)}>
            {engaged.map((e) => (
              <option key={e.relationship} value={e.institution}>
                {e.institutionName} · {e.name}, until {day(e.valid_until)}
              </option>
            ))}
            <option value={oid}>{own} · your own evidence</option>
          </select>
        </label>
        <label>
          <span className="muted">Criteria</span>
          <select aria-label="Criteria" value={cid} onChange={(e) => setCid(e.target.value)}>
            {(work?.criteria ?? []).map((c) => (
              <option key={c.id} value={c.id}>
                {c.name}
              </option>
            ))}
          </select>
        </label>
      </div>
      {other.length > 0 && (
        <div className="muted role-note">
          Not in force: {other.map((e) => `${e.institutionName} (${e.name}, ${e.state === 'ended' ? `ended ${day(e.valid_until)}` : `starts ${day(e.valid_from)}`})`).join('; ')}.
        </div>
      )}
      {error && <div className="mp-err">{error}</div>}
      {view && (
        <>
          <div className="share-card">
            <div className="sc-h">
              <b>{view.institution.name}</b>
              <span className="muted">
                {view.own
                  ? 'your own evidence on record: what an auditor under an engagement reads'
                  : `under ${view.engagement?.name}, in force until ${day(view.engagement?.valid_until)}; this read is in ${view.institution.name}'s history`}
              </span>
            </div>
            <div className="gap-counts">
              {(Object.keys(STATUS) as Criterion['status'][]).map((s) => (
                <span key={s} className={statusClass(s)} title={STATUS[s].hint}>
                  {view.counts[s]} {STATUS[s].label}
                </span>
              ))}
              <span className="muted">
                {view.institution.analysed ? `analysis of ${day(view.institution.analysed)}` : 'no analysis on record yet'}
              </span>
            </div>
            <div className="muted sc-note">
              {view.catalogue.covers} {view.catalogue.terms}
            </div>
          </div>
          <JobLine job={job} live={`role:requests:${key}`} what="drafting the evidence requests" onAgain={draft} />
          {job?.status === 'ready' && <RequestsList r={job} />}
          <div className="section">
            <div className="h">Controls · evidence on record</div>
            {view.criteria.map((c) => (
              <div key={c.id} className="gap-row">
                <div className="gr-h">
                  <span className={statusClass(c.status)} title={STATUS[c.status].hint}>
                    {STATUS[c.status].label}
                  </span>
                  <b className="mono">{c.id}</b> <span>{c.title}</span>
                </div>
                {c.evidence.length > 0 && (
                  <div className="muted gr-ev">
                    {c.on_record.length > 0 && <>on record: {c.on_record.map((k) => <Kind key={k} k={k} v={view} />)}</>}
                    {c.missing.length > 0 && <> missing: {c.missing.map((k) => <Kind key={k} k={k} v={view} missing />)}</>}
                  </div>
                )}
              </div>
            ))}
          </div>
          <details className="section">
            <summary className="h">What is on record, by kind</summary>
            {Object.entries(view.evidence).map(([k, e]) => (
              <div key={k} className="gap-row">
                <b>{e.what}</b> <span className="muted">· {e.detail}{e.latest ? `, last ${day(e.latest)}` : ''}</span>
              </div>
            ))}
            <div className="muted sc-note">Counts and dates only: the institution's files and the text of its findings stay with it.</div>
          </details>
          {view.own && <WhoReads />}
        </>
      )}
      {!view && !error && <div className="empty"><span className="spin" /> Reading the evidence on record…</div>}
    </div>
  )
}

function Kind({ k, v, missing }: { k: string; v: GapView; missing?: boolean }) {
  const e = v.evidence[k]
  return (
    <span className={`tag ${missing ? 'missing' : ''}`} title={`${e?.what ?? k}: ${e?.detail ?? ''}`}>
      {k}
    </span>
  )
}

function RequestsList({ r }: { r: Requests & { at: string; llm?: string } }) {
  return (
    <div className="share-panel">
      <MockReply model={r.llm} />
      <div className="sp-h">Evidence to request · drafted by your agent{r.llm ? ` (${modelName(r.llm)})` : ''}</div>
      {r.first && <p className="role-first">{r.first}</p>}
      {r.requests.map((x, i) => (
        <div key={i} className="share-card">
          <div className="sc-h">
            <b className="mono">{x.criterion}</b> <span className="muted">{x.title}</span>
          </div>
          <div className="sc-body">
            <div className="sc-line">{x.ask}</div>
            {x.why && <div className="muted sc-note">{x.why}</div>}
          </div>
        </div>
      ))}
      {!r.requests.length && <div className="empty">Your agent requested nothing.</div>}
      {r.dropped.length > 0 && (
        <div className="muted sc-note">
          Left out, as not a gap of this view: {r.dropped.map((d) => d.criterion ?? 'no control').join(', ')}.
        </div>
      )}
    </div>
  )
}

/** Who holds an audit engagement over this organization, and how often they read its evidence. */
function WhoReads() {
  const work = useWork()
  const oid = useStore((s) => s.orgId)
  useEffect(() => {
    if (oid) loadWork(oid).catch(loadFailed('what your roles hold'))
  }, [oid])
  const over = work?.audit.over ?? []
  return (
    <div className="section">
      <div className="h">Who reads your evidence</div>
      {over.map((o) => (
        <div key={o.relationship} className="gap-row">
          <b>{o.auditorName}</b> <span className="muted">· {o.name}, until {day(o.valid_until)} · read {o.reads} time{o.reads === 1 ? '' : 's'}
            {o.last ? `, last ${utc(o.last)}` : ''}</span>
        </div>
      ))}
      {!over.length && <div className="muted">No audit engagement in force reads it now.</div>}
    </div>
  )
}
