import { ApiError } from './api'
import { useStore } from './store'

// the loads that failed for one reason while its toast still shows, by that reason
const failing = new Map<string, { toast: number; what: string[] }>()

const listed = (what: string[]) => (what.length < 2 ? what.join('') : `${what.slice(0, -1).join(', ')} and ${what[what.length - 1]}`)
const said = (what: string[], why: string) => `Could not load ${listed(what)}: ${why}`

/** What a load the page makes by itself (nobody pressed anything for it) does when it fails: it says so in a toast, with
 *  the server's answer, so a panel left empty or out of date is not taken for one with nothing in it. Loads that fail
 *  for the same reason while that toast shows (a restarting server fails them all) are named in that one toast. A load
 *  refused for want of a session says nothing here: the page asks for sign-in instead (``api.ts``). */
export const loadFailed = (what: string) => (e: unknown) => {
  if (e instanceof ApiError && e.status === 401) return
  const why = String((e as Error)?.message ?? e)
  const st = useStore.getState()
  for (const [k, f] of failing) if (!st.toast.some((t) => t.id === f.toast)) failing.delete(k)
  const same = failing.get(why)
  if (!same) {
    failing.set(why, { toast: st.pushToast(said([what], why), 'warn'), what: [what] })
  } else if (!same.what.includes(what)) {
    same.what.push(what)
    st.set({ toast: st.toast.map((t) => (t.id === same.toast ? { ...t, text: said(same.what, why) } : t)) })
  }
}
