import { useEffect, useState } from 'react'
import { api } from '../../api'
import { useStore } from '../../store'
import type { DetectorsView as View, Score, Scored } from '../../roles'
import { pressable } from '../pressable'
import { utc } from '../../decided'

const usd = (v: number) => `$${v.toLocaleString('en-US')}`

/** The params of an outflow detector, in words. */
function rule(p: Record<string, number>) {
  return `one block's outflow over ${usd(p.min_usd)}, over ${p.over_baseline}x the recent per-block rate and over ${p.over_peak}x the recent peak, after ${p.warmup_blocks} blocks`
}

/** A slot to plug in a detector and score it: the detectors and labelled benches in the organization's own files (JSON
 *  documents that say they are one), scored by code on a bench next to the rule Orrery's live watch runs, and exported
 *  with the score. A detector is a rule, never code Orrery would run. */
export function DetectorsView() {
  const oid = useStore((s) => s.orgId)
  const files = useStore((s) => s.bundle?.meta.files.length ?? 0)
  const push = useStore((s) => s.pushToast)
  const set = useStore((s) => s.set)
  const [v, setV] = useState<View | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [det, setDet] = useState<string>('')
  const [bench, setBench] = useState<string>('')
  const [busy, setBusy] = useState(false)
  const [shown, setShown] = useState<Scored | null>(null)
  useEffect(() => {
    if (!oid) return
    api
      .get<View>(`/orgs/${oid}/detectors`)
      .then((d) => (setV(d), setError(null), setShown(d.scores[0] ?? null)))
      .catch((e) => setError(String(e.message ?? e)))
  }, [oid, files])
  if (!oid) return null
  const d = det || v?.detectors[0]?.path || ''
  const b = bench || v?.benches[0]?.path || ''
  const score = async () => {
    setBusy(true)
    try {
      const r = await api.post<Scored>(`/orgs/${oid}/detectors/score`, { detector: d, bench: b })
      setShown(r)
      setV((x) => (x ? { ...x, scores: [r, ...x.scores] } : x))
    } catch (e: any) {
      push(e.message, 'bad')
    } finally {
      setBusy(false)
    }
  }
  const exportIt = async (s: Scored) => {
    try {
      const doc = await api.get(`/orgs/${oid}/detectors/scores/${encodeURIComponent(s.id)}/export`)
      const a = document.createElement('a')
      a.href = URL.createObjectURL(new Blob([JSON.stringify(doc, null, 2)], { type: 'application/json' }))
      a.download = `${s.score.detector}.detector.json`
      a.click()
    } catch (e: any) {
      push(e.message, 'bad')
    }
  }
  return (
    <div className="detectors">
      {error && <div className="mp-err">{error}</div>}
      {v && (
        <>
          {!v.detectors.length && (
            <div className="share-card">
              <div className="sc-body">
                No detector in your files yet{files ? '' : ' (you have no files: load them in Dive in)'}. A detector is a JSON file with{' '}
                <span className="mono">"orrery_detector": 1</span>, an id, a name, <span className="mono">"kind": "outflow"</span> and its
                params (<span className="mono">min_usd, over_baseline, over_peak, warmup_blocks</span>); a bench is a JSON file with{' '}
                <span className="mono">"orrery_bench": 1</span> and episodes of per-block outflow, each labelled incident (with its onset) or
                quiet.
                {!files && (
                  <div style={{ marginTop: 6 }}>
                    <button className="btn sm" onClick={() => set({ diveOpen: true })}>
                      Dive in →
                    </button>
                  </div>
                )}
              </div>
            </div>
          )}
          {v.detectors.length > 0 && (
            <div className="share-card">
              <div className="audit-pick">
                <label>
                  <span className="muted">Detector</span>
                  <select aria-label="Detector" value={d} onChange={(e) => setDet(e.target.value)}>
                    {v.detectors.map((x) => (
                      <option key={x.path} value={x.path}>
                        {x.name} · {x.path}
                      </option>
                    ))}
                  </select>
                </label>
                <label>
                  <span className="muted">Bench</span>
                  <select aria-label="Bench" value={b} onChange={(e) => setBench(e.target.value)}>
                    {v.benches.map((x) => (
                      <option key={x.path} value={x.path}>
                        {x.name} · {x.episodes} episodes, {x.incidents} incidents
                      </option>
                    ))}
                  </select>
                </label>
              </div>
              <div className="muted sc-note">
                Yours fires on {rule(v.detectors.find((x) => x.path === d)?.params ?? {})}. Orrery's live rule fires on {rule(v.live.params)}.
              </div>
              <div className="sc-act">
                <button className="btn sm primary" disabled={busy || !d || !b} onClick={score}>
                  {busy ? <span className="spin" /> : null} Score on the bench, next to the live rule
                </button>
              </div>
              {!v.benches.length && <div className="muted sc-note">No bench in your files to score it on.</div>}
            </div>
          )}
          {v.refused.map((r) => (
            <div key={r.path} className="mp-err">
              {r.path} is not read as a detector or bench: {r.why}
            </div>
          ))}
          {shown && <ScoreCard s={shown} onExport={() => exportIt(shown)} />}
          {v.scores.length > 1 && (
            <div className="section">
              <div className="h">Scored before</div>
              {v.scores.map((s) => (
                <div key={s.id} className="gap-row">
                  <a className="ref-link" {...pressable(() => setShown(s))}>
                    {s.score.name} on {s.bench.name}
                  </a>{' '}
                  <span className="muted">
                    · {utc(s.at)} · {s.score.detected}/{s.score.incidents} detected, {s.score.false_alarms} false alarm
                    {s.score.false_alarms === 1 ? '' : 's'}
                  </span>
                </div>
              ))}
            </div>
          )}
        </>
      )}
      {!v && !error && <div className="empty"><span className="spin" /> Reading your files…</div>}
    </div>
  )
}

function Line({ s }: { s: Score }) {
  return (
    <>
      <td className="mono">
        {s.detected}/{s.incidents}
      </td>
      <td className="mono">{s.median_latency ?? '—'}</td>
      <td className="mono">
        {s.false_alarms} <span className="muted">({s.episodes_with_false_alarms}/{s.quiet + s.incidents} episodes)</span>
      </td>
    </>
  )
}

function ScoreCard({ s, onExport }: { s: Scored; onExport: () => void }) {
  const live = new Map(s.live.episodes.map((e) => [e.episode, e]))
  const mark = (e?: Score['episodes'][number]) =>
    !e ? '' : e.label === 'incident' ? (e.detected ? `at +${e.latency}` : 'missed') + (e.false_alarms ? `, ${e.false_alarms} early` : '') : e.false_alarms ? `${e.false_alarms} false alarm` : 'quiet'
  return (
    <div className="share-panel">
      <div className="sp-h">
        Score on {s.bench.name} · {utc(s.at)}
      </div>
      <div className="muted role-note">{s.bench.about}</div>
      <div className="scroll-x">
        <table className="score-table" aria-label="Score">
          <thead>
            <tr>
              <th />
              <th>detected</th>
              <th>blocks to detect (median)</th>
              <th>false alarms</th>
            </tr>
          </thead>
          <tbody>
            <tr>
              <td>{s.score.name}</td>
              <Line s={s.score} />
            </tr>
            <tr>
              <td>Orrery's live rule</td>
              <Line s={s.live} />
            </tr>
          </tbody>
        </table>
      </div>
      <div className="scroll-x">
        <table className="score-table" aria-label="Episodes">
          <thead>
            <tr>
              <th>episode</th>
              <th>label</th>
              <th>{s.score.name}</th>
              <th>live rule</th>
            </tr>
          </thead>
          <tbody>
            {s.score.episodes.map((e) => (
              <tr key={e.episode}>
                <td className="mono">{e.episode}</td>
                <td>{e.label}{e.onset != null ? ` (onset ${e.onset})` : ''}</td>
                <td>{mark(e)}</td>
                <td>{mark(live.get(e.episode))}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="muted sc-note">The bench's labels are the ground truth; Orrery scores, it does not check them.</div>
      <div className="sc-act">
        <button className="btn sm" onClick={onExport}>
          Export the detector with its score
        </button>
      </div>
    </div>
  )
}
