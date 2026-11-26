import { cleanup, render } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { SourcesDrawer } from '../src/ui/SourcesDrawer'
import { fmtCountdown, fmtSecs } from '../src/ui/Speed'
import { useStore } from '../src/store'

// The clock is fixed, so the countdown is the same at every run: nextCheck = NOW + the seconds named in each test.
const INITIAL = useStore.getState()
const NOW = Date.parse('2026-10-15T12:00:00Z')
const HOUR = 3600
const MIN = 60

beforeEach(() => {
  useStore.setState(INITIAL, true)
  vi.useFakeTimers()
  vi.setSystemTime(NOW)
})
afterEach(() => {
  cleanup()
  vi.useRealTimers()
})

/** The schedule text of one listed source whose next check is `seconds` from the fixed clock. */
function scheduleIn(seconds: number): string {
  useStore.setState({
    sources: [{ name: 'Example feed', url: 'https://example.org/feed', count: 3, feed: 'a', enabled: true,
      intervalSeconds: 86400, nextCheck: NOW / 1000 + seconds }] as any,
    installation: { platform: { name: 'Example Platform' } } as any,
    platformHealth: { ok: true } as any,
  })
  const { container } = render(<SourcesDrawer onClose={() => {}} />)
  return container.querySelector('tbody tr:last-child span.src-sched')?.textContent ?? ''
}

describe('The next check in the sources drawer, at a fixed clock', () => {
  it('reads next in 24 h when 23 h 59 min 40 s remain', () => {
    expect(scheduleIn(23 * HOUR + 59 * MIN + 40)).toMatch(/next in 24 h$/)
  })

  it('reads next in 24 h, not 23 h 60 min, when 23 h 59 min 30 s remain', () => {
    const text = scheduleIn(23 * HOUR + 59 * MIN + 30)
    expect(text).toMatch(/next in 24 h$/)
    expect(text).not.toContain('60 min')
  })

  it('reads next in 23 h 59 min when 23 h 59 min 10 s remain', () => {
    expect(scheduleIn(23 * HOUR + 59 * MIN + 10)).toContain('next in 23 h 59 min')
  })

  it('reads next in 1 h 1 min when 1 h 1 min remain', () => {
    expect(scheduleIn(HOUR + MIN)).toContain('next in 1 h 1 min')
  })

  it('reads next in 2 h when 2 h 0 min 40 s remain, as before', () => {
    // a remainder under a minute is not shown
    expect(scheduleIn(2 * HOUR + 40)).toMatch(/next in 2 h$/)
  })

  it('reads next in 2 h 1 min when 2 h 1 min 20 s remain, as before', () => {
    expect(scheduleIn(2 * HOUR + MIN + 20)).toMatch(/next in 2 h 1 min$/)
  })

  it('gives 1 h, not 59 min 60 s, for 59 min 59.6 s', () => {
    expect(fmtCountdown(59 * MIN + 59.6)).toBe('1 h')
  })

  it('reads next in 0 s when the check is overdue', () => {
    expect(scheduleIn(-30)).toContain('next in 0 s')
  })
})

describe('fmtCountdown keeps the words of fmtSecs where nothing is carried', () => {
  it.each([0, 0.4, 42, 89, 90, 130, 190.4, 59 * MIN, 2 * HOUR, 2 * HOUR + 5 * MIN, 3 * HOUR + 59, 86400, 3 * 86400])(
    'gives the same text as fmtSecs for %s s',
    (s) => expect(fmtCountdown(s)).toBe(fmtSecs(s)),
  )
})
