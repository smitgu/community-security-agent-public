import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

// the globe draws with WebGL, which jsdom has not: the screens around it are what is tested here
vi.mock('../src/globe/GlobeView', () => ({ GlobeView: () => null, getGlobe: () => null }))

import App from '../src/App'
import { useStore } from '../src/store'
import { FUND_RULE, serve } from './server'

const INITIAL = useStore.getState()

beforeEach(() => {
  useStore.setState(INITIAL, true) // every test starts from a fresh page
})

const posted = (srv: ReturnType<typeof serve>) => srv.changes().map((c) => [`${c.method} ${c.path}`, c.body])

/** The administration screen's verification fund, signed in as Ana, who operates the deployment. */
async function fund() {
  render(<App />)
  await screen.findByText(/sharing drafts are ready — review in Share/)
  fireEvent.click(screen.getByRole('tab', { name: /^Administration/ }))
  const panel = await screen.findByRole('tablist', { name: 'Administration' })
  fireEvent.click(within(panel).getByRole('tab', { name: /^Verification fund/ }))
  await screen.findByRole('table', { name: 'Kinds of contribution' })
}

const card = (id: string) => screen.getByLabelText(`Contribution ${id}`)

describe('The verification fund, as its operator reviews it', () => {
  it('lets the operator confirm, change or refuse a contribution and close a quarter that is over', async () => {
    const srv = serve({ operator: true })
    await fund()
    expect(screen.getByRole('button', { name: 'Close the quarter' })).toHaveProperty('disabled', true) // three wait
    expect(within(card('CT-b')).getByText(/from anonymous institution/)).toBeTruthy() // anonymous to the operator too
    expect(within(card('CT-c')).getByText("required by: the supervisor's incident-reporting order")).toBeTruthy()
    // what each is reviewed by: a result's relation to what it is about, what it found, when it came
    expect(within(card('CT-a')).getByText(
      "its provider's own declaration (first party) · result: no-issue-found · published after the need was answered · TLP:GREEN")).toBeTruthy()
    // a record shared with its audience only: its kind and TLP, never its title or who made it
    expect(within(card('CT-c')).getByText(/a report or advisory: TLP:AMBER, shared with its audience only: not shown to you/)).toBeTruthy()
    expect(within(card('CT-c')).queryByText(/^from /)).toBeNull()

    fireEvent.click(within(card('CT-a')).getByRole('button', { name: 'Confirm' }))
    await within(card('CT-a')).findByText(/^confirmed by Ana Member/)

    fireEvent.click(within(card('CT-b')).getByRole('button', { name: 'Change kind' }))
    const change = within(card('CT-b')).getByRole('form', { name: 'Change its kind' })
    fireEvent.change(within(change).getByLabelText('Kind'), { target: { value: 'required' } })
    const confirmAs = within(change).getByRole('button', { name: 'Confirm as this kind' })
    expect(confirmAs).toHaveProperty('disabled', true) // why, first
    fireEvent.change(within(change).getByLabelText('Why'), { target: { value: 'the supervisor ordered it' } })
    expect(confirmAs).toHaveProperty('disabled', true) // and, as required, which obligation or agreement
    fireEvent.change(within(change).getByLabelText('Which obligation or agreement'), { target: { value: 'the reporting order' } })
    fireEvent.click(confirmAs)
    await within(card('CT-b')).findByText(/^confirmed as sharing an obligation or agreement requires by Ana Member/)
    expect(within(card('CT-b')).getByText('required by: the reporting order')).toBeTruthy()

    fireEvent.click(within(card('CT-c')).getByRole('button', { name: 'Refuse' }))
    const refuse = within(card('CT-c')).getByRole('form', { name: 'Refuse it' })
    fireEvent.change(within(refuse).getByLabelText('Why'), { target: { value: 'no obligation applies' } })
    fireEvent.click(within(refuse).getByRole('button', { name: 'Refuse it' }))
    await within(card('CT-c')).findByText(/^refused by Ana Member.*no obligation applies/)

    await waitFor(() => expect(screen.getByRole('button', { name: 'Close the quarter' })).toHaveProperty('disabled', false))
    fireEvent.click(screen.getByRole('button', { name: 'Close the quarter' }))
    await screen.findByText(/^closed .* under provisional-1/)
    expect(posted(srv)).toEqual([
      ['PUT /api/admin/fund/contributions/CT-a', { status: 'confirmed' }],
      ['PUT /api/admin/fund/contributions/CT-b', { status: 'confirmed', type: 'required', why: 'the supervisor ordered it',
        basis: 'the reporting order' }],
      ['PUT /api/admin/fund/contributions/CT-c', { status: 'refused', why: 'no obligation applies' }],
      ['POST /api/admin/fund/quarters/2026-Q3/close', {}],
    ])
    expect(srv.unknown).toEqual([])
  })

  it('says a quarter before the fund has no share and is neither reviewed nor closed', async () => {
    const srv = serve({ operator: true, beforeFund: true })
    await fund()
    const close = screen.getByRole('button', { name: 'Close the quarter' })
    expect(close).toHaveProperty('disabled', true)
    expect(close.getAttribute('title')).toBe("Before the fund's first quarter (2026-Q3): its contributions have no share")
    expect(screen.getByText(/before the fund's first quarter: no share of a fund, and nothing to review/)).toBeTruthy()
    expect(within(card('CT-a')).queryByRole('button', { name: 'Confirm' })).toBeNull()
    expect(srv.changes()).toEqual([])
    expect(srv.unknown).toEqual([])
  })

  it("lists the fund's reviews and closings in the platform's history, as kinds and counts", async () => {
    const by = { sub: 'ana', name: 'Ana Member' }
    const srv = serve({ operator: true, history: [
      { at: '2026-10-16T00:00:00Z', subject: 'fund', id: '2026-Q3', event: 'closed', by, rule: 'provisional-1', contributions: 2,
        unspent: 50000 },
      { at: '2026-10-15T00:00:00Z', subject: 'fund', id: 'CT-b', event: 'confirmed', by, type: 'required', quarter: '2026-Q3',
        why: 'the supervisor ordered it', basis: 'the reporting order' },
    ] })
    render(<App />)
    await screen.findByText(/sharing drafts are ready — review in Share/)
    fireEvent.click(screen.getByRole('tab', { name: /^Administration/ }))
    const panel = await screen.findByRole('tablist', { name: 'Administration' })
    fireEvent.click(within(panel).getByRole('tab', { name: /^History/ }))
    expect(await screen.findByText('provisional-1 · 2 contributions')).toBeTruthy()
    expect(screen.getByText('required · 2026-Q3: the supervisor ordered it · required by: the reporting order')).toBeTruthy()
    expect(srv.unknown).toEqual([])
  })

  it('shows the provisional rule', async () => {
    const srv = serve({ operator: true })
    await fund()
    expect(screen.getByText(FUND_RULE.text)).toBeTruthy()
    const row = within(screen.getByRole('table', { name: 'Kinds of contribution' })).getByText("verifying another organization's risk")
    expect((row.closest('tr') as HTMLElement).textContent).toContain('50%')
    expect(srv.changes()).toEqual([])
    expect(srv.unknown).toEqual([])
  })
})
