import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

// the globe draws with WebGL, which jsdom has not: the screens around it are what is tested here
vi.mock('../src/globe/GlobeView', () => ({ GlobeView: () => null, getGlobe: () => null }))

import App from '../src/App'
import { useStore } from '../src/store'
import { serve, TEST_PLATFORM } from './server'
import type { OptionalModel } from '../src/ui/OptionalModels'

const INITIAL = useStore.getState()
const OID = 'kairos-pay'
const PROFILE = {
  summary: 'Payments for small merchants', kind: 'payment provider', roles: ['service provider'], protects: [],
  operates: [], maintains: [], can_verify: [],
  sharing: { default_tlp: 'AMBER', approval: 'a member approves', auto_publish_green: false, confidential_terms: [] },
  remediation_targets: {}, at: '2026-10-15T00:00:00Z',
}
const NAMES: OptionalModel = {
  id: 'name-detection', name: 'Name detection', state: 'not_added', offer: 'settings', can_add: true,
  what: 'Finds the names of people, organizations and places.',
  note: 'It misses some names and can reduce accuracy.',
  used_by: 'Required by this installation’s privacy setting.',
  line: `Until it is added, ${TEST_PLATFORM} does not send requests that your privacy setting says must have names replaced.`,
}
const SEARCH: OptionalModel = {
  id: 'document-search', name: 'Document search', state: 'not_added', offer: 'here', can_add: true,
  what: 'Indexes your documents and chats so the agent can find passages by meaning.',
  used_by: 'Used for new search collections.',
  line: 'Document search is not added, so documents and chats cannot be indexed or searched.',
}
const PAGES = {
  'name-detection': 'https://platform.example.test/user/?open=optional-models&model=name-detection',
  'document-search': 'https://platform.example.test/user/?open=optional-models&model=document-search',
}

beforeEach(() => {
  useStore.setState(INITIAL, true)
})

async function profile(models: OptionalModel[], answers: OptionalModel[] = []) {
  serve()
  const asked: string[] = []
  const scripted = globalThis.fetch as typeof fetch
  vi.stubGlobal('fetch', async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = new URL(String(input), 'http://orrery.test')
    const body = (b: unknown) => ({ ok: true, status: 200, statusText: 'OK', json: async () => b }) as Response
    if (url.pathname === `/api/orgs/${OID}/profile`)
      return body({ profile: PROFILE, draft: null, directory: null, replaced_in_shares: [] })
    if (url.pathname === `/api/orgs/${OID}/external-model`)
      return body({ panel: 'http://127.0.0.1:7200/bff/oidc/login', terms: 3, admin: false, settings: null,
        minimum: 'standard', optional_model_pages: PAGES,
        readiness: { ready: true, pseudonymization: { preset: 'off', decided_by: 'installation' },
          optional_models: { models } } })
    if (url.pathname === `/api/orgs/${OID}/optional-models/document-search`) {
      asked.push(init?.method ?? 'GET')
      const index = models.findIndex(model => model.id === SEARCH.id)
      const next = answers.shift() ?? models[index]
      models = models.map(model => model.id === next.id ? next : model)
      return body(next)
    }
    return scripted(input, init)
  })
  render(<App />)
  await waitFor(() => expect(useStore.getState().bundle?.meta.id).toBe(OID))
  fireEvent.click(screen.getByRole('button', { name: /^Profile/ }))
  await screen.findByText(/confidential terms derived from the files/)
  return asked
}

describe('Optional models in the profile', () => {
  it('shows the registry’s words and the right action for each supported model', async () => {
    await profile([NAMES, SEARCH, { ...SEARCH, id: 'speech-to-text', name: 'Speech to text' }])
    expect(screen.getByText(NAMES.what)).toBeTruthy()
    expect(screen.getByText(NAMES.note!)).toBeTruthy()
    expect(screen.getByText(NAMES.used_by!)).toBeTruthy()
    expect(screen.getByText(NAMES.line!)).toBeTruthy()
    expect(screen.getByRole('link', { name: 'Open Optional models' }).getAttribute('href')).toBe(PAGES['name-detection'])
    expect(screen.getByRole('button', { name: 'Add document search' })).toBeTruthy()
    expect(screen.queryByText('Speech to text')).toBeNull()
  })

  it('adds document search and follows installation progress through checking to Added', async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true })
    try {
      const adding = { ...SEARCH, state: 'adding' as const, line: null,
        progress: { done: 120e6, total: 274e6, said: 'Downloading: 120 of 274 MB' } }
      const checking = { ...adding, progress: { done: 274e6, total: 274e6, said: 'Checking what was downloaded...' } }
      const asked = await profile([SEARCH], [adding, checking, { ...SEARCH, state: 'added', line: null }])
      fireEvent.click(screen.getByRole('button', { name: 'Add document search' }))
      expect((await screen.findByRole('progressbar')).getAttribute('aria-label')).toBe('Document search download')
      expect(screen.getByText(adding.progress.said)).toBeTruthy()
      await vi.advanceTimersByTimeAsync(1600)
      await screen.findByText(checking.progress.said)
      await vi.advanceTimersByTimeAsync(1600)
      expect(await screen.findByText('Added', { exact: true })).toBeTruthy()
      expect(asked).toEqual(['POST', 'GET', 'GET'])
    } finally {
      vi.useRealTimers()
    }
  })

  it('shows a failure once, offers retry, and links an update to Settings', async () => {
    const problem = 'Document search could not be added: the download stopped. Try again.'
    await profile([{ ...SEARCH, state: 'failed', problem }, { ...NAMES, state: 'update' }])
    expect(screen.getAllByText(problem)).toHaveLength(1)
    expect(screen.getByRole('button', { name: 'Try adding document search again' })).toBeTruthy()
    expect(screen.getByText('Update available')).toBeTruthy()
    expect(screen.getByRole('link', { name: 'Open Optional models' })).toBeTruthy()
  })

  it('leaves additions to the administrator when the backend requires it', async () => {
    const line = 'Document search is not set up here; your administrator sets it up.'
    await profile([{ ...SEARCH, can_add: false, line }, { ...NAMES, state: 'added', line: null, can_add: false }])
    expect(screen.getByText(line)).toBeTruthy()
    expect(screen.queryByRole('button', { name: 'Add document search' })).toBeNull()
    expect(screen.queryByRole('link', { name: 'Open Optional models' })).toBeNull()
  })
})

describe('A share prepared without name detection', () => {
  it('shows the backend’s warning beside what was replaced, and Approve stays possible', async () => {
    const { OutgoingPreview } = await import('../src/ui/Outgoing')
    const warning = 'Names were not looked for: name detection is not installed, so the names of people, organizations '
      + 'and places stay as written. Read the text before it leaves.'
    const note = `${TEST_PLATFORM} prepared it.`
    vi.stubGlobal('fetch', async () => ({ ok: true, status: 200, statusText: 'OK', json: async () => ({
      tlp: 'GREEN', prepared_as: 'GREEN', view: { title: 'Outflow', summary: 'Ana Silva saw it.', commitments: [] },
      replacements: [], kinds: [], engine: TEST_PLATFORM, note, digest: 'dg-1', warning }) }) as Response)
    const ready = vi.fn()
    render(<OutgoingPreview oid={OID} sid="s1" version="1" keep={[]} onKeep={() => {}} onReady={ready} />)
    expect((await screen.findByRole('status')).textContent).toBe(warning)
    expect(screen.getByText(note)).toBeTruthy()
    await waitFor(() => expect(ready).toHaveBeenCalledWith(expect.objectContaining({ digest: 'dg-1', warning })))
  })
})
