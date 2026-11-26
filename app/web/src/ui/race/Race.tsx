import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { api } from '../../api'
import { useStore } from '../../store'
import { loadFailed } from '../../loads'
import type { NotARun, RaceEvent, RaceRun, RaceScenario, RaceSummary } from '../../types'
import { derive, EARLIER_METHOD, fmtSec, versionKey } from './derive'
import { OrreryLane, PlainLane } from './Lanes'
import { Results } from './Results'
import './race.css'

type Session = { runId: string; mode: 'live' | 'replay'; clientStart: number; speed: number; recordedAt?: string; earlier?: boolean }

const AUTO_PAUSE_MS = 9000

/** A run is over when the judge has scored it or said why it could not (a lane without an answer, a judge error). */
const finished = (d: ReturnType<typeof derive>) => d.judge.done || !!d.judge.error

/** The head-to-head: recorded runs replayed, and a live run followed as it runs. A live run calls paid models (both
 *  conditions and the judge), so it is started only in Administration, by the deployment's operator, who is shown the
 *  model and an estimate first; here it is watched. */
export function Race() {
  const platform = useStore((s) => s.installation?.platform?.name)
  const liveEvents = useStore((s) => s.raceEvents)
  const pushToast = useStore((s) => s.pushToast)
  const operator = !!useStore((s) => s.auth?.operator)
  const [scenarios, setScenarios] = useState<RaceScenario[]>([])
  const [tab, setTab] = useState<string>('results')
  const [runs, setRuns] = useState<RaceSummary[]>([])
  const [notRuns, setNotRuns] = useState<NotARun[]>([])
  const [sessions, setSessions] = useState<Record<string, Session>>({})
  const [replays, setReplays] = useState<Record<string, RaceEvent[]>>({})
  const [auto, setAuto] = useState(false)
  const [speed, setSpeed] = useState(4)
  const [now, setNow] = useState(Date.now())
  const [method, setMethod] = useState<string>('')
  const autoTimer = useRef<number | null>(null)
  // the recorded runs shipped with the repository (records/runs/), listed with this server's own
  const [shipped, setShipped] = useState<Set<string>>(new Set())
  // autoplay's state for callbacks that outlive a render (its pause timer)
  const autoOn = useRef(false)
  // the live runs already followed here (one started in Administration is followed when its first events arrive)
  const attached = useRef(new Set<string>())

  const refreshRuns = useCallback(() => api.get<{ runs: RaceSummary[]; active: RaceRun[]; unreadable: NotARun[] }>('/race/runs').then((d) => {
    setRuns(d.runs)
    setNotRuns(d.unreadable)
    return d
  }), [])

  const reloadScenarios = useCallback(
    () =>
      api.get<{ scenarios: RaceScenario[]; method: string; model: string }>('/race/scenarios').then((d) => {
        setScenarios(d.scenarios)
        setMethod(versionKey(d.method, d.model))
      }),
    [],
  )

  useEffect(() => {
    reloadScenarios().catch(loadFailed('the scenarios'))
    refreshRuns().then((d) => {
      // re-attach to a run that is still going (e.g. after a reload)
      for (const r of d.active) {
        attached.current.add(r.id)
        const lastT = r.events.length ? r.events[r.events.length - 1].t : 0
        useStore.getState().set({ raceEvents: { ...useStore.getState().raceEvents, [r.id]: r.events } })
        setSessions((s) => ({ ...s, [r.scenario]: { runId: r.id, mode: 'live', clientStart: Date.now() - lastT * 1000, speed: 1 } }))
        setTab(r.scenario)
      }
    }, loadFailed('the runs'))
  }, [refreshRuns, reloadScenarios])

  useEffect(() => {
    api
      .get<{ ids: string[] }>('/race/shipped')
      .then((d) => setShipped(new Set(d.ids)))
      .catch(loadFailed('which runs ship with Orrery'))
  }, [])

  useEffect(() => {
    const t = setInterval(() => setNow(Date.now()), 100)
    return () => clearInterval(t)
  }, [])

  // a live run started in Administration: followed here as soon as its events arrive
  useEffect(() => {
    for (const [rid, evs] of Object.entries(liveEvents)) {
      if (attached.current.has(rid) || !evs.length || !evs[0].scenario) continue
      attached.current.add(rid)
      const sid = evs[0].scenario
      const lastT = evs[evs.length - 1].t
      setSessions((s) => ({ ...s, [sid]: { runId: rid, mode: 'live', clientStart: Date.now() - lastT * 1000, speed: 1 } }))
      setTab(sid)
    }
  }, [liveEvents])

  const sc = scenarios.find((s) => s.id === tab) ?? null
  const session = sc ? sessions[sc.id] : undefined
  const clock = session ? ((now - session.clientStart) / 1000) * (session.mode === 'replay' ? session.speed : 1) : 0
  const events = useMemo(() => {
    if (!session) return [] as RaceEvent[]
    if (session.mode === 'live') return liveEvents[session.runId] ?? []
    return (replays[session.runId] ?? []).filter((e) => e.t <= clock)
  }, [session, liveEvents, replays, clock])
  const d = useMemo(() => derive(events), [events])
  const anyLive = Object.values(sessions).some((s) => s.mode === 'live' && !finished(derive(liveEvents[s.runId] ?? [])))

  const latest = useMemo(() => {
    const m: Record<string, RaceSummary> = {}
    for (const r of runs) if (r.status === 'done' && (!method || versionKey(r.method, r.model) === method) && !m[r.scenario]) m[r.scenario] = r
    return m
  }, [runs, method])
  // what a replay plays: the latest run of the current method and model, else the latest recorded run of
  // any version (e.g. the runs shipped with the repository, on a deployment with another model)
  const recorded = useMemo(() => {
    const m: Record<string, RaceSummary> = { ...latest }
    for (const r of runs) if (r.status === 'done' && !m[r.scenario]) m[r.scenario] = r
    return m
  }, [runs, latest])

  const stopAuto = () => {
    autoOn.current = false
    setAuto(false)
    if (autoTimer.current) clearTimeout(autoTimer.current)
    autoTimer.current = null
  }

  // when a run finishes (scored, or not judged): refresh the results; in autoplay, move on after a pause
  const doneKey = session && finished(d) ? session.runId : null
  useEffect(() => {
    if (!doneKey) return
    refreshRuns().catch(loadFailed('the runs'))
    if (!autoOn.current) return
    autoTimer.current = window.setTimeout(() => {
      autoTimer.current = null
      if (autoOn.current) advance()
    }, AUTO_PAUSE_MS)
    return () => {
      if (autoTimer.current) clearTimeout(autoTimer.current)
      autoTimer.current = null
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [doneKey])

  // a live run is started in Administration (it calls paid models), with the model and an estimate shown first
  const toAdministration = () => useStore.getState().set({ mode: 'admin', adminSection: 'runs', selection: null })

  const startReplay = async (sid: string, runId?: string) => {
    const id = runId ?? recorded[sid]?.id
    if (!id) return false
    setTab(sid)
    const r = await api.get<RaceRun>(`/race/runs/${id}`)
    setReplays((x) => ({ ...x, [id]: r.events }))
    setSessions((s) => ({ ...s, [sid]: { runId: id, mode: 'replay', clientStart: Date.now(), speed, recordedAt: r.started, earlier: !!r.earlier_method } }))
    return true
  }

  const ordered = [...scenarios].sort((a, b) => a.order - b.order)
  // autoplay plays recordings only (a scenario without one is skipped); it never starts a live run
  const playFrom = async (i: number) => {
    for (let j = i; j < ordered.length; j++) {
      if (!autoOn.current) return
      const s = ordered[j]
      if (await startReplay(s.id).catch((e) => (loadFailed(`the recorded run of ${s.title}`)(e), false))) return
    }
    setTab('results')
    stopAuto()
  }
  const advance = async () => {
    const i = ordered.findIndex((s) => s.id === tab)
    await playFrom(i + 1)
  }

  const startAuto = async () => {
    if (!ordered.some((s) => recorded[s.id])) {
      pushToast('No recorded runs to play yet', 'warn')
      return
    }
    autoOn.current = true
    setAuto(true)
    await playFrom(0)
  }

  const statusOf = (sid: string) => {
    const s = sessions[sid]
    if (s && s.mode === 'live' && !finished(derive(liveEvents[s.runId] ?? []))) return 'running'
    return latest[sid] ? 'done' : 'new'
  }

  const autoControls = (
    <div className="rauto">
      <button className={`btn ${auto ? 'on' : ''}`} onClick={() => (auto ? stopAuto() : startAuto())} disabled={anyLive && !auto}
        title="Plays the recorded runs of every scenario in order">
        {auto ? '■ Stop' : '▶ Autoplay recorded runs'}
      </button>
      <select value={speed} onChange={(e) => setSpeed(Number(e.target.value))} title="Replay speed">
        {[1, 2, 4, 8].map((x) => (
          <option key={x} value={x}>
            {x}×
          </option>
        ))}
      </select>
    </div>
  )

  const winner = d.judge.done ? d.judge.winner : null
  const running = !!session && !finished(d)

  return (
    <div className="race fade-in">
      <nav className="race-tabs">
        {ordered.map((s, i) => {
          const st = statusOf(s.id)
          // the current version's latest run, else the latest recorded one, labelled when it is of an earlier method
          const l = latest[s.id] ?? recorded[s.id]
          return (
            <button
              key={s.id}
              className={`rtab ${tab === s.id ? 'on' : ''} ${st} ${s.urgency === 'now' ? 'urgent' : ''}`}
              onClick={() => setTab(s.id)}
            >
              <span className="rnum">{i + 1}</span>
              {s.urgency === 'now' && <span className="rnow">NOW</span>}
              <span className="rtitle">{s.title}</span>
              {st === 'running' ? (
                <span className="spin" />
              ) : l ? (
                <span className={`rmini ${l.earlier_method ? 'earlier' : ''}`} title={l.earlier_method ? `Latest run ${EARLIER_METHOD}` : undefined}>
                  <i className="pl">{l.plain.passed}</i>
                  <i className="or">{l.orrery.passed}</i>
                  <small>/{l.orrery.total}</small>
                </span>
              ) : null}
            </button>
          )
        })}
        <button className={`rtab results ${tab === 'results' ? 'on' : ''}`} onClick={() => setTab('results')}>
          <span className="rtitle">Results</span>
          <span className="rcount">{runs.filter((r) => r.status === 'done').length}</span>
        </button>
      </nav>

      {tab === 'results' || !sc ? (
        <>
          <Results scenarios={ordered} runs={runs} notRuns={notRuns} current={method} shipped={shipped}
            onOpen={(sid, rid) => startReplay(sid, rid)} />
          <footer className="race-foot">
            {autoControls}
            <span>Autoplay plays every scenario's recorded run in order, pauses on each verdict, and ends here.</span>
          </footer>
        </>
      ) : (
        <>
          <section className={`race-head ${session ? 'compact' : ''}`}>
            <div className="rh-left">
              <div className="rh-kicker">
                <span className={`badge ${sc.status}`}>{sc.status === 'held-out' ? 'Held out' : 'Development sample'}</span>
                {sc.shared.length > 0 && <span className="badge access">Tests information access</span>}
                <span className="rh-org">{sc.org} · fictional · {sc.files.length} files</span>
              </div>
              <h2>{sc.title}</h2>
              {sc.mode === 'incident' && sc.alert ? (
                <div className="rh-alert">
                  <div className="ra-h">
                    <span className="pulse" /> <b>ALERT</b> · minutes count
                  </div>
                  <div className="ra-t">{sc.alert.title}</div>
                  {sc.alert.detail && <div className="ra-d">{sc.alert.detail}</div>}
                </div>
              ) : (
                <p>{sc.summary}</p>
              )}
            </div>
            <div className="rh-q">
              <div className="k">The question both receive</div>
              <blockquote>{sc.question}</blockquote>
              <div className="rh-meta">
                {sc.criteria.length} criteria fixed {sc.groundTruthFixedAt} · never shown to either condition
              </div>

            </div>
          </section>

          <section className={`arena ${running ? 'running' : ''} ${winner ? 'judged' : ''}`}>
            <PlainLane d={d} sc={sc} clock={clock} winner={winner} />
            <div className="spine">
              <div className="spine-line" />
              {!session ? (
                <div className="go-wrap">
                  {recorded[sc.id] ? (
                    <button className="go" onClick={() => startReplay(sc.id)} title="Play the last recorded run of this scenario">
                      ↺
                    </button>
                  ) : (
                    <div className="go-sub">no recorded run yet</div>
                  )}
                  <div className="go-sub">{recorded[sc.id] ? 'replay last run' : ''}</div>
                  {operator ? (
                    <button className="replay" onClick={toAdministration}
                      title="A live run calls paid models: it starts in Administration, with the model and an estimate shown">
                      live run →
                    </button>
                  ) : (
                    <div className="go-sub" title="A live run calls paid models: the deployment's operator starts it in Administration">
                      live: operator
                    </div>
                  )}
                </div>
              ) : (
                <div className="vs-wrap">
                  <div className={`vs ${winner ?? ''}`}>{winner ? (winner === 'tie' ? '=' : winner === 'orrery' ? '▶' : '◀') : 'VS'}</div>
                  <div className="spine-clock">{fmtSec(d.judge.done ? d.judge.t : clock)}</div>
                  {d.judge.started && !d.judge.done && <div className="spine-tag">judging</div>}
                  {d.judge.done && <div className="spine-tag">{winner === 'tie' ? 'tie' : `${winner === 'orrery' ? 'Orrery' : 'Plain'} wins`}</div>}
                  {d.judge.error && !d.judge.done && <div className="spine-tag">not judged</div>}
                  {finished(d) && !running && (
                    <div className="spine-actions">
                      <button onClick={() => session && startReplay(sc.id, session.runId)} title="Play this run again">
                        ↺ replay
                      </button>
                    </div>
                  )}
                </div>
              )}
            </div>
            <OrreryLane d={d} sc={sc} clock={clock} winner={winner} />
          </section>

          <footer className="race-foot">
            {autoControls}
            {session?.mode === 'replay' ? (
              <span className="rec">
                ● Recorded run{shipped.has(session.runId) ? ', shipped with the repository' : ''}
                {session.earlier ? `, ${EARLIER_METHOD}` : ''} ·{' '}
                {session.recordedAt?.replace('T', ' ').replace('Z', ' UTC')} · {session.speed}× speed · events, answers and verdicts as stored
              </span>
            ) : session ? (
              <span className="liveb">● Live · both conditions started together{platform ? ` on ${platform}` : ''}</span>
            ) : (
              <span>Replay a recorded run here. A live run calls paid models: the deployment's operator starts it in Administration.</span>
            )}
            <span className="caveat">{sc.caveat}</span>
            {d.judge.error && <span className="lane-error">{d.judge.error}</span>}
          </footer>
        </>
      )}
    </div>
  )
}
