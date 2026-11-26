import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

// the globe draws with WebGL, which jsdom has not: the screens around it are what is tested here
vi.mock('../src/globe/GlobeView', () => ({ GlobeView: () => null, getGlobe: () => null }))

import App from '../src/App'
import { useStore } from '../src/store'
import { serve, TEST_PLATFORM } from './server'

const INITIAL = useStore.getState()

beforeEach(() => {
  useStore.setState(INITIAL, true)
})

/** The app, signed in as Ana for Kairos Pay, with its workspace open. */
async function workspace() {
  render(<App />)
  await waitFor(() => expect(useStore.getState().bundle?.meta.id).toBe('kairos-pay'))
  useStore.getState().set({ diveOpen: true })
  return (await screen.findByText(/private workspace/)).closest('.modal') as HTMLElement
}

describe('Removing a file', () => {
  it('asks to confirm a stored file’s removal, says what stays, and then marks what cites it', async () => {
    const srv = serve({ platformName: TEST_PLATFORM })
    const ws = await workspace()
    fireEvent.click(within(ws).getByRole('button', { name: 'Remove README.md' }))
    // nothing is removed before the confirm step, which says what goes and what stays
    expect(within(ws).getByRole('note').textContent).toContain(`Its record in ${TEST_PLATFORM} is deleted. Findings drawn from it stay, marked source removed`)
    fireEvent.click(within(ws).getByRole('button', { name: 'Keep it' }))
    expect(within(ws).queryByRole('button', { name: /Confirm: remove/ })).toBeNull()
    expect(srv.changes()).toEqual([])

    fireEvent.click(within(ws).getByRole('button', { name: 'Remove README.md' }))
    fireEvent.click(within(ws).getByRole('button', { name: 'Confirm: remove README.md' }))
    await waitFor(() => expect(srv.changes().map((c) => `${c.method} ${c.path}`)).toEqual(['DELETE /api/orgs/kairos-pay/files/README.md']))
    expect(await within(ws).findByText(/^Removed: README\.md \(by Ana Member, 2026-10-15 00:05 UTC\)/)).toBeTruthy()
    expect(within(ws).queryByRole('button', { name: 'Remove README.md' })).toBeNull()

    // what cites it opens no content: it says the source was removed, by whom and when
    useStore.getState().set({ diveOpen: false, fileView: { path: 'README.md', line: 3 } })
    expect((await screen.findByText('Source removed')).parentElement?.textContent).toContain('source removed by Ana Member, 2026-10-15 00:05 UTC')
    expect(srv.calls.some((c) => c.path === '/api/orgs/kairos-pay/file')).toBe(false)
    expect(srv.unknown).toEqual([])
  })

  it('says only that the stored record is deleted when no backend is selected', async () => {
    const srv = serve({ platformName: null })
    const ws = await workspace()
    fireEvent.click(within(ws).getByRole('button', { name: 'Remove README.md' }))
    expect(within(ws).getByRole('note').textContent).toBe('Its stored record is deleted. ' +
      'Findings drawn from it stay, marked source removed, until you analyze again.')
    expect(srv.changes()).toEqual([])
  })

  it('leaves a picked file out, or clears the selection, before anything is sent', async () => {
    const srv = serve({ platformName: TEST_PLATFORM })
    const ws = await workspace()
    const input = ws.querySelector('input[type=file]:not([webkitdirectory])') as HTMLInputElement
    fireEvent.change(input, { target: { files: [new File(['a'], 'a.md'), new File(['b'], 'b.md')] } })
    expect(within(ws).getByRole('button', { name: 'Add files' })).toHaveProperty('disabled', false)
    fireEvent.click(within(ws).getByRole('button', { name: 'Leave a.md out' }))
    expect(within(ws).queryByText('a.md')).toBeNull()
    expect(within(ws).getByText('b.md')).toBeTruthy()
    fireEvent.click(within(ws).getByRole('button', { name: 'Clear selection' }))
    expect(within(ws).queryByText('b.md')).toBeNull()
    expect(within(ws).getByRole('button', { name: 'Add files' })).toHaveProperty('disabled', true)
    expect(srv.changes()).toEqual([])
  })
})
