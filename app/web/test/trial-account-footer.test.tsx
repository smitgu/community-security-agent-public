import { act, cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

// the administration table reads its rows from the backend: the rows are what is tested here
const rows = vi.hoisted(() => ({ organizations: [] as any[] }))
vi.mock('../src/ui/admin/read', async (original) => ({
  ...await original<typeof import('../src/ui/admin/read')>(),
  useAdmin: () => ({ data: { organizations: rows.organizations, operators: { group: null } }, error: null, reload: () => {} }),
}))

import { TopBar } from '../src/ui/TopBar'
import { Organizations } from '../src/ui/admin/Organizations'
import { useStore } from '../src/store'

const INITIAL = useStore.getState()

beforeEach(() => {
  useStore.setState(INITIAL, true)
})
afterEach(cleanup)

const org = (id: string, background: unknown) => ({
  id, name: `Org ${id}`, kind: null, roles: [], demoRole: null, provides: [], trusted: null, results: 0, files: 0,
  analysed: null, background,
})

/** The account menu of the top bar, open, whichever bar the window gets (a chip when wide, the menu when compact). */
function openAccount() {
  const menu = screen.queryByRole('button', { name: 'Menu' })
  fireEvent.click(menu ?? screen.getByRole('button', { name: /Ana/ }))
}

const signedIn = { signedIn: true, name: 'Ana', username: 'ana', org: 'kairos', orgName: 'Kairos Pay', organizations: [] }

describe('The account menu footer', () => {
  it('in a local trial names the version and no connected platform', () => {
    useStore.setState({
      version: '0.6.0', installation: { trial: { banner: 'Local trial', status: [] }, platform: null },
      platformHealth: { ok: false } as any, auth: { ...signedIn, trial: true } as any,
    })
    render(<TopBar />)
    openAccount()
    const foot = document.querySelector('.ap-about') as HTMLElement
    expect(foot.textContent).toBe('Orrery 0.6.0 · local trial')
    expect(foot.querySelectorAll('span')).toHaveLength(1)
  })

  it('connected keeps the platform label', () => {
    useStore.setState({
      version: '0.6.0', installation: { platform: { name: 'Example Platform' } },
      platformHealth: { ok: true, version: '1.2.3', local: true } as any, auth: signedIn as any,
    })
    render(<TopBar />)
    openAccount()
    const foot = document.querySelector('.ap-about') as HTMLElement
    expect(foot.textContent).toContain('Orrery 0.6.0')
    expect(foot.textContent).toContain('Example Platform 1.2.3 · on this PC')
    expect(foot.textContent).not.toContain('local trial')
  })

  it('says a quiet message with one final stop', () => {
    useStore.setState({
      installation: { platform: { name: 'Example Platform' } }, platformHealth: { ok: true } as any,
      auth: { ...signedIn, background: { service: null, state: 'stopped', quiet: true, message: 'It runs for the organization.' } } as any,
    })
    render(<TopBar />)
    openAccount()
    expect(screen.getAllByText(/It runs for the organization/)).toHaveLength(1)
    expect(document.body.textContent).not.toContain('organization..')
  })
})

describe('The administration table: work no person starts', () => {
  it('leaves the mock blank, says the quiet notice in ACP, and keeps connected rows', () => {
    rows.organizations = [
      org('mock', null),
      org('acp', { service: null, state: 'stopped', reason: null, quiet: true, message: 'Orrery runs its own work here.' }),
      org('connected', { service: 'service:connected/orrery', state: 'acting', since: '2026-10-15T00:00:00Z', checked: '2026-10-16T00:00:00Z' }),
    ]
    act(() => { render(<Organizations />) })
    const cell = (id: string) => (screen.getByText(`Org ${id}`).closest('tr') as HTMLElement).lastElementChild as HTMLElement

    expect(cell('mock').textContent).toBe('')

    expect(cell('acp').textContent).toBe('Orrery runs its own work here.')
    expect(cell('acp').textContent).not.toMatch(/no service identity|stopped: null|null/)

    expect(cell('connected').textContent).toContain('service:connected/orrery')
    expect(cell('connected').textContent).toContain('acts')
  })
})
