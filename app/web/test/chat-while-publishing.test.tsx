import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, expect, it, vi } from 'vitest'
import { ChatDock } from '../src/ui/ChatDock'
import { useStore } from '../src/store'
import { SESSION, TEST_PLATFORM } from './server'
import type { AuthSession } from '../src/types'

const INITIAL = useStore.getState()
const AUTH = SESSION as AuthSession
const WAITING = `Orrery is publishing the shared records to ${TEST_PLATFORM} first; the answer begins once they are there`

beforeEach(() => {
  useStore.setState(INITIAL, true)
  useStore.getState().set({ auth: AUTH, orgId: AUTH.org, chatOpen: true })
})

// The question asked first waits for the shared records' publication: it shows as running, with what it waits for, and
// a second Send is told that it is still being answered, never that the connection broke.
it('shows a question that waits for the publication and says a second one waits for its answer', async () => {
  const conversation = { id: 'c1', title: 'Urgent' }
  let turns: any[] = [], running = false
  vi.stubGlobal('fetch', vi.fn(async (input: string, init?: RequestInit) => {
    const path = new URL(input, 'http://localhost').pathname.replace('/api', ''), method = init?.method ?? 'GET'
    const answer = (status: number, body: any) => ({ ok: status < 400, status, statusText: status < 400 ? 'OK' : 'Conflict',
      json: async () => structuredClone(body) })
    if (path === '/chat/conversations' && method === 'GET') return answer(200, { conversations: [conversation] })
    if (path === '/chat' && method === 'GET') return answer(200, { conversation, turns, running })
    if (path === '/chat' && method === 'POST') {
      // the first question, asked in another tab, is running on the server: this one is refused
      turns = [{ id: 't1', question: 'What is most urgent?', status: 'running', steps: [{ kind: 'wait', thought: WAITING }] }]
      running = true
      return answer(409, { detail: 'the agent is still answering the previous question' })
    }
    throw Error(`Unexpected ${method} ${path}`)
  }))
  render(<ChatDock />)
  const box = await screen.findByPlaceholderText('Ask Orrery…')
  fireEvent.change(box, { target: { value: 'And then?' } })
  fireEvent.click(screen.getByRole('button', { name: 'Send' }))
  expect(await screen.findByRole('button', { name: 'Stop' })).toBeTruthy()
  expect(screen.getByText(WAITING)).toBeTruthy()
  expect(screen.getByRole('button', { name: /waiting for the shared records/ })).toBeTruthy()
  await waitFor(() => expect(useStore.getState().toast.map((t) => t.text))
    .toContain('Orrery is still answering the previous question. Send this one once that answer is in.'))
  expect(document.querySelector('.chat-dock')!.textContent).not.toMatch(/interrupted|Delivery is not yet known/)
  expect((screen.getByPlaceholderText('Orrery is answering…') as HTMLTextAreaElement).value).toBe('And then?')
})

function serve(turns: any[]) {
  const conversation = { id: 'c1', title: 'Urgent' }
  vi.stubGlobal('fetch', vi.fn(async (input: string, init?: RequestInit) => {
    const path = new URL(input, 'http://localhost').pathname.replace('/api', ''), method = init?.method ?? 'GET'
    const result = path === '/chat/conversations' ? { conversations: [conversation] }
      : path === '/chat' && method === 'GET' ? { conversation, turns, running: true } : null
    if (!result) throw Error(`Unexpected ${method} ${path}`)
    return { ok: true, status: 200, statusText: 'OK', json: async () => structuredClone(result) }
  }))
}

// Nothing is asked of the model while a question waits for the shared records: the dock says what it waits for, never
// "no output yet" with that the model is reading the work so far (seen on a real stand, 1m 30s into the wait). Once the
// wait is over the model works, and the dock says so as for any question.
it('says only the wait while a question waits for the shared records, and what the model does once it is over', async () => {
  const waiting = { id: 't1', question: 'What is most urgent?', status: 'running', steps: [{ kind: 'wait', thought: WAITING }] }
  serve([waiting])
  const { unmount } = render(<ChatDock />)
  expect(await screen.findByRole('button', { name: /waiting for the shared records/ })).toBeTruthy()
  expect(document.querySelector('.chat-dock')!.textContent).not.toMatch(/no output yet|reading the work so far/)
  unmount()
  useStore.setState(INITIAL, true)
  useStore.getState().set({ auth: AUTH, orgId: AUTH.org, chatOpen: true })
  serve([{ ...waiting, steps: [{ kind: 'wait', thought: WAITING, over: true }] }])
  render(<ChatDock />)
  await screen.findByText(/no output yet/)
  const dock = document.querySelector('.chat-dock')!.textContent!
  expect(dock).not.toMatch(/waiting for the shared records/)
  expect(dock).not.toContain(WAITING)
})
