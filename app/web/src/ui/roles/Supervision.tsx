import { useEffect, useState } from 'react'
import { api } from '../../api'
import { useStore } from '../../store'
import { type Consolidation, type Figures, type Job, type SupervisionView as View, jobKey } from '../../roles'
import { JobLine, RoleStep } from './RolePanel'
import { utc } from '../../decided'
import { modelName } from '../../modelNames'
import { MockReply } from '../MockReply'

const tlpClass = (t: string) => `tag tlp ${t.toLowerCase().replace('+', '-')}`
const at = utc // every time on the screens in UTC, with the zone

/** What a supervisor looks at first: the institutions it supervises (by a relationship in force that grants it their
 *  figures, never by its own role), the reports and advisories that reached it from them, consolidated by the service
 *  they are about, de-identified figures across them (none below the threshold, nor its complement), and its agent's
 *  consolidation. */
export function SupervisionView() {
  const oid = useStore((s) => s.orgId)
  const job = useStore((s) => s.roleJobs[jobKey('consolidation', 'all')]) as Job<Consolidation> | undefined
  const synced = useStore((s) => s.commonsSync.phase)
  const push = useStore((s) => s.pushToast)
  const platformName = useStore((s) => s.installation?.platform?.name)
  const [v, setV] = useState<View | null>(null)
  const [error, setError] = useState<string | null>(null)
  useEffect(() => {
    if (!oid) return
    let on = true
    api
      .get<View>(`/orgs/${oid}/supervision`)
      .then((d) => on && (setV(d), setError(null)))
      .catch((e) => on && setError(String(e.message ?? e)))
    return () => {
      on = false
    }
  }, [oid, job?.status, synced])
  if (!oid) return null
  const cons = job ?? v?.consolidation?.all ?? null
  const consolidate = async () => {
    try {
      const started = await api.post<Job<Consolidation>>(`/orgs/${oid}/supervision/consolidate`)
      useStore.getState().set({ roleJobs: { ...useStore.getState().roleJobs, [jobKey('consolidation', 'all')]: started } })
    } catch (e: any) {
      push(e.message, 'bad')
    }
  }
  const titles = new Map((v?.groups ?? []).flatMap((g) => g.reports.map((r) => [r.id, `${r.institution}: ${r.title}`] as const)))
  return (
    <div className="supervision">
      <RoleStep screen="use" section="supervision">
        <button className="btn sm primary" disabled={!v?.groups.length || cons?.status === 'drafting'} onClick={consolidate}>
          Consolidate the reports
        </button>
      </RoleStep>
      {error && <div className="mp-err">{error}</div>}
      {v && (
        <>
          <div className="share-card">
            <div className="sc-h">
              <b>
                {v.institutions.length} institution{v.institutions.length === 1 ? '' : 's'} you supervise
              </b>
              <span className="muted">{v.institutions.map((x) => `${x.name} (${x.relationships.join(', ')})`).join(' · ')}</span>
            </div>
            <div className="muted sc-note">
              The deployment's operator records whom you supervise, as a relationship in force; your profile's role decides none
              of it.
            </div>
          </div>
          <JobLine job={cons} live="role:consolidation:all" what="consolidating the reports" onAgain={consolidate} />
          {cons?.status === 'ready' && (
            <div className="share-panel">
              <MockReply model={cons.llm} />
              <div className="sp-h">Consolidation · by your agent{cons.llm ? ` (${modelName(cons.llm)})` : ''}, {at(cons.at)}</div>
              {cons.systemic && <p className="role-first">{cons.systemic}</p>}
              {cons.observations.map((o, i) => (
                <div key={i} className={`share-card ${o.severity === 'high' ? 'ready' : ''}`}>
                  <div className="sc-h">
                    <span className="tag">{o.severity}</span> <b>{v.groups.find((g) => (g.target ?? 'none') === o.about)?.name ?? o.about}</b>
                  </div>
                  <div className="sc-body">
                    <div className="sc-line">{o.common}</div>
                    <div className="sc-line">
                      <span className="muted">Ask or require: </span>
                      {o.ask}
                    </div>
                    <div className="muted sc-note">Rests on: {o.reports.map((r) => titles.get(r) ?? r).join('; ')}</div>
                  </div>
                </div>
              ))}
              {cons.dropped.length > 0 && (
                <div className="muted sc-note">{cons.dropped.length} observation(s) left out: they named a report or a group that was not given.</div>
              )}
            </div>
          )}
          <div className="section">
            <div className="h">Reports from them, by what they are about</div>
            {v.waiting > 0 && (
              <div className="muted role-note">
                {v.waiting} more report{v.waiting === 1 ? '' : 's'} from your relationships {v.waiting === 1 ? 'is' : 'are'} waiting
                {platformName ? ` for ${platformName} to share ${v.waiting === 1 ? 'it' : 'them'}.` : ' to be shared.'}
              </div>
            )}
            {v.groups.map((g) => (
              <div key={g.target ?? 'none'} className={`share-card ${g.across ? 'ready' : ''}`}>
                <div className="sc-h">
                  <b>{g.name}</b>
                  {g.across && <span className="tag">across {g.institutions.length} institutions</span>}
                  <span className="muted">
                    {g.reports.length} report{g.reports.length === 1 ? '' : 's'}, {at(g.first)}
                    {g.last !== g.first ? ` to ${at(g.last)}` : ''}
                  </span>
                </div>
                <div className="sc-body">
                  {g.reports.map((r) => (
                    <details key={r.id} className="sc-item">
                      <summary>
                        <span className={tlpClass(r.tlp)}>{r.tlp}</span> <b>{r.institution}</b> · {r.title}{' '}
                        <span className="muted">{at(r.at)}</span>
                      </summary>
                      <div className="muted sc-note">{r.summary}</div>
                    </details>
                  ))}
                </div>
              </div>
            ))}
            {!v.groups.length && <div className="empty">No report or advisory from the institutions you supervise has reached you yet.</div>}
          </div>
          <FiguresView f={v.figures} across="the institutions you supervise" />
        </>
      )}
      {!v && !error && <div className="empty"><span className="spin" /> Reading what reached you…</div>}
    </div>
  )
}

/** De-identified figures: counts of organizations, each with at least the threshold counted and at least the
 *  threshold not (a count of all of a known set, or all but a few, would say what each has); how many were left out is
 *  said. */
export function FiguresView({ f, across }: { f: Figures; across: string }) {
  return (
    <div className="section figures">
      <div className="h">Figures across {across}</div>
      <div className="muted role-note">
        Counts of organizations only: a count is shown when at least {f.threshold} organizations have it and at least{' '}
        {f.threshold} do not{f.population != null ? `, across ${f.population}` : ''}
        {f.analysed != null ? ` (${f.analysed} with an analysis)` : ''}.{f.note ? ` ${f.note.replace(/\.?$/, '.')}` : ''}
      </div>
      {f.tables.map((t) => (
        <div key={t.id} className="fig-table">
          <div className="ft-h">
            <b>{t.title}</b> <span className="muted">· {t.unit}</span>
          </div>
          {t.rows.map((r) => (
            <div key={r.key} className="ft-row">
              <span>{r.label}</span>
              <span className="mono">{r.count}</span>
            </div>
          ))}
          {!t.rows.length && <div className="muted ft-row">none to show</div>}
          {t.left_out > 0 && (
            <div className="muted ft-row">
              {t.left_out} not shown: fewer than {f.threshold} organizations have it, or fewer than {f.threshold} do not
            </div>
          )}
        </div>
      ))}
    </div>
  )
}
