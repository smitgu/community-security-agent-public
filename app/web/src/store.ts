import { create } from 'zustand'
import { layoutNow } from './layout'
import { appendToast, type Toast, type ToastAction } from './toastQueue'
import type {
  AgentModel,
  Alert,
  AuthSession,
  InstallationStatus,
  BlockInfo,
  Category,
  ChainStatus,
  Cluster,
  Community,
  Flow,
  ItemBrief,
  OrgBundle,
  OrgMeta,
  RaceEvent,
  Sample,
  SourceInfo,
  VerifierView,
} from './types'

// Use: the organization's own analysis and response; Share: what it publishes and contributes to others' needs;
// Administration: the deployment's operator's (the server refuses it to anyone else)
export type Mode = 'use' | 'share' | 'race' | 'admin'
// the sections of the administration screen
export type AdminSection = 'aggregates' | 'organizations' | 'relationships' | 'sources' | 'verifiers' | 'fund' | 'runs' | 'history'
// the two sections of Share
export type ShareSection = 'drafts' | 'needs'
/** What a Share review is about: one of the organization's sharing drafts, the information need it prepares for one of
 *  its chokepoints, or another member's need it may contribute to. */
export type ShareTarget = { kind: 'draft'; id: string } | { kind: 'need'; chokepoint: string } | { kind: 'task'; need: string }
/** Where a Share review was opened from, so the screen offers the way back to it. */
export type Origin =
  | { kind: 'use' }
  | { kind: 'chokepoint'; id: string; title?: string }
  // an incident is kept by its id only: its title is read from the incident as it is stored when shown
  | { kind: 'incident'; id: string }
  | { kind: 'chat'; key: string; conversation?: string }
/** A request the agent prepared in a conversation, decided in the Share review it opens (``/chat/approve``). */
export interface PendingApproval {
  key: string
  conversation?: string
  turn: string
  approval: import('./ui/ChatDock').Approval
}
export interface ShareReview {
  target: ShareTarget
  from?: Origin
  approval?: PendingApproval
  restoring?: { key: string; conversation: string; turn: string; approval: string; error?: string }
}
// the windows over the globe a viewer can fold away: the left rail, the right panel and the detail card
export type PanelKey = 'rail' | 'panel' | 'detail'
type Collapsed = Record<PanelKey, boolean>
const OPEN: Collapsed = { rail: false, panel: false, detail: false }
const collapsedKey = (viewer?: string | null) => `orrery.collapsed.${viewer || 'anonymous'}`

/** What this viewer folded away last time (kept in this browser, per signed-in account). A compact window starts with
 *  the rail folded: the side panel, or the first screen, is what is read first. */
export function loadCollapsed(viewer?: string | null): Collapsed {
  let v: Partial<Collapsed> | null = null
  try {
    v = JSON.parse(localStorage.getItem(collapsedKey(viewer)) ?? 'null')
  } catch {
    /* storage unavailable or unreadable: every window open */
  }
  return { rail: !!v?.rail || layoutNow() !== 'wide', panel: !!v?.panel, detail: !!v?.detail }
}

export type Layer = 'flows' | 'threats' | 'org' | 'matches' | 'chokepoints' | 'community'
export type Selection =
  | { kind: 'cluster'; id: string }
  | { kind: 'item'; id: string }
  | { kind: 'assessment'; id: string }
  | { kind: 'chokepoint'; id: string }
  | { kind: 'component'; id: string }
  | { kind: 'request'; id: string }
  | { kind: 'member'; id: string }
  | { kind: 'incident'; id: string }
  // the provider's own modules and services, from the verifier hub on the globe
  | { kind: 'provider'; id: string }
  | null

/** What Orrery published to the record store. The names (``commons``, ``collection``, ``graph``, a manifest's ``deployment``,
 *  ``nodes`` and ``edges``) and what a publication did and why it failed (``reasons``, ``counts``,
 *  ``errors``) come only to whoever configures the platform (``configures``); whether it failed, to everyone. */
interface CommonsStatus {
  commons?: string
  collection?: string
  graph?: string
  manifest: { deployment?: string; updated: string; records: number; nodes?: number; edges?: number } | null
  last: { finished?: string; fresh?: boolean; failed?: boolean; reasons?: string[]; counts?: Record<string, number>; errors?: string[] } | null
}

interface ProgressStep {
  step: string
  info: Record<string, any>
  ts: number
}

/** The platform's latest health and what Orrery published to it. */
export interface PlatformHealth {
  ok: boolean
  // how it answers (answers, slow, starting) or why not (offline, unanswered, failing); ``error`` says why in words
  state?: 'answers' | 'slow' | 'starting' | 'offline' | 'unanswered' | 'failing'
  seconds?: number // how long the look took
  looks?: number // how many looks it took (a second one when the first got no answer)
  // starting, as the Gateway says: when its process began (seconds since the epoch), and what it does meanwhile
  started?: number | null
  phases?: string[]
  // its address, why it does not answer (``error``) and the tokens Orrery calls it with (``auth``): only to whoever
  // configures it
  url?: string
  // whether it is a local install (on this PC) or a server, as the Gateway says; null until it answers
  local?: boolean | null
  error?: string
  version?: string | null
  compatible?: boolean | null
  pinned?: string[] | null
  auth?: { mode: string; note?: string }
  commons?: CommonsStatus
  // the model the backend resolves for the person where they act now, and whether it can answer (GET /v1/agent/model,
  // as the person); null when it does not say
  agent?: AgentModel | null
  // the authenticated component check; publication of shared records says nothing about these named agents
  named_agents?: { status: 'current' | 'missing' | 'older' | 'unavailable'; count: number; message?: string }
  // whether the person reads the details of Orrery's backend connection (its address, tokens and error, the names of what
  // Orrery published): whoever configures it, as the platform said at their sign-in; a member reads plain words
  configures?: boolean
}

interface State {
  mode: Mode
  layers: Record<Layer, boolean>
  categories: Record<string, Category>
  clusters: Cluster[]
  status: ChainStatus | null
  blocks: BlockInfo[]
  flows: Flow[] // rolling 15 minute window
  newFlows: Flow[] // not yet handed to the globe
  items: ItemBrief[]
  classes: ItemBrief[]
  techniques: { id: string; title: string }[]
  sources: SourceInfo[]
  // Orrery's own version, as its server says (/api/meta)
  version: string | null
  platformHealth: PlatformHealth | null
  installation: InstallationStatus | null
  // publishing the shared records: live state from the server
  commonsSync: { phase: 'idle' | 'syncing' | 'done' | 'error'; message?: string; report?: any } 
  orgs: OrgMeta[]
  samples: Sample[]
  orgId: string | null
  bundle: OrgBundle | null
  progress: ProgressStep[]
  analyzing: boolean
  analysisStopPending: boolean
  analysisTaskId: string | null
  analysisContextId: string | null
  analysisStartedAt: string | null
  // why the last analysis failed (from the server's job), until another one starts
  analysisError: string | null
  dismissedAnalysisFailure: string | null
  alerts: Alert[]
  community: Community | null
  verifierId: string
  verifierView: VerifierView | null
  // why the provider side could not be loaded last time (anything but the 404 of a profile with no provider role)
  verifierError: string | null
  auth: AuthSession | null
  restartedTasksNotified: string | null
  selection: Selection
  diveOpen: boolean
  fileView: { path: string; line?: number; end?: number } | null
  toast: Toast[]
  raceEvents: Record<string, RaceEvent[]>
  pushRace: (e: RaceEvent) => void
  chatOpen: boolean
  chatLoading: Record<string, boolean>
  collapsed: Collapsed
  toggleCollapsed: (k: PanelKey) => void
  setCollapsed: (k: PanelKey, folded: boolean) => void
  // what the model is writing right now, per view (org:<id>, chat:<key>, incident:<id>, share:<id>, profile:<org>)
  live: Record<string, string>
  // when each view last finished a step: the wait for the model's next words is counted from here
  liveSince: Record<string, number>
  appendLive: (k: string, text: string) => void
  clearLive: (k: string) => void
  // the sharing side: what each organization can give the others now, drafted by its agent
  shares: Record<string, import('./ui/Sharing').ShareItem[]>
  // each organization's relationships as the registry says: whom each TLP reaches, its links, its receipts
  relations: Record<string, import('./relations').OrgRelations>
  onShareEvent: (e: any) => void
  profiles: Record<string, import('./ui/Profile').Profile | null>
  // a profile the agent drafted, waiting for the team to confirm it
  profileDrafts: Record<string, import('./ui/Profile').Profile | null>
  // an edit of the profile not saved yet, per organization (kept while the member looks elsewhere)
  profileEdits: Record<string, ProfileEdit | null>
  profileJobs: Record<string, string>
  onProfileEvent: (e: any) => void
  incidents: import('./ui/Incidents').IncidentData | null
  incidentOpen: string | null
  controlOpen: string | null
  // the right panel's tab in Use: links elsewhere (the standards view) go there
  triageTab: string
  // Share: its section, and what is open for review there (a draft, a need being prepared, another member's need), with
  // where it was opened from and the request from a conversation it decides
  shareSection: ShareSection
  shareReview: ShareReview | null
  // the administration screen's section (a live run is started from its Head-to-head runs)
  adminSection: AdminSection
  // the Use screen's right panel: the organization's own analysis, or what one of its roles looks at
  useView: import('./roles').UseView
  // what each organization's roles hold (its engagements, the institutions it supervises, its embargoes)
  roleWork: Record<string, import('./roles').RoleWork>
  // the agent's work a role view started, as the live stream last said it (``role-work``), by what and key
  roleJobs: Record<string, any>
  // the information need drafted for each chokepoint, as Share prepared it (kept while the page is open)
  needDrafts: Record<string, import('./types').NeedDraft>
  incidentSteps: Record<string, any[]>
  onIncidentEvent: (e: any) => void
  chats: Record<string, import('./ui/ChatDock').ChatTurn[]>
  chatConversations: Record<string, { id: string; title: string; read_only?: boolean }>
  setChat: (key: string, turns: import('./ui/ChatDock').ChatTurn[]) => void
  onChatEvent: (e: any) => void
  set: (p: Partial<State>) => void
  toggleLayer: (l: Layer) => void
  addFlows: (f: Flow[]) => void
  /** Shows a toast for a few seconds; its id says whether it still shows. */
  pushToast: (text: string, tone?: 'info' | 'warn' | 'bad' | 'good', action?: ToastAction, duration?: number) => number
}

/** An edit of an organization's profile not saved yet: the profile as edited, what it started from (the saved
 *  profile, or a draft waiting for confirmation) and that, as it was (``base``), to tell a newer one from it. */
export type ProfileEdit = { edit: import('./ui/Profile').Profile; from: 'profile' | 'draft'; base: string }

let toastId = 0

export const useStore = create<State>((set, get) => ({
  mode: 'use',
  layers: { flows: true, threats: true, org: true, matches: true, chokepoints: true, community: false },
  categories: {},
  clusters: [],
  status: null,
  blocks: [],
  flows: [],
  newFlows: [],
  items: [],
  classes: [],
  techniques: [],
  sources: [],
  version: null,
  platformHealth: null,
  installation: null,
  commonsSync: { phase: 'idle' },
  orgs: [],
  samples: [],
  orgId: null,
  bundle: null,
  progress: [],
  analyzing: false,
  analysisStopPending: false,
  analysisTaskId: null,
  analysisContextId: null,
  analysisStartedAt: null,
  analysisError: null,
  dismissedAnalysisFailure: null,
  alerts: [],
  community: null,
  verifierId: '',
  verifierView: null,
  verifierError: null,
  auth: null,
  restartedTasksNotified: null,
  selection: null,
  diveOpen: false,
  fileView: null,
  toast: [],
  chatLoading: {},
  chatOpen: false,
  collapsed: { ...OPEN },
  toggleCollapsed: (k) => get().setCollapsed(k, !get().collapsed[k]),
  setCollapsed: (k, folded) => {
    const collapsed = { ...get().collapsed, [k]: folded }
    // a compact window shows one sheet at a time: opening the rail or the side panel folds the other
    if (!folded && k !== 'detail' && layoutNow() !== 'wide') collapsed[k === 'rail' ? 'panel' : 'rail'] = true
    set({ collapsed })
    try {
      localStorage.setItem(collapsedKey(get().auth?.subject ?? get().auth?.username), JSON.stringify(collapsed))
    } catch {
      /* storage unavailable: it holds for this page only */
    }
  },
  live: {},
  liveSince: {},
  appendLive: (k, text) => set({ live: { ...get().live, [k]: ((get().live[k] ?? '') + text).slice(-6000) } }),
  clearLive: (k) => {
    set({ liveSince: { ...get().liveSince, [k]: Date.now() } })
    if (get().live[k]) set({ live: { ...get().live, [k]: '' } })
  },
  shares: {},
  relations: {},
  onShareEvent: (e) => {
    if (e.type === 'share-step') {
      if (e.kind === 'delta') return get().appendLive(`share:${e.share}`, e.text ?? '')
      return get().clearLive(`share:${e.share}`)
    }
    const cur = get().shares[e.org] ?? []
    const items = [e.item, ...cur.filter((x) => x.id !== e.item.id)].sort((a, b) => b.ts - a.ts)
    set({ shares: { ...get().shares, [e.org]: items } })
  },
  profiles: {},
  profileDrafts: {},
  profileEdits: {},
  profileJobs: {},
  onProfileEvent: (e) => {
    if (e.type === 'profile-step') {
      if (e.kind === 'delta') return get().appendLive(`profile:${e.org}`, e.text ?? '')
      return get().clearLive(`profile:${e.org}`)
    }
    set({
      profileJobs: { ...get().profileJobs, [e.org]: e.error ? 'error' : 'done' },
      ...(e.profile ? { profiles: { ...get().profiles, [e.org]: e.profile } } : {}),
      ...(e.draft !== undefined ? { profileDrafts: { ...get().profileDrafts, [e.org]: e.draft } } : {}),
    })
    if (e.draft && e.org === get().orgId) get().pushToast('Your profile was drafted from your documents: review and save it (Profile)', 'info')
    if (e.error) get().pushToast(`Profile: ${e.error}`, 'bad')
  },
  incidents: null,
  incidentOpen: null,
  controlOpen: null,
  triageTab: 'priorities',
  shareSection: 'drafts',
  shareReview: null,
  adminSection: 'organizations',
  useView: 'analysis',
  roleWork: {},
  roleJobs: {},
  needDrafts: {},
  incidentSteps: {},
  onIncidentEvent: (e) => {
    if (e.org !== get().orgId) return
    if (e.type === 'incident-step') {
      if (e.kind === 'delta') return get().appendLive(`incident:${e.incident ?? 'controls'}`, e.text ?? '')
      get().clearLive(`incident:${e.incident ?? 'controls'}`)
      if (!e.incident) return
      const cur = get().incidentSteps[e.incident] ?? []
      set({ incidentSteps: { ...get().incidentSteps, [e.incident]: [...cur, e].slice(-60) } })
      return
    }
    const d = get().incidents ?? { items: [], controls: null, drills: {} }
    const items = [e.incident, ...d.items.filter((x: any) => x.id !== e.incident.id)].sort((a: any, b: any) => b.ts - a.ts)
    const fresh = !d.items.some((x: any) => x.id === e.incident.id)
    set({ incidents: { ...d, items } })
    if (fresh) set({ incidentOpen: e.incident.id }) // the first line takes the screen
  },
  chats: {},
  chatConversations: {},
  setChat: (key, turns) => set({ chats: { ...get().chats, [key]: turns } }),
  onChatEvent: (e) => {
    // Private conversations have their own stream. An answer in another open conversation must not replace this one.
    if (e.conversation && e.conversation !== get().chatConversations[e.key]?.id) return
    const cur = get().chats[e.key] ?? []
    if (e.type === 'chat-step') {
      if (e.step?.kind === 'delta') return get().appendLive(`chat:${e.key}`, e.step.text ?? '')
      if (e.step?.kind === 'thinking') return get().appendLive(`chat:${e.key}:reasoning`, e.step.text ?? '')
      get().clearLive(`chat:${e.key}`)
      get().clearLive(`chat:${e.key}:reasoning`)
      const i = cur.findIndex((t) => t.status === 'running')
      if (i < 0) return
      const t = { ...cur[i], id: cur[i].id ?? e.turn, steps: [...(cur[i].steps ?? []), e.step] }
      set({ chats: { ...get().chats, [e.key]: [...cur.slice(0, i), t, ...cur.slice(i + 1)] } })
    } else if (e.type === 'chat') {
      get().clearLive(`chat:${e.key}`)
      get().clearLive(`chat:${e.key}:reasoning`)
      // the turn it updates: by id (an approval decided later), else the one still running
      const byId = e.turn.id ? cur.findIndex((t) => t.id === e.turn.id) : -1
      const i = byId >= 0 ? byId : cur.findIndex((t) => t.status === 'running')
      const next = i < 0 ? [...cur, e.turn] : [...cur.slice(0, i), e.turn, ...cur.slice(i + 1)]
      set({ chats: { ...get().chats, [e.key]: next } })
    }
  },
  raceEvents: {},
  pushRace: (e) => {
    const id = e.run as string
    const cur = get().raceEvents
    set({ raceEvents: { ...cur, [id]: [...(cur[id] ?? []), e] } })
  },
  set: (p) => set(p),
  toggleLayer: (l) => set({ layers: { ...get().layers, [l]: !get().layers[l] } }),
  addFlows: (f) => {
    const cutoff = Date.now() / 1000 - 900
    const seen = new Set(get().flows.map((x) => x.id))
    const fresh = f.filter((x) => !seen.has(x.id) && (seen.add(x.id), true))
    const flows = [...get().flows, ...fresh].filter((x) => x.ts >= cutoff).slice(-3000)
    set({ flows, newFlows: [...get().newFlows, ...fresh] })
  },
  pushToast: (text, tone = 'info', action, duration = 6500) => {
    const existing = action?.key && get().toast.find((t) => t.action?.key === action.key)
    if (existing) return existing.id
    const id = ++toastId
    const delay = action?.expiresAt === undefined ? duration : Math.max(0, Math.min(duration, action.expiresAt - performance.now()))
    set({ toast: appendToast(get().toast, { id, text, tone, action, dismissAt: performance.now() + delay }) })
    setTimeout(() => set({ toast: get().toast.filter((t) => t.id !== id || t.busy || (t.dismissAt ?? 0) > performance.now()) }), delay)
    return id
  },
}))

export const priorityColor: Record<string, string> = {
  P1: '#ff4f7a',
  P2: '#ff9a52',
  P3: '#ffd166',
  watch: '#8fa3c8',
  downgraded: '#4fd1a5',
}

export const stateMeta: Record<string, { label: string; color: string; hint: string }> = {
  confirmed: { label: 'Confirmed', color: '#ff5c8a', hint: 'Mechanical evidence or a reviewer shows the condition holds.' },
  assumed: { label: 'Assumed', color: '#ffb547', hint: 'The files show the precondition; a deciding fact is still unverified.' },
  insufficient: { label: 'Insufficient info', color: '#b7a6ff', hint: 'Plausible and potentially severe, but the deciding information is missing — not low risk.' },
  ruled_out: { label: 'Ruled out', color: '#4fd1a5', hint: 'Evidence shows the precondition is absent or blocked.' },
}
