import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

// the globe draws with WebGL, which jsdom has not: the screens around it are what is tested here
vi.mock('../src/globe/GlobeView', () => ({ GlobeView: () => null, getGlobe: () => null }))

import App from '../src/App'
import { useStore } from '../src/store'
import { RESOLVED, TASK, serve } from './server'

const INITIAL = useStore.getState()

beforeEach(() => {
  useStore.setState(INITIAL, true)
})

const tab = (name: RegExp) => screen.getByRole('tab', { name })
const posted = (srv: ReturnType<typeof serve>) => srv.changes().map((c) => `${c.method} ${c.path}`)

describe('Publishing a result', () => {
  it('shows what will be published, whom it reaches and how withdrawal preserves copies, and publishes only on confirm', async () => {
    const srv = serve({ provider: true })
    render(<App />)
    await screen.findByText(/sharing drafts are ready — review in Share/)
    fireEvent.click(tab(/^Share/))
    fireEvent.click(tab(/^Contributions to Needs/))
    fireEvent.click(await screen.findByRole('button', { name: `Open the need “${TASK.need.title}”` }))
    const card = (await screen.findByRole('heading', { name: TASK.need.title })).closest('.detail') as HTMLElement
    fireEvent.click(within(card).getByRole('button', { name: 'Submit finding' }))
    const summary = within(card).getByText('Summary').parentElement!.querySelector('textarea')!
    fireEvent.change(summary, { target: { value: 'Bounded at the route limit.' } })
    fireEvent.click(within(card).getByRole('button', { name: /Publish result · counted/ }))

    const step = within(card).getByRole('group', { name: 'Before you publish' })
    expect(within(step).getByText('No issue found within scope · TLP:GREEN')).toBeTruthy()
    expect(within(step).getByText('Reaches every member')).toBeTruthy()
    expect(within(step).getByText('Bounded at the route limit.')).toBeTruthy()
    expect(step.textContent).toContain('You can later withdraw or replace this result in Your findings')
    expect(step.textContent).toContain('The original and received copies stay')
    expect(posted(srv)).toEqual([]) // nothing is published before the confirm step

    fireEvent.click(within(step).getByRole('button', { name: 'Back to the form' }))
    expect(within(card).queryByRole('group', { name: 'Before you publish' })).toBeNull()
    expect(posted(srv)).toEqual([])

    fireEvent.click(within(card).getByRole('button', { name: /Publish result · counted/ }))
    fireEvent.click(within(card).getByRole('button', { name: 'Confirm: publish' }))
    await waitFor(() => expect(posted(srv)).toEqual(['POST /api/community/findings']))
    expect(srv.changes()[0].body).toMatchObject({ need_id: 'n-1', result: 'no-issue-found', tlp: 'GREEN', summary: 'Bounded at the route limit.' })
    expect(srv.unknown).toEqual([])
  })
})

describe('Ways back', () => {
  it('brings back a draft set aside with Not now, as it was', async () => {
    const srv = serve({ aside: true })
    render(<App />)
    await screen.findByText(/sharing drafts are ready — review in Share/)
    fireEvent.click(tab(/^Share/))
    expect(screen.queryByText('Keeper paused at Halden')).toBeNull() // set aside: not among the drafts
    fireEvent.click(screen.getByRole('button', { name: 'Set aside · 1' }))
    const card = screen.getByText('Keeper paused at Halden').closest('.share-card') as HTMLElement
    expect(within(card).getByText('by Ana Member, 2026-10-15 00:03 UTC')).toBeTruthy()
    fireEvent.click(within(card).getByRole('button', { name: 'Bring back' }))
    await waitFor(() => expect(posted(srv)).toEqual(['POST /api/orgs/kairos-pay/shares/s9/restore']))
    // back among the drafts, ready for review
    await waitFor(() => expect(screen.queryByRole('button', { name: /^Set aside/ })).toBeNull())
    expect(document.getElementById('share-s9')?.textContent).toContain('ready')
    expect(srv.unknown).toEqual([])
  })

  it('reopens a resolved incident from the list of those resolved', async () => {
    const srv = serve({ resolved: true })
    render(<App />)
    await screen.findByText(/sharing drafts are ready — review in Share/)
    fireEvent.click(await screen.findByRole('button', { name: 'Resolved · 1' }))
    fireEvent.click(screen.getByRole('button', { name: RESOLVED.plan.headline }))
    expect((await screen.findByText(/^Resolved by Ana Member, 2026-10-15 00:04 UTC/)).textContent).toContain('it stays in the record')
    expect(screen.queryByRole('button', { name: 'Resolve' })).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: 'Reopen' }))
    await waitFor(() => expect(posted(srv)).toEqual([`POST /api/orgs/kairos-pay/incidents/${RESOLVED.id}/reopen`]))
    expect(await screen.findByRole('button', { name: 'Resolve' })).toBeTruthy() // open again: Resolve is the way back
    expect(srv.unknown).toEqual([])
  })
})
