import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

// the globe draws with WebGL, which jsdom has not: the screens around it are what is tested here
vi.mock('../src/globe/GlobeView', () => ({ GlobeView: () => null, getGlobe: () => null }))

import App from '../src/App'
import { useStore } from '../src/store'
import { CHOKEPOINT, RECEIPT, serve } from './server'

const INITIAL = useStore.getState()

beforeEach(() => {
  useStore.setState(INITIAL, true) // every test starts from a fresh page
})

const card = (id: string) => {
  const el = document.getElementById(id)
  if (!el) throw new Error(`no element #${id}`)
  return el
}

async function start() {
  render(<App />)
  await screen.findByText(/sharing drafts are ready — review in Share/)
}

describe('Relationships on the screens', () => {
  it('says whom a draft and a need reach as the server’s relationships say, changing with the TLP chosen', async () => {
    const srv = serve()
    await start()
    fireEvent.click(screen.getByRole('button', { name: 'Review “Abnormal outflow at Across” in Share' }))
    const s1 = card('share-s1')
    await within(s1).findByText('to every member')
    // a TLP the team sets is said with the registry's words for it, the supervisor named where it is a party
    useStore.getState().set({ shares: { 'kairos-pay': useStore.getState().shares['kairos-pay'].map((x) =>
      x.id === 's1' ? { ...x, draft: { ...x.draft!, tlp: 'RED' } } : x) } })
    await within(s1).findByText('to the organizations that depend on what it is about, named as its recipients; Meridia FSA (Supervisor of); you')
    // the need preparation says whom its TLP reaches, from the same registry
    useStore.getState().set({ shareReview: { target: { kind: 'need', chokepoint: CHOKEPOINT.id } } })
    const prep = await waitFor(() => card(`need-${CHOKEPOINT.id}`))
    fireEvent.change(within(prep).getByLabelText('TLP of the need'), { target: { value: 'RED' } })
    expect(within(prep).getByText(/Reaches the providers that cover what it is about; Meridia FSA \(Supervisor of; when you sign it\)/))
      .toBeTruthy()
    // the organization's relationships are listed with the other party, from its side
    fireEvent.click(screen.getByRole('button', { name: /Whom your records reach · 2 relationships, 1 with named parties/ }))
    expect(screen.getByText(/both ways with Meridia FSA/)).toBeTruthy()
    expect(srv.unknown).toEqual([])
  })

  it('lists what reached the organization along a relationship that asks for its receipt, and acknowledges it', async () => {
    const srv = serve({ receipt: true })
    await start()
    const use = await screen.findByRole('region', { name: 'Receipts to acknowledge' })
    expect(within(use).getByText(RECEIPT.title)).toBeTruthy()
    expect(within(use).getByText(/reached you along Supervisor of, which asks that its receipt be acknowledged/)).toBeTruthy()
    fireEvent.click(within(use).getByRole('button', { name: /Acknowledge receipt/ }))
    await waitFor(() => expect(screen.queryByRole('region', { name: 'Receipts to acknowledge' })).toBeNull())
    const posted = srv.changes().map((c) => [`${c.method} ${c.path}`, c.body])
    expect(posted).toEqual([['POST /api/orgs/kairos-pay/receipts/acknowledge', { record: RECEIPT.record }]])
    expect(srv.unknown).toEqual([])
  })
})
