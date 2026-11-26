import { cleanup, render } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it } from 'vitest'

import { SourcesDrawer } from '../src/ui/SourcesDrawer'
import { useStore } from '../src/store'

const INITIAL = useStore.getState()
const TRIAL = { banner: 'Local trial', status: [] }

beforeEach(() => {
  useStore.setState(INITIAL, true)
})
afterEach(cleanup)

const source = (over: Record<string, unknown>) => ({ name: 'Example feed', url: 'https://example.org/feed', count: 3, ...over })

const sources = [
  source({ name: 'Enabled feed', feed: 'a', enabled: true, intervalSeconds: 3600, fetchedAt: '2026-10-15T00:00:00Z',
    note: "not checked yet: checked at the scheduler's next look" }),
  source({ name: 'Switched-off feed', feed: 'b', enabled: false }),
  source({ name: 'Failing feed', feed: 'c', enabled: true, stale: true, error: 'timeout', fetchedAt: '2026-10-15T00:00:00Z' }),
]

const status = (over: Record<string, unknown>) => ({ head: 1, lastBlockTime: 0, prices: {}, rpc: 'https://rpc.example', error: null,
  blocksSeen: 12, flowsSeen: 0, usdSeen: 0, uptime: 0, minFlowUsd: 0, ...over })

const cells = (row: Element) => Array.from(row.querySelectorAll('td')).map((td) => td.textContent ?? '')

describe('The sources drawer', () => {
  it('in a local trial shows the same sources table as the connected app, with real figures', () => {
    useStore.setState({
      sources: sources as any,
      status: status({}) as any,
      installation: { trial: TRIAL, platform: null } as any,
      platformHealth: { ok: false } as any,
    })
    const { container } = render(<SourcesDrawer onClose={() => {}} />)
    const rows = Array.from(container.querySelectorAll('tbody tr'))
    // the two chain rows and the three listed sources
    expect(rows).toHaveLength(5)
    expect(container.textContent).not.toMatch(/not read in a local trial|no outside sources|local trial does not/i)
    expect(cells(rows[0])[1]).toContain('12 blocks')
    expect(cells(rows[0])[3]).toBe('live')
    expect(container.textContent).toContain('every block (~3 s)')
    expect(container.textContent).toMatch(/every \d/)
    expect(container.textContent).toContain('last check failed')
    expect(container.textContent).toContain("the scheduler's next look")
  })

  it('shows the real chain error instead of a live reading, in a trial and when connected', () => {
    for (const installation of [{ trial: TRIAL, platform: null }, { platform: { name: 'Example Platform' } }]) {
      useStore.setState({ sources: sources as any, status: status({ error: 'rpc timeout' }) as any, installation: installation as any,
        platformHealth: { ok: true } as any })
      const { container, unmount } = render(<SourcesDrawer onClose={() => {}} />)
      const rows = Array.from(container.querySelectorAll('tbody tr'))
      expect(rows[0].textContent).toContain('chain read failing: rpc timeout')
      expect(cells(rows[0])[3]).toBe('not reading')
      expect(cells(rows[1])[3]).toBe('not reading')
      unmount()
    }
  })

  it('in a local trial the foot speaks of this installation, not of a platform', () => {
    useStore.setState({
      sources: sources as any,
      installation: { trial: TRIAL, platform: null } as any,
      platformHealth: { ok: false } as any,
    })
    const { container } = render(<SourcesDrawer onClose={() => {}} />)
    expect(container.textContent).toContain('This installation')
    expect(container.textContent).toContain(
      'Local trial, no platform. Files and shared records stay in the data folder on this computer.')
    expect(container.textContent).not.toMatch(/Connected|your model|each organization's files are kept apart|not yet published/)
  })

  it('connected keeps the platform foot with its status details', () => {
    useStore.setState({
      sources: sources as any,
      installation: { platform: { name: 'Example Platform' } } as any,
      platformHealth: { ok: true } as any,
    })
    const { container } = render(<SourcesDrawer onClose={() => {}} />)
    expect(container.textContent).toContain('Example Platform')
    expect(container.textContent).toContain('Connected · your model not said')
    expect(container.textContent).toContain("each organization's files are kept apart")
    expect(container.textContent).toContain('Shared records not yet published to Example Platform.')
    expect(container.textContent).not.toContain('Local trial, no platform')
  })

  it('connected keeps its schedules and live chain rows', () => {
    useStore.setState({
      sources: sources as any,
      installation: { platform: { name: 'Example Platform' } },
      platformHealth: { ok: true } as any,
    })
    const { container } = render(<SourcesDrawer onClose={() => {}} />)
    expect(container.textContent).not.toContain('not read in a local trial')
    expect(container.textContent).toContain('every block (~3 s)')
    expect(container.textContent).toContain('last check failed')
    expect(container.textContent).toContain('off')
  })
})
