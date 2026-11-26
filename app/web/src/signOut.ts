import { api } from './api'
import { useStore } from './store'

export const OTHER_ACCOUNT_LOGIN = '/api/auth/login?organization=&reauthenticate=1'

/** Orrery's sign-in, for the organization chosen last, back to this page. */
export const signInHref = () => `/api/auth/login?next=${encodeURIComponent(window.location.pathname)}`

export function signInWithAnotherAccount() {
  window.location.assign(OTHER_ACCOUNT_LOGIN)
}

/** End the runs for this browser's sign-in, then end the sign-in and report any remaining work. */
export async function endSignIn(): Promise<string[]> {
  const { auth, installation } = useStore.getState()
  const platform = auth?.platform?.name || installation?.platform?.name || 'The platform'
  const r = await api.post<{ runs_error?: string; keycloak_session_error?: string }>('/auth/logout')
  return [
    r.runs_error ? `${platform} did not end the runs of this sign-in (${r.runs_error}). The runs end when your sign-in ends.` : '',
    r.keycloak_session_error ? `Your sign-in was not ended everywhere (${r.keycloak_session_error}): the other apps you signed in to stay signed in until it ends.` : '',
  ].filter(Boolean)
}
