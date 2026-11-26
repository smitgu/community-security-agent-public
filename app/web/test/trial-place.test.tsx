import { cleanup, render, screen } from '@testing-library/react'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { keepPlace, restorePlace } from '../src/place'
import { useStore } from '../src/store'
import { SharePanel } from '../src/ui/Share'
import { SESSION } from './server'
import type { AuthSession } from '../src/types'

const INITIAL = useStore.getState()
const TRIAL = { banner: 'Local trial', status: [] }
const trial = (installation?: string) => ({ ...SESSION, trial: TRIAL, installation }) as AuthSession
const A = trial('installation-a-0123456789'), B = trial('installation-b-9876543210')
const KEY = (a: AuthSession) => `orrery.place.trial.${a.installation}.${a.subject}.${a.org}`

beforeEach(() => {
  localStorage.clear()
  useStore.setState(INITIAL, true)
  vi.stubGlobal('fetch', vi.fn(async () => { throw Error('offline') }))
})
afterEach(cleanup)

function remember(a: AuthSession) {
  useStore.getState().set({ auth: a, orgId: a.org, mode: 'share', shareSection: 'needs' })
  const stop = keepPlace()
  useStore.getState().set({ incidentOpen: 'inc-a', controlOpen: 'control-a', fileView: { path: 'a.md' },
    shareReview: { target: { kind: 'task', need: 'need-a' }, from: { kind: 'incident', id: 'inc-a' } } })
  stop()
  expect(localStorage.getItem(KEY(a))).toContain('inc-a')
}

function signIn(a: AuthSession) {
  useStore.setState(INITIAL, true)
  useStore.getState().set({ auth: a, orgId: a.org })
  restorePlace(a)
}

it('restores a trial place on the same installation after a repeated sign-in', () => {
  remember(A)
  signIn(A)
  const s = useStore.getState()
  expect(s.shareReview?.from).toEqual({ kind: 'incident', id: 'inc-a' })
  expect(s.incidentOpen).toBe('inc-a')
  expect(s.controlOpen).toBe('control-a')
  expect(s.fileView).toEqual({ path: 'a.md' })
  expect(s.mode).toBe('share')
})

it("does not restore another installation's saved links at the same origin and organization", () => {
  remember(A)
  const before = localStorage.getItem(KEY(A))
  signIn(B)
  const s = useStore.getState()
  expect(s.shareReview).toBeNull()
  expect(s.incidentOpen).toBeNull()
  expect(s.controlOpen).toBeNull()
  expect(s.fileView).toBeNull()
  expect(s.selection).toBeNull()
  useStore.getState().set({ mode: 'share', shareSection: 'needs' })
  render(<SharePanel />)
  expect(screen.queryByText(/Opened from/)).toBeNull()
  // installation A's place is untouched and resumes on its own folder
  expect(localStorage.getItem(KEY(A))).toBe(before)
  expect(localStorage.getItem(KEY(B))).toBeNull()
  signIn(A)
  expect(useStore.getState().shareReview?.from).toEqual({ kind: 'incident', id: 'inc-a' })
})

it('ignores a legacy trial place and a trial without an installation id, and refuses another owner\'s history entry', () => {
  localStorage.setItem(`orrery.place.${A.subject}.${A.org}`, JSON.stringify({ mode: 'share', incidentOpen: 'old',
    shareReview: { target: { kind: 'task', need: 'n' }, from: { kind: 'incident', id: 'old' } } }))
  signIn(B)
  expect(useStore.getState().shareReview).toBeNull()
  expect(useStore.getState().incidentOpen).toBeNull()
  signIn(trial(undefined))
  expect(useStore.getState().shareReview).toBeNull()
  useStore.setState(INITIAL, true)
  useStore.getState().set({ auth: B, orgId: B.org })
  const stop = keepPlace()
  window.dispatchEvent(new PopStateEvent('popstate', { state: { owner: KEY(A), orrery: { mode: 'share', incidentOpen: 'inc-a' } } }))
  stop()
  expect(useStore.getState().incidentOpen).toBeNull()
})

it("keeps a connected installation's original place key", () => {
  const connected = { ...SESSION } as AuthSession
  useStore.getState().set({ auth: connected, orgId: connected.org, mode: 'share' })
  const stop = keepPlace()
  useStore.getState().set({ incidentOpen: 'inc-c' })
  stop()
  expect(localStorage.getItem(`orrery.place.${connected.subject}.${connected.org}`)).toContain('inc-c')
})
