import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

// the globe draws with WebGL, which jsdom has not: the screens around it are what is tested here
vi.mock('../src/globe/GlobeView', () => ({ GlobeView: () => null, getGlobe: () => null }))
// the page is loaded again after a sign-out, a message said at it read first (read for a moment here)
vi.mock('../src/reload', () => ({ reloadPage: vi.fn(), READ_FOR: 400 }))

import App from '../src/App'
import { reloadPage } from '../src/reload'
import { useStore } from '../src/store'
import { serve } from './server'

const INITIAL = useStore.getState()
const WHY = 'Ana no longer acts for Kairos Pay (the sign-in service\'s token names no such organization): sign in again'

beforeEach(() => {
  useStore.setState(INITIAL, true)
  vi.mocked(reloadPage).mockClear()
})

describe('A sign-in that acts no more says why on the sign-in screen, and still signs out', () => {
  it('why it ended is said, next to signing in again; its sign-out ends what is left of it', async () => {
    const srv = serve({ ended: WHY, signOut: { runs_ended: true, runs_stopped: 0, keycloak_session_ended: true } })
    render(<App />)
    expect((await screen.findByText(/^Your sign-in no longer acts:/)).textContent).toContain(WHY)
    expect(screen.getByRole('link', { name: 'Sign in' })).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'Sign out' }))
    await waitFor(() => expect(reloadPage).toHaveBeenCalledTimes(1))
    expect(srv.changes().map((c) => `${c.method} ${c.path}`)).toEqual(['POST /api/auth/logout'])
  })

  it('what its sign-out could not end is said before the page is loaded again', async () => {
    serve({ ended: WHY, signOut: { runs_ended: false, runs_error: 'ConnectError: connection refused', keycloak_session_ended: true } })
    render(<App />)
    fireEvent.click(await screen.findByRole('button', { name: 'Sign out' }))
    expect((await screen.findByText(/^Signed out of Orrery\./)).textContent).toContain(
      'The platform did not end the runs of this sign-in (ConnectError: connection refused)')
    expect(reloadPage).not.toHaveBeenCalled() // read first
    await waitFor(() => expect(reloadPage).toHaveBeenCalledTimes(1), { timeout: 2000 })
  })

  it('a sign-in that could not be told is said so, never shown as signed out with nothing to say', async () => {
    serve({ sessionUnanswered: 'the sign-in service at http://idp.test gave no token: HTTP 503, no JSON: try again in a moment' })
    render(<App />)
    expect((await screen.findByText(/^Whether you are signed in could not be told:/)).textContent).toContain('HTTP 503')
    expect(screen.queryByRole('button', { name: 'Sign out' })).toBeNull()
  })
})

describe('A restart of Orrery', () => {
  it('resumes sign-in after a server restart the page did not request', async () => {
    serve()
    const scripted = globalThis.fetch as typeof fetch
    const why = "Orrery's server restarted since you signed in, and a restart ends every sign-in (Orrery keeps them in memory only): sign in again"
    vi.stubGlobal('fetch', async (input: RequestInfo | URL, init?: RequestInit) =>
      new URL(String(input), 'http://orrery.test').pathname === '/api/auth/session'
        ? ({ ok: true, status: 200, statusText: 'OK', json: async () => ({ signedIn: false, ended: why, restarted: true }) } as Response)
        : scripted(input, init))
    const assign = vi.fn()
    vi.stubGlobal('location', { ...window.location, pathname: '/', assign })
    try {
      render(<App />)
      await waitFor(() => expect(assign).toHaveBeenCalledWith('/api/auth/login?next=%2F'))
      expect(screen.queryByRole('link', { name: 'Sign in' })).toBeNull()
    } finally {
      vi.unstubAllGlobals()
    }
  })

  it('a request the server did not answer while it restarts says so, not a bare 502', async () => {
    const { api } = await import('../src/api')
    vi.stubGlobal('fetch', async () =>
      ({ ok: false, status: 502, statusText: 'Bad Gateway', json: async () => { throw new Error('not JSON') } }) as unknown as Response)
    await expect(api.post('/orgs/kairos-pay/shares/s1/publish')).rejects.toThrow(
      /Orrery's server did not answer \(HTTP 502 Bad Gateway\): it may be restarting/)
    vi.stubGlobal('fetch', async () => { throw new TypeError('Failed to fetch') })
    await expect(api.get('/orgs/kairos-pay')).rejects.toThrow(/Orrery's server did not answer \(Failed to fetch\)/)
  })
})

describe('A live stream that hears nothing', () => {
  it('is taken for dead after a few missed keep-alives, and the page asks whether it is still signed in', async () => {
    vi.useFakeTimers()
    try {
      const { LiveEvents, liveEvents } = await import('./live')
      const { stream } = await import('../src/api')
      liveEvents()
      const session = vi.fn(async () => ({ json: async () => ({ signedIn: false }) }) as unknown as Response)
      vi.stubGlobal('fetch', session)
      const signin = vi.fn()
      window.addEventListener('orrery:signin', signin)
      const stop = stream(() => {})
      await vi.advanceTimersByTimeAsync(30000)
      await LiveEvents.send('alive', { type: 'alive' }) // the server's keep-alive: still alive
      await vi.advanceTimersByTimeAsync(30000)
      expect(session).not.toHaveBeenCalled()
      await vi.advanceTimersByTimeAsync(30000) // nothing for longer than three keep-alives
      expect(session).toHaveBeenCalledWith('/api/auth/session')
      await vi.advanceTimersByTimeAsync(10)
      expect(signin).toHaveBeenCalled()
      expect(LiveEvents.open.length).toBe(0) // the dead stream was closed
      stop()
      window.removeEventListener('orrery:signin', signin)
    } finally {
      vi.useRealTimers()
    }
  })
})
