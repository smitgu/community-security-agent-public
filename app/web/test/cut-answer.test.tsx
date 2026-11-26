import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, expect, it, vi } from 'vitest'
import { ChatDock } from '../src/ui/ChatDock'
import { useStore } from '../src/store'
import { SESSION } from './server'
import type { AuthSession } from '../src/types'

const INITIAL = useStore.getState()
const AUTH = SESSION as AuthSession
const CUT = { reason: 'max_tokens', notice: 'This answer stopped at its length limit.', continue: { message: 'Continue' } }

beforeEach(() => {
  useStore.setState(INITIAL, true)
  useStore.getState().set({ auth: AUTH, orgId: AUTH.org, chatOpen: true })
})

function server(turns: any[]) {
  const posts: any[] = []
  vi.stubGlobal('fetch', vi.fn(async (input: string, init?: RequestInit) => {
    const u = new URL(input, 'http://localhost'), path = u.pathname.replace('/api', ''), method = init?.method ?? 'GET'
    const body = JSON.parse(String(init?.body ?? '{}'))
    const conversation = { id: 'c1', title: 'Long answer' }
    let result: any
    if (path === '/chat/conversations' && method === 'GET') result = { conversations: [conversation] }
    else if (path === '/chat' && method === 'GET') result = { conversation, turns, running: false }
    else if (path === '/chat' && method === 'POST') { posts.push(body); result = { started: true, conversation } }
    else throw Error(`Unexpected ${method} ${path}`)
    return { ok: true, status: 200, statusText: 'OK', json: async () => structuredClone(result) }
  }))
  return posts
}

// A cut answer keeps the backend's notice. Continue uses the supplied message in the same conversation.
it('shows an answer that stopped at its length limit as the answer, with its line and Continue on the last one', async () => {
  const posts = server([
    { id: 't1', question: 'List every finding', status: 'done', answer: 'First, the bridge key.', cut: CUT, llm: 'vertex:m' },
    { id: 't2', question: 'Continue', status: 'done', answer: 'Then the custody signer.', cut: CUT, llm: 'vertex:m' },
  ])
  render(<ChatDock />)
  await screen.findByText('Then the custody signer.')
  expect(screen.getByText('First, the bridge key.')).toBeTruthy()
  const lines = [...document.querySelectorAll('.turn .cut')]
  expect(lines.map((l) => l.textContent)).toEqual(['This answer stopped at its length limit.',
    'This answer stopped at its length limit.Continue'])
  expect(document.querySelector('.turn .a.err')).toBeNull()
  expect(screen.queryByText(/Not answered|Try this question again/)).toBeNull()
  fireEvent.click(screen.getByRole('button', { name: 'Continue' }))
  await waitFor(() => expect(posts).toEqual([{ key: 'org:kairos-pay', conversation: 'c1', message: 'Continue', continue: true }]))
  expect(screen.getAllByText('Continue').length).toBeGreaterThan(0)
})
