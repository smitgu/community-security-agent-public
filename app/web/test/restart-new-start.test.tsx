import { act, render, screen, waitFor, within } from '@testing-library/react'
import { expect, it, vi } from 'vitest'

// the globe draws with WebGL, which jsdom has not: the screens around it are what is tested here
vi.mock('../src/globe/GlobeView', () => ({ GlobeView: () => null, getGlobe: () => null }))

import App from '../src/App'
import { askRestart } from '../src/ui/stopping'
import { serve } from './server'

// A file of its own: whether the page came back from a restart is read once per page load (stopping.ts)

it('a request refused for want of a sign-in during a restart is the new start: the page loads again, no sign-in screen', async () => {
  serve({ restart: true })
  HTMLDialogElement.prototype.showModal = function () { this.setAttribute('open', '') }
  const reload = vi.fn()
  vi.stubGlobal('location', { ...window.location, reload })
  render(<App />)
  await screen.findByText(/sharing drafts are ready — review in Share/)
  await act(async () => { askRestart() }) // the account menu's Restart
  const dialog = await screen.findByRole('dialog', { name: 'Restart' })
  await within(dialog).findByText('Checking what is still running…')
  // Orrery stopped and started again before the dialog saw it go: its first answer refuses the old sign-in
  const scripted = globalThis.fetch as typeof fetch
  const why = "Orrery's server restarted since you signed in, and a restart ends every sign-in (Orrery keeps them in memory only): sign in again"
  const answer = (status: number, body: unknown) => ({ ok: status === 200, status, statusText: '', json: async () => body }) as Response
  vi.stubGlobal('fetch', async (input: RequestInfo | URL, init?: RequestInit) => {
    const path = new URL(String(input), 'http://orrery.test').pathname
    if (path === '/api/health') return answer(200, { version: '0.4.6', started: 2 })
    if (path === '/api/auth/session') return answer(200, { signedIn: false, ended: why, restarted: true })
    if (path.startsWith('/api/')) return answer(401, { detail: why })
    return scripted(input, init)
  })
  await waitFor(() => expect(reload).toHaveBeenCalled(), { timeout: 3000 })
  expect(sessionStorage.getItem('app-restart.back')).toBe('1') // the page signs in again by itself (restart-sign-in.test)
  expect(screen.queryByText(/^Your sign-in ended:/)).toBeNull()
  expect(screen.getByRole('dialog', { name: 'Restart' })).toBeTruthy()
})
