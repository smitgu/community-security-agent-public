import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { act } from 'react'
import { beforeEach, expect, it, vi } from 'vitest'

vi.mock('../src/globe/GlobeView', () => ({ GlobeView: () => null, getGlobe: () => null }))

import { Detail } from '../src/ui/Detail'
import { useStore } from '../src/store'

const INITIAL = useStore.getState()

beforeEach(() => useStore.setState(INITIAL, true))

function form() {
  const calls: { question: string; finish: () => void }[] = []
  vi.stubGlobal('fetch', async (input: string, init?: RequestInit) => {
    const path = new URL(input, 'http://orrery.test').pathname
    let data: unknown = { rungs: [], entries: [] }
    if (path.endsWith('/ask')) {
      await new Promise<void>((resolve) => calls.push({ question: JSON.parse(String(init?.body)).question, finish: resolve }))
      data = { answer: 'Read the operating procedure.', citations: [], missing: [] }
    } else if (path.startsWith('/api/items/')) data = { provenance: { content_sha256: '0'.repeat(64), tlp: 'GREEN' } }
    return { ok: true, status: 200, json: async () => data } as Response
  })
  const assessment = {
    id: 'assessment-input', item_id: 'record-input', component_id: 'component-input', title: 'Operating procedure',
    applicability: 'confirmed', priority: 'P1', merged: [], user_need: 0.5, general_importance: 0.5,
    because: [], evidence: [], unconfirmed: [], actions: [], decision: 'Read the procedure', whom_to_ask: 'Operations',
  }
  useStore.setState({ selection: { kind: 'assessment', id: assessment.id }, bundle: {
    meta: { id: 'kairos-pay' }, org: { components: [] }, triage: { assessments: [assessment], chokepoints: [] },
  } as any })
  render(<Detail />)
  const input = screen.getByPlaceholderText('e.g. Which payment flow is affected?')
  fireEvent.change(input, { target: { value: '運用手順' } })
  return { input, calls, finish: async () => { await act(async () => { for (const call of calls) call.finish() }) } }
}

it.each([{ isComposing: true, keyCode: 13 }, { isComposing: false, keyCode: 229 }])(
  'keeps an IME confirmation in the question without asking (%j)', async (native) => {
    const { input, calls, finish } = form()
    try {
      fireEvent.keyDown(input, { key: 'Enter', ...native })
      expect(calls).toEqual([])
      expect((input as HTMLInputElement).value).toBe('運用手順')
    } finally { await finish() }
  },
)

it('starts one question for committed Enter and retains later input while it is pending', async () => {
  const { input, calls, finish } = form()
  try {
    fireEvent.keyDown(input, { key: 'Enter', isComposing: false })
    expect(calls.map((call) => call.question)).toEqual(['運用手順'])
    expect(input.parentElement!.querySelector('button')!.disabled).toBe(true)
    fireEvent.change(input, { target: { value: '次の質問' } })
    fireEvent.keyDown(input, { key: 'Enter', isComposing: false })
    expect(calls).toHaveLength(1)
    expect((input as HTMLInputElement).value).toBe('次の質問')
  } finally { await finish() }
  await screen.findByText('Read the operating procedure.')
  fireEvent.click(screen.getByRole('button', { name: 'Ask' }))
  await waitFor(() => expect(calls.map((call) => call.question)).toEqual(['運用手順', '次の質問']))
  await finish()
})
