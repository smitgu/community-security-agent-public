import { useState } from 'react'
import { api } from '../../api'
import { useStore } from '../../store'
import { Problem, Reading } from './common'
import { type Estimate, estimateText, modelText, n, useAdmin, when } from './read'
import { notRunsText } from '../race/derive'
import type { NotARun } from '../../types'

type Scenario = { id: string; title: string; status: string; mode?: string; order: number; estimate: Estimate | null;
  last: { id: string; started: string; status: string; model: string } | null }
type RaceView = {
  model: string
  method: string
  ceiling: { agentTurns: number; judgeCalls: number; iterations: number; outputTokens: number }
  quota: { perDay: number | null; used: number; left: number | null }
  active: { id: string; scenario: string; started: string; model: string }[]
  // the files in the runs folder that are not runs: no estimate counts them
  unreadable: NotARun[]
  scenarios: Scenario[]
}

/** The head-to-head runs: a live run calls paid models (both conditions and the judge), so it starts only here, on the
 *  model shown, after its estimate; the server refuses a start that names another model than a run would use now. One
 *  run at a time, within the daily quota; each start is in the platform's history under your name. */
export function RunsAdmin() {
  const { data, error, reload } = useAdmin<RaceView>('/admin/race')
  const push = useStore((s) => s.pushToast)
  const set = useStore((s) => s.set)
  const [asked, setAsked] = useState<string | null>(null)
  const [busy, setBusy] = useState(false)
  const [problem, setProblem] = useState<string | null>(null)
  const [started, setStarted] = useState<string | null>(null)
  // A local trial started with --backend none has no agent: the server reports its agent as the mock. A trial or a
  // platform whose agent is real can still name an example model 'mock'; it keeps the start. The server still
  // refuses a start without an agent.
  const noAgent = useStore((s) => !!s.installation?.trial?.status?.some((row) => row.port === 'agent' && row.implementation === 'mock'))
  if (noAgent) return <p className="admin-note">A head-to-head run needs an agent: both sides and the judge are models.</p>
  if (error) return <Problem text={`The head-to-head runs could not be read: ${error}`} />
  if (!data) return <Reading what="the head-to-head runs" />
  const c = data.ceiling
  // Show the installation's default label when the platform leaves the model open.
  const known = data.model !== 'default:default'
  const busyRun = data.active[0]
  const noQuota = data.quota.left === 0
  const start = async (sc: Scenario) => {
    setBusy(true)
    setProblem(null)
    try {
      const r = await api.post<{ id: string; model: string }>('/admin/race/runs', { scenario: sc.id, model: data.model })
      setAsked(null)
      setStarted(sc.title)
      push(`Live run of “${sc.title}” started on ${modelText(r.model)}`, 'good')
      reload()
    } catch (e: any) {
      setProblem(e.message)
      reload() // the model or the quota as they are now
    } finally {
      setBusy(false)
    }
  }
  return (
    <>
      <p className="admin-note">
        Each comparison gives the same scenario to the same agent twice. In the second run Orrery adds its context.
        A judge scores both answers. The comparison uses <b>{c.agentTurns} agent turns and {c.judgeCalls} judge calls</b>,
        each with up to {n(c.iterations)} iterations and {n(c.outputTokens)} output tokens. It uses{' '}
        <b className={known ? 'mono' : ''}>{modelText(data.model)}</b>. Recorded runs replay in Head-to-head without any model call.
      </p>
      <p className="admin-note">
        {data.quota.perDay ? `Daily quota: ${data.quota.left} of ${data.quota.perDay} runs left in the last 24 hours (ORRERY_RACE_RUNS_PER_DAY).` : 'No daily quota is set (ORRERY_RACE_RUNS_PER_DAY=0).'}
        {busyRun ? ` A run is in progress: ${busyRun.scenario}, started ${when(busyRun.started)}.` : ''}
      </p>
      {data.unreadable.length > 0 && <Problem text={notRunsText(data.unreadable, 'the estimates')} />}
      {started && (
        <div className="admin-confirm" role="status">
          The run of “{started}” is live.{' '}
          <button className="btn sm" onClick={() => set({ mode: 'race', selection: null })}>Follow it in Head-to-head →</button>
        </div>
      )}
      <div className="admin-list">
        {[...data.scenarios].sort((a, b) => a.order - b.order).map((sc) => (
          <div key={sc.id} className="admin-card">
            <div className="ac-h">
              <b>{sc.title}</b> <span className="muted mono">{sc.id}</span>
              <span className="tag">{sc.status === 'held-out' ? 'held out' : 'development sample'}</span>
              {sc.mode === 'incident' && <span className="tag">incident</span>}
            </div>
            <div className="ac-b">
              <div>{estimateText(sc.estimate)}</div>
              <div className="muted">
                {sc.last ? `last run ${when(sc.last.started)}, ${sc.last.status}, on ${modelText(sc.last.model)}` : 'never run here'}
              </div>
            </div>
            {asked === sc.id ? (
              <div className="admin-confirm" role="group" aria-label={`Start ${sc.title}`}>
                <div>
                  Start a live run of <b>{sc.title}</b> on <b className={known ? 'mono' : ''}>{modelText(data.model)}</b>?{' '}
                  {estimateText(sc.estimate)}
                </div>
                <Problem text={problem} />
                <div className="row" style={{ marginTop: 8 }}>
                  <button className="btn sm gold" disabled={busy} onClick={() => start(sc)}>
                    {busy ? <span className="spin" /> : null} Start on {known ? modelText(data.model) : "the installation's default model"}
                  </button>
                  <button className="btn sm ghost" disabled={busy} onClick={() => setAsked(null)}>Cancel</button>
                </div>
              </div>
            ) : (
              <div className="ac-act">
                <button className="btn sm" disabled={!!busyRun || noQuota || asked !== null} onClick={() => (setProblem(null), setAsked(sc.id))}
                  title={busyRun ? 'A run is in progress' : noQuota ? 'The daily quota is used' : 'Shows the model and the estimate before it starts'}>
                  Start a live run…
                </button>
              </div>
            )}
          </div>
        ))}
      </div>
    </>
  )
}
