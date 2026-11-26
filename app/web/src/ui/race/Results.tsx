import { Fragment, useEffect, useMemo, useState } from 'react'
import { api } from '../../api'
import type { EvidenceRow, NotARun, RaceScenario, RaceSummary } from '../../types'
import { loadFailed } from '../../loads'
import { EARLIER_METHOD, SECTION_LABEL, fmtSec, notRunsText, versionKey } from './derive'
import { pressable } from '../pressable'

function Bar({ v, total, tone }: { v?: number; total?: number; tone: 'plain' | 'orrery' }) {
  const p = total ? (100 * (v ?? 0)) / total : 0
  return (
    <div className={`rbar ${tone}`}>
      <div className="fill" style={{ width: `${p}%` }} />
      <span>
        {v ?? 0}/{total ?? 0}
      </span>
    </div>
  )
}

/** Every judged run of one condition, pooled: mean criteria passed, the same by what each criterion
 *  needs (the files alone, the shared records, traps avoided) and the median seconds to an answer. */
function pool(rs: RaceSummary[], arm: 'plain' | 'orrery') {
  const n = rs.length
  const passed = n ? rs.reduce((a, r) => a + (r[arm].passed ?? 0), 0) / n : 0
  const total = rs[0]?.[arm].total ?? 0
  const secs = rs.map((r) => r[arm].seconds).filter((x): x is number => x != null).sort((a, b) => a - b)
  const median = secs.length ? (secs.length % 2 ? secs[(secs.length - 1) / 2] : (secs[secs.length / 2 - 1] + secs[secs.length / 2]) / 2) : null
  const by: Record<string, { passed: number; total: number }> = {}
  for (const r of rs)
    for (const [k, v] of Object.entries(r[arm].byNeeds ?? {})) {
      by[k] ??= { passed: 0, total: 0 }
      by[k].passed += v.passed
      by[k].total += v.total
    }
  return { n, passed, total, median, by }
}

const pct = (g?: { passed: number; total: number }) => (g && g.total ? `${g.passed}/${g.total} (${Math.round((100 * g.passed) / g.total)}%)` : '—')

const INFO_SHORT: Record<string, string> = {
  'own-files': 'own files',
  web: 'web',
  advisory: 'advisory',
  vex: 'VEX',
  technique: 'technique',
  ioc: 'indicators',
  actor: 'actor',
  'incident-dataset': 'past incidents',
  'member-report': "member's report",
  'verifier-result': "verifier's result",
  need: 'need',
  'shared-other': 'shared',
  none: 'no source',
}

/** Which kind of information carried the decisions each condition got right, pooled over the runs. */
function WhatCarried({ method, model, heldOutOnly }: { method?: string; model?: string; heldOutOnly: boolean }) {
  const [rows, setRows] = useState<EvidenceRow[] | null>(null)
  const [runs, setRuns] = useState(0)
  const [open, setOpen] = useState<string | null>(null)
  useEffect(() => {
    setRows(null) // another version's pool is never shown under this one, not even when this one fails to load
    if (!method) return
    const q = new URLSearchParams({ method, ...(model ? { model } : {}), ...(heldOutOnly ? { status: 'held-out' } : {}) })
    api
      .get<{ rows: EvidenceRow[]; runs: number }>(`/race/evidence?${q}`)
      .then((d) => {
        setRows(d.rows)
        setRuns(d.runs)
      })
      .catch(loadFailed('what carried the decisions'))
  }, [method, model, heldOutOnly])
  if (!rows || !rows.length) return null
  return (
    <section className="res-carried">
      <div className="rh-title">
        What carried the decisions · {runs} judged run{runs === 1 ? '' : 's'}
        {heldOutOnly ? ' of the held-out scenarios' : ''}
      </div>
      <p className="muted">
        Each decision a condition got right (a criterion it met), and what the judge found it rests on: the organization's own
        files, a shared record (by kind), a web page, or no source. A decision resting on several kinds counts once for each.
      </p>
      <div className="scroll-x">
        <table>
          <thead>
            <tr>
              <th>Information</th>
              <th>Published as</th>
              <th className="c">Plain</th>
              <th className="c">Orrery</th>
              <th className="c">Scenarios</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <Fragment key={r.info}>
                <tr className={`rc-row ${open === r.info ? 'on' : ''}`} aria-expanded={open === r.info} {...pressable(() => setOpen(open === r.info ? null : r.info))}>
                  <td>
                    <b>{r.label}</b>
                  </td>
                  <td>
                    {r.standard && <span className="muted">{r.standard}</span>}
                    {r.position && <span className={`pos ${r.position.replace(/\s+/g, '-')}`}>{r.position}</span>}
                  </td>
                  <td className="c">{r.plain || '—'}</td>
                  <td className="c">{r.orrery || '—'}</td>
                  <td className="c">{r.scenarios.length}</td>
                </tr>
                {open === r.info && (
                  <tr className="rc-ex">
                    <td colSpan={5}>
                      {r.examples.map((e, i) => (
                        <div key={i} className="rc-e">
                          <span className={`arm ${e.arm}`}>{e.arm === 'orrery' ? 'Orrery' : 'Plain'}</span>
                          <span className="muted">{e.scenario}</span> <b>{e.criterion}</b> {e.title}
                          {e.fact ? <> — <i>{e.fact}</i></> : null}
                          {e.source_title || e.ref ? <span className="muted"> ({e.source_title || e.ref})</span> : null}
                        </div>
                      ))}
                    </td>
                  </tr>
                )}
              </Fragment>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  )
}

function carriedBy(att: RaceSummary['plain']['attribution'], id: string): string {
  const it = att?.items?.find((x) => x.id === id)
  if (!it) return ''
  return [...new Set(it.sources.map((s) => INFO_SHORT[s.info] ?? s.info))].join(' · ')
}

// the current method version, and the runs of other versions as recorded with an earlier version of the method
const METHOD_LABEL = (v: string, current: string, earlier: boolean) =>
  v === current ? `${v} — current` : earlier ? `${v} — ${EARLIER_METHOD}` : v

export function Results({ scenarios, runs, notRuns, current, shipped, onOpen }: {
  scenarios: RaceScenario[]
  runs: RaceSummary[]
  // the files in the runs folder that are not runs: left out of everything shown here
  notRuns: NotARun[]
  current: string
  // ids of the recorded runs shipped with the repository
  shipped?: Set<string>
  onOpen: (sid: string, rid: string) => void
}) {
  const [sel, setSel] = useState<string | null>(null)
  const versions = [...new Set(runs.filter((r) => r.status === 'done').map((r) => versionKey(r.method, r.model)))]
  const [picked, setPicked] = useState<string | null>(null)
  const version = picked ?? (versions.includes(current) ? current : versions[0] ?? current)
  const done = runs.filter((r) => r.status === 'done' && r.plain.total && versionKey(r.method, r.model) === version)
  const by = useMemo(() => {
    const m: Record<string, RaceSummary[]> = {}
    for (const r of done) (m[r.scenario] ??= []).push(r)
    return m
  }, [done])
  const latest = scenarios.map((s) => by[s.id]?.[0]).filter(Boolean) as RaceSummary[]
  const sum = (arm: 'plain' | 'orrery') => latest.reduce((a, r) => a + (r[arm].passed ?? 0), 0)
  const tot = latest.reduce((a, r) => a + (r.orrery.total ?? 0), 0)
  const heldOut = latest.filter((r) => scenarios.find((s) => s.id === r.scenario)?.status === 'held-out')
  const hoSum = (arm: 'plain' | 'orrery') => heldOut.reduce((a, r) => a + (r[arm].passed ?? 0), 0)
  const hoTot = heldOut.reduce((a, r) => a + (r.orrery.total ?? 0), 0)
  // the formal comparison: every judged run of every held-out scenario of this version
  const hoRuns = done.filter((r) => scenarios.find((s) => s.id === r.scenario)?.status === 'held-out')
  const hoScen = new Set(hoRuns.map((r) => r.scenario)).size
  const hp = pool(hoRuns, 'plain')
  const ho = pool(hoRuns, 'orrery')
  const rec = { orrery: done.filter((r) => r.winner === 'orrery').length, plain: done.filter((r) => r.winner === 'plain').length, tie: done.filter((r) => r.winner === 'tie').length }
  const methods = [...new Set(latest.map((r) => r.method ?? 'unrecorded'))]
  const focus = sel ? scenarios.find((s) => s.id === sel) : null
  const focusRun = sel ? by[sel]?.[0] : null

  return (
    <div className="results fade-in">
      <div className="res-ver">
        <span className="muted">Method version · model</span>
        <select value={version} onChange={(e) => setPicked(e.target.value)}>
          {versions.map((v) => (
            <option key={v} value={v}>
              {METHOD_LABEL(v, current, runs.some((r) => r.earlier_method && versionKey(r.method, r.model) === v))}
            </option>
          ))}
        </select>
        <span className="muted">Results of different versions are never pooled.</span>
        {done.some((r) => r.earlier_method) && <span className="res-earlier">These runs were {EARLIER_METHOD}.</span>}
      </div>
      {notRuns.length > 0 && (
        <div className="res-unread" role="alert">
          {notRunsText(notRuns, 'the results, the evidence and the estimates')}
        </div>
      )}
      <section className="res-hero">
        <div className="res-total plain">
          <div className="k">Plain agent</div>
          <div className="v">
            {sum('plain')}
            <small>/{tot}</small>
          </div>
          <div className="s">criteria passed · latest run of each scenario</div>
          {hoTot > 0 && <div className="s ho">held-out scenarios only: {hoSum('plain')}/{hoTot}</div>}
        </div>
        <div className="res-mid">
          <div className="k">All recorded runs</div>
          <div className="rec">
            <span className="or">{rec.orrery}</span>
            <i>Orrery wins</i>
            <span className="tie">{rec.tie}</span>
            <i>ties</i>
            <span className="pl">{rec.plain}</span>
            <i>plain wins</i>
          </div>
          <div className="s">{done.length} runs judged · same model and judge on both sides</div>
          <div className={`s ver ${methods.length > 1 ? 'mixed' : ''}`}>
            {methods.length > 1 ? `latest runs mix method versions: ${methods.join(', ')}` : `method version ${methods[0] ?? '—'}`}
          </div>
        </div>
        <div className="res-total orrery">
          <div className="k">Orrery</div>
          <div className="v">
            {sum('orrery')}
            <small>/{tot}</small>
          </div>
          <div className="s">criteria passed · latest run of each scenario</div>
          {hoTot > 0 ? (
            <div className="s ho">held-out scenarios only: {hoSum('orrery')}/{hoTot}</div>
          ) : (
            <div className="s ho">no held-out scenario for this version yet</div>
          )}
        </div>
      </section>

      {hoRuns.length > 0 && (
        <section className="res-held">
          <div className="rh-title">
            Held-out scenarios · {hoRuns.length} judged run{hoRuns.length > 1 ? 's' : ''} of {hoScen} scenario{hoScen > 1 ? 's' : ''}, pooled
          </div>
          <div className="scroll-x">
            <table>
              <thead>
                <tr>
                  <th />
                  <th className="c">Plain agent</th>
                  <th className="c">Orrery</th>
                </tr>
              </thead>
              <tbody>
                <tr>
                  <td>Criteria met from the files alone</td>
                  <td className="c">{pct(hp.by.files)}</td>
                  <td className="c">{pct(ho.by.files)}</td>
                </tr>
                <tr>
                  <td>Criteria that need the shared records (only Orrery can read them)</td>
                  <td className="c">{pct(hp.by.shared)}</td>
                  <td className="c">{pct(ho.by.shared)}</td>
                </tr>
                <tr>
                  <td>Traps avoided</td>
                  <td className="c">{pct(hp.by.trap)}</td>
                  <td className="c">{pct(ho.by.trap)}</td>
                </tr>
                <tr>
                  <td>Median seconds to an answer</td>
                  <td className="c">{hp.median != null ? fmtSec(hp.median) : '—'}</td>
                  <td className="c">{ho.median != null ? fmtSec(ho.median) : '—'}</td>
                </tr>
              </tbody>
            </table>
          </div>
        </section>
      )}

      <WhatCarried method={done[0]?.method} model={done[0]?.model} heldOutOnly={hoRuns.length > 0} />

      <section className="res-grid">
        {scenarios.map((s, i) => {
          const rs = by[s.id] ?? []
          const l = rs[0]
          const pp = pool(rs, 'plain')
          const po = pool(rs, 'orrery')
          const w = { o: rs.filter((r) => r.winner === 'orrery').length, p: rs.filter((r) => r.winner === 'plain').length, t: rs.filter((r) => r.winner === 'tie').length }
          return (
            <button key={s.id} className={`res-card ${sel === s.id ? 'on' : ''} ${l ? '' : 'empty'}`} onClick={() => setSel(sel === s.id ? null : s.id)}>
              <div className="rc-top">
                <span className="rnum">{i + 1}</span>
                <span className="rc-title">{s.title}</span>
                <span className={`badge ${s.status}`}>{s.status === 'held-out' ? 'held out' : 'dev sample'}</span>
              </div>
              {l ? (
                <>
                  <div className="rc-bars">
                    <div className="lbl">Plain</div>
                    <Bar v={rs.length > 1 ? Math.round(pp.passed * 10) / 10 : l.plain.passed} total={l.plain.total} tone="plain" />
                    <div className="sec">{fmtSec(rs.length > 1 ? pp.median : l.plain.seconds)}</div>
                    <div className="lbl">Orrery</div>
                    <Bar v={rs.length > 1 ? Math.round(po.passed * 10) / 10 : l.orrery.passed} total={l.orrery.total} tone="orrery" />
                    <div className="sec">{fmtSec(rs.length > 1 ? po.median : l.orrery.seconds)}</div>
                  </div>
                  {rs.length > 1 && <div className="rc-rec">mean of {rs.length} runs · median seconds</div>}
                  <div className="rc-rec">
                    {rs.length} run{rs.length > 1 ? 's' : ''} · Orrery {w.o} · tie {w.t} · plain {w.p}
                  </div>
                </>
              ) : (
                <div className="rc-empty">Not run yet</div>
              )}
            </button>
          )
        })}
      </section>

      {focus && focusRun && (
        <section className="res-matrix fade-in">
          <div className="rm-head">
            <h4>
              {focus.title} — criterion by criterion (latest run)
              <span className="rm-ver">
                {focusRun.started.replace('T', ' ').replace('Z', ' UTC')} · method {focusRun.method ?? 'unrecorded'}
                {focusRun.earlier_method ? ` · ${EARLIER_METHOD}` : ''}
                {shipped?.has(focusRun.id) ? ' · shipped with the repository (records/runs)' : ''}
              </span>
            </h4>
            <button className="btn" onClick={() => onOpen(focus.id, focusRun.id)}>
              ↺ Replay this run
            </button>
          </div>
          <div className="scroll-x">
            <table>
              <thead>
                <tr>
                  <th>Criterion</th>
                  <th className="c">Plain</th>
                  <th className="c">Orrery</th>
                </tr>
              </thead>
              <tbody>
                {focus.criteria.map((c) => {
                  const p = focusRun.plain.items?.find((x) => x.id === c.id)
                  const o = focusRun.orrery.items?.find((x) => x.id === c.id)
                  return (
                    <tr key={c.id}>
                      <td>
                        <b>{c.id}</b> <span className="csec">{SECTION_LABEL[c.section]}</span> {c.title}
                      </td>
                      <td className={`c ${p?.pass ? 'pass' : 'fail'}`} title={p?.reason}>
                        {p ? (p.pass ? '✓' : '✕') : '—'}
                        {p?.pass && carriedBy(focusRun.plain.attribution, c.id) && (
                          <div className="carried">{carriedBy(focusRun.plain.attribution, c.id)}</div>
                        )}
                      </td>
                      <td className={`c ${o?.pass ? 'pass' : 'fail'}`} title={o?.reason}>
                        {o ? (o.pass ? '✓' : '✕') : '—'}
                        {o?.pass && carriedBy(focusRun.orrery.attribution, c.id) && (
                          <div className="carried">{carriedBy(focusRun.orrery.attribution, c.id)}</div>
                        )}
                      </td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        </section>
      )}

      <footer className="res-notes">
        The judge is a model (the same one for both sides, not told which side wrote an answer) and every verdict keeps its reason;
        hover a cell to read it. Criteria were fixed before each scenario's first run. Held-out scenarios were written independently
        of the agent and are never used to change it; development scenarios were used while building it, so a win there is not
        evidence on its own. Criteria that need the shared records measure access to information the plain agent does not have, and
        are counted apart from those the files alone can meet. Single runs vary: pooled figures count every judged run of the
        selected version.
      </footer>
    </div>
  )
}
