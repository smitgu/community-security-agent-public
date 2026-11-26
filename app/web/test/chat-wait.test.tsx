import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, expect, it, vi } from 'vitest'
import { ChatDock } from '../src/ui/ChatDock'
import { useStore } from '../src/store'
import { SESSION, TEST_PLATFORM } from './server'
import { draftKey, saveDraft } from '../src/drafts'

const INITIAL = useStore.getState()
const KEY = `org:${SESSION.org}`
const URL = 'https://platform.example/approve/task-42?decision=review'
const DECISION_LINK = /^(?:Decide in|Open (?:it|the conversation) in) /
const SUMMARY = 'Add the reviewed source to the organization'
const WAIT = `Waiting for your decision in ${TEST_PLATFORM}: ${SUMMARY}. Decide there; Orrery carries on once you have.`
const SHARED = `Orrery is publishing the shared records to ${TEST_PLATFORM} first; the answer begins once they are there`
const conversation = { id: 'conversation-42', title: 'Review the source' }
const turn = (steps: any[]) => ({ id: 'turn-42', question: 'Review this source', status: 'running' as const, steps })

function serve(turns: any[], stop?: () => Promise<any>) {
  const requests: string[] = []
  vi.stubGlobal('fetch', vi.fn(async (input: string, init?: RequestInit) => {
    const path = new globalThis.URL(input, 'http://localhost').pathname.replace('/api', '')
    const method = init?.method ?? 'GET'
    requests.push(`${method} ${path}`)
    let body
    if (path === '/chat/conversations' && method === 'GET') body = { conversations: [conversation] }
    else if (path === '/chat' && method === 'GET') body = { conversation, turns, running: turns.some(t => t.status === 'running' || t.stop_pending) }
    else if (path === '/chat/stop' && method === 'POST' && stop) body = await stop()
    else throw Error(`Unexpected ${method} ${path}`)
    return { ok: true, status: 200, statusText: 'OK', json: async () => structuredClone(body) }
  }))
  return requests
}

beforeEach(() => {
  useStore.setState(INITIAL, true)
  useStore.getState().set({ auth: SESSION as any, orgId: SESSION.org, chatOpen: true,
    installation: { platform: { name: TEST_PLATFORM } } })
})

it('keeps a live Task decision URL and its actual sentence while suppressing model output placeholders', async () => {
  serve([turn([{ kind: 'wait', thought: WAIT, step: 2, summary: SUMMARY, url: URL }])])
  render(<ChatDock />)
  const link = await screen.findByRole('link', { name: `Decide in ${TEST_PLATFORM}` })
  expect(link.getAttribute('href')).toBe(URL)
  expect(link.getAttribute('target')).toBe('_blank')
  expect(link.getAttribute('rel')).toContain('noreferrer')
  expect(screen.getByText(WAIT)).toBeTruthy()
  expect(screen.getByRole('button', { name: new RegExp(`waiting for your decision in ${TEST_PLATFORM}`) })).toBeTruthy()
  expect(document.querySelector('.chat-dock')?.textContent).not.toMatch(/waiting for the shared records|no output yet|reading the work so far/)
  expect(screen.getByRole('button', { name: 'Stop' })).toBeTruthy()
})

it('puts away an ended decision wait and shows progress followed by the actual answer', async () => {
  const step = { kind: 'wait', thought: WAIT, summary: SUMMARY, url: URL }
  serve([turn([step])])
  render(<ChatDock />)
  await screen.findByRole('link', { name: `Decide in ${TEST_PLATFORM}` })
  act(() => useStore.getState().setChat(KEY, [turn([{ ...step, over: true }, { kind: 'tool', tool: 'read_file', input: 'README.md' }])]))
  expect(screen.queryByRole('link', { name: `Decide in ${TEST_PLATFORM}` })).toBeNull()
  expect(screen.queryByText(WAIT)).toBeNull()
  expect(screen.getByRole('button', { name: /reading a file/ })).toBeTruthy()
  act(() => useStore.getState().setChat(KEY, [{ ...turn([{ ...step, over: true }]), status: 'done', answer: 'The reviewed source was added.' }]))
  expect(await screen.findByText('The reviewed source was added.')).toBeTruthy()
  expect(screen.queryByRole('button', { name: 'Stop' })).toBeNull()
})

it('keeps the earlier shared-record publication wait with no decision link', async () => {
  serve([turn([{ kind: 'wait', thought: SHARED }])])
  render(<ChatDock />)
  expect(await screen.findByRole('button', { name: /waiting for the shared records/ })).toBeTruthy()
  expect(screen.getByText(SHARED)).toBeTruthy()
  expect(screen.queryByRole('link', { name: DECISION_LINK })).toBeNull()
  expect(document.querySelector('.chat-dock')?.textContent).not.toMatch(/no output yet|reading the work so far/)
})

it('keeps Stop available when the typed response has not confirmed cancellation', async () => {
  let attempts = 0
  const requests = serve([turn([{ kind: 'wait', thought: WAIT, summary: SUMMARY, url: URL }])], async () => {
    attempts++
    return { stopped: false, failed: true, reason: `${TEST_PLATFORM} has not confirmed that this task stopped.` }
  })
  render(<ChatDock />)
  const stop = await screen.findByRole('button', { name: 'Stop' })
  fireEvent.click(stop)
  await waitFor(() => expect(attempts).toBe(1))
  await waitFor(() => expect(useStore.getState().toast.some(t => t.text.includes('not confirmed'))).toBe(true))
  expect(useStore.getState().chats[KEY][0].status).toBe('running')
  fireEvent.click(screen.getByRole('button', { name: 'Stop' }))
  await waitFor(() => expect(attempts).toBe(2))
  expect(requests.filter(r => r === 'POST /chat/stop')).toHaveLength(2)
})

const STOP_UNCONFIRMED = `Stop was requested, but ${TEST_PLATFORM} has not confirmed that the task ended. Press Stop again.`
const DRAFT = 'Keep this question for later'
function pendingTurn(status = 'not-completed') {
  return { ...turn([{ kind: 'wait', thought: WAIT, summary: SUMMARY, url: URL, over: true }]),
    status, code: 'interrupted', error: STOP_UNCONFIRMED, stop_pending: true,
    task_id: 'task-42', context_id: 'context-42', resolveAt: null, resolveInPlatform: false }
}
function keepDraft() {
  saveDraft(draftKey(SESSION.subject, SESSION.org, 'chat', KEY, conversation.id), DRAFT)
}

it.each(['not-completed', 'error'])('keeps Stop reachable after a %s reader ends with cancellation unconfirmed', async (status) => {
  keepDraft()
  serve([pendingTurn(status)], async () => ({ stopped: false, pending: true, failed: true, task_id: 'task-42', reason: STOP_UNCONFIRMED }))
  render(<ChatDock />)
  await screen.findByDisplayValue(DRAFT)
  expect(await screen.findByRole('button', { name: 'Stop' })).toBeTruthy()
  expect((document.querySelector('.chat-input textarea') as HTMLTextAreaElement).disabled).toBe(true)
  expect((screen.getByRole('button', { name: 'New' }) as HTMLButtonElement).disabled).toBe(true)
  expect((screen.getByRole('button', { name: 'Try this question again' }) as HTMLButtonElement).disabled).toBe(true)
  expect(document.querySelector('.chat-dock')?.textContent).toContain(STOP_UNCONFIRMED)
  expect(screen.queryByRole('link', { name: DECISION_LINK })).toBeNull()
  expect(screen.queryByText('Stopped')).toBeNull()
})

it.each(['canceled', 'completed', 'failed', 'rejected'])('keeps the draft until a repeated Stop receives the actual %s acknowledgement', async (state) => {
  keepDraft()
  let attempts = 0
  const turns: any[] = [pendingTurn()]
  const requests = serve(turns, async () => {
    attempts++
    if (attempts === 1) return { stopped: false, pending: true, failed: true, task_id: 'task-42', reason: STOP_UNCONFIRMED }
    turns[0] = { ...turns[0], stop_pending: false,
      ...(state === 'canceled' ? { status: 'stopped', code: 'stopped', error: 'The task stopped before its answer finished.' }
        : { error: `That task already ended in ${TEST_PLATFORM}.` }) }
    return { stopped: state === 'canceled', pending: false, state, task_id: 'task-42',
      ...(state === 'canceled' ? {} : { reason: `That task already ended in ${TEST_PLATFORM}.` }) }
  })
  render(<ChatDock />)
  await screen.findByDisplayValue(DRAFT)
  fireEvent.click(await screen.findByRole('button', { name: 'Stop' }))
  await waitFor(() => expect(attempts).toBe(1))
  expect(useStore.getState().chats[KEY][0].stop_pending).toBe(true)
  expect((document.querySelector('.chat-input textarea') as HTMLTextAreaElement).disabled).toBe(true)
  expect(screen.queryByText('Stopped')).toBeNull()
  fireEvent.click(screen.getByRole('button', { name: 'Stop' }))
  await waitFor(() => expect(useStore.getState().chats[KEY][0].stop_pending).toBe(false))
  expect(attempts).toBe(2)
  expect(requests.filter(r => r === 'POST /chat/stop')).toHaveLength(2)
  expect(requests.slice(requests.lastIndexOf('POST /chat/stop') + 1)).toContain('GET /chat')
  expect(screen.queryByRole('button', { name: 'Stop' })).toBeNull()
  const input = screen.getByDisplayValue(DRAFT) as HTMLTextAreaElement
  expect(input.disabled).toBe(false)
  expect((screen.getByRole('button', { name: 'Send' }) as HTMLButtonElement).disabled).toBe(false)
  expect((screen.getByRole('button', { name: 'New' }) as HTMLButtonElement).disabled).toBe(false)
  expect(screen.queryByRole('link', { name: DECISION_LINK })).toBeNull()
  if (state === 'canceled') expect(screen.getByText('Stopped')).toBeTruthy()
  else expect(screen.queryByText('Stopped')).toBeNull()
})
