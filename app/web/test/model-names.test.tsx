import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

// the globe draws with WebGL, which jsdom has not: the screens around it are what is tested here
vi.mock('../src/globe/GlobeView', () => ({ GlobeView: () => null, getGlobe: () => null }))

import App from '../src/App'
import { byText } from '../src/decided'
import { inUse, modelName } from '../src/modelNames'
import { useStore } from '../src/store'
import { modelText } from '../src/ui/admin/read'
import { versionKey } from '../src/ui/race/derive'
import { LiveEvents, liveEvents } from './live'
import { RESOLVED, serve, TEST_PLATFORM } from './server'

const INITIAL = useStore.getState()
const OID = 'kairos-pay'
const RECORD_PREFIX = 'archive[1]:'
// Models and their display names reported by the connected backend.
const MODELS = {
  available: ['vertex:gemini-3.5-flash::global', 'ollama:qwen3.8:27b-q8_0'],
  names: { 'vertex:gemini-3.5-flash::global': 'Gemini 3.5 Flash', 'ollama:qwen3.8:27b-q8_0': 'Qwen3.8 27B Q8_0' },
  providers: { vertex: 'Google Cloud', ollama: 'Self-hosted' },
}
const AGENT = { ready: true, provider: 'vertex', model: 'gemini-3.5-flash::global', name: 'Gemini 3.5 Flash', source: 'person', models: MODELS }
const COMMONS = { commons: 'orrery-commons', collection: 'c', graph: 'g', manifest: null, last: null }

beforeEach(() => {
  useStore.setState(INITIAL, true)
  liveEvents()
})

/** The scripted server (test/server.ts), with these requests ("METHOD /path") answered as given. */
function also(routes: Record<string, (scripted: () => Promise<any>) => unknown>) {
  const scripted = globalThis.fetch as typeof fetch
  vi.stubGlobal('fetch', async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = new URL(String(input), 'http://orrery.test')
    const route = routes[`${(init?.method ?? 'GET').toUpperCase()} ${url.pathname}`]
    if (!route) return scripted(input, init)
    const b = await route(() => scripted(input, init).then((r) => r.json()))
    return { ok: true, status: 200, statusText: 'OK', json: async () => b } as Response
  })
}

function catalog(configures: boolean) {
  return {
    current: { provider: 'vertex', model: 'gemini-3.5-flash::global', name: 'Gemini 3.5 Flash', source: 'person', pinned: false, note: null },
    allowed: ['vertex:*', 'ollama:qwen3.8:27b-q8_0'], ready: true, problem: null, checks: {},
    providers: { vertex: { models: ['gemini-3.5-flash::global'] }, ollama: { models: ['qwen3.8:27b-q8_0'] } },
    models: { names: MODELS.names, providers: MODELS.providers }, configures,
  }
}

async function openPicker(configures: boolean) {
  serve()
  also({
    'GET /api/meta': async (s) => ({ ...(await s()), backend: { ok: true, url: 'http://127.0.0.1:7101', version: '0.10.21', agent: AGENT, commons: COMMONS } }),
    'GET /api/models': async () => catalog(configures),
  })
  render(<App />)
  await waitFor(() => expect(useStore.getState().bundle?.meta.id).toBe(OID))
  const chip = document.querySelector('.chip-wrap .chip') as HTMLElement
  await waitFor(() => expect(chip.textContent).toContain('Gemini 3.5 Flash'))
  fireEvent.click(chip)
  return { chip, picker: await waitFor(() => document.querySelector('.model-pop') as HTMLElement) }
}

describe('Model and provider names', () => {
  it('uses the catalog names for recorded models, the current model and the agent that decided', () => {
    useStore.setState({ platformHealth: { ok: true, agent: AGENT } as any,
      installation: { platform: { name: TEST_PLATFORM, modelRecordPrefix: RECORD_PREFIX } } })
    // what Orrery records of a call: it said "qwen3.8:27b-q8_0" under a chat answer and an incident's decision
    expect(modelName(`${RECORD_PREFIX}ollama:qwen3.8:27b-q8_0`)).toBe('Qwen3.8 27B Q8_0')
    expect(byText({ agent: 'orrery-triage', model: `${RECORD_PREFIX}ollama:qwen3.8:27b-q8_0` } as any)).toBe('the agent (Qwen3.8 27B Q8_0)')
    expect(inUse(AGENT)).toBe('Gemini 3.5 Flash (Google Cloud)')
    // A model absent from the catalog uses its ID without its provider and location.
    expect(modelName(`${RECORD_PREFIX}vertex:gemini-2.5-pro::us-central1`)).toBe('gemini-2.5-pro')
    const recordedDefault = `${RECORD_PREFIX}default:default`
    expect(modelName(recordedDefault)).toBe("the installation's default model")
    const defaultLabel = "the installation's default model (model name unavailable)"
    expect(modelText('default:qwen3.8:27b-q8_0')).toBe('default:qwen3.8:27b-q8_0')
    expect(modelText('default:default')).toBe(defaultLabel)
    expect(modelName(null)).toBe('')
  })

  it('the top bar and the picker say names to a member, and no id', async () => {
    const { chip, picker } = await openPicker(false)
    expect(chip.title).toContain('your model Gemini 3.5 Flash (Google Cloud)')
    expect(chip.title).not.toContain('vertex/')
    const text = picker.textContent ?? ''
    expect(text).toContain('In use: Gemini 3.5 Flash (Google Cloud)')
    expect(text).toContain('allows any Google Cloud model, Qwen3.8 27B Q8_0 (Self-hosted)')
    expect(within(picker).getByRole('button', { name: /Google Cloud/ })).toBeTruthy()
    expect(within(picker).getByText('Gemini 3.5 Flash')).toBeTruthy()
    for (const id of ['gemini-3.5-flash::global', 'vertex:', 'Vertex AI', 'Ollama (local)']) expect(text).not.toContain(id)
  })

  it('the person who configures models also sees each model’s ID', async () => {
    const { picker } = await openPicker(true)
    const row = within(picker).getByText('Gemini 3.5 Flash').closest('.mp-name') as HTMLElement
    expect(within(row).getByText('vertex:gemini-3.5-flash::global')).toBeTruthy()
    expect(screen.queryByText('Vertex AI')).toBeNull()
  })
})


it('keeps the whole recorded route when grouping comparison results', () => {
  const chosen = 'ollama:qwen3.8:27b-q8_0'
  expect(versionKey('method-1', chosen)).toBe(`method-1 · ${chosen}`)
  expect(versionKey('method-1', chosen)).not.toBe(versionKey('method-1', 'ollama:qwen3.8:27b'))
  expect(versionKey('method-1', chosen)).not.toBe(versionKey('method-2', chosen))
  expect(versionKey('method-1', 'vertex:gemini::region')).toBe('method-1 · vertex:gemini::region')
})


it('uses the installed prefix for earlier chat answers and incident decisions', async () => {
  let prefix: string | undefined = RECORD_PREFIX
  const oldModel = `${RECORD_PREFIX}ollama:qwen3.8:27b-q8_0`
  const called = serve({ platformName: TEST_PLATFORM, chats: {
    [`org:${OID}`]: [{ id: 'earlier-answer', question: 'Review the payout', answer: 'The record is ready.',
      status: 'done', llm: oldModel }],
  } })
  also({
    'GET /api/meta': async (scripted) => {
      const body = await scripted()
      return { ...body, platform: { ...body.platform, modelRecordPrefix: prefix },
        backend: { ...body.backend, agent: AGENT } }
    },
    [`GET /api/orgs/${OID}/incidents`]: () => ({ items: [{ ...RESOLVED, status: 'ready', llm: oldModel, seconds: 2 }],
      controls: null, drills: {} }),
  })
  render(<App />)
  await waitFor(() => expect(useStore.getState().bundle?.meta.id).toBe(OID))
  expect(useStore.getState().installation?.platform?.modelRecordPrefix).toBe(RECORD_PREFIX)
  fireEvent.click(screen.getByRole('button', { name: /Ask Orrery/ }))
  expect(await screen.findByText('Qwen3.8 27B Q8_0')).toBeTruthy()
  await waitFor(() => expect(useStore.getState().incidents?.items[0]?.id).toBe(RESOLVED.id))
  act(() => useStore.getState().set({ incidentOpen: RESOLVED.id }))
  expect(await screen.findByText(/decided in 2s · Qwen3.8 27B Q8_0/)).toBeTruthy()

  const reads = called.calls.filter((request) => request.path === '/api/meta').length
  prefix = undefined
  await LiveEvents.send('backend', { type: 'backend', phase: 'health' })
  expect(await screen.findByText('ollama:qwen3.8:27b-q8_0')).toBeTruthy()
  expect(screen.getByText(/decided in 2s · ollama:qwen3.8:27b-q8_0/)).toBeTruthy()
  expect(called.calls.filter((request) => request.path === '/api/meta')).toHaveLength(reads + 1)
})

it('leaves the whole canonical model portion intact when no prefix is configured', () => {
  useStore.setState({ platformHealth: { ok: true, agent: AGENT } as any })
  expect(modelName('ollama:qwen3.8:27b-q8_0')).toBe('Qwen3.8 27B Q8_0')
  expect(modelName(`${RECORD_PREFIX}ollama:qwen3.8:27b-q8_0`)).toBe('ollama:qwen3.8:27b-q8_0')
  expect(modelName('default:qwen:review:latest')).toBe('qwen:review:latest')
})
