import { useEffect, useState } from 'react'
import { PlatformUpdateNotice } from './PlatformUpdateNotice'
import { RestartDialog } from './RestartDialog'
import { askRestart, useRestartOffered } from './stopping'
import { endSignIn, signInWithAnotherAccount } from '../signOut'
import { useStore } from '../store'
import { actFor, ordered, SOURCE } from '../acting'
import { IncidentPill } from './Incidents'
import { SourcesDrawer } from './SourcesDrawer'
import { StandardsModal } from './StandardsModal'
import { ModelPicker } from './ModelPicker'
import { showTab } from '../navigate'
import type { DemoRole } from '../types'
import type { Mode, PlatformHealth } from '../store'
import { useLayout } from '../layout'
import { READ_FOR, reloadPage } from '../reload'
import { utc } from '../decided'
import { inUse, modelName } from '../modelNames'
import { PLATFORM_STATE, endSentence, startingWords, platformDown, platformPlace } from '../platformState'

const SCREENS: Record<Mode, string> = { use: 'Use', share: 'Share', race: 'Head-to-head', admin: 'Administration' }
const agentsWait = (platformName: string) => `Orrery's agents are not set up in this ${platformName} yet · retrying`

/** The name of the platform Orrery runs on, as the installation supplies it; Platform when it does not. */
function usePlatformName(): string {
  return useStore((s) => s.installation?.platform?.name) || 'Platform'
}

/** The top bar. Wide, it holds everything in one row. Compact (below 1200 px), it keeps the brand, the screens and an
 *  open incident, and a menu holds the rest: the platform and your model, the standards, the sources and your account; on
 *  a phone (below 720 px) the screens move into the menu too, and the menu button names the screen shown. */
export function TopBar() {
  const layout = useLayout()
  const mode = useStore((s) => s.mode)
  const auth = useStore((s) => s.auth)
  const installation = useStore((s) => s.installation)
  const platformName = usePlatformName()
  useEffect(() => {
    const stopped = auth?.restarted_tasks
    if (!auth?.signedIn || !auth.subject || typeof stopped !== 'number' || !Number.isSafeInteger(stopped) || stopped <= 0) return
    const receipt = `${auth.subject}:${auth.csrf ?? ''}:${stopped}`
    const state = useStore.getState()
    if (state.restartedTasksNotified === receipt) return
    state.set({ restartedTasksNotified: receipt })
    state.pushToast(`Orrery restarted, so ${stopped} earlier tasks were stopped.`, 'info')
  }, [auth?.signedIn, auth?.subject, auth?.csrf, auth?.restarted_tasks])
  // the deployment's operator: a platform administrator, or a member of the operator group it names
  const operator = useStore((s) => !!s.auth?.operator)
  const sys = useStore((s) => s.platformHealth)
  const sync = useStore((s) => s.commonsSync)
  const sources = useStore((s) => s.sources)
  const bundle = useStore((s) => s.bundle)
  const ready = useStore((s) => (s.orgId ? (s.shares[s.orgId] ?? []).filter((x) => x.status === 'ready').length : 0))
  const [showSources, setShowSources] = useState(false)
  const [showStandards, setShowStandards] = useState(false)
  const [menuWanted, setMenu] = useState(false)
  const menu = menuWanted && layout !== 'wide' // the menu is the compact bar's
  const p1 = bundle?.triage?.assessments.filter((a) => a.priority === 'P1').length ?? 0
  // the first line: an open incident outranks the findings, which follow by when to act
  const actNow = useStore(
    (s) => (s.incidents?.items ?? []).filter((x) => x.status !== 'resolved' && x.plan?.severity === 'act-now').length,
  )
  // Escape closes the menu
  useEffect(() => {
    if (!menu) return
    const esc = (e: KeyboardEvent) => e.key === 'Escape' && setMenu(false)
    window.addEventListener('keydown', esc)
    return () => window.removeEventListener('keydown', esc)
  }, [menu])
  const go = (m: Mode) => {
    setMenu(false)
    showTab(m)
  }
  const open = (show: (v: boolean) => void) => () => {
    setMenu(false)
    show(true)
  }

  const tabs = (
    // switching tabs changes only what is shown: it never publishes, nor changes the organization or access
    <div className="seg" role="tablist" aria-label="Screens" aria-orientation={layout === 'phone' ? 'vertical' : 'horizontal'}>
      <button role="tab" aria-selected={mode === 'use'} className={mode === 'use' ? 'on' : ''} onClick={() => go('use')}
        title="Your own analysis and response: the shared information and your files, judged for your exposure">
        Use {actNow ? <span className="n now">ACT NOW</span> : p1 ? <span className="n">{p1} P1</span> : null}
      </button>
      <button role="tab" aria-selected={mode === 'share'} className={mode === 'share' ? 'on' : ''} onClick={() => go('share')}
        title="What you publish and contribute: sharing drafts, information needs, and your answers to others' needs">
        Share {ready ? <span className="n">{ready} ready</span> : null}
      </button>
      <button role="tab" aria-selected={mode === 'race'} className={mode === 'race' ? 'on' : ''} onClick={() => go('race')}>
        Head-to-head
      </button>
      {operator && (
        <button role="tab" aria-selected={mode === 'admin'} className={mode === 'admin' ? 'on' : ''} onClick={() => go('admin')}
          title="The deployment's administration: organizations, relationships, sources, trusted verifiers, head-to-head runs">
          Administration
        </button>
      )}
    </div>
  )
  const tools = (
    <>
      <PlatformChip sys={sys} sync={sync} />
      <button className="chip std" onClick={open(setShowStandards)}
        title="The standards Orrery reads and writes, how far each carries what it records, and the candidate standards for what none carries yet">
        Standards <b>in use · candidates</b>
      </button>
      <button className="chip" onClick={open(setShowSources)}>
        Sources <b>{sources.filter((x) => x.enabled !== false).length}</b>
      </button>
    </>
  )
  const brand = (
    <div className="brand">
      <button type="button" className="brand-mark" aria-label="Return to Orrery Use" title="Return to Use"
        onClick={() => { go('use'); useStore.getState().set({ incidentOpen: null }) }} />
      <div className="brand-text">
        <h1>ORRERY</h1>
        <small>Community Security Agent</small>
      </div>
    </div>
  )
  // on a phone the screens are in the menu: its button says when another screen has something to act on now
  const waiting = layout === 'phone' && ((mode !== 'use' && actNow) || (mode !== 'share' && ready))
  return (
    <>
      {layout === 'wide' ? (
        <div className="hud topbar glass fade-in">
          {brand}
          {tabs}
          <IncidentPill />
          <div className="spacer" />
          {tools}
          <PlatformUpdateNotice app="Orrery" />
          <Account />
        </div>
      ) : (
        <div className="hud topbar compact glass fade-in">
          {brand}
          {layout === 'compact' && tabs}
          <IncidentPill />
          <div className="spacer" />
          <PlatformUpdateNotice app="Orrery" />
          <button className={`tb-menu-btn ${menu ? 'on' : ''}`} aria-expanded={menu} aria-controls="tb-menu" aria-label="Menu"
            title={installation?.trial ? 'Menu: local trial models, standards, sources and account' :
              `Menu: ${platformName} and your model, the standards, the sources and your account`}
            onClick={() => setMenu(!menu)}>
            <span className="burger" aria-hidden="true">
              <i />
              <i />
              <i />
            </span>
            <span className="tb-where">{layout === 'phone' ? SCREENS[mode] : 'Menu'}</span>
            {waiting ? <span className="tb-flag" title="Something waits on another screen" /> : null}
          </button>
        </div>
      )}
      {menu && (
        <>
          <div className="tb-scrim" onClick={() => setMenu(false)} />
          <nav id="tb-menu" className="tb-menu glass strong fade-in" aria-label="Menu">
            {layout === 'phone' && tabs}
            <div className="tb-tools">{tools}</div>
            <div className="tb-account">
              <AccountBody onRestart={() => setMenu(false)} />
            </div>
          </nav>
        </>
      )}
      {showSources && <SourcesDrawer onClose={() => setShowSources(false)} />}
      {showStandards && <StandardsModal onClose={() => setShowStandards(false)} />}
      <RestartDialog app="Orrery" />
    </>
  )
}

/** The account chip of the wide bar: who is signed in and for which organization; it opens ``AccountBody``. */
function Account() {
  const auth = useStore((s) => s.auth)
  const [open, setOpen] = useState(false)
  if (!auth) return null
  return (
    <span className="account">
      <button className="chip" onClick={() => setOpen(!open)} aria-expanded={open} title={auth.username ?? undefined}>
        <span className={`dot ${auth.org ? 'live' : 'warn'}`} /> <b>{auth.name ?? auth.username ?? 'Signed in'}</b>
        <span className="muted"> {auth.org ? `for ${auth.orgName ?? auth.org}` : 'for no organization'}</span>
        {auth.operator ? <span className="muted"> · {auth.operatorAs === 'platform administrator' || !auth.operatorAs ? 'platform administrator' : 'operator'}</span> : null}
      </button>
      {open && (
        <div className="account-pop glass strong" onMouseLeave={() => setOpen(false)}>
          <AccountBody onRestart={() => setOpen(false)} />
        </div>
      )}
    </span>
  )
}

/** An account message with one final stop, whether or not the backend's words already end with one. */
const stop = (text: string) => (/[.!?]$/.test(text.trim()) ? text.trim() : `${text.trim()}.`)

/** Who is signed in, the organization they act for and the others they may act for (a switch is a new sign-in for
 *  that organization), what the organization's work no person starts acts as, sign-out, and which Orrery this is with
 *  its Restart: in the wide bar's account pop-up, and in the compact bar's menu (``onRestart`` closes either). */
function AccountBody({ onRestart }: { onRestart: () => void }) {
  const auth = useStore((s) => s.auth)
  const platformName = usePlatformName()
  const push = useStore((s) => s.pushToast)
  const [switching, setSwitching] = useState<string | null>(null)
  const [signingOut, setSigningOut] = useState(false)
  if (!auth) return null
  const signOut = async (switchAccount: boolean) => {
    setSigningOut(true)
    const next = switchAccount ? signInWithAnotherAccount : reloadPage
    try {
      // what could not end is said, and read before the page is loaded again
      const left = await endSignIn()
      if (!left.length) return next()
      push(`Signed out of Orrery. ${left.join(' ')}`, 'bad')
      window.setTimeout(next, READ_FOR)
    } catch (e: any) {
      setSigningOut(false)
      push(e.message, 'bad')
    }
  }
  const go = async (alias: string | null, role?: DemoRole) => {
    setSwitching(alias ?? '')
    try {
      await actFor(alias, role)
    } catch (e: any) {
      setSwitching(null)
      push(e.message, 'bad')
    }
  }
  const others = ordered(auth.organizations).filter((o) => o.alias !== auth.org)
  const b = auth.background
  const name = auth.name || auth.username || auth.email
  const same = (a?: string | null, b?: string | null) => a?.trim().toLowerCase() === b?.trim().toLowerCase()
  const username = same(auth.username, name) ? null : auth.username
  const email = same(auth.email, name) || same(auth.email, auth.username) ? null : auth.email
  return (
    <>
      <div className="ap-k">Signed in as yourself</div>
      <div className="ap-v">
        <b>{name}</b> {username && <span className="muted mono">{username}</span>}
        <div className="muted ap-who">
          {[email, auth.operator ? (auth.operatorAs && auth.operatorAs !== 'platform administrator'
            ? 'Operator of this Orrery' : 'Platform administrator') : null].filter(Boolean).join(' · ')}
        </div>
        {auth.operatorUnknown && (
          <div className="muted" style={{ fontSize: 11 }}>
            {auth.operatorUnknown}
          </div>
        )}
      </div>
      <div className="ap-k">Acting for</div>
      <div className="ap-v">
        {auth.org ? (
          <>
            <b>{auth.orgName ?? auth.org}</b>
            {auth.admin ? ' · you administer it' : ''}
            {auth.organizationPanel && (
              <div className="muted" style={{ fontSize: 11 }}>
                <a href={auth.organizationPanel} target="_blank" rel="noreferrer">{platformName}'s Organization panel</a>:{' '}
                {auth.admin ? 'where you choose' : 'where its administrators choose'} its models and what the
                external model sees.
              </div>
            )}
          </>
        ) : (
          <>No organization: choose one below to analyze it.</>
        )}
      </div>
      {others.length > 0 && (
        <>
          <div className="ap-k">Act for another organization</div>
          <div className="ap-v ap-orgs">
            {others.map((o) => (
              <button key={o.alias} className="btn sm" disabled={switching !== null || signingOut} onClick={() => go(o.alias, o.role)}
                title={o.role?.looks_at ?? undefined}>
                {switching === o.alias ? <span className="spin" /> : null} {o.name ?? o.alias}
                {o.role?.label ? <span className="muted"> · {o.role.label}</span> : null}
              </button>
            ))}
            {auth.org && !auth.trial && (
              <button className="btn sm ghost" disabled={switching !== null || signingOut} onClick={() => go(null)}>
                For no organization
              </button>
            )}
          </div>
        </>
      )}
      {auth.org && (!auth.trial || b != null) && (
        <>
          <div className="ap-k">{b?.quiet ? "Orrery's own work" : 'Work no person starts'}</div>
          <div className="ap-v">
            {b?.quiet ? (
              stop(b.message ?? 'It runs for the organization, never as you or another member.')
            ) : b?.state === 'stopped' ? (
              <>
                <b>Stopped</b>: {stop(String(b.message ?? b.reason))} Nothing acts as a person in its place.
              </>
            ) : b?.unanswered ? (
              <>
                <b>No answer</b>: the sign-in service or {platformName} did not answer when Orrery last asked
                {b.checked ? ` (${utc(b.checked)})` : ''}: {b.unanswered}.
                {b.state === 'acting' ? ' It acted at the last answer.' : ' Whether it may act is not known yet.'} Nothing
                acts as a person in its place.
              </>
            ) : b?.state === 'acting' ? (
              <>
                {auth.orgName ?? auth.org}'s alerts, targeted triage, incident plans and share drafts act as its service
                identity <span className="mono">{b.service}</span>, which its administrators enabled in {platformName}: never
                as you or another member.
              </>
            ) : (
              <>
                Acts as {b?.service ? <span className="mono">{b.service}</span> : "the organization's service identity"} once
                {platformName} admits it; never as you or another member.
              </>
            )}
            {b?.panel && b.state !== 'acting' && !b.quiet && (
              <div className="muted" style={{ fontSize: 11 }}>
                <a href={b.panel} target="_blank" rel="noreferrer">Open {platformName}'s Organization panel</a>
              </div>
            )}
          </div>
        </>
      )}
      {!auth.trial && (
        <>
          <div className="ap-b">
            <button className="btn sm" onClick={() => signOut(false)} disabled={signingOut || switching !== null} title="Ends this sign-in here and in the other apps you signed in to">
              Sign out
            </button>
            <button className="btn sm" onClick={() => signOut(true)} disabled={signingOut || switching !== null}>
              Switch account
            </button>
          </div>
          <div className="muted">Signing out also signs you out of the other apps you signed in to.</div>
        </>
      )}
      <About onRestart={onRestart} />
    </>
  )
}

/** The foot of the account menu: which Orrery this is, and the platform it runs on, on this PC or hosted; and on this
 *  PC, while its start.py runs it, Restart. */
function About({ onRestart }: { onRestart: () => void }) {
  const version = useStore((s) => s.version)
  const sys = useStore((s) => s.platformHealth)
  const platformName = usePlatformName()
  const restartable = useRestartOffered()
  const trial = useStore((s) => Boolean(s.installation?.trial))
  const place = platformPlace(sys)
  const where = place ? ` · ${place}` : ''
  return (
    <>
      <div className="ap-about muted">
        {trial ? (
          // the loopback trial has no integration: no connected-platform label
          <span>{`Orrery ${version ?? ''}`.trim()} · local trial</span>
        ) : (
          <>
            <span>Orrery {version ?? ''}</span>
            <span>{sys?.ok ? `${platformName} ${sys.version ?? ''}${where}` : `${platformName} ${platformDown(sys)}${where}`}</span>
          </>
        )}
      </div>
      {restartable && (
        <button className="btn sm ap-restart" title="Running work finishes first; this page comes back by itself"
          onClick={() => { onRestart(); askRestart() }}>
          Restart Orrery
        </button>
      )}
    </>
  )
}

function PlatformChip({ sys, sync }: { sys: PlatformHealth | null; sync: { phase: string; message?: string; report?: any } }) {
  const name = usePlatformName()
  const AGENTS_WAIT = agentsWait(name)
  const commons = sys?.commons
  const m = commons?.manifest
  const last = sync.report ?? commons?.last
  // The status shows publication failures. The backend supplies details to its administrators.
  const errors: string[] = last?.errors ?? []
  const failed = last?.failed === true
  const missingAgents = sys?.ok && ['missing', 'older'].includes(sys.named_agents?.status ?? '')
  const syncing = sync.phase === 'syncing'
  const agent = sys?.agent
  const model = agent?.name || modelName(agent?.provider && agent.model ? `${agent.provider}:${agent.model}` : '')
  const unready = sys?.ok && agent?.ready === false ? agent : null
  // the platform answers but did not say which model this person's agent uses (it did not answer GET /v1/agent/model in
  // time, as right after it starts): said, and asked again (App: refreshPlatformStatus)
  const unknown = sys?.ok && !agent
  // it answers, late: busy, never taken for offline
  const slow = sys?.ok && sys.state === 'slow' ? sys : null
  // it says itself that it is starting: before it serves (nothing answers yet), or loading what it needs
  const starting = sys?.state === 'starting' ? sys : null
  const down = !sys?.ok && !starting
  const tone = down || failed || unready ? 'bad' : missingAgents || syncing || !m || unknown || slow || starting ? 'warn' : ''
  const status = missingAgents ? AGENTS_WAIT : unready ? 'agent not ready' : starting ? PLATFORM_STATE.starting
    : slow ? PLATFORM_STATE.slow : syncing ? 'syncing…' : failed ? 'shared records not updated · retrying'
    : m ? `${m.records} shared` : 'no shared records yet'
  // the details of Orrery's backend connection (its address, tokens and error, the names of what Orrery published and what
  // publishing does now, why it failed) only for whoever configures it (``configures``); a member reads plain words
  const ids = sys?.configures === true
  const title = [
    missingAgents ? AGENTS_WAIT : null,
    unready ? `Your agent cannot answer: ${endSentence(String(unready.problem))}
` : null,
    unknown ? `${name} did not say which model your agent uses when Orrery last asked (it did not answer in time); Orrery asks again every 30 seconds.
` : null,
    slow ? `${name} is slow to answer: its health check took ${slow.seconds} s${(slow.looks ?? 1) > 1 ? ' (it answered only when looked at again)' : ''}. It runs, but busy: what you ask of it may take longer. Orrery looks again every 10 seconds.
` : null,
    starting && sys?.ok ? `${startingWords(starting, name)}: it answers, and a request that waits for what it still loads is asked again while it starts.
` : null,
    sys?.ok
      ? `${name}${ids ? ` ${sys.url}` : ''}${sys.version ? ` ${sys.version}` : ''} · your model ${agent ? inUse(agent) || 'not said' : 'not known'}${agent?.source ? ` (${SOURCE[agent.source.split(':')[0]] ?? agent.source})` : ''}`
      : starting
        ? `${startingWords(starting, name)}: it takes requests once it serves. Orrery looks again every 10 seconds.`
        : `${name} ${platformDown(sys)}${ids && sys?.error ? `: ${sys.error}` : '. Orrery looks again every 10 seconds.'}`,
    ids ? `tokens: ${sys?.auth?.mode ?? 'unknown'}${sys?.auth?.note ? ` (${sys.auth.note})` : ''}` : null,
    '',
    ids ? `Shared records published by Orrery (subject ${commons?.commons ?? 'orrery-commons'}):` : 'Shared records Orrery published:',
    m ? `${m.records} records, each shared only with the members allowed to read it` : 'nothing published yet',
    ids && m ? `RAG collection ${commons?.collection} · provenance graph ${commons?.graph}: ${m.nodes} nodes, ${m.edges} edges` : null,
    m ? `last change ${utc(m.updated)}` : '',
    ids && syncing && sync.message ? `now: ${sync.message}` : '',
    ...(ids ? [...(last?.reasons ?? []), ...errors] : []),
    failed ? `${ids ? '' : 'The shared records could not be updated. '}Orrery tries again every minute until it succeeds.` : null,
  ].filter((x) => x !== undefined && x !== null).join('\n')
  const installation = useStore((s) => s.installation)
  const trial = Boolean(installation?.trial)
  const [picking, setPicking] = useState(false)
  useEffect(() => {
    if (!picking) return
    const close = () => setPicking(false)
    window.addEventListener('click', close)
    return () => window.removeEventListener('click', close)
  }, [picking])
  return (
    <span className="chip-wrap">
      <button
        className={`chip${missingAgents ? ' needs-agents' : ''}`}
        aria-label={trial ? 'Local trial models' : `${name} ${sys?.ok ? model || 'model not known' : platformDown(sys)}${sys?.ok ? `. ${status}` : ''}`}
        disabled={!sys?.ok}
        title={trial ? 'View the models and capabilities of this installation.' :
          sys?.ok ? `${title}

Click to choose your own model from ${name}'s list.` : title}
        onClick={(e) => {
          e.stopPropagation()
          if (sys?.ok) setPicking((v) => !v)
        }}
      >
        <span className={`dot ${tone}`} />
        {trial ? 'Local trial models' : <>{name} {sys?.ok ? <b>{model || 'model not known'}</b> : <b>{platformDown(sys)}</b>}
          {sys?.ok && <span className={missingAgents ? 'agent-setup' : 'muted'}>{status}</span>}</>}
        {sys?.ok && <span className="caret">▾</span>}
      </button>
      {picking && <ModelPicker onClose={() => setPicking(false)} />}
    </span>
  )
}
