import { useEffect, useState } from 'react'
import { api } from '../../api'

/** One read of the administration API, again on ``reload()``; its failure is said, never hidden. */
export function useAdmin<T>(path: string) {
  const [data, setData] = useState<T | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [n, setN] = useState(0)
  useEffect(() => {
    let live = true
    api
      .get<T>(path)
      .then((d) => live && (setData(d), setError(null)))
      .catch((e) => live && setError(String(e.message ?? e)))
    return () => {
      live = false
    }
  }, [path, n])
  return { data, error, reload: () => setN((x) => x + 1) }
}

/** A time as the screen shows it (minutes, UTC). */
export { utc as when } from '../../decided'

/** A time as typed, for the server to check (it says what is wrong); null when the field is empty, which clears it. */
export const isoOrNone = (v: string) => (v.trim() ? v.trim() : null)

/** Seconds in words. */
export function every(s?: number) {
  if (!s) return 'pushed, not polled'
  if (s % 86400 === 0) return `every ${s / 86400 === 1 ? 'day' : `${s / 86400} days`}`
  if (s % 3600 === 0) return `every ${s / 3600 === 1 ? 'hour' : `${s / 3600} h`}`
  if (s % 60 === 0) return `every ${s / 60} min`
  return `every ${s} s`
}

/** What a scenario's recorded runs took: the tokens of the two agent turns and the minutes until judged. */
export type Estimate = { runs: number; sameModel: boolean; models: string[]; tokens: { median: number; low: number; high: number };
  minutes: { median: number; high: number }; judgeTokens?: number | null }

/** The recorded model as text, with a label for the installation's default. */
export function modelText(m?: string | null) {
  if (!m) return 'no model on record'
  return m === 'default:default' ? "the installation's default model (model name unavailable)" : m
}

export const n = (x: number) => x.toLocaleString('en-US')

/** What a scenario's recorded runs took, in words. */
export function estimateText(e: Estimate | null) {
  if (!e) return 'No recorded run of this scenario to estimate from.'
  return `${n(e.tokens.median)} tokens for the two agent turns (from ${e.runs} recorded run${e.runs === 1 ? '' : 's'}${
    e.sameModel ? ' on this model' : ` on ${e.models.map(modelText).join(', ')}, not this model`}; ${n(e.tokens.low)}–${n(e.tokens.high)}), about ${
    e.minutes.median} min until judged (up to ${e.minutes.high}), plus ${
    e.judgeTokens != null ? `about ${n(e.judgeTokens)} tokens for the judge's calls` : "the judge's calls, whose tokens these records do not count"}.`
}
