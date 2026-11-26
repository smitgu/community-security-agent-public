import { act, fireEvent, render, screen } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { useStore } from '../src/store'
import { TopBar } from '../src/ui/TopBar'
import { Toasts } from '../src/ui/Toasts'
import { SESSION, TEST_PLATFORM } from './server'
import type { AuthSession } from '../src/types'

const INITIAL = useStore.getState()
const MISSING = `Orrery's agents are not set up in this ${TEST_PLATFORM} yet · retrying`
const RECORDS = 'shared records not updated · retrying'
const SYS = {
  ok: true, state: 'answers' as const, version: '0.11.0', configures: false,
  agent: { ready: true, provider: 'vertex', model: 'model-x', name: 'Model X' },
  commons: { manifest: { records: 3, updated: '2026-11-14T03:34:56Z' }, last: null },
}

function viewport(width: number) {
  vi.stubGlobal('matchMedia', (media: string) => ({
    matches: media.includes('720') ? width < 720 : width < 1200, media,
    addEventListener() {}, removeEventListener() {},
  }))
}
function show(width: number, named_agents?: any, failed = false) {
  viewport(width)
  useStore.getState().set({ platformHealth: { ...SYS, ...(named_agents ? { named_agents } : {}) } as any,
    commonsSync: { phase: failed ? 'error' : 'done', report: { failed, errors: [] } } })
  const mounted = render(<><TopBar /><Toasts /></>)
  if (width < 1200) fireEvent.click(screen.getByRole('button', { name: 'Menu' }))
  return mounted
}
const chip = () => document.querySelector('.chip-wrap .chip') as HTMLButtonElement

beforeEach(() => {
  useStore.setState(INITIAL, true)
  useStore.getState().set({ auth: SESSION as any, orgId: SESSION.org, installation: { platform: { name: TEST_PLATFORM } } })
  vi.stubGlobal('fetch', vi.fn(async () => ({ ok: true, status: 200, json: async () => ({ configured: false }) })))
})

describe.each([1280, 375])('Task readiness at width %i', (width) => {
  it.each(['missing', 'older'])('shows known %s named agents in full and in the accessible chip name', (status) => {
    show(width, { status, count: status === 'missing' ? 0 : 19 })
    expect(chip().textContent).toContain(MISSING)
    expect(screen.getByRole('button', { name: new RegExp(MISSING) })).toBe(chip())
    expect(chip().title).toContain(MISSING)
    expect(chip().disabled).toBe(false)
  })

  it('keeps an ordinary shared-record failure separate from named-agent setup', () => {
    show(width, { status: 'current', count: 19 }, true)
    expect(chip().textContent).toContain(RECORDS)
    expect(chip().textContent).not.toContain(MISSING)
    expect(chip().textContent).not.toContain('publishing failed')
    expect(chip().title).toContain('shared records')
  })

  it.each([undefined, { status: 'unavailable', count: 0, message: 'The authenticated check did not answer.' }])(
    'does not infer missing agents from an absent or unavailable check', (readiness) => {
      show(width, readiness, true)
      expect(chip().textContent).not.toContain(MISSING)
      expect(chip().title).not.toContain(MISSING)
      expect(chip().textContent).toContain(RECORDS)
    },
  )

  it('removes the setup notice after a current authenticated read without a reload', () => {
    show(width, { status: 'missing', count: 0 })
    expect(chip().textContent).toContain(MISSING)
    act(() => useStore.getState().set({ platformHealth: { ...SYS, named_agents: { status: 'current', count: 19 } } as any }))
    expect(chip().textContent).not.toContain(MISSING)
    expect(chip().textContent).toContain('3 shared')
  })

  it('shows a positive authenticated restart receipt once across reads and remounts', () => {
    const auth: AuthSession = { ...(SESSION as AuthSession), restarted_tasks: 3 }
    useStore.getState().set({ auth })
    const mounted = show(width, { status: 'current', count: 19 })
    const line = 'Orrery restarted, so 3 earlier tasks were stopped.'
    expect(screen.getByText(line)).toBeTruthy()
    expect(useStore.getState().toast.find(t => t.text === line)?.tone).toBe('info')
    act(() => useStore.getState().set({ auth: { ...auth } }))
    mounted.unmount()
    show(width, { status: 'current', count: 19 })
    expect(useStore.getState().toast.filter(t => t.text === line)).toHaveLength(1)
  })
})

it.each([0, -1, 1.5, undefined])('does not announce a restart count of %s', (restarted_tasks) => {
  useStore.getState().set({ auth: { ...SESSION, restarted_tasks } as any })
  show(1280)
  expect(document.querySelector('.toasts')?.textContent).not.toContain('earlier tasks were stopped')
})

it('does not announce a task count before a verified sign-in', () => {
  useStore.getState().set({ auth: { signedIn: false, restarted: true, restarted_tasks: 3 } as any })
  show(1280)
  expect(document.querySelector('.toasts')?.textContent).not.toContain('earlier tasks were stopped')
})
