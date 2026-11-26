import { fireEvent, render, screen, within } from '@testing-library/react'
import { act } from 'react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

// the globe draws with WebGL, which jsdom has not: the screens around it are what is tested here
vi.mock('../src/globe/GlobeView', () => ({ GlobeView: () => null, getGlobe: () => null }))

import App from '../src/App'
import { useStore } from '../src/store'
import { NowSection } from '../src/ui/Incidents'
import { serve } from './server'

// The questions before an action, asked in the page (ui/Ask.tsx). An embedded browser pane has neither
// window.confirm nor window.prompt (2026-11-15): there, Report an incident and the auto-publish switch threw and did
// nothing. The browser here has none either.
const INITIAL = useStore.getState()
type Sent = { method: string; path: string; body: any }

beforeEach(() => {
  useStore.setState(INITIAL, true)
  vi.stubGlobal('confirm', undefined)
  vi.stubGlobal('prompt', undefined)
  HTMLDialogElement.prototype.showModal = function () { this.setAttribute('open', '') }
})

/** Kairos Pay's Now card with no open incident, and a server that keeps what the page sends. */
function nowCard() {
  const sent: Sent[] = []
  vi.stubGlobal('fetch', async (input: RequestInfo | URL, init?: RequestInit) => {
    sent.push({ method: init?.method ?? 'GET', path: new URL(String(input), 'http://orrery.test').pathname,
      body: init?.body ? JSON.parse(String(init.body)) : null })
    return { ok: true, status: 200, statusText: 'OK', json: async () => ({ ok: true }) } as Response
  })
  useStore.setState({ orgId: 'kairos-pay', incidents: { items: [], controls: { controls: [] }, drills: {} } as any })
  render(<NowSection />)
  return sent
}

describe('Report an incident', () => {
  it('asks both questions in one form in the page; Cancel opens nothing', async () => {
    const sent = nowCard()
    fireEvent.click(screen.getByRole('button', { name: 'Report an incident' }))
    const dialog = await screen.findByRole('dialog', { name: 'Report an incident' })
    expect(within(dialog).getByLabelText('What is happening? (one line)')).toBe(document.activeElement)
    fireEvent.change(within(dialog).getByLabelText('What is happening? (one line)'), { target: { value: 'typed, then Cancel' } })
    fireEvent.click(within(dialog).getByRole('button', { name: 'Cancel' }))
    expect(screen.queryByRole('dialog')).toBeNull()
    await act(() => new Promise((r) => setTimeout(r, 20)))
    expect(sent.filter((call) => call.method === 'POST')).toEqual([])
  })

  it('opens the incident with what was typed; without what is happening it opens none', async () => {
    const sent = nowCard()
    fireEvent.click(screen.getByRole('button', { name: 'Report an incident' }))
    let dialog = await screen.findByRole('dialog', { name: 'Report an incident' })
    fireEvent.click(within(dialog).getByRole('button', { name: 'Report' })) // nothing typed: the form stays
    expect(screen.getByRole('dialog')).toBeTruthy()
    fireEvent.change(within(dialog).getByLabelText('What is happening? (one line)'), { target: { value: ' Payouts fail ' } })
    fireEvent.change(within(dialog).getByLabelText(/^What do you see\?/), { target: { value: 'since 10:02, api-2' } })
    fireEvent.click(within(dialog).getByRole('button', { name: 'Report' }))
    await act(() => new Promise((r) => setTimeout(r, 20)))
    expect(screen.queryByRole('dialog')).toBeNull()
    expect(sent.filter((call) => call.method === 'POST')).toEqual([
      { method: 'POST', path: '/api/orgs/kairos-pay/incidents', body: { title: 'Payouts fail', detail: 'since 10:02, api-2' } }])

    // the second question needs no first one
    fireEvent.click(screen.getByRole('button', { name: 'Report an incident' }))
    dialog = await screen.findByRole('dialog', { name: 'Report an incident' })
    fireEvent.change(within(dialog).getByLabelText('What is happening? (one line)'), { target: { value: 'Card API down' } })
    fireEvent.click(within(dialog).getByRole('button', { name: 'Report' }))
    await act(() => new Promise((r) => setTimeout(r, 20)))
    expect(sent.filter((call) => call.method === 'POST').at(-1)?.body).toEqual({ title: 'Card API down', detail: '' })
  })
})

const PROFILE = {
  summary: 'Payments for small merchants', kind: 'payment provider', roles: ['service provider'], protects: [],
  operates: [], maintains: [], can_verify: [],
  sharing: { default_tlp: 'AMBER', approval: 'a member approves', auto_publish_green: false, confidential_terms: [] },
  remediation_targets: {}, at: '2026-10-15T00:00:00Z',
}

describe('Publishing GREEN shares without approval', () => {
  it('is switched on only once the member answers the question in the page', async () => {
    serve()
    const scripted = globalThis.fetch as typeof fetch
    const puts: Sent[] = []
    vi.stubGlobal('fetch', async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = new URL(String(input), 'http://orrery.test')
      const body = (b: unknown) => ({ ok: true, status: 200, statusText: 'OK', json: async () => b }) as Response
      if ((init?.method ?? 'GET') === 'GET' && url.pathname === '/api/orgs/kairos-pay/profile')
        return body({ profile: PROFILE, draft: null, directory: null, replaced_in_shares: [] })
      if ((init?.method ?? 'GET') === 'GET' && url.pathname === '/api/orgs/kairos-pay/external-model') return body({})
      if (init?.method === 'PUT' && url.pathname === '/api/orgs/kairos-pay/profile/auto-publish') {
        puts.push({ method: 'PUT', path: url.pathname, body: JSON.parse(String(init.body)) })
        return body({ profile: { ...PROFILE, sharing: { ...PROFILE.sharing, auto_publish_green: true } } })
      }
      return scripted(input, init)
    })
    render(<App />)
    await screen.findByText(/sharing drafts are ready — review in Share/)
    fireEvent.click(screen.getByRole('button', { name: /^Profile/ }))
    const toggle = await screen.findByRole('checkbox', { name: /publish GREEN items without approval/ })

    fireEvent.click(toggle)
    let dialog = await screen.findByRole('dialog')
    expect(within(dialog).getByText(/AMBER and stricter shares, and drills, still wait for a click/)).toBeTruthy()
    fireEvent.click(within(dialog).getByRole('button', { name: 'Cancel' }))
    await act(() => new Promise((r) => setTimeout(r, 20)))
    expect(puts).toEqual([])

    fireEvent.click(toggle)
    dialog = await screen.findByRole('dialog')
    fireEvent.click(within(dialog).getByRole('button', { name: 'Publish without approval' }))
    await act(() => new Promise((r) => setTimeout(r, 20)))
    expect(puts).toEqual([{ method: 'PUT', path: '/api/orgs/kairos-pay/profile/auto-publish',
      body: { auto_publish_green: true } }])
    expect(await screen.findByText('GREEN shares are now published without approval')).toBeTruthy()
  })
})


it('says where to resolve an incident whose plan needs a decision', () => {
  useStore.setState({
    orgId: 'kairos-pay',
    installation: { platform: { name: 'Test installation' } },
    incidents: { items: [{ id: 'incident-review', at: '2026-10-15T00:00:00Z', ts: 1,
      event: { title: 'Review the record' }, status: 'error', resolveInPlatform: true }],
      controls: null, drills: {} },
  })
  render(<NowSection />)
  expect(screen.getByText(/Resolve it in Test installation, signed in for this organization/)).toBeTruthy()
})
