import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

// the globe draws with WebGL, which jsdom has not: the screens around it are what is tested here
vi.mock('../src/globe/GlobeView', () => ({ GlobeView: () => null, getGlobe: () => null }))

import App from '../src/App'
import { useStore } from '../src/store'
import { MODEL, NOT_A_RUN, RACE_VIEW, TASK, serve } from './server'

const INITIAL = useStore.getState()

beforeEach(() => {
  useStore.setState(INITIAL, true) // every test starts from a fresh page
})

const tab = (name: RegExp) => screen.getByRole('tab', { name })
const posted = (srv: ReturnType<typeof serve>) => srv.changes().map((c) => [`${c.method} ${c.path}`, c.body])

/** The app, signed in as Ana for Kairos Pay, once its analysis is on screen. */
async function start() {
  render(<App />)
  await screen.findByText(/sharing drafts are ready — review in Share/)
}

/** The administration screen, on one of its sections. */
async function admin(section: RegExp) {
  fireEvent.click(tab(/^Administration/))
  const panel = await screen.findByRole('tablist', { name: 'Administration' })
  fireEvent.click(within(panel).getByRole('tab', { name: section }))
}

describe('Administration', () => {
  it('is no tab of a member who does not operate the deployment', async () => {
    const srv = serve()
    await start()
    expect(screen.queryByRole('tab', { name: /^Administration/ })).toBeNull()
    expect(srv.calls.some((c) => c.path.startsWith('/api/admin/'))).toBe(false)
    expect(srv.unknown).toEqual([])
  })

  it('lists organizations and explains which administrators manage the connected deployment', async () => {
    const srv = serve({ operator: true })
    await start()
    act(() => useStore.setState({ installation: { platform: { name: 'Team directory' } } }))
    await admin(/^Organizations/)
    const table = await screen.findByRole('table', { name: 'Organizations' })
    const row = within(table).getByText('Kairos Pay').closest('tr') as HTMLElement
    expect(within(row).getByText('operator (main)')).toBeTruthy()
    expect(within(row).getByText(/not listed: its results are not counted/)).toBeTruthy()
    expect(screen.getByText('/orrery-operators')).toBeTruthy()
    expect(screen.getByText(/Team directory's platform administrators/)).toBeTruthy()
    const guidance = screen.getByText(/creates organizations and adds members/)
    expect(guidance.textContent).toContain("invite members in Team directory's Organization panel")
    expect(guidance.textContent).toContain('open from their Orrery account menu')
    expect(srv.changes()).toEqual([])
    expect(srv.unknown).toEqual([])
  })

  it('shows the local operator and sample workspace guidance in the trial', async () => {
    const srv = serve({ operator: true })
    await start()
    act(() => useStore.setState({ installation: { trial: { banner: 'Local trial', status: [] } } }))
    await admin(/^Organizations/)
    await screen.findByRole('table', { name: 'Organizations' })
    expect(screen.getByText('The local trial browser operates this deployment.')).toBeTruthy()
    expect(screen.getByText(/Choose a sample workspace on the first screen or in the account menu/)).toBeTruthy()
    expect(screen.queryByText('/orrery-operators')).toBeNull()
    expect(screen.queryByText(/creates organizations and adds members/)).toBeNull()
    expect(srv.changes()).toEqual([])
  })

  it('says, for an organization whose check got no answer, why and when, not that it was never asked', async () => {
    const srv = serve({ operator: true, unanswered: true })
    await start()
    await admin(/^Organizations/)
    const table = await screen.findByRole('table', { name: 'Organizations' })
    const row = within(table).getByText('Kairos Pay').closest('tr') as HTMLElement
    expect(within(row).getByText(/^not known/)).toBeTruthy()
    expect(within(row).getByText(/^no answer when asked .*HTTP 503, no JSON$/)).toBeTruthy()
    expect(within(row).queryByText(/not asked yet/)).toBeNull()
    expect(srv.unknown).toEqual([])
  })

  it('starts a head-to-head run only after showing the model and the estimate, naming that model', async () => {
    const srv = serve({ operator: true })
    await start()
    // the Head-to-head tab replays and follows runs; it starts none
    fireEvent.click(tab(/^Head-to-head/))
    await waitFor(() => expect(srv.calls.some((c) => c.path === '/api/race/runs')).toBe(true))
    expect(screen.queryByRole('button', { name: /^GO$/ })).toBeNull()
    await admin(/^Head-to-head runs/)
    const card = (await screen.findByText(RACE_VIEW.scenarios[0].title)).closest('.admin-card') as HTMLElement
    expect(within(card).getByText(/240,000 tokens for the two agent turns \(from 3 recorded runs on this model/)).toBeTruthy()
    expect(screen.getByText(/2 agent turns and 4 judge calls/)).toBeTruthy()
    fireEvent.click(within(card).getByRole('button', { name: /Start a live run/ }))
    expect(posted(srv)).toEqual([]) // asking is not starting
    const confirm = within(card).getByRole('group', { name: `Start ${RACE_VIEW.scenarios[0].title}` })
    expect(within(confirm).getAllByText('vertex:model-x').length).toBeGreaterThan(0)
    fireEvent.click(within(confirm).getByRole('button', { name: /Start on vertex:model-x/ }))
    await screen.findByText(/is live/)
    expect(posted(srv)).toEqual([['POST /api/admin/race/runs', { scenario: 'kairos-now', model: MODEL }]])
    expect(srv.unknown).toEqual([])
  })

  it('says which file in the runs folder is not a run, in Head-to-head and where a run is started', async () => {
    const srv = serve({ operator: true, notARun: true })
    await start()
    fireEvent.click(tab(/^Head-to-head/))
    const said = await screen.findByText(/^A file in the runs folder is not a run/)
    expect(said.textContent).toContain('left out of the results, the evidence and the estimates')
    expect(said.textContent).toContain(`${NOT_A_RUN.file} (${NOT_A_RUN.why})`)
    await admin(/^Head-to-head runs/)
    expect((await screen.findByText(/^A file in the runs folder is not a run and is left out of the estimates/)).textContent)
      .toContain(NOT_A_RUN.file)
    expect(srv.unknown).toEqual([])
  })

  it('puts a verifier on the trusted list with what the approval rests on; who approved it is the server’s', async () => {
    const srv = serve({ operator: true })
    await start()
    await admin(/^Trusted verifiers/)
    fireEvent.click(await screen.findByRole('button', { name: 'Add a verifier' }))
    const form = screen.getByRole('form', { name: 'Add a verifier' })
    fireEvent.change(within(form).getByLabelText('Organization'), { target: { value: 'kairos-pay' } })
    fireEvent.click(within(form).getByLabelText('Across'))
    fireEvent.change(within(form).getByLabelText('What the approval rests on'), { target: { value: 'its route harness was reviewed' } })
    fireEvent.click(within(form).getByRole('button', { name: /Approve and add/ }))
    await screen.findByText(/approved by Ana Member/)
    expect(posted(srv)).toEqual([['POST /api/admin/verifiers',
      { organization: 'kairos-pay', targets: ['across'], since: null, until: null, basis: 'its route harness was reviewed' }]])
    expect(srv.unknown).toEqual([])
  })
})

describe('Trusted verifiers on the members’ screens', () => {
  it('shows who can answer what, and whether the provider’s own answer counts', async () => {
    const srv = serve({ provider: true })
    await start()
    fireEvent.click(tab(/^Share/))
    fireEvent.click(screen.getByRole('button', { name: /Who can answer what · 1 trusted verifier/ }))
    expect(screen.getByText(/its route harness was reviewed/)).toBeTruthy()
    fireEvent.click(screen.getByRole('tab', { name: /^Contributions to Needs/ }))
    expect(await screen.findByText('Your answers count')).toBeTruthy()
    // what it operates or maintains, it declares: counted, never another party's verification
    expect(screen.getByText(/An answer about what you operate or maintain is your own declaration \(first party\), counted all the same\./)).toBeTruthy()
    const task = screen.getByText(TASK.need.title).closest('.task') as HTMLElement
    expect(within(task).getByText('your answer counts')).toBeTruthy()
    expect(srv.changes()).toEqual([])
    expect(srv.unknown).toEqual([])
  })
})
