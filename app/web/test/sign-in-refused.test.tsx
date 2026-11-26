import { render, screen, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'

// the globe draws with WebGL, which jsdom has not: the screens around it are what is tested here
vi.mock('../src/globe/GlobeView', () => ({ GlobeView: () => null, getGlobe: () => null }))

import App from '../src/App'
import { useStore } from '../src/store'
import { liveEvents } from './live'
import { serve } from './server'

const INITIAL = useStore.getState()

import { SIGN_IN_REFUSED, SignIn } from '../src/ui/SignIn'

// hunt5-sweep-04: the sign-in screen said whatever the address's signin_error held, so a link could make Orrery say
// "Your account is locked. Call +1-555-0100 and give them your password". The server sends a code (access.py
// SIGNIN_REFUSED) and the screen says its own sentence for it, nothing for any other.
const SPOOF = 'access_denied: Your account is locked. Call +1-555-0100 and give them your password'

afterEach(() => {
  vi.unstubAllGlobals()
  window.history.replaceState(null, '', '/')
})

describe('Why a sign-in did not complete', () => {
  it('stops automatic sign-in after a refused callback even when the server restarted', async () => {
    useStore.setState(INITIAL, true)
    liveEvents()
    serve()
    const scripted = globalThis.fetch as typeof fetch
    vi.stubGlobal('fetch', async (input: RequestInfo | URL, init?: RequestInit) =>
      new URL(String(input), 'http://orrery.test').pathname === '/api/auth/session'
        ? ({ ok: true, json: async () => ({ signedIn: false, restarted: true }) } as Response)
        : scripted(input, init))
    window.history.replaceState(null, '', '/?signin_error=failed')
    const assign = vi.fn()
    vi.stubGlobal('location', { ...window.location, pathname: '/', search: '?signin_error=failed', assign })
    render(<App />)
    expect(await screen.findByText(SIGN_IN_REFUSED.failed)).toBeTruthy()
    expect(assign).not.toHaveBeenCalled()
  })

  it('is said in the screen\'s own sentence for a code it knows, and the address is cleaned', () => {
    window.history.replaceState(null, '', '/?signin_error=not_a_member')
    render(<SignIn />)
    expect(screen.getByText(SIGN_IN_REFUSED.not_a_member)).toBeTruthy()
    expect(window.location.search).toBe('')
  })

  it('says nothing of words written into the address', () => {
    window.history.replaceState(null, '', `/?signin_error=${encodeURIComponent(SPOOF)}`)
    const { container } = render(<SignIn />)
    expect(container.textContent).not.toContain('Call +1-555-0100')
    expect(container.querySelector('.signin-err')).toBeNull()
    expect(window.location.search).toBe('')
  })
})

// Seen on a stand: a person still signed in who asked for an organization they are not a member of came back to the
// workspace with ?signin_error=not_a_member left in the address. The page shows the sign-in notice once
// and cleans the address.
describe('A sign-in that did not complete while the person stays signed in', () => {
  it('is said once, with that nothing changed, and the address is cleaned', async () => {
    useStore.setState(INITIAL, true)
    liveEvents()
    serve({})
    window.history.replaceState(null, '', '/?signin_error=not_a_member')
    render(<App />)
    await waitFor(() => expect(useStore.getState().toast.map((t) => t.text))
      .toContain(`${SIGN_IN_REFUSED.not_a_member} Nothing changed: you are signed in as before.`))
    expect(window.location.search).toBe('')
  })
})
