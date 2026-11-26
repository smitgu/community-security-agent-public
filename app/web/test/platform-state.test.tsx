import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

// the globe draws with WebGL, which jsdom has not: the screens around it are what is tested here
vi.mock('../src/globe/GlobeView', () => ({ GlobeView: () => null, getGlobe: () => null }))

import App from '../src/App'
import { useStore } from '../src/store'
import { inUse } from '../src/modelNames'
import { endSentence, platformPlace } from '../src/platformState'
import { ModelPicker } from '../src/ui/ModelPicker'
import { LiveEvents, liveEvents } from './live'
import { serve, TEST_PLATFORM } from './server'

const INITIAL = useStore.getState()
const OID = 'kairos-pay'
const COMMONS = { commons: 'orrery-commons', collection: 'c', graph: 'g', manifest: null, last: null }
// An administrator sees the readiness and connection details.
const UP = { ok: true, url: 'http://127.0.0.1:7101', version: '0.10', agent: { ready: true, provider: 'vertex', model: 'model-x' }, commons: COMMONS, configures: true }
const DOWN = { ok: false, url: 'http://127.0.0.1:7101', error: '[WinError 10061] No connection could be made', agent: null, commons: COMMONS, configures: true }
const PROFILE = {
  summary: 'Payments for small merchants', kind: 'payment provider', roles: ['service provider'], protects: [],
  operates: [], maintains: [], can_verify: [{ target: 'pendle', what: 'payout recipients' }],
  sharing: { default_tlp: 'AMBER', approval: 'a member approves', auto_publish_green: false, confidential_terms: [] },
  remediation_targets: {}, at: '2026-10-15T00:00:00Z',
}

beforeEach(() => {
  useStore.setState(INITIAL, true)
  liveEvents()
})

type Route = (scripted: () => Promise<any>) => unknown
/** The scripted server (test/server.ts), with these requests ("METHOD /path") answered as given (from what the
 *  scripted server answers, when a route asks for it). */
function also(routes: Record<string, Route>) {
  const scripted = globalThis.fetch as typeof fetch
  vi.stubGlobal('fetch', async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = new URL(String(input), 'http://orrery.test')
    const route = routes[`${(init?.method ?? 'GET').toUpperCase()} ${url.pathname}`]
    if (!route) return scripted(input, init)
    const b = await route(() => scripted(input, init).then((r) => r.json()))
    return { ok: true, status: 200, statusText: 'OK', json: async () => b } as Response
  })
}

async function start() {
  render(<App />)
  await waitFor(() => expect(useStore.getState().bundle?.meta.id).toBe(OID))
  expect(LiveEvents.open.map((stream) => stream.url)).toContain('/api/stream?backend_events=1')
}
const chip = () => document.querySelector('.chip-wrap .chip') as HTMLElement

describe('How the open page reports the backend', () => {
  it('shows record publication without retired skill or tool registration notices', async () => {
    serve()
    const commons = { ...COMMONS, manifest: { records: 3, nodes: 3, edges: 0,
      skills: ['retired-component-copy'], updated: '2026-11-14T03:34:56Z' },
      last: { errors: [], tools: { ok: false, again: true, message: 'Retired app-tool registration notice' } } }
    also({ 'GET /api/meta': async (s) => ({ ...(await s()), backend: { ...UP, commons } }) })
    await start()
    await waitFor(() => expect(chip().textContent).toContain('3 shared'))
    expect(chip().textContent).not.toContain('tools connecting')
    expect(chip().title).not.toContain('Retired app-tool')
    expect(chip().title).not.toContain('retired-component-copy')
    fireEvent.click(screen.getByRole('button', { name: /^Sources/ }))
    const drawer = document.querySelector('.modal') as HTMLElement
    expect(drawer.textContent).toContain('3 records published')
    expect(drawer.textContent).not.toContain('retired-component-copy')
    expect(drawer.textContent).toContain('3 nodes, 0 edges')
  })

  it('uses the successful model check even when the last readiness read said the agent could not answer', async () => {
    serve()
    const agent = { ...UP.agent, name: 'Model X', ready: false, problem: 'The earlier check timed out' }
    useStore.getState().set({ platformHealth: { ...UP, agent } })
    also({
      'GET /api/models': () => ({
        current: { ...agent, pinned: false }, ready: false, problem: agent.problem, allowed: null,
        providers: { vertex: { models: ['model-x', 'model-y'] } }, models: { names: {}, providers: {} }, checks: {},
      }),
      'PUT /api/models': () => ({
        current: { provider: 'vertex', model: 'model-y', name: 'Model Y', source: 'person', pinned: false },
        check: { ok: true, seconds: 0.2, at: '2026-11-16T00:00:00Z' },
      }),
    })
    render(<ModelPicker onClose={() => {}} />)
    expect(await screen.findByText(/Your agent cannot answer/)).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'model-y' }))
    await waitFor(() => expect(useStore.getState().platformHealth?.agent).toMatchObject({ model: 'model-y', ready: true }))
    expect(inUse(useStore.getState().platformHealth?.agent)).toContain('Model Y')
    expect(screen.queryByText(/Your agent cannot answer/)).toBeNull()
  })


  it('the top bar follows the backend stopping and answering again, without a reload', async () => {
    const sys = { now: UP as any }
    serve()
    also({ 'GET /api/meta': async (s) => ({ ...(await s()), backend: sys.now }) })
    await start()
    await waitFor(() => expect(chip().textContent).toContain('model-x'))
    sys.now = DOWN
    await LiveEvents.send('backend', { type: 'backend', phase: 'health', ok: false, error: DOWN.error })
    await waitFor(() => expect(chip().textContent).toContain('offline'))
    expect(chip().title).toContain('10061')
    sys.now = UP
    await LiveEvents.send('backend', { type: 'backend', phase: 'health', ok: true, error: null })
    await waitFor(() => expect(chip().textContent).toContain('model-x'))
  })

  it('shows a slow response while keeping the model available', async () => {
    const sys = { now: UP as any }
    serve()
    also({ 'GET /api/meta': async (s) => ({ ...(await s()), backend: sys.now }) })
    await start()
    await waitFor(() => expect(chip().textContent).toContain('model-x'))
    sys.now = { ...UP, state: 'slow', seconds: 7.3, looks: 1 }
    await LiveEvents.send('backend', { type: 'backend', phase: 'health', ok: true, state: 'slow', error: null })
    await waitFor(() => expect(chip().textContent).toContain('slow to answer'))
    expect(chip().textContent).toContain('model-x')
    expect(chip().textContent).not.toContain('offline')
    expect(chip().title).toContain(`${TEST_PLATFORM} is slow to answer: its health check took 7.3 s`)
  })

  it('says whether the backend is offline, does not answer, or is not healthy, with why', async () => {
    const sys = { now: UP as any }
    serve()
    also({ 'GET /api/meta': async (s) => ({ ...(await s()), backend: sys.now }) })
    await start()
    await waitFor(() => expect(chip().textContent).toContain('model-x'))
    const down = [
      ['offline', 'no connection (looked at twice): [WinError 10061] No connection could be made', 'offline'],
      ['unanswered', 'no answer to its health check within 10 s, looked at twice: it runs (the connection was taken) but is busy or stuck', 'not answering'],
      ['failing', 'it answers that it is not healthy (HTTP 503): the database file runtime.db was removed', 'not healthy'],
    ]
    for (const [state, error, word] of down) {
      sys.now = { ...DOWN, state, error }
      await LiveEvents.send('backend', { type: 'backend', phase: 'health', ok: false, state, error })
      await waitFor(() => expect(chip().textContent).toContain(`${TEST_PLATFORM} ${word}`))
      expect(chip().title).toContain(`${TEST_PLATFORM} ${word}: ${error}`)
    }
  })

  it('says when the backend started and what it is doing, before it serves and once it answers', async () => {
    const sys = { now: UP as any }
    serve()
    also({ 'GET /api/meta': async (s) => ({ ...(await s()), backend: sys.now }) })
    await start()
    await waitFor(() => expect(chip().textContent).toContain('model-x'))
    const since = { started: 1792662067 } // 2026-10-22T09:41:07Z
    sys.now = { ...DOWN, ...since, error: undefined, state: 'starting', phases: ['applying data steps'] }
    await LiveEvents.send('backend', { type: 'backend', phase: 'health', ok: false, state: 'starting', error: null })
    await waitFor(() => expect(chip().textContent).toContain(`${TEST_PLATFORM} starting`))
    expect(chip().textContent).not.toContain('offline')
    expect(chip().title).toContain(`${TEST_PLATFORM} is starting (since 2026-10-22 09:41 UTC: applying data steps): it takes requests once it serves`)
    sys.now = { ...UP, ...since, state: 'starting', phases: ['loading detection'] }
    await LiveEvents.send('backend', { type: 'backend', phase: 'health', ok: true, state: 'starting', error: null })
    await waitFor(() => expect(chip().textContent).toContain('model-x'))
    expect(chip().textContent).toContain('starting')
    expect(chip().title).toContain(`${TEST_PLATFORM} is starting (since 2026-10-22 09:41 UTC: loading detection): it answers`)
  })

  it('shows connection details only to whoever configures the backend: a member reads plain words', async () => {
    const manifest = { records: 3, nodes: 5, edges: 2, skills: ['orrery-triage'], updated: '2026-11-14T03:34:56Z' }
    const commons = { ...COMMONS, commons: 'orrery-commons', collection: 'orrery-records', graph: 'orrery-graph', manifest }
    // what the server sends a member (identity.health_for, commons_for): no address, error, tokens or names
    const plain = { manifest: { records: 3, updated: '2026-11-14T03:34:56Z' }, last: null }
    const { url: _url, ...up } = UP
    const sys = { now: { ...up, commons: plain, configures: false } as any }
    serve()
    also({ 'GET /api/meta': async (s) => ({ ...(await s()), backend: sys.now }) })
    await start()
    await waitFor(() => expect(chip().textContent).toContain('3 shared'))
    const connection = ['127.0.0.1:7101', 'tokens:', 'orrery-commons', 'orrery-records', 'orrery-graph', 'orrery-triage',
      'RAG', 'MCP', '10061', 'namespace']
    const member = () => {
      expect(chip().title).toContain('your model model-x')
      expect(chip().title).toContain('3 records, each shared only with the members allowed to read it')
      fireEvent.click(screen.getByRole('button', { name: /^Sources/ }))
      const drawer = document.querySelector('.modal') as HTMLElement
      expect(drawer.textContent).toContain('3 records Orrery published')
      // when they last changed, in Orrery's words for a time (decided.utc), not as it is stored
      expect(drawer.textContent).toContain('updated 2026-11-14 03:34 UTC')
      expect(chip().title).toContain('last change 2026-11-14 03:34 UTC')
      for (const said of [chip().title, drawer.textContent ?? '']) for (const x of connection) expect(said).not.toContain(x)
      fireEvent.click(within(drawer).getByRole('button', { name: /Close the sources/ }))
    }
    member()
    // what publishing does now, without what it names (identity.backend_event_for)
    await LiveEvents.send('backend', { type: 'backend', phase: 'sync' })
    await waitFor(() => expect(chip().textContent).toContain('syncing'))
    member()
    // a publication that failed: that it failed and is tried again, without why
    await LiveEvents.send('backend', { type: 'backend', phase: 'sync-done', report: { failed: true, tools: { ok: true } } })
    await waitFor(() => expect(chip().textContent).toContain('shared records not updated · retrying'))
    expect(chip().title).toContain('The shared records could not be updated. Orrery tries again every minute')
    member()
    const { url: _down, error: _error, ...down } = DOWN
    sys.now = { ...down, commons: plain, configures: false }
    await LiveEvents.send('backend', { type: 'backend', phase: 'health', ok: false })
    await waitFor(() => expect(chip().textContent).toContain('offline'))
    expect(chip().title).toContain(`${TEST_PLATFORM} offline. Orrery looks again every 10 seconds.`)
    expect(chip().title).not.toContain('10061')
    // whoever configures it reads them all
    sys.now = { ...UP, auth: { mode: 'user' }, commons, configures: true }
    await LiveEvents.send('backend', { type: 'backend', phase: 'health', ok: true, error: null })
    await waitFor(() => expect(chip().title).toContain(`${TEST_PLATFORM} http://127.0.0.1:7101 0.10`))
    expect(chip().title).toContain('tokens: user')
    expect(chip().title).toContain('RAG collection orrery-records')
    const why = `${TEST_PLATFORM} did not answer at http://127.0.0.1:7101: nothing was published`
    await LiveEvents.send('backend', { type: 'backend', phase: 'sync-done', report: { failed: true, errors: [why], tools: { ok: true } } })
    await waitFor(() => expect(chip().title).toContain(why))
    expect(chip().textContent).toContain('shared records not updated · retrying')
  })

  it('says why the model is not known, never a bare question mark', async () => {
    serve()
    also({ 'GET /api/meta': async (s) => ({ ...(await s()), backend: { ...UP, agent: null } }) })
    await start()
    await waitFor(() => expect(chip().textContent).toContain('model not known'))
    expect(chip().textContent).not.toContain('?')
    expect(chip().title).toMatch(/did not say which model your agent uses/)
  })

  it('a draft that waits says what it waits for by the configured name, and why, in Sharing drafts', async () => {
    serve()
    also({ 'GET /api/meta': async (s) => ({ ...(await s()), platform: { name: 'Team platform' } }) })
    const waiting = { id: 'w1', at: '2026-10-22T01:54:12Z', ts: 0, status: 'waiting', draft: null, key: 'need:n-pendle',
      waiting: `${TEST_PLATFORM} does not answer: [WinError 10061]: your agent drafts it once ${TEST_PLATFORM} answers again`,
      trigger: { kind: 'need', need: 'n-pendle', target: 'pendle', question: 'Who receives the payouts?' } }
    also({ [`GET /api/orgs/${OID}/shares`]: async (s) => ({ items: [waiting, ...(await s()).items] }) })
    await start()
    fireEvent.click(screen.getByRole('tab', { name: /^Share/ }))
    const card = await waitFor(() => document.getElementById('share-w1') as HTMLElement)
    expect(within(card).getByText('waits for Team platform')).toBeTruthy()
    expect(within(card).queryByText(/waits for the agent/)).toBeNull()
    expect(within(card).getByText(new RegExp(`your agent drafts it once ${TEST_PLATFORM} answers again`))).toBeTruthy()
  })

  it('the profile explains a pending directory publication', async () => {
    serve()
    const why = 'Team platform did not answer. Orrery will retry publication'
    also({
      [`GET /api/orgs/${OID}/profile`]: () => ({ profile: PROFILE, draft: null, replaced_in_shares: [],
        directory: { tlp: 'GREEN', published: true, name: 'Kairos Pay', modules: [{ target: 'pendle', name: 'payout recipients' }],
          methods: [], publicationWait: why } }),
      [`GET /api/orgs/${OID}/external-model`]: () => ({}),
    })
    await start()
    fireEvent.click(screen.getByRole('button', { name: /^Profile/ }))
    expect((await screen.findByText(/Directory publication is pending/)).textContent).toContain(why)
  })

  it('shows the startup retry while the request waits', async () => {
    serve()
    await start()
    const message =
      `${TEST_PLATFORM} is starting (since 09:41:07 UTC): preparing what would be shared did not answer in time (timed out), so Orrery asks again in 5 s`
    await LiveEvents.send('backend', { type: 'backend', phase: 'again', org: OID, message })
    await waitFor(() => expect(document.querySelector('.toasts')?.textContent).toContain(message))
    expect(document.querySelector('.toasts .toast.warn')?.textContent).toContain(`${TEST_PLATFORM} is starting`)
  })
})

describe('What changes elsewhere reaches the open page', () => {
  it('a read of the organization’s evidence by its auditor is counted again at once, without a reload', async () => {
    const srv = serve()
    await start()
    const fetched = (path: string) => srv.calls.filter((c) => c.method === 'GET' && c.path === path).length
    await waitFor(() => expect(fetched(`/api/orgs/${OID}/relationships`)).toBeGreaterThan(0))
    const [relations, work] = [fetched(`/api/orgs/${OID}/relationships`), fetched(`/api/orgs/${OID}/work`)]
    await LiveEvents.send('evidence-read', { type: 'evidence-read', org: OID, relationship: 'larkspur-thornbury-engagement' })
    await waitFor(() => expect(fetched(`/api/orgs/${OID}/relationships`)).toBe(relations + 1))
    expect(fetched(`/api/orgs/${OID}/work`)).toBe(work + 1)
  })
})

it('the account menu uses the location reported by the Gateway', () => {
  expect(platformPlace({ ok: true, url: 'http://127.0.0.1:7101', local: true })).toBe('on this PC')
  expect(platformPlace({ ok: true, url: 'http://127.0.0.1:17103', local: false })).toBe('hosted')
  expect(platformPlace({ ok: false, url: 'https://platform.example.org', local: false, state: 'offline' })).toBe('hosted')
  // until it has said, nothing is said of it
  expect(platformPlace({ ok: false, url: 'http://127.0.0.1:7101', local: null, state: 'offline' })).toBe('')
  expect(platformPlace(null)).toBe('')
})

it('uses one full stop for readiness messages to the member and administrator', () => {
  // The backend can include punctuation in the member's message and omit it from the administrator's.
  expect(endSentence('The model Qwen3.8 27B Q8_0 is not ready yet; your administrator sets it up.'))
    .toBe('The model Qwen3.8 27B Q8_0 is not ready yet; your administrator sets it up.')
  expect(endSentence('ollama:qwen3.8:27b-q8_0 is not installed: run ollama pull qwen3.8:27b-q8_0'))
    .toBe('ollama:qwen3.8:27b-q8_0 is not installed: run ollama pull qwen3.8:27b-q8_0.')
})

it('on the lab’s trial server the account menu says hosted, its Gateway and this page both on loopback', async () => {
  // inside the server the Gateway is 127.0.0.1:17103, and the page is reached on 127.0.0.1 through a forwarder
  serve({ hosted: true })
  expect(window.location.hostname).toBe('localhost')
  render(<App />)
  await screen.findByText(/sharing drafts are ready — review in Share/)
  fireEvent.click(screen.getByRole('button', { name: /Ana Member/ }))
  expect(await screen.findByText(`${TEST_PLATFORM} 0.10.20 · hosted`)).toBeTruthy()
  expect(screen.queryByText(/on this PC/)).toBeNull()
})
