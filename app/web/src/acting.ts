import { api } from './api'
import { useStore } from './store'
import type { AuthSession, DemoRole, OrgChoice } from './types'

/** Where the next session opens after a switch: the screen the role looks at first, and where on it. Kept for one
 *  page load only. */
const ENTERED = 'orrery.entered'
const SCREENS = ['use', 'share', 'admin'] as const

/** The screen a role opens first, and where on it. */
export type Entered = { screen: DemoRole['screen']; section?: string }

/** Act for another organization (null: for none, as yourself). On the platform, Keycloak starts a sign-in for that
 *  organization; a trial browser instead selects another shipped sample locally. A role button passes the screen
 *  that role looks at first, and where on it. */
export async function actFor(alias: string | null, role?: Pick<DemoRole, 'screen' | 'section'> | null) {
  const path = useStore.getState().auth?.trial ? '/trial/organization' : '/auth/organization'
  const r = await api.post<{ redirect: string }>(path, { alias, next: '/' })
  try {
    sessionStorage.setItem(ENTERED, JSON.stringify({ alias, screen: role?.screen ?? 'use', section: role?.section }))
  } catch {
    /* storage unavailable: the new session opens on Use */
  }
  window.location.href = r.redirect
}

/** The screen to open now, and where on it, when this page load follows a switch to the organization the session
 *  acts for. Administration opens only for the deployment's operator. */
export function enteredScreen(auth: AuthSession): Entered | null {
  try {
    const raw = sessionStorage.getItem(ENTERED)
    sessionStorage.removeItem(ENTERED)
    const e = raw ? JSON.parse(raw) : null
    if (!e || e.alias !== (auth.org ?? null) || !SCREENS.includes(e.screen)) return null
    if (e.screen === 'admin' && !auth.operator) return null
    return { screen: e.screen, section: typeof e.section === 'string' ? e.section : undefined }
  } catch {
    return null
  }
}

/** The organizations a person may act for, the main demo first, then the other roles, then the rest. */
export function ordered(list: OrgChoice[] | undefined): OrgChoice[] {
  const rank = (o: OrgChoice) => (o.main ? 0 : o.role ? 1 : 2)
  return [...(list ?? [])].sort((a, b) => rank(a) - rank(b))
}

/** Who decided the model a person's calls use (``source`` of GET /v1/agent/model). */
export const SOURCE: Record<string, string> = {
  person: 'your own choice',
  installation: "the installation's default",
  organization: "the organization's allowed list, in place of the installation's default",
  request: 'named by this run',
}
