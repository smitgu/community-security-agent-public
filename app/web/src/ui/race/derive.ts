import type { NotARun, RaceEvent, RaceScore } from '../../types'

/** Lane state is derived from the event log alone, so a live run and the replay of a
 * stored run render through the same code. */

interface ToolCall {
  tool: string
  status: 'running' | 'succeeded' | 'failed' | string
  input?: string
  summary?: string
  t: number
}

/** One condition: an agent turn, streamed as text and tool calls up to its answer. */
function lane() {
  return {
    started: false,
    done: false,
    error: null as string | null,
    // the Orrery skill the condition is given as guidance
    skill: '',
    text: '',
    tools: [] as ToolCall[],
    tokens: null as number | null,
    tEnd: null as number | null,
    runError: null as string | null,
    // the latest event: a silence after it is the model reading and thinking
    tLast: 0,
  }
}

export function derive(events: RaceEvent[]) {
  const arms = { plain: lane(), orrery: lane() }
  const judge = {
    started: false,
    done: false,
    verdicts: {} as Record<string, RaceScore>,
    winner: null as null | 'plain' | 'orrery' | 'tie',
    error: null as string | null,
    t: null as number | null,
  }
  for (const e of events) {
    if (e.arm === 'judge') {
      if (e.kind === 'start') judge.started = true
      else if (e.kind === 'verdict') judge.verdicts[e.target] = e.score
      else if (e.kind === 'error' && !e.target) judge.error = e.error
      else if (e.kind === 'done') {
        judge.done = true
        judge.winner = e.winner
        judge.verdicts.plain = e.plain
        judge.verdicts.orrery = e.orrery
        judge.t = e.t
      }
      continue
    }
    const a = arms[e.arm]
    a.tLast = e.t
    if (e.kind === 'start') {
      a.started = true
      a.skill = e.skill ?? ''
    } else if (e.kind === 'text') a.text += e.delta ?? ''
    else if (e.kind === 'tool') {
      if (e.status === 'started') a.tools.push({ tool: e.tool, status: 'running', t: e.t })
      else {
        const open = [...a.tools].reverse().find((x) => x.tool === e.tool && x.status === 'running')
        if (open) Object.assign(open, { status: e.status, input: e.input, summary: e.summary })
        else a.tools.push({ tool: e.tool, status: e.status, input: e.input, summary: e.summary, t: e.t })
      }
    } else if (e.kind === 'answer') {
      a.done = true
      a.text = e.text ?? a.text
      a.tokens = e.tokens
      a.tEnd = e.t
      a.runError = e.error ?? null
    } else if (e.kind === 'error') {
      a.error = e.error
      a.tEnd = e.t
    }
  }
  return { ...arms, judge }
}

export type Derived = ReturnType<typeof derive>

export const fmtSec = (s: number | null | undefined) => {
  if (s == null) return '—'
  const m = Math.floor(s / 60)
  const r = Math.floor(s % 60)
  return m ? `${m}:${String(r).padStart(2, '0')}` : `${s.toFixed(1)}s`
}

/** What a run of another method version than the current one is labelled with: it is shown and replayed, not hidden. */
export const EARLIER_METHOD = 'recorded with an earlier version of the method'

/** The files in the runs folder that are not runs, said with what they are left out of. */
export function notRunsText(files: NotARun[], leftOutOf: string) {
  const one = files.length === 1
  return `${one ? 'A file' : `${files.length} files`} in the runs folder ${one ? 'is' : 'are'} not a run and ${one ? 'is' : 'are'} ` +
    `left out of ${leftOutOf}: ${files.map((f) => `${f.file} (${f.why})`).join('; ')}`
}

/** Results are grouped by method version and model; different groups are never pooled. */
export const versionKey = (method?: string | null, model?: string | null) =>
  `${method ?? 'unrecorded'} · ${model ?? 'model unrecorded'}`

export const SECTION_LABEL: Record<string, string> = {
  critical: 'must find',
  chokepoints: 'chokepoint',
  downgrades: 'must rule out',
  traps: 'must not',
}
