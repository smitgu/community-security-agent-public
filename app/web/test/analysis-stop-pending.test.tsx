import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { beforeEach, expect, it, vi } from 'vitest'

// jsdom cannot draw the map; the actual app and analysis controls remain mounted.
vi.mock('../src/globe/GlobeView', () => ({ GlobeView: () => null, getGlobe: () => null }))

import App from '../src/App'
import { Hero } from '../src/ui/Hero'
import { useStore } from '../src/store'
import { LiveEvents, liveEvents } from './live'
import { serve, TEST_PLATFORM } from './server'

const INITIAL = useStore.getState()
const OID = 'kairos-pay'
const ORG = `/api/orgs/${OID}`
const STOP = `${ORG}/analyze/stop`
const PENDING = `Stop was requested, but ${TEST_PLATFORM} has not confirmed that the task ended. Press Stop again.`
const DONE = 'The task stopped before its answer finished.'

beforeEach(() => {
  useStore.setState(INITIAL, true)
  liveEvents()
  vi.stubGlobal('matchMedia', (media: string) => ({ matches: false, media, addEventListener() {}, removeEventListener() {} }))
})

function analysisServer(pending: boolean) {
  const ordinary = serve()
  const original = globalThis.fetch
  const requests: { method: string; path: string }[] = []
  let stopped = false, attempts = 0
  let previous: unknown
  vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const path = new URL(String(input), 'http://orrery.test').pathname
    const method = (init?.method ?? 'GET').toUpperCase()
    requests.push({ method, path })
    const reply = (body: unknown) => ({ ok: true, status: 200, json: async () => body }) as Response
    if (method === 'GET' && path === ORG) {
      const base = await (await original(input, init)).json()
      previous ??= structuredClone(base.triage)
      return reply({ ...base, job: stopped ? 'error' : 'running', jobStopPending: !stopped && pending,
        jobError: stopped ? DONE : pending ? PENDING : null,
        jobTaskId: stopped ? null : 'task-analysis-42', jobContextId: stopped ? null : 'context-analysis-42' })
    }
    if (method === 'POST' && path === STOP) {
      attempts++
      if (attempts === 1) return reply({ stopped: false, pending: true, failed: true, task_id: 'task-analysis-42', reason: PENDING })
      stopped = true
      return reply({ stopped: true, pending: false, state: 'canceled', task_id: 'task-analysis-42' })
    }
    return original(input, init)
  }))
  return { requests, ordinary, previous: () => previous, attempts: () => attempts, pending: () => { pending = true } }
}

const postCount = (requests: { method: string; path: string }[], path: string) =>
  requests.filter(r => r.method === 'POST' && r.path === path).length

async function openWorkspace() {
  fireEvent.click(screen.getByTitle('Add documents to the organization you act for, then analyze again'))
  return (await screen.findByText(/private workspace/)).closest('.modal') as HTMLElement
}

it('keeps Stop and the completed analysis after a reload while another analysis awaits its Stop acknowledgement', async () => {
  const srv = analysisServer(true)
  const app = render(<App />)
  await waitFor(() => expect(useStore.getState().bundle?.meta.id).toBe(OID))
  expect(useStore.getState().bundle?.triage).toEqual(srv.previous())
  expect(document.querySelector('.progress')?.textContent).toContain(PENDING)
  expect(screen.getByRole('button', { name: 'Stop' })).toHaveProperty('disabled', false)
  expect(document.querySelector('.progress')?.textContent).not.toMatch(/no output yet|reading the work so far/)

  const workspace = await openWorkspace()
  const analyze = within(workspace).getByRole('button', { name: 'Analyze the stored documents' })
  expect(analyze).toHaveProperty('disabled', true)
  fireEvent.click(analyze)
  expect(postCount(srv.requests, `${ORG}/analyze`)).toBe(0)
  expect(useStore.getState().bundle?.triage).toEqual(srv.previous())

  // Hero also owns a retry action when it is mounted; the same pending state guards that component.
  app.unmount()
  render(<Hero />)
  const retry = screen.getByRole('button', { name: 'Retry the analysis' })
  expect(retry).toHaveProperty('disabled', true)
  fireEvent.click(retry)
  expect(postCount(srv.requests, `${ORG}/analyze`)).toBe(0)
  expect(srv.ordinary.unknown).toEqual([])
})

it('keeps an ended reader retryable until the same analysis receives a terminal Stop acknowledgement and organization read', async () => {
  const srv = analysisServer(false)
  render(<App />)
  await waitFor(() => expect(useStore.getState().bundle?.meta.id).toBe(OID))
  expect(await screen.findByRole('button', { name: 'Stop' })).toBeTruthy()
  srv.pending()
  await LiveEvents.send('progress', { org: OID, step: 'error', ts: Date.now() / 1000,
    error: PENDING, code: 'interrupted', stop_pending: true, task_id: 'task-analysis-42', context_id: 'context-analysis-42' })
  expect(useStore.getState().analyzing).toBe(true)
  expect(document.querySelector('.progress')?.textContent).toContain(PENDING)
  expect(screen.getByRole('button', { name: 'Stop' })).toHaveProperty('disabled', false)
  expect(useStore.getState().bundle?.triage).toEqual(srv.previous())

  fireEvent.click(screen.getByRole('button', { name: 'Stop' }))
  await waitFor(() => expect(srv.attempts()).toBe(1))
  await waitFor(() => expect(screen.getByRole('button', { name: 'Stop' })).toHaveProperty('disabled', false))
  expect(useStore.getState().analyzing).toBe(true)
  expect(screen.queryByText('Analysis stopped')).toBeNull()
  const workspace = await openWorkspace()
  expect(within(workspace).getByRole('button', { name: 'Analyze the stored documents' })).toHaveProperty('disabled', true)
  act(() => useStore.getState().set({ diveOpen: false }))

  fireEvent.click(screen.getByRole('button', { name: 'Stop' }))
  await waitFor(() => expect(useStore.getState().analyzing).toBe(false))
  expect(srv.attempts()).toBe(2)
  const lastStop = srv.requests.map(r => `${r.method} ${r.path}`).lastIndexOf(`POST ${STOP}`)
  expect(srv.requests.slice(lastStop + 1)).toContainEqual({ method: 'GET', path: ORG })
  expect(screen.queryByRole('button', { name: 'Stop' })).toBeNull()
  expect(useStore.getState().bundle?.triage).toEqual(srv.previous())
  const after = await openWorkspace()
  expect(within(after).getByRole('button', { name: 'Analyze the stored documents' })).toHaveProperty('disabled', false)
  expect(postCount(srv.requests, `${ORG}/analyze`)).toBe(0)
  expect(srv.ordinary.unknown).toEqual([])
})

it('keeps the notification for an ordinary analysis error', async () => {
  const srv = analysisServer(false)
  render(<App />)
  await waitFor(() => expect(useStore.getState().bundle?.meta.id).toBe(OID))
  const ordinary = 'The analysis service did not answer.'
  await LiveEvents.send('progress', { org: OID, step: 'error', ts: Date.now() / 1000,
    error: ordinary, code: 'executor_unavailable', stop_pending: false })
  const notice = `Analysis not completed: ${ordinary}`
  expect(useStore.getState().toast.some(t => t.text === notice && t.tone === 'bad')).toBe(true)
  expect(screen.getByText(notice)).toBeTruthy()
  expect(useStore.getState().analyzing).toBe(false)
  expect(screen.queryByRole('button', { name: 'Stop' })).toBeNull()
  expect(useStore.getState().bundle?.triage).toEqual(srv.previous())
  expect(srv.ordinary.unknown).toEqual([])
})

it('keeps a pending live Stop reason inline without a duplicate notification', async () => {
  const srv = analysisServer(false)
  srv.pending()
  render(<App />)
  await waitFor(() => expect(useStore.getState().bundle?.meta.id).toBe(OID))
  expect(await screen.findByRole('button', { name: 'Stop' })).toBeTruthy()
  await LiveEvents.send('progress', { org: OID, step: 'error', ts: Date.now() / 1000,
    error: PENDING, code: 'interrupted', stop_pending: true, task_id: 'task-analysis-42', context_id: 'context-analysis-42' })
  expect(useStore.getState().analyzing).toBe(true)
  expect(document.querySelector('.progress')?.textContent).toContain(PENDING)
  expect(screen.getByRole('button', { name: 'Stop' })).toHaveProperty('disabled', false)
  expect(useStore.getState().toast.filter(t => t.text.includes(PENDING))).toHaveLength(0)
  expect(useStore.getState().bundle?.triage).toEqual(srv.previous())
  expect(postCount(srv.requests, STOP)).toBe(0)
  expect(postCount(srv.requests, `${ORG}/analyze`)).toBe(0)
  expect(srv.ordinary.unknown).toEqual([])
})
