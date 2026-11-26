import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, expect, it, vi } from 'vitest'

vi.mock('../src/globe/GlobeView', () => ({ GlobeView: () => null, getGlobe: () => null }))

import { TriagePanel } from '../src/ui/TriagePanel'
import { useStore } from '../src/store'

const INITIAL = useStore.getState()
const REASON = 'The analysis service did not answer.'
const STARTED = '2026-10-16T08:30:00Z'
const EARLIER = '2026-10-15T00:00:00Z'

let posts: string[]
let retryRejected: boolean
beforeEach(() => {
  useStore.setState(INITIAL, true)
  posts = []
  retryRejected = false
  vi.stubGlobal('fetch', async (input: string, init?: RequestInit) => {
    const path = new URL(input, 'http://orrery.test').pathname
    if (init?.method === 'POST') {
      posts.push(path)
      if (retryRejected) {
        return { ok: false, status: 409, json: async () => ({ detail: 'Stop has yet to finish.' }) } as Response
      }
      return { ok: true, status: 200, json: async () => ({ status: 'started' }) } as Response
    }
    const current = { ...useStore.getState().bundle, job: 'running', jobStartedAt: '2026-10-16T08:31:00Z' }
    return { ok: true, status: 200, json: async () => current } as Response
  })
})

function show(extra: Record<string, unknown> = {}) {
  useStore.setState({
    orgId: 'kairos-pay',
    bundle: {
      meta: { id: 'kairos-pay', name: 'Kairos Pay', files: [] }, org: { name: 'Kairos Pay', components: [], unknowns: [] },
      triage: { assessments: [], chokepoints: [], stats: {}, at: EARLIER },
    } as any,
    analyzing: false, analysisStopPending: false, analysisError: REASON,
    analysisStartedAt: STARTED, dismissedAnalysisFailure: null, ...extra,
  } as any)
  return render(<TriagePanel />)
}

const alertText = (t: string) => `The analysis started at ${t} did not finish: ${REASON} The result below is the earlier one, from 2026-10-15 00:00 UTC.`

it('keeps the reason of a failed analysis above the earlier result', async () => {
  show()
  const alert = screen.getByRole('alert')
  expect(alert.textContent).toContain(alertText('2026-10-16 08:30 UTC'))
  // the earlier result stays on screen, below the notice
  const earlier = screen.getByText('Nothing above the watch line.')
  expect(alert.compareDocumentPosition(earlier) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()

  // Retry goes through the ordinary analysis request
  fireEvent.click(screen.getByRole('button', { name: 'Retry the analysis' }))
  await waitFor(() => expect(posts).toEqual(['/api/orgs/kairos-pay/analyze']))
  await waitFor(() => expect(useStore.getState().analyzing).toBe(true))
  expect(useStore.getState().analysisError).toBeNull()
  expect(screen.queryByRole('alert')).toBeNull()
  expect(screen.getByText('Nothing above the watch line.')).toBeTruthy()
})

it('keeps the original notice when the retry request is refused', async () => {
  retryRejected = true
  show()
  const retry = screen.getByRole('button', { name: 'Retry the analysis' })
  fireEvent.click(retry)
  await waitFor(() => expect((retry as HTMLButtonElement).disabled).toBe(false))
  expect(posts).toEqual(['/api/orgs/kairos-pay/analyze'])
  expect(screen.getByRole('alert').textContent).toContain(alertText('2026-10-16 08:30 UTC'))
})

it('dismisses one attempt only, and keeps it dismissed after the panel is toggled', () => {
  const first = show()
  fireEvent.click(screen.getByRole('button', { name: 'Dismiss analysis notice' }))
  expect(screen.queryByRole('alert')).toBeNull()
  const key = useStore.getState().dismissedAnalysisFailure!
  expect(JSON.parse(key)).toEqual(['kairos-pay', STARTED, REASON])
  expect(screen.getByText('Nothing above the watch line.')).toBeTruthy()

  first.unmount()
  const again = render(<TriagePanel />)
  expect(screen.queryByRole('alert')).toBeNull()
  again.unmount()

  // another attempt, or another reason, shows again
  act(() => useStore.getState().set({ analysisStartedAt: '2026-10-17T08:30:00Z' } as any))
  const next = render(<TriagePanel />)
  expect(screen.getByRole('alert').textContent).toContain('The analysis started at 2026-10-17 08:30 UTC did not finish')
  next.unmount()
  act(() => useStore.getState().set({ analysisStartedAt: STARTED, analysisError: 'The task stopped.' }))
  render(<TriagePanel />)
  expect(screen.getByRole('alert').textContent).toContain('did not finish: The task stopped.')
})

it('hides during a new analysis or a pending Stop', () => {
  show({ analyzing: true })
  expect(screen.queryByRole('alert')).toBeNull()
  act(() => useStore.getState().set({ analyzing: false, analysisStopPending: true }))
  expect(screen.queryByRole('alert')).toBeNull()
  act(() => useStore.getState().set({ analysisStopPending: false }))
  expect(screen.getByRole('alert')).toBeTruthy()
})

it('invents no time for an older response and shows nothing without a failure or an earlier result', () => {
  const view = show({ analysisStartedAt: null })
  expect(screen.getByRole('alert').textContent).toContain(`The analysis did not finish: ${REASON} The result below is the earlier one, from 2026-10-15 00:00 UTC.`)
  expect(screen.getByRole('alert').textContent).not.toContain('started at')
  act(() => useStore.setState((s) => ({ bundle: { ...s.bundle!, triage: { ...s.bundle!.triage!, at: '' } } })))
  expect(screen.getByRole('alert').textContent).toContain(`${REASON} The result below is the earlier one.`)
  act(() => useStore.getState().set({ analysisError: null }))
  expect(screen.queryByRole('alert')).toBeNull()
  view.unmount()
})
