import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

// the globe draws with WebGL, which jsdom has not: the screens around it are what is tested here
vi.mock('../src/globe/GlobeView', () => ({ GlobeView: () => null, getGlobe: () => null }))

import App from '../src/App'
import { api, ApiError } from '../src/api'
import { useStore } from '../src/store'
import { Results } from '../src/ui/race/Results'
import type { RaceSummary } from '../src/types'
import { serve } from './server'

const INITIAL = useStore.getState()

beforeEach(() => {
  useStore.setState(INITIAL, true) // every test starts from a fresh page
})

const tab = (name: RegExp) => screen.getByRole('tab', { name })

describe('A load the page makes by itself that fails', () => {
  it('says what was not loaded and why, once for the loads that failed for the same reason', async () => {
    const srv = serve({ notAnswering: ['/api/orgs/kairos-pay/shares', '/api/orgs/kairos-pay/relationships'] })
    render(<App />)
    const said = await screen.findByText(/^Could not load your/)
    expect(said.textContent).toContain(": Orrery's server did not answer (HTTP 503 Service Unavailable): it may be restarting")
    await waitFor(() => expect(said.textContent).toMatch(/your sharing drafts/))
    await waitFor(() => expect(said.textContent).toMatch(/your relationships/))
    // the screens that load the drafts both asked; one toast says all of it
    await waitFor(() => expect(srv.calls.filter((c) => c.path === '/api/orgs/kairos-pay/shares').length).toBeGreaterThan(1))
    expect(screen.getAllByText(/^Could not load/)).toHaveLength(1)
    expect(srv.unknown).toEqual([])
  })

  it('a provider side that could not be loaded is said so in Share, not taken for a profile with no provider role', async () => {
    const srv = serve({ notAnswering: ['/api/verifiers/org-kairos-pay'] })
    render(<App />)
    await screen.findByText(/sharing drafts are ready — review in Share/)
    fireEvent.click(tab(/^Share/))
    fireEvent.click(tab(/^Contributions to Needs/))
    const said = await screen.findByText(/^What reaches you as a provider could not be loaded:/)
    expect(said.textContent).toContain('HTTP 503 Service Unavailable')
    expect(screen.queryByText(/names none yet/)).toBeNull()
    expect(screen.queryByRole('button', { name: /Draft the profile from your files/ })).toBeNull()
    expect(screen.getByText(/^Could not load your provider side:/)).toBeTruthy()
    expect(srv.changes()).toEqual([])
    expect(srv.unknown).toEqual([])
  })

  it('what informed the analysis, not loaded, is said so in its tab, never as no analysis yet', async () => {
    const srv = serve({ notAnswering: ['/api/orgs/kairos-pay/evidence'] })
    render(<App />)
    await screen.findByText(/sharing drafts are ready — review in Share/)
    fireEvent.click(screen.getByRole('button', { name: /^What informed it/ }))
    expect((await screen.findByText(/^What informed your analysis could not be loaded:/)).textContent).toContain('HTTP 503')
    expect(screen.queryByText('No analysis yet.')).toBeNull()
    expect(srv.unknown).toEqual([])
  })

  it('the evidence pool of another version, not loaded, shows nothing of the version before', async () => {
    const run = (id: string, method: string) =>
      ({ id, scenario: 'kairos-now', started: '2026-10-15T00:00:00Z', method, model: 'model-x', status: 'done', winner: 'orrery',
        plain: { passed: 1, total: 3 }, orrery: { passed: 3, total: 3 } }) as RaceSummary
    const row = { info: 'advisory', label: 'Advisory', standard: 'OSV', position: 'shared', plain: 0, orrery: 2,
      scenarios: ['kairos-now'], examples: [] }
    const get = vi.spyOn(api, 'get').mockImplementation(async (path: string) => {
      if (path.includes('method=m1')) return { rows: [row], runs: 1 } as any
      throw new ApiError("Orrery's server did not answer (HTTP 503 Service Unavailable): it may be restarting", 503)
    })
    render(<Results scenarios={[]} runs={[run('r2', 'm2'), run('r1', 'm1')]} notRuns={[]} current="m1 · model-x" onOpen={() => {}} />)
    expect((await screen.findByText(/^What carried the decisions/)).textContent).toContain('1 judged run')
    expect(screen.getByText('Advisory')).toBeTruthy()
    fireEvent.change(screen.getByRole('combobox'), { target: { value: 'm2 · model-x' } })
    await waitFor(() => expect(get).toHaveBeenCalledWith(expect.stringContaining('method=m2')))
    await waitFor(() => expect(useStore.getState().toast.map((t) => t.text).join()).toMatch(/^Could not load what carried the decisions: /))
    // m1's rows are not shown under m2, right under "Results of different versions are never pooled"
    expect(screen.queryByText(/^What carried the decisions/)).toBeNull()
    expect(screen.queryByText('Advisory')).toBeNull()
    get.mockRestore()
  })
})
