/** A person's place, per organization, without access tokens or conversation transcripts. */
import { useStore } from './store'
import type { AuthSession } from './types'
import { api } from './api'
import { REVIEWED_IN_SHARE } from './requests'

/** Where this person's place is kept. A local trial's place belongs to the installation (its data folder) that made it:
 *  a trial that restarts with a new or emptied data folder, at the same Web origin, never reads another trial's saved
 *  links. A trial that names no installation keeps nothing (''). Connected installations keep their original keys. */
const key = (a: AuthSession) => a.trial
  ? (a.installation ? `orrery.place.trial.${a.installation}.${a.subject ?? a.username}.${a.org ?? ''}` : '')
  : `orrery.place.${a.subject ?? a.username}.${a.org ?? ''}`
const fields = ['mode', 'selection', 'chatOpen', 'chatConversations', 'triageTab', 'shareSection', 'shareReview',
  'useView', 'adminSection', 'incidentOpen', 'controlOpen', 'diveOpen', 'fileView', 'collapsed'] as const

function current() {
  const s = useStore.getState()
  const saved: Record<string, unknown> = Object.fromEntries(fields.map((f) => [f, s[f]]))
  const p = s.shareReview?.approval
  // Navigation keeps only a reference. Private result drafts/quotes are re-read from the authenticated server.
  if (p) saved.shareReview = { ...s.shareReview, approval: { key: p.key, conversation: p.conversation, turn: p.turn, approval: { id: p.approval.id } } }
  return saved
}

function apply(value: unknown, auth: AuthSession) {
  if (!value || typeof value !== 'object') return
  const saved = value as Record<string, any>
  const next = Object.fromEntries(fields.filter((f) => f in saved).map((f) => [f, saved[f]]))
  if (!['use', 'share', 'race', 'admin'].includes(next.mode) || (next.mode === 'admin' && !auth.operator)) next.mode = 'use'
  // A sign-in for another organization never opens its conversation, pending approval or selection.
  next.chatConversations = Object.fromEntries(Object.entries(next.chatConversations ?? {}).filter(([k, c]: [string, any]) =>
    [ `org:${auth.org}`, `verifier:org-${auth.org}` ].includes(k) && c && typeof c.id === 'string'))
  // A request prepared in a chat stays on the server; restoring its review reloads the conversation before approval.
  const p = next.shareReview?.approval
  const ref = p ? { key: p.key, conversation: p.conversation, turn: p.turn, approval: p.approval?.id } : next.shareReview?.restoring
  if (ref && [ `org:${auth.org}`, `verifier:org-${auth.org}` ].includes(ref.key) &&
      [ref.conversation, ref.turn, ref.approval].every(x => typeof x === 'string' && !!x)) {
    next.shareReview = { ...next.shareReview, approval: undefined, restoring: ref,
      ...(next.shareReview.from?.kind === 'chat' ? { from: { ...next.shareReview.from, conversation: ref.conversation } } : {}) }
  } else if (p || ref) next.shareReview = null
  // An incident is kept by its id: a title an earlier place recorded with it may be a scripted plan's headline, and the
  // title shown is read from the incident as it is stored now. The rest of the saved place stays as it was.
  if (next.shareReview?.from?.kind === 'incident') {
    const { title: _recorded, ...from } = next.shareReview.from
    next.shareReview = { ...next.shareReview, from }
  }
  useStore.getState().set(next)
  if (next.shareReview?.restoring) void restoreReview(auth)
}

/** Resume only an authenticated, still-pending request for this exact review target. A failed read keeps the review
 * blocked: it must never silently become an ordinary publication form or trust a cached draft from localStorage. */
export async function restoreReview(auth: AuthSession) {
  const review = useStore.getState().shareReview, ref = review?.restoring
  if (!review || !ref) return
  const current = () => {
    const s = useStore.getState()
    return s.auth?.subject === auth.subject && s.auth?.org === auth.org && s.shareReview === review
  }
  try {
    const r = await api.get<{ conversation: { id: string; read_only?: boolean }; turns: import('./ui/ChatDock').ChatTurn[] }>(`/chat?key=${encodeURIComponent(ref.key)}&conversation=${encodeURIComponent(ref.conversation)}`)
    if (!current()) return
    if (r.conversation?.id !== ref.conversation || r.conversation.read_only) throw Error('The original private conversation is no longer available.')
    const a = r.turns.find(t => t.id === ref.turn)?.approvals?.find(a => a.id === ref.approval)
    const target = a && REVIEWED_IN_SHARE[a.action]?.(a.args ?? {})
    const expected = review.target
    if (!target || target.kind !== expected.kind ||
        (target.kind === 'task' && (expected.kind !== 'task' || target.need !== expected.need)) ||
        (target.kind === 'draft' && (expected.kind !== 'draft' || target.id !== expected.id)) ||
        (target.kind === 'need' && (expected.kind !== 'need' || target.chokepoint !== expected.chokepoint))) {
      throw Error('The saved request no longer matches this review. Return to the original conversation.')
    }
    const s = useStore.getState()
    s.setChat(ref.key, r.turns)
    s.set({ shareReview: { ...review, restoring: undefined,
      approval: a!.status === 'pending' ? { key: ref.key, conversation: ref.conversation, turn: ref.turn, approval: a! } : undefined } })
    if (a!.status !== 'pending') s.pushToast(`This request is already ${a!.status}; nothing was published again.`, 'info')
  } catch (e: any) {
    if (current()) useStore.getState().set({ shareReview: { ...review, restoring: { ...ref, error: String(e.message ?? e) } } })
  }
}

export function restorePlace(auth: AuthSession) {
  if (!auth.signedIn || !auth.org || !key(auth)) return
  try {
    const saved = localStorage.getItem(key(auth))
    if (!saved) return
    apply(JSON.parse(saved), auth)
    // An older saved place may contain the full draft. Migrate it to the reference immediately, even before
    // keepPlace subscribes or when the ensuing server read fails.
    localStorage.setItem(key(auth), JSON.stringify(current()))
  } catch { /* no saved place */ }
}

/** Every navigation made through the store also has a browser Back/Forward entry. Server updates to the same view
 *  change no history. A reload or a renewed sign-in reads the same saved place for this person and organization. */
export function keepPlace() {
  let last = JSON.stringify(current())
  let restoring = false
  const owner = () => { const a = useStore.getState().auth; return a ? key(a) : '' }
  let identity = owner()
  window.history.replaceState({ orrery: current(), owner: owner() }, '')
  const unsubscribe = useStore.subscribe((s) => {
    if (!s.auth?.signedIn || !s.auth.org) return
    const value = current(), text = JSON.stringify(value)
    if (identity !== owner()) {
      identity = owner(); last = text
      window.history.replaceState({ orrery: value, owner: identity }, '')
      return // restoring a newly signed-in person's place must not overwrite it with the prior person's view
    }
    if (text === last) return
    last = text
    try { if (identity) localStorage.setItem(key(s.auth), text) } catch { /* private browsing: navigation still works */ }
    if (!restoring) window.history.pushState({ orrery: value, owner: owner() }, '')
  })
  const back = (e: PopStateEvent) => {
    const auth = useStore.getState().auth
    if (!auth?.signedIn || !e.state?.orrery || !e.state.owner || e.state.owner !== key(auth)) return
    restoring = true
    apply(e.state.orrery, auth)
    restoring = false
  }
  window.addEventListener('popstate', back)
  return () => { unsubscribe(); window.removeEventListener('popstate', back) }
}
