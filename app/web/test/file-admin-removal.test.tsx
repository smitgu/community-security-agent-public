import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, expect, it, vi } from 'vitest'

vi.mock('../src/App', () => ({ loadOrg: vi.fn(async () => ({})) }))
import { loadOrg } from '../src/App'
import { StoredFiles } from '../src/ui/StoredFiles'
import { useStore } from '../src/store'
import { SESSION } from './server'
import type { AuthSession, OrgBundle } from '../src/types'

const INITIAL = useStore.getState()
const OID = 'kairos-pay'
beforeEach(() => { useStore.setState(INITIAL, true); useStore.getState().set({ auth: SESSION as AuthSession, orgId: OID }) })

function server(reauth = false, stale = false) {
  let removed = false, auth = !reauth, checksum = 'sha256:first'
  const calls: { path: string; method: string; body: any }[] = []
  const bundle = () => ({ meta: { id: OID, name: 'Kairos', files: removed ? [] : ['a.md'], storage: {} },
    filesRemoved: removed ? [{ path: 'a.md', at: '2026-11-01T00:00:00Z', by: { sub: 'alice', name: 'Alice' } }] : [],
    filesRestorable: removed ? [{ path: 'a.md', tombstone_id: 't1', checksum: 'sha256:tomb', restorable_until: '2099-01-01T00:00:00+00:00' }] : [],
  }) as unknown as OrgBundle
  useStore.getState().set({ bundle: bundle() })
  vi.mocked(loadOrg).mockImplementation(async () => { const b = bundle(); useStore.getState().set({ bundle: b }); return b })
  vi.stubGlobal('fetch', vi.fn(async (path: string, init?: RequestInit) => {
    const method = init?.method ?? 'GET', body = JSON.parse(String(init?.body ?? '{}'))
    calls.push({ path, method, body })
    let status = 200, result: any = {}
    if (method === 'DELETE') { status = 403; result = { detail: 'Your account has no direct deletion grant' } }
    else if (path.endsWith('/preview')) {
      if (!auth) { status = 403; result = { detail: 'Confirm your identity before administrator removal', reason: 'reauth_required' } }
      else result = { checksum, name: 'a.md', size_bytes: 24, restorable_days: 30 }
    } else if (path.endsWith('/restore')) { removed = false; result = { restored: 'a.md' } }
    else if (path.endsWith('/file-deletions')) {
      if (stale) { stale = false; checksum = 'sha256:second'; status = 409; result = { detail: 'File changed' } }
      else { expect(body.confirm).toBe(checksum); removed = true; result = { removed: 'a.md' } }
    } else throw Error(`Unexpected ${method} ${path}`)
    return { ok: status === 200, status, statusText: 'Error', json: async () => result }
  }))
  return { calls, fresh: () => { auth = true } }
}

async function confirmOrdinaryRemoval() {
  fireEvent.click(screen.getByRole('button', { name: 'Remove a.md' }))
  fireEvent.click(screen.getByRole('button', { name: 'Confirm: remove a.md' }))
}

it('offers the administrator preview after a direct refusal, then can restore without overwriting', async () => {
  const srv = server()
  render(<StoredFiles oid={OID} disabled={false} />)
  await confirmOrdinaryRemoval()
  const confirm = await screen.findByRole('button', { name: 'Confirm as administrator: remove a.md' })
  expect(screen.getByText(/Restorable for 30 days/)).toBeTruthy()
  expect(srv.calls.filter((c) => c.path.endsWith('/file-deletions'))).toHaveLength(0)
  fireEvent.click(confirm)
  expect(await screen.findByText('Recently removed · can be restored')).toBeTruthy()
  fireEvent.click(screen.getByRole('button', { name: 'Restore…' }))
  expect(srv.calls.some((c) => c.path.endsWith('/restore'))).toBe(false)
  fireEvent.click(screen.getByRole('button', { name: 'Confirm restore' }))
  expect(await screen.findByRole('button', { name: 'Remove a.md' })).toBeTruthy()
  expect(srv.calls.find((c) => c.path.endsWith('/restore'))?.body).toEqual({ confirm: 'sha256:tomb' })
})

it('preserves the removal through fresh sign-in and asks for confirmation on the new preview', async () => {
  const srv = server(true)
  const ui = render(<StoredFiles oid={OID} disabled={false} />)
  await confirmOrdinaryRemoval()
  const link = await screen.findByRole('link', { name: 'Confirm your identity and return' })
  expect(link.getAttribute('href')).toContain('reauthenticate=1')
  link.addEventListener('click', (e) => e.preventDefault())
  fireEvent.click(link)
  expect(srv.calls.filter((c) => c.path.endsWith('/file-deletions'))).toHaveLength(0)
  ui.unmount(); srv.fresh()
  render(<StoredFiles oid={OID} disabled={false} />)
  expect(await screen.findByRole('button', { name: 'Confirm as administrator: remove a.md' })).toBeTruthy()
  expect(srv.calls.filter((c) => c.path.endsWith('/preview'))).toHaveLength(2)
  expect(srv.calls.filter((c) => c.path.endsWith('/file-deletions'))).toHaveLength(0)
})

it('refreshes a stale preview and keeps the file until the refreshed confirmation', async () => {
  const srv = server(false, true)
  render(<StoredFiles oid={OID} disabled={false} />)
  await confirmOrdinaryRemoval()
  fireEvent.click(await screen.findByRole('button', { name: 'Confirm as administrator: remove a.md' }))
  expect(await screen.findByRole('alert')).toHaveProperty('textContent', 'The file changed. Review the refreshed preview and confirm again.Refresh removal preview')
  expect(useStore.getState().bundle?.meta.files).toEqual(['a.md'])
  fireEvent.click(screen.getByRole('button', { name: 'Confirm as administrator: remove a.md' }))
  await waitFor(() => expect(srv.calls.filter((c) => c.path.endsWith('/file-deletions'))).toHaveLength(2))
  expect(srv.calls.filter((c) => c.path.endsWith('/file-deletions'))[1].body.confirm).toBe('sha256:second')
})
