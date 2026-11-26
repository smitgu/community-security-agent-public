import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

// the globe draws with WebGL, which jsdom has not: the screens around it are what is tested here
vi.mock('../src/globe/GlobeView', () => ({ GlobeView: () => null, getGlobe: () => null }))

import App from '../src/App'
import { useStore } from '../src/store'
import { serve } from './server'

const INITIAL = useStore.getState()

beforeEach(() => {
  useStore.setState(INITIAL, true) // every test starts from a fresh page
})

const ROLES = {
  auditor: { label: 'Auditor', screen: 'use', section: 'audit', looks_at: 'each audited institution’s evidence on record',
    first_step: 'open Thornbury Trust Bank’s gap view and draft the evidence requests' },
  supervisor: { label: 'Supervisor', screen: 'use', section: 'supervision', looks_at: 'the reports of the institutions it supervises',
    first_step: 'consolidate the reports from the institutions it supervises' },
  researcher: { label: 'Researcher', screen: 'share', section: 'drafts', looks_at: 'the finding it discloses in coordination',
    first_step: 'prepare the advisory under its embargo, then score its detector' },
  operator: { label: 'Standards body', screen: 'admin', section: 'aggregates', looks_at: 'de-identified figures across the community',
    first_step: 'export the standards input report' },
} as const

/** The page as it loads after a role button switched the organization: it opens the screen that role looks at first. */
function enter(role: keyof typeof ROLES) {
  sessionStorage.setItem('orrery.entered', JSON.stringify({ alias: 'kairos-pay', screen: ROLES[role].screen, section: ROLES[role].section }))
  render(<App />)
}

const posted = (srv: ReturnType<typeof serve>) => srv.changes().map((c) => [`${c.method} ${c.path}`, c.body])

describe('Each role opens the screen it looks at first, with its first step', () => {
  it('the auditor: the gap view of the institution it audits, and its agent drafts the evidence requests', async () => {
    const srv = serve({ role: ROLES.auditor })
    enter('auditor')
    const step = await screen.findByRole('note', { name: "This role's first step" })
    expect(within(step).getByText(/First step: open Thornbury Trust Bank’s gap view/)).toBeTruthy()
    await screen.findByText('GV.SC-07')
    expect(screen.getByText(/under Audit engagement, in force until 2027-01-13/)).toBeTruthy()
    expect(screen.getByRole('tab', { name: 'Audit' }).getAttribute('aria-selected')).toBe('true')
    expect(srv.changes()).toEqual([]) // opening it changes nothing
    fireEvent.click(within(step).getByRole('button', { name: /Draft the evidence requests for Thornbury Trust Bank/ }))
    await waitFor(() => expect(posted(srv)).toEqual([['POST /api/orgs/kairos-pay/audit/thornbury-bank/requests', { catalogue: 'nist-csf-2.0' }]]))
    await screen.findByText(/Your agent is drafting the evidence requests, asked by Ana Member/)
    expect(srv.unknown).toEqual([])
  })

  it('the supervisor: the reports of the institutions it supervises, consolidated, and its agent consolidates them', async () => {
    const srv = serve({ role: ROLES.supervisor, platformName: 'Team platform' })
    enter('supervisor')
    const step = await screen.findByRole('note', { name: "This role's first step" })
    await screen.findByText('across 2 institutions')
    expect(screen.getByText(/1 more report from your relationships is waiting for Team platform to share it/)).toBeTruthy()
    expect(screen.getByText('2 not shown: fewer than 3 organizations have it, or fewer than 3 do not')).toBeTruthy() // de-identified: what is left out is counted
    fireEvent.click(within(step).getByRole('button', { name: 'Consolidate the reports' }))
    await waitFor(() => expect(posted(srv)).toEqual([['POST /api/orgs/kairos-pay/supervision/consolidate', {}]]))
    expect(srv.unknown).toEqual([])
  })

  it('the researcher: its coordinated disclosure in Share, and its agent prepares the advisory under the embargo', async () => {
    const srv = serve({ role: ROLES.researcher })
    enter('researcher')
    const region = await screen.findByRole('region', { name: 'Coordinated disclosures' })
    expect(within(region).getByRole('note', { name: "This role's first step" })).toBeTruthy()
    expect(within(region).getByText(/First to Quillon Systems, and, named as recipients/)).toBeTruthy()
    expect(screen.getByRole('tab', { name: /^Sharing drafts/ }).getAttribute('aria-selected')).toBe('true')
    fireEvent.click(within(region).getByRole('button', { name: /Prepare the advisory under this embargo/ }))
    await waitFor(() =>
      expect(posted(srv)).toEqual([['POST /api/orgs/kairos-pay/disclosures', { relationship: 'wrenfield-wl-2026-007-embargo' }]]))
    expect(srv.unknown).toEqual([])
  })

  it('the researcher cannot ask for the advisory before its files are loaded, from which its agent drafts it', async () => {
    const srv = serve({ role: ROLES.researcher })
    const scripted = globalThis.fetch as typeof fetch
    vi.stubGlobal('fetch', async (input: RequestInfo | URL, init?: RequestInit) => {
      const r = await scripted(input, init)
      if (new URL(String(input), 'http://orrery.test').pathname !== '/api/orgs/kairos-pay') return r
      const b = await r.json()
      return { ...r, json: async () => ({ ...b, meta: { ...b.meta, files: [] } }) } as Response
    })
    enter('researcher')
    const region = await screen.findByRole('region', { name: 'Coordinated disclosures' })
    await within(region).findByText(/load them first/)
    const ask = within(region).getByRole('button', { name: /Prepare the advisory under this embargo/ }) as HTMLButtonElement
    expect(ask.disabled).toBe(true)
    fireEvent.click(ask)
    expect(srv.changes()).toEqual([])
  })

  it('the operator reads community figures and exports the standards input report', async () => {
    const srv = serve({ role: ROLES.operator, operator: true })
    URL.createObjectURL = vi.fn(() => 'blob:report')
    const click = vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(() => {})
    enter('operator')
    const step = await screen.findByRole('note', { name: "This role's first step" })
    expect(screen.getByRole('tab', { name: 'Figures and standards input' }).getAttribute('aria-selected')).toBe('true')
    await screen.findByText(/it would let \[\[TERM:1\]\] answer/) // a member's note, as it passed on, without its name
    const use = screen.getByRole('table', { name: 'Use of each row' })
    expect(within(use).getByRole('columnheader', { name: 'date unknown' })).toBeTruthy()
    expect(within(use).getByRole('cell', { name: '2' })).toBeTruthy()
    expect(within(use).getByText('candidate')).toBeTruthy()
    expect(screen.getByText('facts disclosed with the part of the question each answers')).toBeTruthy()
    expect(screen.getByText('key rotation interval — time to revoke a key')).toBeTruthy()
    expect(screen.getAllByText('2 not shown: fewer than 3 organizations have it, or fewer than 3 do not').length).toBe(1)
    fireEvent.click(within(step).getByRole('button', { name: /Export standards input \(JSON\)/ }))
    await waitFor(() => expect(click).toHaveBeenCalled())
    const exp = srv.calls.find((c) => c.path === '/api/admin/standards-input' && c.query.get('download') === '1')
    expect(exp?.query.get('format')).toBe('json')
    expect(srv.changes()).toEqual([])
    expect(srv.unknown).toEqual([])
    click.mockRestore()
  })

  it('Administration is not opened for a member who does not operate the deployment, whatever the role says', async () => {
    const srv = serve({ role: ROLES.operator })
    enter('operator')
    await screen.findByText(/sharing drafts are ready — review in Share/)
    expect(screen.queryByRole('tab', { name: /^Administration/ })).toBeNull()
    expect(srv.calls.some((c) => c.path.startsWith('/api/admin/'))).toBe(false)
    expect(srv.unknown).toEqual([])
  })
})

describe('A fixed-text (mock) agent result is marked inside the result card of its role view', () => {
  const BADGE = 'MOCK · fixed text, not an analysis'
  /** The scripted server, but one read answers with a ready job from the mock model. */
  function withReadyJob(path: string, change: (body: any) => any) {
    const scripted = globalThis.fetch as typeof fetch
    vi.stubGlobal('fetch', async (input: RequestInfo | URL, init?: RequestInit) => {
      const r = await scripted(input, init)
      if (new URL(String(input), 'http://orrery.test').pathname !== path) return r
      return { ...r, json: async () => change(await r.json()) } as Response
    })
  }

  it('Audit: the drafted evidence requests carry the mock marker in their own card', async () => {
    const srv = serve({ role: ROLES.auditor })
    const job = { status: 'ready', at: '2026-10-15T00:00:00Z', llm: 'mock', first: 'Fixed first line', requests: [], dropped: [] }
    withReadyJob('/api/orgs/kairos-pay/audit/thornbury-bank', (b) => ({ ...b, requests: job }))
    enter('auditor')
    const head = await screen.findByText(/^Evidence to request · drafted by your agent/)
    const card = head.closest('.share-panel') as HTMLElement
    expect(within(card).getByText(BADGE)).toBeTruthy()
    expect(within(card).getByText('Fixed first line')).toBeTruthy()
    expect(screen.getAllByText(BADGE).length).toBe(1)
    expect(srv.unknown).toEqual([])
  })

  it('Supervision: the consolidation carries the mock marker in its own card', async () => {
    const srv = serve({ role: ROLES.supervisor, platformName: 'Team platform' })
    const job = { status: 'ready', at: '2026-10-15T00:00:00Z', llm: 'mock', systemic: 'Fixed systemic line', observations: [], dropped: [] }
    withReadyJob('/api/orgs/kairos-pay/supervision', (b) => ({ ...b, consolidation: { all: job } }))
    enter('supervisor')
    const head = await screen.findByText(/^Consolidation · by your agent/)
    const card = head.closest('.share-panel') as HTMLElement
    expect(within(card).getByText(BADGE)).toBeTruthy()
    expect(within(card).getByText('Fixed systemic line')).toBeTruthy()
    expect(screen.getAllByText(BADGE).length).toBe(1)
    expect(srv.unknown).toEqual([])
  })
})
