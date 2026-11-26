import { act, cleanup, render } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { useStore } from '../src/store'
import { IncidentHost, IncidentPill, NowSection } from '../src/ui/Incidents'
import { RESOLVED } from './server'

const INITIAL = useStore.getState()
const OID = 'kairos-pay'
// a controlled clock: the incident was opened exactly 5 s before this instant
const T0 = Date.parse('2026-11-06T12:00:00.000Z')
const INCIDENT = { ...RESOLVED, id: 'i1', status: 'ready', resolved_by: undefined, resolved_at: undefined, ts: T0 / 1000 - 5 }
const AGE = /(\d+h|\d+m \d+s|\d+s) ago/

beforeEach(() => {
  vi.useFakeTimers()
  vi.setSystemTime(T0)
  useStore.setState(INITIAL, true)
  // the host loads the incidents when it opens: it is given the same one
  vi.stubGlobal('fetch', async () => ({
    ok: true, status: 200, statusText: 'OK',
    json: async () => ({ items: [INCIDENT], controls: null, drills: {} }),
  }))
  useStore.setState({ orgId: OID, incidents: { items: [INCIDENT], controls: null, drills: {} } as any })
})
afterEach(() => {
  cleanup()
  vi.useRealTimers()
})

const advance = (ms: number) => act(() => { vi.advanceTimersByTime(ms) })
const text = (root: HTMLElement, selector: string) => root.querySelector(selector)?.textContent ?? ''
const age = (s: string) => s.match(AGE)?.[0]

describe('the incident detail shows the same elapsed time as its tile', () => {
  it('ticks the detail every second, equal to the tile, from a controlled clock', () => {
    const { container } = render(<><NowSection /><IncidentHost /></>)
    // the detail is opened 400 ms after the tile started its second: a clock of its own would lag the tile
    advance(400)
    act(() => useStore.getState().set({ incidentOpen: 'i1' }))
    const tile = () => age(text(container, '.now-card .nc-h .muted'))
    const detail = () => age(text(container, '.incident-panel .kicker'))

    expect(tile()).toBe('5s ago')
    expect(detail()).toBe('5s ago')
    advance(600) // the clock's first tick, 1 s after the tile began
    expect(tile()).toBe('6s ago')
    expect(detail()).toBe('6s ago')
    for (let s = 7; s <= 59; s++) {
      advance(1000)
      expect(tile()).toBe(`${s}s ago`)
      expect(detail()).toBe(tile())
    }
    advance(1000)
    expect(tile()).toBe('1m 0s ago')
    expect(detail()).toBe('1m 0s ago')
  })

  it('reads the same elapsed time in the top-bar pill, the tile and the detail', () => {
    useStore.setState({ bundle: { triage: {} } as any })
    const { container } = render(<><IncidentPill /><NowSection /><IncidentHost /></>)
    act(() => useStore.getState().set({ incidentOpen: 'i1' }))
    for (const s of [5, 6, 7]) {
      const ages = [
        text(container, '.incident-pill .muted'),
        text(container, '.now-card .nc-h .muted'),
        text(container, '.incident-panel .kicker'),
      ].map(age)
      expect(ages).toEqual([`${s}s ago`, `${s}s ago`, `${s}s ago`])
      advance(1000)
    }
  })
})
