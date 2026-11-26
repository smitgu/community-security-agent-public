import { useEffect, useRef, useState } from 'react'
import type { RaceScenario, RaceScore } from '../../types'
import { Markdown } from '../Markdown'
import { fmtSec, SECTION_LABEL, type Derived } from './derive'

function ScoreRing({ score, tone, size = 64 }: { score?: RaceScore | null; tone: 'plain' | 'orrery'; size?: number }) {
  const r = size / 2 - 5
  const c = 2 * Math.PI * r
  const p = score && score.total ? score.passed / score.total : 0
  return (
    <div className={`ring ${tone} ${score ? 'on' : ''}`} style={{ width: size, height: size }}>
      <svg width={size} height={size}>
        <circle cx={size / 2} cy={size / 2} r={r} className="track" />
        <circle
          cx={size / 2}
          cy={size / 2}
          r={r}
          className="val"
          strokeDasharray={`${c * p} ${c}`}
          transform={`rotate(-90 ${size / 2} ${size / 2})`}
        />
      </svg>
      <div className="ring-txt">
        {score ? (
          <>
            <b>{score.passed}</b>
            <span>/{score.total}</span>
          </>
        ) : (
          <span className="muted">—</span>
        )}
      </div>
    </div>
  )
}

function Checklist({ sc, score, judging }: { sc: RaceScenario; score?: RaceScore; judging: boolean }) {
  const [open, setOpen] = useState<string | null>(null)
  const by = new Map((score?.items ?? []).map((i) => [i.id, i]))
  return (
    <div className="checklist">
      {sc.criteria.map((c, i) => {
        const v = by.get(c.id)
        const st = v ? (v.pass ? 'pass' : 'fail') : judging ? 'judging' : 'pending'
        return (
          <div key={c.id} className={`crit ${st}`} style={{ animationDelay: `${i * 70}ms` }}>
            <button className="crit-row" onClick={() => setOpen(open === c.id ? null : c.id)} disabled={!v}>
              <span className="mark">{st === 'pass' ? '✓' : st === 'fail' ? '✕' : st === 'judging' ? <span className="spin" /> : '·'}</span>
              <span className="cid">{c.id}</span>
              <span className="csec">{SECTION_LABEL[c.section]}</span>
              <span className="ctitle">{c.title}</span>
            </button>
            {open === c.id && v?.reason && <div className="crit-why">“{v.reason}”</div>}
          </div>
        )
      })}
    </div>
  )
}

function Follow({ dep, children, className }: { dep: unknown; children: React.ReactNode; className?: string }) {
  const ref = useRef<HTMLDivElement>(null)
  const stick = useRef(true)
  useEffect(() => {
    const el = ref.current
    if (el && stick.current) el.scrollTop = el.scrollHeight
  }, [dep])
  return (
    <div
      ref={ref}
      className={className}
      onScroll={(e) => {
        const el = e.currentTarget
        stick.current = el.scrollHeight - el.scrollTop - el.clientHeight < 40
      }}
    >
      {children}
    </div>
  )
}

const toolLabel: Record<string, string> = {
  select_tools: 'load tools',
  google_search: 'web search',
  web_content_reader: 'read page',
}

/** The agent calls Orrery's tools over MCP as orrery_<tool>. */
const ORRERY = 'orrery_'

function prettyInput(s?: string) {
  if (!s) return ''
  try {
    const o = JSON.parse(s)
    return o.query ?? o.url ?? o.urls?.[0] ?? o.task ?? o.queries?.join(' · ') ?? o.path ?? o.pattern ?? o.id ?? o.target ?? s
  } catch {
    return s
  }
}

export function PlainLane({ d, sc, clock, winner }: { d: Derived; sc: RaceScenario; clock: number; winner: string | null }) {
  const p = d.plain
  const running = p.started && !p.done && !p.error
  const score = d.judge.verdicts.plain
  return (
    <section className={`lane plain ${running ? 'live' : ''} ${winner === 'plain' ? 'won' : ''} ${winner && winner !== 'plain' && winner !== 'tie' ? 'lost' : ''}`}>
      <header className="lane-head">
        <div>
          <div className="lane-kicker">Condition A</div>
          <h3>Plain agent</h3>
          <div className="lane-sub">
            Same files{sc.mode === 'incident' ? ', alert' : ''} and model · web search · no method, no shared records
          </div>
        </div>
        <div className="lane-clock">
          <div className="v">{fmtSec(p.tEnd ?? (p.started ? clock : null))}</div>
          <div className="k">{p.done ? `${p.tokens?.toLocaleString() ?? '—'} tokens` : running ? 'running' : p.error ? 'failed' : 'ready'}</div>
        </div>
        <ScoreRing score={score} tone="plain" />
      </header>
      <div className="lane-body">
        {p.tools.length > 0 && (
          <div className="tools">
            {p.tools.map((t, i) => (
              <div key={i} className={`tool ${t.status}`}>
                <span className="tdot" />
                <span className="tname">{toolLabel[t.tool] ?? t.tool}</span>
                <span className="tin">{prettyInput(t.input)}</span>
                {t.summary && <span className="tout">{t.summary}</span>}
              </div>
            ))}
          </div>
        )}
        {!p.started && <div className="lane-empty">Waiting for the start…</div>}
        {p.started && !p.text && !p.error && (
          <div className="thinking">
            <span className="spin" /> reading {sc.files.length} files{p.tools.length ? ' and the web' : ''}…
            {clock - p.tLast >= 15 && <> · no output for {fmtSec(clock - p.tLast)}</>}
          </div>
        )}
        {running && !p.text && clock - p.tLast >= 15 && (
          <div className="lt-hint lane-hint">
            The agent is preparing its next step. Reasoning is shown when the model sends it.
          </div>
        )}
        {p.text && (
          <Follow dep={p.text} className="answer md">
            <Markdown text={p.text} />
            {running && <span className="caret" />}
          </Follow>
        )}
        {p.error && <div className="lane-error">{p.error}</div>}
        {p.runError && <div className="lane-warn">Agent reported: {p.runError}</div>}
      </div>
      <footer className="lane-foot">
        <Checklist sc={sc} score={score} judging={d.judge.started && !score} />
      </footer>
    </section>
  )
}

/** Calls that read the community's shared records: the backend's search and graph, and Orrery's record tools. */
const SHARED_TOOL = new Set([
  'universal_search', 'prov_light_query', 'prov_browser', 'prov_read_content', 'analyze_prov_graph',
  ...['advisories', 'advisory', 'threat_intel', 'relations', 'check_addresses', 'shared_records'].map((t) => ORRERY + t),
])

function orreryToolName(tool: string) {
  const name = tool.startsWith(ORRERY) ? `Orrery · ${tool.slice(ORRERY.length)}` : (toolLabel[tool] ?? tool)
  return SHARED_TOOL.has(tool) ? `shared · ${name}` : name
}

/** The Orrery condition: the plain agent's tools and answer, with the calls that read the community's
 *  shared records marked. */
export function OrreryLane({ d, sc, clock, winner }: { d: Derived; sc: RaceScenario; clock: number; winner: string | null }) {
  const o = d.orrery
  const running = o.started && !o.done && !o.error
  const score = d.judge.verdicts.orrery
  return (
    <section className={`lane orrery ${running ? 'live' : ''} ${winner === 'orrery' ? 'won' : ''} ${winner && winner !== 'orrery' && winner !== 'tie' ? 'lost' : ''}`}>
      <header className="lane-head">
        <div>
          <div className="lane-kicker">Condition B</div>
          <h3>Orrery</h3>
          <div className="lane-sub">
            {`The same agent, files, model and web as the plain agent · plus Orrery's tools on the files and the community's shared records, and the backend's search and graph over those records${sc.shared.length ? `, incl. ${sc.mode === 'incident' ? 'a report from another member' : 'a verified result'}` : ''}${o.skill ? ` · Orrery's skill ${o.skill} as guidance` : ''}`}
          </div>
        </div>
        <div className="lane-clock">
          <div className="v">{fmtSec(o.tEnd ?? (o.started ? clock : null))}</div>
          <div className="k">{o.done ? `${o.tokens?.toLocaleString() ?? '—'} tokens` : running ? 'running' : o.error ? 'failed' : 'ready'}</div>
        </div>
        <ScoreRing score={score} tone="orrery" />
      </header>
      <div className="lane-body">
        {o.tools.length > 0 && (
          <div className="tools">
            {o.tools.map((t, i) => (
              <div key={i} className={`tool ${t.status} ${SHARED_TOOL.has(t.tool) ? 'shared' : ''}`}>
                <span className="tdot" />
                <span className="tname">{orreryToolName(t.tool)}</span>
                <span className="tin">{prettyInput(t.input)}</span>
                {t.summary && <span className="tout">{t.summary}</span>}
              </div>
            ))}
          </div>
        )}
        {o.started && !o.text && !o.error && (
          <div className="thinking">
            <span className="spin" /> reading {sc.files.length} files{o.tools.length ? ', the shared records and the web' : ''}…
            {running && clock - o.tLast >= 15 && <> · no output for {fmtSec(clock - o.tLast)}</>}
          </div>
        )}
        {o.text && (
          <Follow dep={o.text} className="answer md">
            <Markdown text={o.text} />
            {running && <span className="caret" />}
          </Follow>
        )}
        {o.error && <div className="lane-error">{o.error}</div>}
      </div>
      <footer className="lane-foot">
        <Checklist sc={sc} score={score} judging={d.judge.started && !score} />
      </footer>
    </section>
  )
}
