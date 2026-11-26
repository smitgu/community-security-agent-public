import { render, renderHook, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { api } from '../src/api'
import { realControls } from '../src/realControls'
import { useStore } from '../src/store'
import { CapabilitiesTab } from '../src/ui/Capabilities'
import { NowSection, type Control } from '../src/ui/Incidents'
import { OrgEvidence } from '../src/ui/OrgEvidence'
import { useClientYours } from '../src/ui/StandardsLinks'

const INITIAL = useStore.getState()
beforeEach(() => {
  useStore.setState(INITIAL, true)
  vi.restoreAllMocks()
})

const SCRIPTED: Control = { id: 'pause', name: 'Pause the payout release job', time_to_effect: 'unknown', missing: ['who', 'where'] }
const REAL: Control = { id: 'hold', name: 'Hold all releases', time_to_effect: 'within 5 minutes', missing: [] }

const setControls = (llm: string, controls: Control[]) =>
  useStore.setState({ orgId: 'kairos-pay', incidents: { items: [], controls: { llm, controls } } as any })

describe('what is derived from a scripted result is neither counted nor named', () => {
  it('the selector gives no control for either mark of a scripted reply, and the same empty list each time', () => {
    for (const llm of ['mock', 'default:mock']) expect(realControls({ llm, controls: [SCRIPTED] })).toEqual([])
    expect(realControls({ llm: 'mock', controls: [SCRIPTED] })).toBe(realControls(null))
    expect(realControls({ llm: 'claude', controls: [SCRIPTED] })).toEqual([SCRIPTED])
    expect(realControls({ controls: [REAL] })).toEqual([REAL])
  })

  it('Use: the strip counts and names nothing of a scripted set', () => {
    setControls('mock', [SCRIPTED])
    render(<NowSection />)
    const said = document.querySelector('.nc-ready')?.textContent ?? ''
    expect(said).toContain('No response controls on record: reading them from your files needs an agent.')
    expect(said).not.toMatch(/none can run yet|details? still missing|Pause the payout release job|unknown/)
  })

  it('Use: a real set is counted and named as before', () => {
    setControls('claude', [REAL])
    render(<NowSection />)
    expect(document.querySelector('.nc-ready')?.textContent).toMatch(/1 response control ready to run|Hold all releases/)
  })

  it('Can do: the example stays under its tag, said as an example, with no date or claim of reading', () => {
    useStore.setState({ orgId: 'kairos-pay', incidents: { items: [], controls: { llm: 'mock', at: '2026-10-08T11:00:00Z', controls: [SCRIPTED] } } as any })
    render(<CapabilitiesTab />)
    expect(screen.getByText(/MOCK · fixed text, not an analysis/)).toBeTruthy()
    expect(screen.getByText('An example of the form a response control takes. Nothing was read from your files.')).toBeTruthy()
    expect(screen.getByText('Pause the payout release job')).toBeTruthy()
    const text = document.querySelector('.cap-list')?.textContent ?? ''
    expect(text).not.toMatch(/read by your agent|quoted words|still miss details|2026/)
  })

  it('Can do: a real set keeps its own intro', () => {
    useStore.setState({ orgId: 'kairos-pay', incidents: { items: [], controls: { llm: 'claude', at: '2026-10-08T11:00:00Z', controls: [REAL] } } as any })
    render(<CapabilitiesTab />)
    expect(screen.getByText(/read by your agent from your own files/)).toBeTruthy()
  })

  it('the standards rows and the globe take no response control from a scripted set', () => {
    setControls('mock', [SCRIPTED])
    expect(JSON.stringify(renderHook(() => useClientYours()).result.current)).not.toContain('Pause the payout release job')
    setControls('claude', [REAL])
    expect(JSON.stringify(renderHook(() => useClientYours()).result.current)).toContain('Hold all releases')
  })

  it('mixed: a real set is named while a scripted one in the same store is not', () => {
    setControls('claude', [REAL])
    const first = renderHook(() => useClientYours()).result.current
    setControls('mock', [SCRIPTED, REAL])
    const second = renderHook(() => useClientYours()).result.current
    expect(JSON.stringify(first)).toContain('Hold all releases')
    expect(JSON.stringify(second)).not.toMatch(/Hold all releases|Pause the payout release job/)
  })

  const evidence = (d: object) => vi.spyOn(api, 'get').mockResolvedValue(d as any)

  it('What informed it: with only scripted results it says an agent is needed, never a count', async () => {
    useStore.setState({ orgId: 'kairos-pay' })
    evidence({ rows: [], decisions: 0, scripted: true })
    render(<OrgEvidence />)
    expect(await screen.findByText('No decisions yet: an analysis needs an agent.')).toBeTruthy()
    expect(document.body.textContent).not.toMatch(/For each of your/)
  })

  it('What informed it: with no analysis at all it keeps its earlier words', async () => {
    useStore.setState({ orgId: 'kairos-pay' })
    evidence({ rows: [], decisions: 0 })
    render(<OrgEvidence />)
    expect(await screen.findByText('No analysis yet.')).toBeTruthy()
  })

  it('What informed it: real decisions are counted when scripted ones were left out beside them', async () => {
    useStore.setState({ orgId: 'kairos-pay' })
    evidence({
      rows: [{ info: 'own-files', label: 'Your own files', standard: '', position: '', decisions: 1,
        examples: [{ id: 'a1', kind: 'finding', title: 'Real finding', facts: [] }] }],
      decisions: 1,
      scripted: true,
    })
    render(<OrgEvidence />)
    await waitFor(() => expect(document.body.textContent).toMatch(/For each of your 1 decisions/))
    expect(document.body.textContent).not.toMatch(/needs an agent/)
  })
})
