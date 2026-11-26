import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

// the globe draws with WebGL, which jsdom has not: the screens around it are what is tested here
vi.mock('../src/globe/GlobeView', () => ({ GlobeView: () => null, getGlobe: () => null }))

import App from '../src/App'
import { shownStep } from '../src/steps'
import { useStore } from '../src/store'
import { liveEvents } from './live'
import { serve, TEST_PLATFORM } from './server'

const INITIAL = useStore.getState()
const KEY = 'org:kairos-pay'

beforeEach(() => {
  useStore.setState(INITIAL, true)
  liveEvents()
})

// A chat answer describes each lookup in a separate row. Tool loading and raw results stay hidden.
describe('A chat answer’s lookups', () => {
  it('say each step in words, without the tools loaded or what a tool returned', async () => {
    const steps = [
      { kind: 'tool', tool: 'select_tools', input: 'advisories read_file' },
      { kind: 'observation', tool: 'select_tools', ok: true, summary: 'loaded advisories, read_file, shared_records' },
      { kind: 'tool', tool: 'read_file', input: 'README.md' },
      { kind: 'observation', tool: 'read_file', ok: true, summary: '# Kairos Pay No IR plan.' },
      { kind: 'tool', tool: 'advisories', input: 'fastapi' },
      { kind: 'observation', tool: 'advisories', ok: true, summary: '0 advisories' },
    ]
    const chats = { [KEY]: [{ id: 't1', question: 'What must we do right now?', status: 'done', answer: 'Nothing urgent.', steps }] }
    const srv = serve({ platformName: TEST_PLATFORM, chats })
    render(<App />)
    await waitFor(() => expect(useStore.getState().bundle?.meta.id).toBe('kairos-pay'))
    fireEvent.click(screen.getByRole('button', { name: /Ask Orrery/ }))
    fireEvent.click(await screen.findByRole('button', { name: /2 lookups/ }))
    const rows = [...document.querySelectorAll('.steps-list .st')]
    expect(rows.map((r) => r.textContent)).toEqual(['reading a file README.md', 'checking the shared advisories fastapi'])
    expect(rows.every((r) => !r.classList.contains('tool'))).toBe(true)
    const said = document.querySelector('.steps')?.textContent ?? ''
    for (const raw of ['loaded', 'read_file', 'select_tools', '→', 'No IR plan', '0 advisories']) expect(said).not.toContain(raw)
    expect(srv.unknown).toEqual([])
  })

  // Seen on a stand: an answer that looked nothing up showed "0 lookups ▾" over two empty rows, the steps of what the
  // model wrote (delta, final), which the answer itself says.
  it('are not shown over an answer that looked nothing up', async () => {
    const steps = [{ kind: 'delta', text: '{"answer": "Nothing urgent."}' }, { kind: 'final' }]
    const chats = { [KEY]: [{ id: 't1', question: 'What must we do right now?', status: 'done', answer: 'Nothing urgent.', steps }] }
    serve({ platformName: TEST_PLATFORM, chats })
    render(<App />)
    await waitFor(() => expect(useStore.getState().bundle?.meta.id).toBe('kairos-pay'))
    fireEvent.click(screen.getByRole('button', { name: /Ask Orrery/ }))
    await screen.findByText('Nothing urgent.')
    expect(screen.queryByRole('button', { name: /lookup/ })).toBeNull()
    expect(document.querySelector('.steps')).toBeNull()
  })

  it('follow one rule with the analysis’s progress', () => {
    expect(shownStep('tool', 'read_file')).toBe(true)
    expect(shownStep('tool_start', 'advisories')).toBe(true)
    expect(shownStep('plan')).toBe(true)
    expect(shownStep('tool', 'select_tools')).toBe(false)
    expect(shownStep('tool_start', 'select_tools')).toBe(false)
    expect(shownStep('observation', 'read_file')).toBe(false)
  })
})
