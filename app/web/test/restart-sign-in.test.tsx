import { render, screen, waitFor } from '@testing-library/react'
import { afterEach, expect, it, vi } from 'vitest'

// the globe draws with WebGL, which jsdom has not: the screens around it are what is tested here
vi.mock('../src/globe/GlobeView', () => ({ GlobeView: () => null, getGlobe: () => null }))

import App from '../src/App'
import { serve } from './server'

// A file of its own: whether the page came back from a restart is read once per page load (stopping.ts)
afterEach(() => vi.unstubAllGlobals())

it('back from a restart this page asked for, it signs in again by itself, with no sign-in screen or warning', async () => {
  serve()
  const scripted = globalThis.fetch as typeof fetch
  const why = "Orrery's server restarted since you signed in, and a restart ends every sign-in (Orrery keeps them in memory only): sign in again"
  vi.stubGlobal('fetch', async (input: RequestInfo | URL, init?: RequestInit) =>
    new URL(String(input), 'http://orrery.test').pathname === '/api/auth/session'
      ? ({ ok: true, status: 200, statusText: 'OK', json: async () => ({ signedIn: false, ended: why, restarted: true }) } as Response)
      : scripted(input, init))
  const assign = vi.fn()
  vi.stubGlobal('location', { ...window.location, pathname: '/', assign })
  sessionStorage.setItem('app-restart.back', '1') // as the restart or update dialog leaves it before it loads the page again
  render(<App />)
  await waitFor(() => expect(assign).toHaveBeenCalledWith('/api/auth/login?next=%2F'))
  expect(screen.queryByRole('link', { name: 'Sign in' })).toBeNull()
  expect(screen.queryByText(/^Your sign-in ended:/)).toBeNull()
  expect(sessionStorage.getItem('app-restart.back')).toBeNull() // the next page load is an ordinary one
})
