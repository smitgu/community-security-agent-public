import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

// the globe draws with WebGL, which jsdom has not: the screens around it are what is tested here
vi.mock('../src/globe/GlobeView', () => ({ GlobeView: () => null, getGlobe: () => null }))

import App from '../src/App'
import { useStore } from '../src/store'
import type { InstallationStatus } from '../src/types'
import { RACE_VIEW, serve } from './server'

const INITIAL = useStore.getState()

beforeEach(() => {
  useStore.setState(INITIAL, true)
})

const trial = (agent: { implementation: string; real: boolean }) => ({
  banner: 'Local trial',
  status: [{ port: 'agent', description: 'Agent.', lacks: [], ...agent }],
})
/** `--backend none`: the server reports the mock agent. */
const NO_AGENT: InstallationStatus = { trial: trial({ implementation: 'mock', real: false }) }
/** A connected trial: a real harness whose model is named mock. */
const HARNESS: InstallationStatus = { trial: trial({ implementation: 'acp:opencode', real: true }) }

/** The administration screen's head-to-head section, on this installation and with the server naming `model`. */
async function openRuns(installation: InstallationStatus, model: string) {
  const srv = serve({ operator: true })
  const scripted = globalThis.fetch
  vi.stubGlobal('fetch', async (input: RequestInfo | URL, init?: RequestInit) => {
    const { pathname } = new URL(String(input), 'http://orrery.test')
    if ((init?.method ?? 'GET').toUpperCase() === 'GET' && pathname === '/api/admin/race') {
      return new Response(JSON.stringify({ ...RACE_VIEW, model }), { headers: { 'Content-Type': 'application/json' } })
    }
    return scripted(input, init)
  })
  render(<App />)
  await screen.findByText(/sharing drafts are ready — review in Share/)
  act(() => useStore.setState({ installation }))
  fireEvent.click(screen.getByRole('tab', { name: /^Administration/ }))
  const panel = await screen.findByRole('tablist', { name: 'Administration' })
  fireEvent.click(within(panel).getByRole('tab', { name: /^Head-to-head runs/ }))
  return srv
}

describe('Head-to-head runs and the agent of the installation', () => {
  it('offers no start and names no model in a local trial without an agent', async () => {
    const srv = await openRuns(NO_AGENT, 'default:mock')
    await screen.findByText('A head-to-head run needs an agent: both sides and the judge are models.')
    expect(screen.queryByRole('button', { name: /Start/ })).toBeNull()
    expect(screen.queryByText(/default:mock|It uses/)).toBeNull()
    expect(screen.queryByText(RACE_VIEW.scenarios[0].title)).toBeNull()
    expect(srv.changes()).toEqual([])
    expect(srv.unknown).toEqual([])
  })

  it('keeps the start in a connected trial whose model is the example mock', async () => {
    const srv = await openRuns(HARNESS, 'default:mock')
    const card = (await screen.findByText(RACE_VIEW.scenarios[0].title)).closest('.admin-card') as HTMLElement
    await waitFor(() => expect(within(card).getByRole('button', { name: /Start a live run/ })).toBeTruthy())
    expect(screen.queryByText(/needs an agent/)).toBeNull()
    expect(srv.unknown).toEqual([])
  })

  it('keeps the start on a platform', async () => {
    const srv = await openRuns({ platform: { name: 'Team platform' } }, RACE_VIEW.model)
    const card = (await screen.findByText(RACE_VIEW.scenarios[0].title)).closest('.admin-card') as HTMLElement
    await waitFor(() => expect(within(card).getByRole('button', { name: /Start a live run/ })).toBeTruthy())
    expect(screen.queryByText(/needs an agent/)).toBeNull()
    expect(srv.unknown).toEqual([])
  })
})
