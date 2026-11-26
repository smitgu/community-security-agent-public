import { ChatDock, loadChat } from './ui/ChatDock'
import { IncidentHost, loadIncidents } from './ui/Incidents'
import { useEffect, useLayoutEffect } from 'react'
import { ApiError, api, setCsrf, stream } from './api'
import { enteredScreen } from './acting'
import { loadShares } from './shares'
import { loadRelations } from './relations'
import { jobKey, loadWork } from './roles'
import { openEntered } from './navigate'
import { SignIn, signInRefused } from './ui/SignIn'
import { TrialBanner, TrialEntry } from './ui/TrialInstallation'
import { signInHref } from './signOut'
import { cameBackFromRestart, signInEndedByRestart } from './ui/stopping'
import { GlobeView, getGlobe } from './globe/GlobeView'
import { loadCollapsed, useStore } from './store'
import { loadFailed } from './loads'
import { fitDistance, useLayout } from './layout'
import type { Alert, AuthSession, ChainStatus, Community, Flow, ItemBrief, OrgBundle, VerifierView } from './types'
import { TopBar } from './ui/TopBar'
import { LeftRail } from './ui/LeftRail'
import { Hero } from './ui/Hero'
import { DivePanel } from './ui/DivePanel'
import { Progress } from './ui/Progress'
import { TriagePanel } from './ui/TriagePanel'
import { Detail } from './ui/Detail'
import { FileViewer } from './ui/FileViewer'
import { ControlModal } from './ui/Capabilities'
import { Toasts } from './ui/Toasts'
import { SharePanel } from './ui/Share'
import { Race } from './ui/race/Race'
import { Admin } from './ui/admin/Admin'
import { RolePanel } from './ui/roles/RolePanel'
import { Folded } from './ui/Collapse'
import { keepPlace, restorePlace } from './place'

/** The platform's own name from the installation state, or 'the platform' while it has none. */
const platformName = () => useStore.getState().installation?.platform?.name || 'the platform'

export async function loadOrg(id: string) {
  const account = useStore.getState().auth
  const b = await api.get<OrgBundle>(`/orgs/${id}`)
  const current = useStore.getState().auth
  if (account?.subject !== current?.subject || account?.org !== current?.org) return b
  const pending = b.jobStopPending === true
  // the analysis state follows the server's job: a reload during an analysis shows it, a failed one says why
  useStore.getState().set({
    bundle: b,
    orgId: id,
    analyzing: pending || b.job === 'running',
    analysisStopPending: pending,
    analysisTaskId: b.jobTaskId ?? null,
    analysisContextId: b.jobContextId ?? null,
    analysisStartedAt: b.jobStartedAt ?? null,
    analysisError: pending ? (b.jobError ?? `Stop was requested, but ${platformName()} has not confirmed that the task ended. Press Stop again.`) :
      b.job === 'error' ? (b.jobError ?? 'the analysis failed') : null,
  })
  return b
}

export async function loadCommunity() {
  const c = await api.get<Community>('/community')
  useStore.getState().set({ community: c })
}

/** Share's contributions to others' needs show the current organization as a provider: for what its profile says it
 *  operates, maintains or can verify. Without such a role there is none yet (its sharing drafts and needs are there
 *  all the same): the server says so with a 404. Any other failure is a view not loaded, kept as such (``verifierError``)
 *  and thrown, never taken for having no role. */
export async function loadVerifier() {
  const s = useStore.getState()
  const vid = s.orgId ? `org-${s.orgId}` : ''
  try {
    const v = vid ? await api.get<VerifierView>(`/verifiers/${vid}`) : null
    s.set({ verifierId: v ? vid : '', verifierView: v, verifierError: null })
  } catch (e) {
    if (e instanceof ApiError && e.status === 404) return s.set({ verifierId: '', verifierView: null, verifierError: null })
    s.set({ verifierError: String((e as Error)?.message ?? e) })
    throw e
  }
}

async function loadSession() {
  const a = await api.get<AuthSession>('/auth/session')
  setCsrf(a.csrf ?? '')
  // after a role button switched the organization: the screen that role looks at first, and where on it
  const entered = a.signedIn ? enteredScreen(a) : null
  const previous = useStore.getState().auth
  const changed = previous?.subject !== a.subject || previous?.org !== a.org || previous?.installation !== a.installation
  useStore.getState().set({ auth: a, collapsed: loadCollapsed(a.subject ?? a.username), ...(changed ? {
    chats: {}, chatConversations: {}, chatLoading: {}, live: {}, liveSince: {}, toast: [], chatOpen: false,
    selection: null, shareReview: null, bundle: null, orgId: null, incidents: null, incidentOpen: null, controlOpen: null,
    analyzing: false, analysisStopPending: false, analysisTaskId: null, analysisContextId: null, analysisStartedAt: null,
    analysisError: null, dismissedAnalysisFailure: null, progress: [],
    fileView: null, diveOpen: false, verifierView: null, verifierId: '',
  } : {}) })
  restorePlace(a)
  if (entered) openEntered(entered)
  // a sign-in that did not complete while this person stays signed in (for an organization they are not a member of,
  // say) comes back with its code: said once, in the sign-in screen's sentence, and the address cleaned, as the platform's
  // own pages say it (console.js sayRefusedSignIn)
  const refused = a.signedIn ? new URLSearchParams(window.location.search).get('signin_error') : null
  if (refused !== null) {
    window.history.replaceState(null, '', window.location.pathname)
    const said = signInRefused(refused)
    if (said) useStore.getState().pushToast(`${said} Nothing changed: you are signed in as before.`, 'warn')
  }
  return a
}

const PLATFORM_RECHECK_MS = 30000 // delay between checks while the platform starts or prepares a model

/** Refresh backend readiness, the current agent and shared record publication. */
function refreshPlatformStatus() {
  api.get<any>('/meta').then(({ backend, trial, platform }) => {
    useStore.getState().set({ platformHealth: backend, installation: { trial, platform } })
  }).catch(loadFailed(`${platformName()}'s state`))
}

// what each load the page makes by itself brings, as a toast names it when it fails
const ANALYSIS = "your organization's analysis"
const INCIDENTS = 'your incidents'
const SHARES = 'your sharing drafts'
const RELATIONS = 'your relationships'
const WORK = 'what your roles hold'
const COMMUNITY = "the community's needs and results"
const PROVIDER = 'your provider side'
const CHAIN = "the chain's alerts and flows"
const INTEL = 'the threat records'
const CHAT = 'the conversation'

/** After the live stream was down: what it carries, fetched again. */
function refetchAll() {
  const s = useStore.getState()
  if (s.orgId) {
    loadOrg(s.orgId).catch(loadFailed(ANALYSIS))
    loadIncidents(s.orgId).catch(loadFailed(INCIDENTS))
    loadShares(s.orgId).catch(loadFailed(SHARES))
    loadRelations(s.orgId).catch(loadFailed(RELATIONS))
    loadWork(s.orgId).catch(loadFailed(WORK))
  }
  // the conversations loaded (Use's, Share's): a turn that ended meanwhile shows its answer, and Send is offered again
  for (const key of Object.keys(s.chats)) loadChat(key).catch(loadFailed(CHAT))
  loadCommunity().catch(loadFailed(COMMUNITY))
  loadVerifier().catch(loadFailed(PROVIDER))
  refreshPlatformStatus()
  api
    .get<any>('/chain')
    .then((c) => {
      s.set({ alerts: c.alerts ?? [] })
      s.addFlows(c.flows as Flow[])
    })
    .catch(loadFailed(CHAIN))
}

let refusedOnLoad: boolean | null = null
function cameBackFromRefusedSignIn() {
  refusedOnLoad ??= new URLSearchParams(window.location.search).has('signin_error')
  return refusedOnLoad
}

/** Nothing loads before the person has signed in. Back from a restart this page asked for (stopping.ts), which ended
 *  the sign-in, the page goes to sign in by itself instead of showing the sign-in screen; Keycloak usually still knows
 *  the person, so they are back at once. A request refused for want of a sign-in while the page follows a restart or
 *  an update is the new start's: the page loads again for it (signInEndedByRestart). */
export default function App() {
  const auth = useStore((s) => s.auth)
  const installation = useStore((s) => s.installation)
  const trial = auth?.platform || installation?.platform ? null : auth?.trial ?? installation?.trial
  const resume = !!auth && !trial && !auth.signedIn && !auth.unanswered && (cameBackFromRestart() || (auth.restarted && !cameBackFromRefusedSignIn()))
  useEffect(() => {
    if (resume) window.location.assign(signInHref())
  }, [resume])
  useEffect(() => {
    // not known (the server, or the identity provider it asks, did not answer): the sign-in screen says why
    loadSession().catch((e) => useStore.getState().set({ auth: { signedIn: false, unanswered: String(e?.message ?? e) } }))
    const again = () => void signInEndedByRestart().then((restarted) => {
      if (!restarted) loadSession().catch(loadFailed('your session'))
    })
    window.addEventListener('orrery:signin', again)
    return () => window.removeEventListener('orrery:signin', again)
  }, [])
  return (
    <>
      {trial?.banner && <TrialBanner trial={trial} />}
      {!auth || resume ? <div className="stage" /> : !auth.signedIn ? (
        trial ? <TrialEntry /> : <SignIn ended={auth.ended} restarted={auth.restarted} unanswered={auth.unanswered} />
      ) : <Main key={`${auth.subject}:${auth.org}:${auth.installation ?? ''}`} />}
    </>
  )
}

function Main() {
  useEffect(keepPlace, [])
  const layout = useLayout()
  const compact = layout !== 'wide'
  const mode = useStore((s) => s.mode)
  const bundle = useStore((s) => s.bundle)
  const diveOpen = useStore((s) => s.diveOpen)
  const analyzing = useStore((s) => s.analyzing)
  const fileView = useStore((s) => s.fileView)
  const collapsed = useStore((s) => s.collapsed)
  const useView = useStore((s) => s.useView)
  // compact, the sheets give way to the map while a selection is looked at there: an incident shown on the map, or a
  // selection whose detail card is folded to its title (a need chosen in Share is shown in the side panel)
  const onMap = useStore((s) => compact && !!s.selection && s.selection.kind !== 'request' &&
    (s.selection.kind === 'incident' || s.collapsed.detail))
  const ready = useStore((s) => (s.orgId ? (s.shares[s.orgId] ?? []).filter((x) => x.status === 'ready').length : 0))
  const p1 = bundle?.triage?.assessments.filter((a) => a.priority === 'P1').length ?? 0

  useEffect(() => {
    const s = useStore.getState()
    api.get<any>('/meta').then((m) => {
      s.set({ version: m.version, categories: m.categories, clusters: m.clusters, platformHealth: m.backend,
              sources: m.intel.sources, orgs: m.orgs, samples: m.samples,
              installation: { trial: m.trial, platform: m.platform } })
      const own = s.auth?.org // the organization this sign-in acts for; none: the person chooses one first
      if (own) {
        loadOrg(own).then(() => loadVerifier().catch(loadFailed(PROVIDER)), loadFailed(ANALYSIS))
        loadShares(own).catch(loadFailed(SHARES)) // what waits in Share, counted on its tab
        loadRelations(own).catch(loadFailed(RELATIONS)) // whom each TLP reaches, its relationships, receipts to acknowledge
        loadWork(own).catch(loadFailed(WORK)) // what its roles hold: engagements, the institutions it supervises, its embargoes
      }
    }).catch(loadFailed(`the map and ${platformName()}'s state`))
    api.get<any>('/chain').then((c) => {
      s.set({ status: c.status, blocks: c.blocks, alerts: c.alerts ?? [] })
      s.addFlows(c.flows as Flow[])
    }).catch(loadFailed(CHAIN))
    api
      .get<{ items: ItemBrief[]; classes: ItemBrief[]; techniques: { id: string; title: string }[] }>('/intel')
      .then((d) => s.set({ items: d.items, classes: d.classes, techniques: d.techniques }))
      .catch(loadFailed(INTEL))
    loadCommunity().catch(loadFailed(COMMUNITY))
    loadVerifier().catch(loadFailed(PROVIDER))
    const stop = stream((type, data) => {
      const st = useStore.getState()
      if (type === 'block') {
        st.set({ blocks: [...st.blocks, data.block].slice(-40), status: st.status ? { ...st.status, head: data.block.number, prices: data.prices, lastBlockTime: data.block.timestamp, error: null } : st.status })
        st.addFlows(data.flows)
      } else if (type === 'chain_status' || type === 'hello') {
        st.set({ status: (data.status ?? data) as ChainStatus })
      } else if (type === 'alert') {
        const a = data as Alert
        st.set({ alerts: [...st.alerts, a].slice(-60) })
        const grave = a.severity === 'high' || a.severity === 'critical'
        if (a.kind !== 'ioc' || grave) st.pushToast(a.title, grave ? 'bad' : 'warn')
      } else if (type === 'progress') {
        if (data.org !== st.orgId) return
        if (data.step === 'queued') {
          // asked again while the agent is at it: it looks again when the current analysis ends
          st.pushToast('Queued: the agent looks again when the current analysis ends', 'info')
          return
        }
        if (data.step === 'reanalyze') {
          // new shared information arrived: the agent looks again
          st.set({ analyzing: true, analysisStopPending: false, analysisTaskId: data.task_id ?? null,
            analysisContextId: data.context_id ?? null, analysisStartedAt: null, analysisError: null,
            dismissedAnalysisFailure: null, progress: [{ step: data.step, info: data, ts: data.ts }] })
          st.pushToast(data.note ?? 'New shared information — re-analysing', 'info')
          return
        }
        if (data.kind === 'delta' || data.kind === 'thinking') {
          // what the model writes, and the reasoning it streams (the backend relays both), each shown live
          st.appendLive(data.kind === 'thinking' ? `org:${data.org}:reasoning` : `org:${data.org}`, data.text ?? '')
          return
        }
        if (data.step === 'agent') {
          st.clearLive(`org:${data.org}`)
          st.clearLive(`org:${data.org}:reasoning`)
        }
        const progress = { step: data.step, info: data, ts: data.ts }
        st.set({ progress: data.step === 'start' ? [progress] : [...st.progress, progress] })
        if (data.step === 'start') st.set({ analyzing: true, analysisStopPending: false,
          analysisTaskId: data.task_id ?? null, analysisContextId: data.context_id ?? null,
          analysisStartedAt: data.started_at ?? null, analysisError: null, dismissedAnalysisFailure: null })
        if (data.step === 'complete') {
          loadOrg(data.org)
            .then(() => {
              useStore.getState().pushToast('Triage complete — mapped onto the chain', 'good')
              getGlobe()?.focus('org', fitDistance(5.4), -0.32)
            }, loadFailed(ANALYSIS))
            .finally(() => {
              const s = useStore.getState()
              if (!s.analysisStopPending) s.set({ analyzing: false })
            })
        } else if (data.step === 'error') {
          const pending = data.stop_pending === true
          st.set({ analyzing: pending, analysisStopPending: pending, analysisTaskId: data.task_id ?? null,
            analysisContextId: data.context_id ?? null, analysisStartedAt: data.started_at ?? st.analysisStartedAt,
            analysisError: data.error ?? (pending ?
              `Stop was requested, but ${platformName()} has not confirmed that the task ended. Press Stop again.` : 'the analysis failed') })
          // a turn the backend did not complete (stopped, refused, paused for approval) is not a failure of the agent
          const said = data.code === 'stopped' ? 'Analysis stopped' : data.code ? 'Analysis not completed' : 'Analysis failed'
          if (!pending) st.pushToast(`${said}: ${data.error}`, data.code === 'stopped' ? 'info' : 'bad')
        }
      } else if (type === 'reconnected') {
        // the stream was down: fetch what it may have missed (an analysis may have finished meanwhile)
        refetchAll()
      } else if (type === 'finding') {
        loadCommunity().catch(loadFailed(COMMUNITY))
        loadVerifier().catch(loadFailed(PROVIDER))
        if (st.orgId && data.reassessed?.includes(st.orgId)) {
          loadOrg(st.orgId).catch(loadFailed(ANALYSIS))
          st.pushToast(data.finding ? `New community finding: ${data.finding.title}` : 'A new community result about what you depend on', 'good')
        }
      } else if (type === 'delivery') {
        // what a record this organization published says of its delivery (a share draft's says it in its 'share' event)
        if (data.org === st.orgId && data.kind === 'finding') loadVerifier().catch(loadFailed(PROVIDER))
      } else if (type === 'community') {
        // a need, or the trusted verifier list (who can answer what) changed
        loadCommunity().catch(loadFailed(COMMUNITY))
        loadVerifier().catch(loadFailed(PROVIDER))
      } else if (type === 'intel-sources') {
        // the feeds were checked again: their age, and whether a fetch failed
        st.set({ sources: data.sources ?? st.sources })
        if (data.changed?.length) {
          api
            .get<{ items: ItemBrief[]; classes: ItemBrief[] }>('/intel')
            .then((d) => useStore.getState().set({ items: d.items, classes: d.classes }))
            .catch(loadFailed(INTEL))
        }
      } else if (type === 'intel') {
        if (data.item) st.set({ items: [...st.items.filter((i) => i.id !== data.item.id), data.item] })
      } else if (type === 'targeted') {
        // a new record matched your files: your agent triages that record only, not everything again
        if (data.org !== st.orgId) return
        const what = (data.items ?? []).join(', ')
        if (data.phase === 'start') st.pushToast(`Your agent is triaging ${what} for you (only that)`, 'info')
        else if (data.phase === 'done') st.pushToast(`Triage of ${what} done in ${data.seconds} s · findings updated`, 'good')
        else if (data.phase === 'error') st.pushToast(`Triage of ${what} failed: ${data.error}`, 'bad')
      } else if (type === 'triage' && data.org === st.orgId) {
        loadOrg(data.org).catch(loadFailed(ANALYSIS))
      } else if (type === 'race') {
        st.pushRace(data)
      } else if (type === 'storage' && data.org === st.orgId) {
        loadOrg(data.org).catch(loadFailed(ANALYSIS))
      } else if (type === 'files-unread' && data.org === st.orgId && st.bundle) {
        // its files could not be read from storage (or can be again): said at the top of its panel
        st.set({ bundle: { ...st.bundle, filesUnread: data.unread ?? null } })
      } else if (type === 'background' && data.org === st.orgId) {
        // its work no person starts stopped (its service identity is not enabled, revoked, refused) or acts again
        st.set({
          ...(st.bundle ? { bundle: { ...st.bundle, background: data.background ?? null } } : {}),
          ...(st.auth ? { auth: { ...st.auth, background: data.background ?? null } } : {}),
        })
      } else if (type === 'receipts' && data.org === st.orgId) {
        loadRelations(data.org).catch(loadFailed(RELATIONS))
      } else if (type === 'evidence-read' && data.org === st.orgId) {
        // an auditor read this organization's evidence: counted where it says whom its records reach, and in its work
        loadRelations(data.org).catch(loadFailed(RELATIONS))
        loadWork(data.org).catch(loadFailed(WORK))
      } else if (type === 'role-work' && data.org === st.orgId) {
        // an agent's work a role view started (evidence requests, a consolidation): drafting, ready or failed
        st.clearLive(`role:${data.what}:${data.key}`)
        st.set({ roleJobs: { ...st.roleJobs, [jobKey(data.what, data.key)]: data.state } })
      } else if (type === 'role-work-step' && data.org === st.orgId) {
        if (data.kind === 'delta') st.appendLive(`role:${data.what}:${data.key}`, data.text ?? '')
        else st.clearLive(`role:${data.what}:${data.key}`)
      } else if (type === 'incident' || type === 'incident-step') {
        st.onIncidentEvent(data)
      } else if (type === 'share' || type === 'share-step') {
        st.onShareEvent(data)
      } else if (type === 'profile' || type === 'profile-step') {
        st.onProfileEvent(data)
        if (type === 'profile' && data.org === st.orgId) setTimeout(() => loadVerifier().catch(loadFailed(PROVIDER)), 1500)
      } else if (type === 'controls' && data.org === st.orgId) {
        loadIncidents(data.org).catch(loadFailed(INCIDENTS))
      } else if (type === 'chat' || type === 'chat-step') {
        st.onChatEvent(data)
      } else if (type === 'backend') {
        // Refresh the top bar and model when the backend's health changes.
        if (data.phase === 'health') refreshPlatformStatus()
        // The request still waits. The notice says it was retried.
        else if (data.phase === 'again') st.pushToast(data.message, 'warn')
        else if (data.phase === 'sync-start') st.set({ commonsSync: { phase: 'syncing', message: 'publishing shared records' } })
        else if (data.phase === 'sync') st.set({ commonsSync: { phase: 'syncing', message: data.message } })
        else if (data.phase === 'sync-done') {
          st.set({ commonsSync: { phase: data.report?.failed ? 'error' : 'done', report: data.report } })
          refreshPlatformStatus()
          // A result or report may become visible once it is shared with this organization.
          loadCommunity().catch(loadFailed(COMMUNITY))
          // what reached it along a relationship that asks for a receipt is known once it is published
          if (st.orgId) loadRelations(st.orgId).catch(loadFailed(RELATIONS))
          if (st.orgId) loadWork(st.orgId).catch(loadFailed(WORK)) // an embargo released, an engagement started or ended
        }
      }
    })
    // while the backend answers but has not said which model this person's agent uses, it is asked again; whether it
    // answers at all the server tells the page (``health`` above, and after a reconnect): the top bar never keeps a
    // state the page loaded with, and the page retries when the backend responds
    const again = window.setInterval(() => {
      const sys = useStore.getState().platformHealth
      if (sys?.ok && (!sys.agent || sys.agent.ready === false)) refreshPlatformStatus()
    }, PLATFORM_RECHECK_MS)
    return () => {
      stop()
      window.clearInterval(again)
    }
  }, [])

  // compact, the rail starts folded: the side panel, or the first screen, is what is read first
  useEffect(() => {
    if (compact) useStore.setState((s) => ({ collapsed: { ...s.collapsed, rail: true } }))
  }, [compact])
  // compact, a new selection opens its detail card: folding the card is how a selection is looked at on the map
  const selected = useStore((s) => (s.selection ? `${s.selection.kind}:${s.selection.id}` : ''))
  useLayoutEffect(() => {
    if (compact && selected) useStore.setState((s) => ({ collapsed: { ...s.collapsed, detail: false } }))
  }, [compact, selected])

  // bring a freshly loaded organization into view
  const orgKey = bundle?.triage ? bundle.meta.id : null
  useEffect(() => {
    if (!orgKey || mode !== 'use') return
    const t = setTimeout(() => getGlobe()?.focus('org', fitDistance(5.4), -0.32), 600)
    return () => clearTimeout(t)
  }, [orgKey, mode])

  useEffect(() => {
    if (mode === 'share') loadVerifier().catch(loadFailed(PROVIDER))
    const g = getGlobe()
    if (mode === 'race' || mode === 'admin') {
      // the globe stays behind the arena (and the administration) as a quiet backdrop
      g?.zoomTo(fitDistance(7.4))
      g?.setShift(0)
      return
    }
    g?.zoomTo(fitDistance(mode === 'share' ? 5.6 : bundle?.triage ? 5.4 : 6.0))
    // keep the globe clear of the panels: right of the hero or the rail, left of the side panel; a folded
    // window gives its room back. Compact, the panels are sheets over the globe: it stays in the middle
    const panel = (mode === 'share' || !!bundle?.triage || useView !== 'analysis') && !collapsed.panel
    const left = mode === 'use' && !bundle?.triage ? 0.22 : collapsed.rail ? 0 : 0.08
    g?.setShift(compact ? 0 : panel ? left - 0.21 : left)
  }, [mode, bundle?.triage, collapsed.panel, collapsed.rail, useView, layout, compact])

  const name = bundle?.org?.name ?? bundle?.meta.name ?? ''
  const panelLabel = mode === 'share' ? `${name || 'Your organization'} · Share` : name
  const panelBadge = mode === 'share' ? ready : p1
  // the organization's two screens; the head-to-head and the administration take the stage whole
  const orgScreen = mode === 'use' || mode === 'share'
  // Use's right panel: the organization's own analysis, or what one of its roles looks at
  const roleView = mode === 'use' && useView !== 'analysis'
  const hasPanel = mode === 'share' || roleView || (mode === 'use' && !!bundle?.triage)
  // compact, the rail and the side panel are full-width sheets, one at a time (the side panel first), and both give way
  // while a selection is looked at on the map
  const panelOpen = hasPanel && !collapsed.panel && !onMap
  const railOpen = orgScreen && !collapsed.rail && !(compact && (panelOpen || onMap))
  return (
    <div className={`stage ${mode === 'race' || mode === 'admin' ? 'racing' : ''} ${railOpen ? '' : 'rail-folded'} ${panelOpen ? '' : 'panel-folded'}`}>
      <GlobeView />
      <div className="vignette" />
      <div className="grain" />
      <TopBar />
      {orgScreen && !onMap && (railOpen ? <LeftRail /> : <Folded k="rail" side="left" label="Chain · layers" />)}
      {mode === 'race' && <Race />}
      {mode === 'admin' && <Admin />}
      {mode === 'use' && !bundle?.triage && !analyzing && !(compact && railOpen) && <Hero />}
      {hasPanel && !panelOpen && !onMap && (
        <Folded k="panel" side="right" label={panelLabel}
          badge={panelBadge ? <span className="n" title={mode === 'share' ? 'sharing drafts ready for review' : 'P1 risks'}>{panelBadge}{mode === 'share' ? ' ready' : ' P1'}</span> : null} />
      )}
      {mode === 'use' && !roleView && bundle?.triage && panelOpen && <TriagePanel />}
      {roleView && panelOpen && <RolePanel />}
      {mode === 'share' && panelOpen && <SharePanel />}
      {analyzing && !(compact && railOpen) && <Progress />}
      {orgScreen && <Detail />}
      {diveOpen && <DivePanel />}
      {fileView && <FileViewer />}
      <ControlModal />
      <IncidentHost />
      <ChatDock />
      <Toasts />
    </div>
  )
}
