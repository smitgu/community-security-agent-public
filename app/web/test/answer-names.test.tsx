import { render, screen } from '@testing-library/react'
import { beforeEach, expect, it, vi } from 'vitest'
import { ChatDock } from '../src/ui/ChatDock'
import { useStore } from '../src/store'
import { SESSION } from './server'
import type { AuthSession } from '../src/types'

const INITIAL = useStore.getState()
const AUTH = SESSION as AuthSession

beforeEach(() => {
  useStore.setState(INITIAL, true)
  useStore.getState().set({
    auth: AUTH, orgId: AUTH.org, chatOpen: true,
    clusters: [{ id: 'ext:pypdf', name: 'pypdf', category: 'infra', layer: 'orbit', position: [0, 0, 0], addressCount: 0, aliases: [] }],
    items: [{ id: 'HACK:lumbrook-2026', kind: 'incident', title: 'Lumbrook payout rail breach', summary: '', severity: null,
      targets: [], date: null, lossUsd: null, stats: {}, related: [], actors: [], addressCount: 0 }] as any,
    bundle: { meta: { id: AUTH.org }, org: { components: [] }, triage: {
      assessments: [{ id: 'A1', title: 'Payout signing key held on one host' }],
      chokepoints: [{ id: 'CP:npm-registry', title: 'Packages from the npm registry' }] } } as any,
  })
})

// As answers with sources do in well-known assistants: each source by its name, in the text and in the chips, never by
// Orrery's own id (seen on the trial VM: "(A1)", "CP:ext:pypdf", "CP:npm-registry", "CP:ext:lab-maintainer").
it('names the findings, chokepoints, targets and records an answer cites, in its text and its chips', async () => {
  const conversation = { id: 'c1', title: 'Right now' }
  const turns = [{
    id: 't1', question: 'What must we do right now?', status: 'done', llm: 'vertex:m',
    answer: '*Decision*: rotate the payout key (A1). Pin `CP:ext:pypdf` and watch CP:npm-registry; HACK:lumbrook-2026 '
      + 'shows why. CVE-2024-3772 stays as it is.',
    citations: [{ ref: 'A1', kind: 'finding', ok: true }, { ref: 'CP:npm-registry', kind: 'chokepoint', ok: true },
      { ref: 'CP:ext:lab-maintainer', kind: 'chokepoint', ok: true }, { ref: 'HACK:lumbrook-2026', kind: 'record', ok: true }],
    suggested: ['Who maintains CP:ext:pypdf?'], missing: ['Who signs for A1'],
  }]
  vi.stubGlobal('fetch', vi.fn(async (input: string, init?: RequestInit) => {
    const path = new URL(input, 'http://localhost').pathname.replace('/api', ''), method = init?.method ?? 'GET'
    const result = path === '/chat/conversations' ? { conversations: [conversation] }
      : path === '/chat' && method === 'GET' ? { conversation, turns, running: false } : null
    if (!result) throw Error(`Unexpected ${method} ${path}`)
    return { ok: true, status: 200, statusText: 'OK', json: async () => structuredClone(result) }
  }))
  render(<ChatDock />)
  await screen.findByText(/rotate the payout key/)
  const text = document.querySelector('.turn .a')!.textContent!
  for (const name of ['Payout signing key held on one host', 'pypdf', 'Packages from the npm registry',
    'Lumbrook payout rail breach', 'lab maintainer', 'CVE-2024-3772'])
    expect(text).toContain(name)
  const dock = document.querySelector('.chat-dock')!.textContent!
  for (const id of ['(A1)', 'CP:', 'ext:', 'HACK:']) expect(dock).not.toContain(id)
  expect(screen.getByRole('button', { name: 'Who maintains pypdf?' })).toBeTruthy()
  expect(dock).toContain('Who signs for Payout signing key held on one host')
  // the chip still opens what it names
  const chip = [...document.querySelectorAll('.ref-chip')].find((c) => c.textContent === 'Packages from the npm registry')!
  chip.dispatchEvent(new MouseEvent('click', { bubbles: true }))
  expect(useStore.getState().selection).toEqual({ kind: 'chokepoint', id: 'CP:npm-registry' })
})

// What the agent looked up names each reference as the answer does, while it answers and in the list of its lookups
// (seen on a stand: "reading a finding CP:ext:pypdf").
it('names what the agent looked up instead of showing its ids', async () => {
  const conversation = { id: 'c1', title: 'Right now' }
  const turns = [{ id: 't1', question: 'Who maintains our PDF parser?', status: 'running', llm: 'vertex:m',
    steps: [{ kind: 'tool', tool: 'finding', input: 'A1' }, { kind: 'tool', tool: 'finding', input: 'CP:ext:pypdf' }] }]
  vi.stubGlobal('fetch', vi.fn(async (input: string, init?: RequestInit) => {
    const path = new URL(input, 'http://localhost').pathname.replace('/api', ''), method = init?.method ?? 'GET'
    const result = path === '/chat/conversations' ? { conversations: [conversation] }
      : path === '/chat' && method === 'GET' ? { conversation, turns, running: true } : null
    if (!result) throw Error(`Unexpected ${method} ${path}`)
    return { ok: true, status: 200, statusText: 'OK', json: async () => structuredClone(result) }
  }))
  render(<ChatDock />)
  expect(await screen.findByRole('button', { name: /2 lookups · reading a finding: pypdf/ })).toBeTruthy()
  const steps = document.querySelector('.steps-list')!.textContent!
  expect(steps).toContain('Payout signing key held on one host')
  for (const id of ['A1', 'CP:', 'ext:']) expect(steps).not.toContain(id)
})
