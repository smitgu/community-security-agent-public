import { render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

// the globe draws with WebGL, which jsdom has not: the screens around it are what is tested here
vi.mock('../src/globe/GlobeView', () => ({ GlobeView: () => null, getGlobe: () => null }))

import App from '../src/App'
import { useStore } from '../src/store'
import { Progress } from '../src/ui/Progress'
import { LiveEvents, liveEvents } from './live'
import { serve, TEST_PLATFORM } from './server'

const INITIAL = useStore.getState()
const OID = 'kairos-pay'

beforeEach(() => {
  useStore.setState(INITIAL, true)
  liveEvents()
})

const progress = (step: string, info: Record<string, unknown> = {}) =>
  LiveEvents.send('progress', { type: 'progress', org: OID, step, ts: Date.now() / 1000, ...info })

describe('The live progress of an analysis', () => {
  it('counts the agent’s steps, its reads of the files and its shared-record lookups as the events arrive', async () => {
    serve()
    render(<App />)
    await waitFor(() => expect(useStore.getState().bundle?.meta.id).toBe(OID))
    await progress('start', { files: 5 })
    expect(await screen.findByText(`${TEST_PLATFORM}'s agent · step 1`)).toBeTruthy()
    await progress('agent', { kind: 'tool', tool: 'select_tools', input: 'orrery', n: 6 }) // loading tools reads no file
    await progress('agent', { kind: 'tool', tool: 'read_file', input: 'README.md', n: 7 })
    await progress('agent', { kind: 'tool', tool: 'threat_intel', input: 'key compromise', n: 26 })
    await progress('agent', { kind: 'observation', tool: 'threat_intel', ok: true, summary: '2 records', n: 26 })
    expect(screen.getByText(`${TEST_PLATFORM}'s agent · step 26`)).toBeTruthy()
    expect(screen.getByText(/of your files$/).textContent).toBe('1 read of your files')
    expect(screen.getByText(/shared-record lookup/).textContent).toBe('1 shared-record lookup')
    // Each displayed step describes the action. Loading tools does not count as a step.
    expect(screen.getByText('› searching threat intelligence: key compromise')).toBeTruthy()
    expect(screen.getByText('› reading a file: README.md')).toBeTruthy()
    expect(document.querySelector('.plog')?.textContent).not.toMatch(/select_tools|read_file|threat_intel|orrery$/)
    expect(screen.queryByText(/reading 5 files/)).toBeNull()
  })

  it('folds what the model wrote once the agent takes its next step', async () => {
    serve()
    render(<App />)
    await waitFor(() => expect(useStore.getState().bundle?.meta.id).toBe(OID))
    await progress('start', { files: 5 })
    await progress('agent', { kind: 'delta', text: 'Looking at the custody setup', n: 3 })
    expect(useStore.getState().live[`org:${OID}`]).toBe('Looking at the custody setup')
    await progress('agent', { kind: 'tool', tool: 'read_file', input: 'custody.md', n: 4 })
    expect(useStore.getState().live[`org:${OID}`] ?? '').toBe('')
  })

  it('links a paused analysis to the connected platform', () => {
    const url = 'https://platform.example.test/decisions/analysis'
    useStore.getState().set({
      orgId: OID,
      installation: { platform: { name: 'Team platform' } },
      progress: [{ step: 'error', ts: 0, info: { resolveInPlatform: true, resolveAt: url } }],
    })
    render(<Progress />)
    expect(screen.getByRole('link', { name: 'Open it in Team platform' }).getAttribute('href')).toBe(url)
  })
})
