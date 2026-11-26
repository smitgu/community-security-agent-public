import { fireEvent, render, screen } from '@testing-library/react'
import { act } from 'react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

// the globe draws with WebGL, which jsdom has not: the screens around it are what is tested here
vi.mock('../src/globe/GlobeView', () => ({ GlobeView: () => null, getGlobe: () => null }))

import App from '../src/App'
import { useStore } from '../src/store'
import { serve } from './server'

const INITIAL = useStore.getState()
const PROFILE = {
  summary: 'Payments for small merchants', kind: 'payment provider', roles: ['service provider'], protects: [],
  operates: [], maintains: [], can_verify: [],
  sharing: { default_tlp: 'AMBER', approval: 'a member approves', auto_publish_green: false, confidential_terms: [] },
  remediation_targets: {}, at: '2026-10-15T00:00:00Z',
}
const TYPED = 'Payments and card issuing for small merchants (typed, not saved)'

beforeEach(() => {
  useStore.setState(INITIAL, true) // every test starts from a fresh page
})

/** The scripted server (test/server.ts), answering Kairos Pay's profile too. */
function withProfile() {
  const srv = serve()
  const scripted = globalThis.fetch as typeof fetch
  vi.stubGlobal('fetch', async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = new URL(String(input), 'http://orrery.test')
    const body = (b: unknown) => ({ ok: true, status: 200, statusText: 'OK', json: async () => b }) as Response
    if ((init?.method ?? 'GET') === 'GET' && url.pathname === '/api/orgs/kairos-pay/profile')
      return body({ profile: PROFILE, draft: null, directory: null, replaced_in_shares: [] })
    if ((init?.method ?? 'GET') === 'GET' && url.pathname === '/api/orgs/kairos-pay/external-model') return body({})
    return scripted(input, init)
  })
  return srv
}

/** The app signed in as Ana for Kairos Pay, its profile open, an edit typed and not saved. */
async function typedEdit() {
  withProfile()
  render(<App />)
  await screen.findByText(/sharing drafts are ready — review in Share/)
  fireEvent.click(screen.getByRole('button', { name: /^Profile/ }))
  fireEvent.click(await screen.findByRole('button', { name: 'Edit' }))
  const summary = (await screen.findByDisplayValue('Payments for small merchants')) as HTMLTextAreaElement
  fireEvent.change(summary, { target: { value: TYPED } })
  expect(screen.getByDisplayValue(TYPED)).toBeTruthy()
}

describe('An edit of the profile not saved yet', () => {
  it('is still there when the member looks at another tab and comes back', async () => {
    await typedEdit()
    fireEvent.click(screen.getByRole('button', { name: /^Priorities/ })) // a look at the findings
    fireEvent.click(screen.getByRole('button', { name: /^Profile/ })) // and back to finish the edit
    await screen.findByRole('button', { name: /Draft again from the files/ })
    await act(() => new Promise((r) => setTimeout(r, 100))) // the profile has been fetched again
    expect(screen.getByDisplayValue(TYPED)).toBeTruthy()
    expect(screen.getByRole('button', { name: 'Save' })).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'Cancel' })) // ends it
    expect(screen.queryByDisplayValue(TYPED)).toBeNull()
    expect(useStore.getState().profileEdits['kairos-pay']).toBeNull()
  })

  it('is not replaced by a newer draft: the member is told and chooses', async () => {
    await typedEdit()
    const drafted = { ...PROFILE, summary: 'Drafted again by the agent', source: 'drafted by the agent', drafted_because: 'new files' }
    act(() => useStore.getState().onProfileEvent({ type: 'profile', org: 'kairos-pay', draft: drafted }))
    expect(await screen.findByText(/A newer draft arrived, new files/)).toBeTruthy()
    expect(screen.getByDisplayValue(TYPED)).toBeTruthy() // the edit is kept
    fireEvent.click(screen.getByRole('button', { name: 'Open the newer draft' }))
    expect(screen.getByDisplayValue('Drafted again by the agent')).toBeTruthy()
    expect(screen.queryByText(/A newer draft arrived/)).toBeNull()
    expect(screen.getByRole('button', { name: 'Discard the draft' })).toBeTruthy()
  })
})
