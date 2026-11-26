import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

// the globe draws with WebGL, which jsdom has not: the screens around it are what is tested here
vi.mock('../src/globe/GlobeView', () => ({ GlobeView: () => null, getGlobe: () => null }))
// the page is loaded again after a sign-out, a message said at it read first: what the test sees of it (read for a
// moment here)
vi.mock('../src/reload', () => ({ reloadPage: vi.fn(), READ_FOR: 400 }))
vi.mock('../src/signOut', async (original) => ({
  ...await original<typeof import('../src/signOut')>(), signInWithAnotherAccount: vi.fn(),
}))

import App from '../src/App'
import { reloadPage } from '../src/reload'
import { signInWithAnotherAccount } from '../src/signOut'
import { useStore } from '../src/store'
import { serve } from './server'

const INITIAL = useStore.getState()

beforeEach(() => {
  useStore.setState(INITIAL, true)
  vi.mocked(reloadPage).mockClear()
  vi.mocked(signInWithAnotherAccount).mockClear()
})

/** The app, signed in as Ana for Kairos Pay, with its account pop-up open; ``said``: the sign-out's answer. */
async function signOut(said: Record<string, unknown>, action = 'Sign out') {
  const srv = serve({ signOut: said, platformName: 'Example Platform' })
  render(<App />)
  await screen.findByText(/sharing drafts are ready — review in Share/)
  fireEvent.click(screen.getByRole('button', { name: /Ana Member/ }))
  fireEvent.click(screen.getByRole('button', { name: action }))
  return srv
}

describe('Signing out says what could not be ended', () => {
  it('switching accounts signs out before opening fresh sign-in', async () => {
    const srv = await signOut({ runs_ended: true, keycloak_session_ended: true }, 'Switch account')
    await waitFor(() => expect(signInWithAnotherAccount).toHaveBeenCalledTimes(1))
    expect(srv.changes().map((c) => `${c.method} ${c.path}`)).toEqual(['POST /api/auth/logout'])
    expect(reloadPage).not.toHaveBeenCalled()
  })

  it('everything ended: the page is loaded again at once, with nothing to say', async () => {
    const srv = await signOut({ runs_ended: true, runs_stopped: 1, keycloak_session_ended: true })
    await waitFor(() => expect(reloadPage).toHaveBeenCalledTimes(1))
    expect(srv.changes().map((c) => `${c.method} ${c.path}`)).toEqual(['POST /api/auth/logout'])
    expect(useStore.getState().toast.filter((t) => t.text.startsWith('Signed out'))).toEqual([])
  })

  it('runs the platform did not end, and a sign-in not ended everywhere, are said before the page is loaded again', async () => {
    await signOut({ runs_ended: false, runs_error: 'ConnectError: connection refused', keycloak_session_ended: false,
      keycloak_session_error: 'RuntimeError: the sign-in service refused to end it (HTTP 400)' })
    const toast = await screen.findByText(/^Signed out of Orrery\./)
    expect(toast.textContent).toContain('Example Platform did not end the runs of this sign-in (ConnectError: connection refused). The runs end when your sign-in ends.')
    expect(toast.textContent).toContain('Your sign-in was not ended everywhere (RuntimeError: the sign-in service refused to end it (HTTP 400)): the other apps you signed in to stay signed in until it ends.')
    expect(toast.textContent).not.toMatch(/Keycloak|identity provider/)
    expect(reloadPage).not.toHaveBeenCalled() // read first
    await waitFor(() => expect(reloadPage).toHaveBeenCalledTimes(1), { timeout: 2000 })
  })

  it('only the runs, or only the sign-in: just that is said', async () => {
    await signOut({ runs_ended: false, runs_error: 'IdentityProviderUnanswered: HTTP 503', keycloak_session_ended: true })
    const toast = await screen.findByText(/^Signed out of Orrery\./)
    expect(toast.textContent).toContain('Example Platform did not end the runs of this sign-in (IdentityProviderUnanswered: HTTP 503)')
    expect(toast.textContent).not.toContain('not ended everywhere')
  })
})
