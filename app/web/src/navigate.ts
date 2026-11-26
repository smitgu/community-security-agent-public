import { type AdminSection, type Mode, type Origin, type PendingApproval, type ShareTarget, useStore } from './store'
import type { UseView } from './roles'
import type { DemoRole } from './types'
import type { Incident } from './ui/Incidents'
import { isMockReply } from './ui/MockReply'

/** Show another tab. Only what is shown changes: nothing is published, and the organization the person acts for and
 *  what they may do stay as they are (switching the organization is a new sign-in, ``acting.actFor``). */
export function showTab(mode: Mode) {
  useStore.getState().set({ mode, selection: null })
}

const VIEWS: UseView[] = ['analysis', 'audit', 'supervision', 'detectors']
const ADMIN: AdminSection[] = ['aggregates', 'organizations', 'relationships', 'sources', 'verifiers', 'runs', 'history']

/** Open the screen a role looks at first, and where on it: Use (its analysis, or what the role looks at: the gap view,
 *  the reports of the institutions it supervises, its detectors), Share (its drafts, or the needs that reach it) or,
 *  for the deployment's operator, Administration. Only what is shown changes. */
export function openEntered(role: Pick<DemoRole, 'screen' | 'section'>) {
  const s = useStore.getState()
  const open = { selection: null, collapsed: { ...s.collapsed, panel: false } }
  if (role.screen === 'share') s.set({ ...open, mode: 'share', shareSection: role.section === 'drafts' ? 'drafts' : 'needs' })
  else if (role.screen === 'admin' && s.auth?.operator)
    s.set({ ...open, mode: 'admin', adminSection: ADMIN.find((x) => x === role.section) ?? 'aggregates' })
  else s.set({ ...open, mode: 'use', useView: VIEWS.find((x) => x === role.section) ?? 'analysis' })
}

/** Open one thing for review in Share: a sharing draft, the information need for a chokepoint, or another member's need.
 *  ``from``: where it was opened, offered as the way back; ``approval``: the request a conversation prepared for it,
 *  decided there. Opening it prepares the review; it publishes nothing. */
export function openShare(target: ShareTarget, from?: Origin, approval?: PendingApproval) {
  const s = useStore.getState()
  s.set({
    mode: 'share',
    shareSection: target.kind === 'task' ? 'needs' : 'drafts',
    shareReview: { target, from, approval },
    selection: null,
    incidentOpen: null,
    // the review is on the side panel: unfold it; a conversation in Use gives way to it (the way back reopens it)
    collapsed: { ...s.collapsed, panel: false },
    ...(approval && approval.key.startsWith('org:') ? { chatOpen: false } : {}),
  })
}

/** Back to where a Share review was opened from: the analysis in Use (the chokepoint or incident it came from), or the
 *  conversation that prepared it. */
export function backTo(from: Origin) {
  const s = useStore.getState()
  if (from.kind === 'chokepoint') s.set({ mode: 'use', selection: { kind: 'chokepoint', id: from.id } })
  else if (from.kind === 'incident') s.set({ mode: 'use', selection: null, incidentOpen: from.id })
  else if (from.kind === 'chat') {
    const changed = !!from.conversation && s.chatConversations[from.key]?.id !== from.conversation
    if (changed) {
      // Selection and visible history must change together. The dock re-reads the original private conversation;
      // while that read is pending, another conversation's transcript or stream is never shown under its name.
      s.setChat(from.key, [])
      s.clearLive(`chat:${from.key}`)
      s.clearLive(`chat:${from.key}:reasoning`)
    }
    s.set({ mode: from.key.startsWith('org:') ? 'use' : 'share', selection: null, chatOpen: true,
      ...(changed ? { chatConversations: { ...s.chatConversations, [from.key]: { id: from.conversation!, title: 'Opening conversation…' } },
        chatLoading: { ...s.chatLoading, [from.key]: true } } : {}) })
  }
  else s.set({ mode: 'use', selection: null })
}

/** The title an incident is shown under now: its plan's headline when the connected agent decided that plan, else the
 *  title it was reported under. A scripted plan's headline is never named outside its tagged block. */
export function incidentTitle(inc?: Pick<Incident, 'event' | 'plan' | 'llm'> | null): string | undefined {
  if (!inc) return undefined
  const headline = inc.plan && !isMockReply(inc.llm) ? inc.plan.headline : undefined
  return headline || inc.event?.title || undefined
}

/** The way back, in words. An incident is named by its id and its title is read from the incident as it is stored now
 *  (``incidents``: the loaded list), never from what the place or a draft recorded when it was opened. */
export function originText(from: Origin, incidents?: { items: Incident[] } | null): string {
  if (from.kind === 'chokepoint') return `the chokepoint${from.title ? ` “${from.title}”` : ''} in Use`
  if (from.kind === 'incident') {
    const title = incidentTitle(incidents?.items.find((x) => x.id === from.id))
    return `the incident${title ? ` “${title}”` : ''} in Use`
  }
  if (from.kind === 'chat') return from.key.startsWith('org:') ? 'the conversation in Use' : 'the conversation'
  return 'your analysis in Use'
}
