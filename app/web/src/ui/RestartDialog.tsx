import { useEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { localRestartApi, localUpdateApi } from '../api'
import { RESTART_ASKED, askRestart, followRestart, markRestartReturn, reloadForRestart, stillRunning, type Waiting } from './stopping'
import './UpdateNotice.css'

/** Restart as the app's server reads it (the update worker's, team_updates.Controller.restart_status): its stage,
 *  queued, finishing_work (with what still runs, and ``stopping`` once the app stops whatever a cancel says),
 *  restarting, then complete, cancelled or failed (with why); and where its log is. */
export interface RestartState {
  execution?: { stage?: string; waiting_for?: Waiting; stopping?: boolean; message?: string }
  log?: string
}

const LONG = 5 * 60 * 1000 // a restart takes a minute or two: past this the dialog says where its log is
const GOING = ['queued', 'finishing_work', 'restarting'] // its stages until it ends
// running work still finishes, and Cancel and Restart now can still act: until the stop begins
const waits = (s: RestartState | null) =>
  ['queued', 'finishing_work'].includes(s?.execution?.stage ?? '') && !s?.execution?.stopping

/** The restart dialog, mounted once beside the account menu. As VS Code's Reload Window or Docker Desktop's
 *  Restart: the running work on the app's Gateway finishes first (nothing new starts there; Cancel, or Restart now),
 *  then what its start.py started stops and starts again, and the page loads again by itself on the new start, the
 *  person's drafts kept as they always are. Once the stop has begun (Restart now, or nothing left), the dialog says the
 *  app stops, with nothing left to cancel. */
export function RestartDialog({ app }: { app: string }) {
  const dialog = useRef<HTMLDialogElement>(null)
  const started = useRef<number | null>(null) // when the app's server that this page knows started
  const [state, setState] = useState<RestartState | null>(null)
  const [error, setError] = useState('')
  const [sending, setSending] = useState(false)
  const [cancelling, setCancelling] = useState(false)
  const [away, setAway] = useState<number | null>(null) // the app stopped answering for the restart: since when (ms)
  const [now, setNow] = useState(() => Date.now())
  const stage = state?.execution?.stage ?? ''
  const stopping = !!state?.execution?.stopping // a cancel can no longer keep the app running
  const finishing = waits(state)
  const going = GOING.includes(stage)
  useEffect(() => {
    const begin = async () => {
      setError(''); setAway(null); setCancelling(false); setSending(true)
      setState({ execution: { stage: 'queued', waiting_for: null } })
      if (!dialog.current?.open) dialog.current?.showModal()
      try {
        started.current = (await localUpdateApi.health()).started
      } catch {
        started.current = null // the page then loads again on the first start it sees
      }
      try {
        setState(await localRestartApi.start())
      } catch (e) {
        // asked from another page as well: the restart under way is this one
        const other = await localRestartApi.status().then((s) => s, () => null)
        if (other && GOING.includes(other.execution?.stage ?? '')) setState(other)
        else { setState(null); setError((e as Error).message) }
      } finally {
        setSending(false)
      }
    }
    const ask = () => void begin()
    window.addEventListener(RESTART_ASKED, ask)
    return () => window.removeEventListener(RESTART_ASKED, ask)
  }, [])
  useEffect(() => {
    if (!going || away !== null) return
    let mounted = true
    // its stage every second; once the server this page knows no longer answers, the app is restarting
    const timer = setInterval(() => {
      localRestartApi.status().then((s) => {
        if (!mounted) return
        setState(s); setError('')
        const seen = s.execution?.stage // the new start answers: a background tab missed the stop
        if (seen === 'restarting' || seen === 'complete')
          void localUpdateApi.health().then((h) => {
            if (started.current === null || h.started !== started.current) reloadForRestart()
          }, () => { /* asked again in a second */ })
      }, (e: Error & { status?: number | null }) => {
        if (!mounted || (e.status != null && e.status < 502)) return
        void localUpdateApi.health().then((h) => h.started, () => null).then((then) => {
          if (mounted && (then === null || started.current === null || then !== started.current)) setAway((t) => t ?? Date.now())
        })
      })
    }, 1000)
    return () => { mounted = false; clearInterval(timer) }
  }, [going, away])
  useEffect(() => {
    if (away === null) return
    if (!dialog.current?.open) dialog.current?.showModal()
    markRestartReturn() // a load of the page from now on, by whatever, comes back from this restart
    const timer = setInterval(() => {
      setNow(Date.now())
      void localUpdateApi.health().then((h) => {
        if (started.current === null || h.started !== started.current) reloadForRestart()
      }, () => { /* not back yet */ })
    }, 2000)
    return () => clearInterval(timer)
  }, [away])
  useEffect(() => {
    if (!going && away === null) return
    // a request refused for want of a sign-in meanwhile may have met the app's new start
    followRestart('restart', { started: () => started.current, back: reloadForRestart })
    return () => followRestart('restart', null)
  }, [going, away])
  const act = async (call: () => Promise<RestartState>) => {
    setSending(true); setError('')
    try {
      setState(await call())
      return true
    } catch (e) {
      // refused as the app began to stop meanwhile (a late press): the dialog says so at once, with nothing to retry
      const now = await localRestartApi.status().then((s) => s, () => null)
      if (now) setState(now)
      if (!now || waits(now)) setError((e as Error).message)
      return false
    } finally {
      setSending(false)
    }
  }
  const failed = stage === 'failed' || (!state && !!error)
  const [title, description] = away !== null || stage === 'restarting' ? [`Starting ${app} again…`, 'This page comes back by itself.']
    : stopping ? [`Stopping ${app}…`, 'Then it starts again by itself.']
    : finishing ? [cancelling ? 'Cancelling…' : 'Finishing running work', `${app} lets what is running finish; nothing new starts meanwhile.`]
    : stage === 'cancelled' ? ['Restart cancelled', `Nothing was stopped; ${app} goes on as before.`]
    : failed ? [`${app} could not be restarted`, (state ? state.execution?.message : error) || `${app} goes on as before.`]
    : [`${app} has restarted`, 'This page shows the new start.']
  const long = away !== null && now - away > LONG
  const close = () => dialog.current?.close()
  return createPortal(
    <dialog ref={dialog} className="tu-dialog" aria-labelledby="restart-title" aria-describedby="restart-description"
      onClick={(e) => {
        if (e.target !== dialog.current) return
        const box = e.currentTarget.getBoundingClientRect()
        if (e.clientX < box.left || e.clientX > box.right || e.clientY < box.top || e.clientY > box.bottom) close()
      }}>
      <header className="tu-header">
        <div><div className="tu-eyebrow">{app.toUpperCase()}</div><h2 id="restart-title">Restart</h2></div>
        <button className="tu-close" type="button" aria-label="Close restart" onClick={close}>
          <svg viewBox="0 0 24 24" aria-hidden="true"><path d="m6 6 12 12M18 6 6 18" /></svg>
        </button>
      </header>
      <div className="tu-body">
        <section className={`tu-status${failed ? ' is-warning' : ''}`} aria-live="polite">
          <strong>{(going || away !== null) && <span className="tu-spinner" aria-hidden="true" />}{title}</strong>
          <p id="restart-description">{description}</p>
          {away === null && finishing && <ul className="tu-waiting">
            {stillRunning(state?.execution?.waiting_for).map((line) => <li key={line}>{line}</li>)}</ul>}
        </section>
        {long && <section className="tu-long">
          <h3>This is taking longer than usual</h3>
          <p>What the restart did is in <code>{state?.log ?? 'updates/update.log'}</code>.</p>
          <p>If it ends with a failure, start {app} as you usually do.</p>
        </section>}
        {!!error && !!state && away === null && <p className="tu-error" role="alert">{error}</p>}
      </div>
      <footer className="tu-footer">
        {(going || away !== null) && <p>Settings and data are kept{away === null ? '; this page comes back by itself' : ''}.</p>}
        <div className="tu-actions">
          {away === null && finishing ? <>
            <button className="tu-secondary" disabled={sending || cancelling || stage === 'queued'}
              onClick={() => void act(localRestartApi.cancel).then((done) => setCancelling(done))}>Cancel</button>
            <button className="tu-secondary" disabled={sending || cancelling || stage === 'queued'}
              onClick={() => void act(localRestartApi.now)}>Restart now (stops what is running)</button>
          </> : going || away !== null ? <button className="tu-primary" disabled>Restarting…</button> : <>
            <button className="tu-secondary" onClick={close}>Close</button>
            {(failed || stage === 'cancelled') && <button className="tu-primary" onClick={askRestart}>{failed ? 'Try again' : `Restart ${app}`}</button>}
          </>}
        </div>
      </footer>
    </dialog>, document.body)
}
