import { render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { utc } from '../src/decided'
import { useStore } from '../src/store'
import { DeliveryNote } from '../src/ui/Delivery'
import { History } from '../src/ui/History'
import { FiguresView } from '../src/ui/roles/Supervision'

const INITIAL = useStore.getState()

beforeEach(() => {
  useStore.setState(INITIAL, true)
})

describe('Times, labels and sentences on the checked screens', () => {
  it('says every time in UTC, with the zone, the same in a delivery note and in a history', async () => {
    expect(utc('2026-10-22T02:09:11Z')).toBe('2026-10-22 02:09 UTC')
    expect(utc('2026-10-22T11:09:11+09:00')).toBe('2026-10-22 02:09 UTC')
    render(<DeliveryNote d={{ delivered_by: { by: { code: 'restart' }, at: '2026-10-22T02:09:11Z' }, reached: 0 } as any}
      busy={false} onDeliver={() => {}} />)
    expect(screen.getByText(/Its recipients were told/).textContent).toBe(
      'Its recipients were told by Orrery, after a restart, 2026-10-22 02:09 UTC, after an attempt had failed · reached 0 organization(s).')
    vi.stubGlobal('fetch', async () => ({ ok: true, status: 200, json: async () => ({ entries: [
      { at: '2026-10-22T01:38:00Z', subject: 'finding', id: 'f1', event: 'act-by', by: { code: 'act-by rules' },
        label: 'Act by 2026-11-15 09:38 UTC', signal: 'incidents' },
      { at: '2026-10-22T01:39:00Z', subject: 'finding', id: 'f1', event: 'act-by', by: { code: 'act-by rules' }, label: 'Now' },
    ] }) }) as unknown as Response)
    render(<History oid="kairos-pay" subject="finding" id="f1" />)
    await waitFor(() => expect(screen.getByText(/2026-10-22 01:38 UTC/)).toBeTruthy())
    expect(screen.getByText('Act by 2026-11-15 09:38 UTC (from incidents)')).toBeTruthy()
    expect(screen.getByText('act-by: Now')).toBeTruthy()
    expect(screen.queryByText(/act-by: Act by/)).toBeNull()
  })

  it('says what de-identified figures leave out in whole sentences', () => {
    render(<FiguresView across="the institutions you supervise" f={{ threshold: 3, population: null, analysed: null, tables: [
      { id: 'dependencies', title: 'Depend on it', unit: 'organizations', rows: [], left_out: 2 }],
      note: 'Fewer than 6 organizations: no figure is shown, since none could have at least 3 organizations with it and 3 without' } as any} />)
    const intro = screen.getByText(/^Counts of organizations only/).textContent ?? ''
    expect(intro).toBe('Counts of organizations only: a count is shown when at least 3 organizations have it and at least 3 do not. '
      + 'Fewer than 6 organizations: no figure is shown, since none could have at least 3 organizations with it and 3 without.')
    expect(screen.getByText('2 not shown: fewer than 3 organizations have it, or fewer than 3 do not')).toBeTruthy()
  })
})
