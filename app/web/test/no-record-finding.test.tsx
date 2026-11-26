import { render, screen, waitFor } from '@testing-library/react'
import { beforeEach, expect, it, vi } from 'vitest'

vi.mock('../src/globe/GlobeView', () => ({ GlobeView: () => null, getGlobe: () => null }))

import { Detail } from '../src/ui/Detail'
import { useStore } from '../src/store'

const INITIAL = useStore.getState()

beforeEach(() => useStore.setState(INITIAL, true))

const RUNG1 = { level: 1, name: 'Public record', standard: '—', status: 'absent', refs: [] }

/** The finding's detail with the server's answers: its ladder and, for a record it names, the store's reply. */
function open(item_id: string, held: boolean) {
  const asked: string[] = []
  vi.stubGlobal('fetch', async (input: string) => {
    const path = new URL(input, 'http://orrery.test').pathname
    asked.push(path)
    if (path.startsWith('/api/items/'))
      return held
        ? ({ ok: true, status: 200, json: async () => ({ id: item_id, kind: 'advisory', provenance: { publisher: 'OSV', content_sha256: '0'.repeat(64), tlp: 'CLEAR' } }) } as Response)
        : ({ ok: false, status: 404, statusText: 'Not Found', json: async () => ({ detail: 'unknown item' }), text: async () => '{"detail":"unknown item"}' } as Response)
    const detail = item_id.startsWith('agent:') ? 'this finding rests on your files' : `${item_id} is no longer in the store`
    return { ok: true, status: 200, json: async () => ({ rungs: [{ ...RUNG1, detail }], entries: [] }) } as Response
  })
  const a = {
    id: 'A9', item_id, component_id: 'c', title: 'x402 facilitator failure semantics unknown', applicability: 'insufficient',
    priority: 'P3', merged: [], user_need: 0.5, general_importance: 0.5, because: [], evidence: [], unconfirmed: [], actions: [],
    decision: '', whom_to_ask: '',
  }
  useStore.setState({ selection: { kind: 'assessment', id: a.id }, bundle: {
    meta: { id: 'o' }, org: { components: [] }, triage: { assessments: [a], chokepoints: [] },
  } as any })
  render(<Detail />)
  return asked
}

const toasts = () => useStore.getState().toast.map((t) => t.text)

it('a finding that names no record shows no load error and never asks the store for one', async () => {
  const asked = open('agent:x402-facilitator-failure-semantics-unknown', false)
  await screen.findByText('this finding rests on your files')
  expect(screen.queryByText(/no longer in the store/)).toBeNull()
  expect(asked.some((p) => p.startsWith('/api/items/'))).toBe(false)
  expect(toasts().filter((t) => /Could not load/.test(t))).toEqual([])
})

it('a finding that names a record the store does not hold says which record could not be loaded', async () => {
  const asked = open('GHSA-gone-gone-gone', false)
  await screen.findByText('GHSA-gone-gone-gone is no longer in the store')
  await waitFor(() => expect(toasts().join()).toMatch(/Could not load the source and provenance of GHSA-gone-gone-gone/))
  expect(asked.some((p) => p.startsWith('/api/items/GHSA-gone-gone-gone'))).toBe(true)
})

it('a finding whose record is held keeps its source and provenance', async () => {
  open('GHSA-held-held-held', true)
  await screen.findByText('Source & provenance')
  expect(toasts().filter((t) => /Could not load/.test(t))).toEqual([])
})
