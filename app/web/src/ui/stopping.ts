import { useEffect, useState } from 'react'
import { localRestartApi, localUpdateApi } from '../api'

/** The app's stop as its dialogs show it (UpdateNotice.tsx, RestartDialog.tsx), and Restart as an account menu offers
 *  and asks it. */

/** What the app's stop still waits for on its Gateway, by kind: null until the stop has asked, {} once nothing is left. */
export type Waiting = { turns?: number; background_agents?: number; scheduled?: number } | null

const KINDS = [['turns', 'conversation turn'], ['background_agents', 'background agent'], ['scheduled', 'scheduled job']] as const

/** What still runs while the app finishes its running work, a line each, as the update reports it. Once
 *  nothing is left, or Restart now or Update now was asked, the status says ``stopping`` and the dialogs say the app
 *  stops instead, with nothing left to cancel. */
export function stillRunning(waiting: Waiting | undefined): string[] {
  const lines = KINDS.flatMap(([kind, noun]) => {
    const n = waiting?.[kind] ?? 0
    return n > 0 ? [`${n} ${noun}${n === 1 ? '' : 's'}`] : []
  })
  return lines.length ? lines : ['Checking what is still running…']
}

const BACK = 'app-restart.back' // this page loads again for a restart it asked for
let back: boolean | null = null // read once per page load

/** The app went away for a Restart or an Update and restart this page follows: whatever loads the page again from now
 *  on comes back from it. That may be this page once the app is back (reloadForRestart), the web app's development
 *  server, whose page script loads the page again as soon as that server is back, or the person. The restart ended the
 *  sign-in the app's server kept in memory: the page that loads signs in again by itself (cameBackFromRestart), as
 *  Keycloak still knows the person, instead of showing the sign-in screen. */
export function markRestartReturn() {
  try { sessionStorage.setItem(BACK, '1') } catch { /* no storage here: the page still loads again */ }
}

/** Load the page again on the app's new start, after a Restart or an Update and restart this page asked for. */
export function reloadForRestart() {
  markRestartReturn()
  window.location.reload()
}

/** A restart, or an update that restarts the app, that this page follows: the start of the app's server that the page
 *  knew before it, and how the page comes back on a new one. */
type Following = { started: () => number | null; back: () => void }
const following = new Map<string, Following>() // by the dialog that shows it
let asking: Promise<boolean> | null = null

/** Follow, or with null no longer follow, the restart or update that the dialog ``who`` shows while it goes on or the
 *  app is away for it (signInEndedByRestart). */
export function followRestart(who: string, what: Following | null) {
  if (what) following.set(who, what)
  else following.delete(who)
}

/** Whether a request refused for want of a sign-in (401) met the app's new start: a restart ends every sign-in the app's
 *  server keeps in memory, so while this page follows a restart or an update, that refusal is no lost sign-in. On a new
 *  start the page comes back as the dialog that follows it would (signed in again by itself, the Updates dialog open
 *  again); while the app does not answer, it is still restarting, and the dialog brings the page back. False while the
 *  server the page knew still answers: the sign-in ended for another reason, which the page says as it always does. */
export function signInEndedByRestart(): Promise<boolean> {
  if (!following.size) return Promise.resolve(false)
  asking ??= localUpdateApi.health().then((h) => {
    const back = [...following.values()].find((f) => f.started() === null || f.started() !== h.started)
    back?.back()
    return !!back
  }, () => true).finally(() => { asking = null })
  return asking
}

/** Whether this page loaded again for a restart it asked for (reloadForRestart); the same answer all through this page
 *  load, and false at the next one. */
export function cameBackFromRestart(): boolean {
  if (back === null) {
    try {
      back = sessionStorage.getItem(BACK) === '1'
      sessionStorage.removeItem(BACK)
    } catch {
      back = false
    }
  }
  return back
}

/** The event an account menu's Restart sends; RestartDialog takes it from there. */
export const RESTART_ASKED = 'app-restart'

export function askRestart() {
  window.dispatchEvent(new Event(RESTART_ASKED))
}

let offered = false // the last answer, shown at once the next time a menu opens

/** Whether the app offers Restart here: on this PC, while its start.py runs it. Asked each time an account menu
 *  shows it. */
export function useRestartOffered(): boolean {
  const [yes, setYes] = useState(offered)
  useEffect(() => {
    let mounted = true
    void localRestartApi.status().then(() => true, () => false).then((v) => {
      offered = v
      if (mounted) setYes(v)
    })
    return () => { mounted = false }
  }, [])
  return yes
}
