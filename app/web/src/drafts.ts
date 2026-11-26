/** Unsent input belongs to one person, organization and target, in this tab. No tokens or transcript are stored. */
import { useState } from 'react'

const PREFIX = 'orrery.draft.'
const AGE = 7 * 86400000
export const draftKey = (subject: string | undefined, org: string | null | undefined, ...target: string[]) =>
  subject && org ? PREFIX + JSON.stringify([subject, org, ...target]) : null

export function readDraft<T>(key: string | null, initial: T): T {
  if (!key) return initial
  try {
    const saved = JSON.parse(sessionStorage.getItem(key) ?? 'null')
    const compatible = (a: unknown, b: unknown): boolean => b === null ? a === null || typeof a === 'string' :
      typeof b === 'object' ? !!a && typeof a === 'object' && Object.entries(b as object).every(([k, v]) => compatible((a as Record<string, unknown>)[k], v)) :
        typeof a === typeof b
    if (saved && saved.at > Date.now() - AGE && compatible(saved.value, initial)) return saved.value as T
    sessionStorage.removeItem(key)
  } catch { /* storage disabled or an obsolete draft */ }
  return initial
}

export function saveDraft(key: string | null, value: unknown) {
  if (!key) return
  try {
    if (value === null || value === '') { sessionStorage.removeItem(key); return }
    // Bound retained input, including drafts left by other accounts in this tab.
    const keys = Object.keys(sessionStorage).filter((k) => k.startsWith(PREFIX))
    for (const k of keys) {
      try { if (JSON.parse(sessionStorage.getItem(k) ?? 'null')?.at <= Date.now() - AGE) sessionStorage.removeItem(k) }
      catch { sessionStorage.removeItem(k) }
    }
    const retained = keys.filter((k) => k !== key && sessionStorage.getItem(k))
      .sort((a, b) => (JSON.parse(sessionStorage.getItem(a)!).at - JSON.parse(sessionStorage.getItem(b)!).at))
    for (const k of retained.slice(0, Math.max(0, retained.length - 49))) sessionStorage.removeItem(k)
    sessionStorage.setItem(key, JSON.stringify({ at: Date.now(), value }))
  } catch { /* quota/private mode: the mounted input still works */ }
}

export function useSavedDraft<T>(key: string | null, initial: T) {
  const [state, set] = useState(() => ({ key, value: readDraft(key, initial) }))
  const value = state.key === key ? state.value : readDraft(key, initial)
  const update = (next: T) => { saveDraft(key, next); set({ key, value: next }) }
  const discard = () => { saveDraft(key, null); set({ key, value: initial }) }
  return [value, update, discard] as const
}
