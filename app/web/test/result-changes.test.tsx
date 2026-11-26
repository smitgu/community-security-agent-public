import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, expect, it, vi } from 'vitest'

vi.mock('../src/App', () => ({ loadCommunity: vi.fn(async () => {}), loadVerifier: vi.fn(async () => {}), loadOrg: vi.fn(async () => {}) }))
import { ResultChanges } from '../src/ui/ResultChanges'
import { NeedWithdrawal } from '../src/ui/NeedWithdrawal'
import { useStore } from '../src/store'
import type { AuthSession, Finding } from '../src/types'
import { SESSION } from './server'

const INITIAL = useStore.getState()
const finding: Finding = { id: 'FND:n1:old', request_id: 'n1', target: 'across', verifier_id: 'org-kairos-pay', verifier_name: 'Kairos',
  title: 'Route checked', summary: 'All routes checked', scope: 'All routes', result: 'no-issue-found', methods: [], evidence: ['https://example.test/proof'],
  tlp: 'GREEN', at: '2026-11-01T00:00:00Z', bound: { value: '1M', method: 'Receipt check', inputs: 'record 1' } }

beforeEach(() => { useStore.setState(INITIAL, true); useStore.getState().set({ orgId: 'kairos-pay', verifierId: 'org-kairos-pay' }) })

function server() {
  const calls: { path: string; body: any }[] = []
  let fail = false
  vi.stubGlobal('fetch', vi.fn(async (path: string, init: RequestInit) => {
    calls.push({ path, body: JSON.parse(String(init?.body ?? '{}')) })
    return { ok: !fail, status: fail ? 503 : 200, statusText: 'Unavailable', json: async () => fail ? { detail: 'Try again; the server is restarting' } : {} }
  }))
  return { calls, fail: (value: boolean) => { fail = value } }
}

it('shows the effects and keeps the reason through a failed withdrawal and retry', async () => {
  const srv = server()
  render(<ResultChanges finding={finding} />)
  fireEvent.click(screen.getByRole('button', { name: 'Withdraw result…' }))
  expect(screen.getByText(/old result and copies already received stay/)).toBeTruthy()
  fireEvent.change(screen.getByLabelText('Reason for changing the result'), { target: { value: 'A check found a gap' } })
  expect(srv.calls).toEqual([])
  fireEvent.click(screen.getByRole('button', { name: 'Review change' }))
  srv.fail(true)
  fireEvent.click(screen.getByRole('button', { name: 'Confirm withdrawal' }))
  expect(await screen.findByRole('alert')).toHaveProperty('textContent', 'Try again; the server is restarting')
  expect(screen.getByLabelText('Reason for changing the result')).toHaveProperty('value', 'A check found a gap')
  srv.fail(false)
  fireEvent.click(screen.getByRole('button', { name: 'Confirm withdrawal' }))
  await waitFor(() => expect(srv.calls).toHaveLength(2))
  expect(srv.calls[1].body).toEqual({ reason: 'A check found a gap' })
})

it('prefills a replacement and publishes the reviewed text linked to the original', async () => {
  const srv = server()
  render(<ResultChanges finding={finding} />)
  fireEvent.click(screen.getByRole('button', { name: 'Replace result…' }))
  expect(screen.getByLabelText('Replacement summary')).toHaveProperty('value', finding.summary)
  expect(screen.getByLabelText('Replacement bound')).toHaveProperty('value', '1M')
  fireEvent.change(screen.getByLabelText('Replacement result'), { target: { value: 'partial' } })
  fireEvent.change(screen.getByLabelText('Replacement summary'), { target: { value: 'Only the first route was checked' } })
  fireEvent.change(screen.getByLabelText('Reason for changing the result'), { target: { value: 'Scope corrected' } })
  fireEvent.click(screen.getByRole('button', { name: 'Review change' }))
  expect(srv.calls).toEqual([])
  fireEvent.click(screen.getByRole('button', { name: 'Publish replacement' }))
  await waitFor(() => expect(srv.calls).toHaveLength(1))
  expect(srv.calls[0].body).toMatchObject({ supersedes: finding.id, need_id: 'n1', result: 'partial',
    summary: 'Only the first route was checked', reason: 'Scope corrected', evidence: finding.evidence, bound: finding.bound })
})

it('keeps a recorded withdrawal visible while notification retries, and can retry it now', async () => {
  const srv = server()
  render(<ResultChanges finding={{ ...finding, withdrawal: { at: finding.at }, changes: { pending: 1, told: 0, error: 'Index unavailable' } }} />)
  expect(screen.getByText('Withdrawn')).toBeTruthy()
  expect(screen.getByRole('status').textContent).toContain('retried automatically')
  fireEvent.click(screen.getByRole('button', { name: 'Tell recipients now' }))
  await waitFor(() => expect(srv.calls[0].path).toContain('/withdrawal-notice'))
  expect(screen.queryByRole('button', { name: 'Withdraw result…' })).toBeNull()
})

it('withdraws only our disclosure after showing what other requesters keep', async () => {
  const srv = server()
  render(<NeedWithdrawal id="n1" />)
  fireEvent.click(screen.getByRole('button', { name: 'Withdraw our disclosure…' }))
  expect(screen.getByText(/Other organizations’ requests|Other organizations' requests/)).toBeTruthy()
  fireEvent.change(screen.getByLabelText('Reason for withdrawing the need'), { target: { value: 'We no longer use it' } })
  expect(srv.calls).toEqual([])
  fireEvent.click(screen.getByRole('button', { name: 'Confirm withdrawal of our disclosure' }))
  await waitFor(() => expect(srv.calls[0]).toEqual({ path: '/api/orgs/kairos-pay/needs/n1/withdraw', body: { reason: 'We no longer use it' } }))
})

it('restores replacement input after sign-in or reload, but requires review again', async () => {
  server()
  useStore.getState().set({ auth: SESSION as AuthSession })
  let ui = render(<ResultChanges finding={finding} />)
  fireEvent.click(screen.getByRole('button', { name: 'Replace result…' }))
  fireEvent.change(screen.getByLabelText('Replacement summary'), { target: { value: 'My corrected scope' } })
  fireEvent.change(screen.getByLabelText('Reason for changing the result'), { target: { value: 'Rechecked the evidence' } })
  fireEvent.click(screen.getByRole('button', { name: 'Review change' }))
  ui.unmount()
  useStore.getState().set({ auth: { ...SESSION, subject: 'bob' } as AuthSession })
  ui = render(<ResultChanges finding={finding} />)
  expect(screen.queryByLabelText('Replacement summary')).toBeNull()
  ui.unmount()
  useStore.getState().set({ auth: SESSION as AuthSession })
  render(<ResultChanges finding={finding} />)
  expect(screen.getByLabelText('Replacement summary')).toHaveProperty('value', 'My corrected scope')
  expect(screen.getByLabelText('Reason for changing the result')).toHaveProperty('value', 'Rechecked the evidence')
  expect(screen.getByRole('button', { name: 'Review change' })).toBeTruthy()
  expect(screen.queryByRole('button', { name: 'Publish replacement' })).toBeNull()
})
