import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, expect, it, vi } from 'vitest'
import { ChatDock } from '../src/ui/ChatDock'
import { Toasts } from '../src/ui/Toasts'
import { useStore } from '../src/store'
import { keepPlace, restorePlace } from '../src/place'
import { SESSION } from './server'
import type { AuthSession } from '../src/types'
import type { ChatTurn } from '../src/ui/ChatDock'

const INITIAL = useStore.getState()
const AUTH = SESSION as AuthSession
const KEY = 'org:kairos-pay'
const old = { id: 'c1', title: 'Bridge review', turns: [{ id: 't1', question: 'Our next step?', status: 'done', answer: 'Rotate the key.' }] }

beforeEach(() => {
  useStore.setState(INITIAL, true)
  useStore.getState().set({ auth: AUTH, orgId: AUTH.org, chatOpen: true })
})

function server() {
  const rows: any[] = [structuredClone(old), { id: 'organization-before-0.3.1', title: 'Organization conversation (before 0.3.1)',
    read_only: true, turns: [{ id: 'legacy', question: 'Earlier team question', status: 'done', answer: 'Earlier shared answer',
      approvals: [{ id: 'pending', status: 'pending', summary: 'Old action', action: 'record_review' }] }] }]
  const calls: { path: string; method: string; body: any; query: URLSearchParams }[] = []
  let failSend = false
  let loseSend = false
  let failRecovery = false, failRead = false
  let delayRestore: (() => Promise<void>) | undefined
  let delaySend: (() => Promise<void>) | undefined
  vi.stubGlobal('fetch', vi.fn(async (input: string, init?: RequestInit) => {
    const u = new URL(input, 'http://localhost'), path = u.pathname.replace('/api', ''), method = init?.method ?? 'GET'
    const body = JSON.parse(String(init?.body ?? '{}')), cid = u.searchParams.get('conversation') ?? body.conversation
    calls.push({ path, method, body, query: u.searchParams })
    if (path === '/chat' && method === 'POST' && delaySend) await delaySend()
    let status = 200, result: any = {}
    if (path === '/chat/conversations' && method === 'GET') result = { conversations: rows.filter((c) => !c.deleted) }
    else if (path === '/chat/conversations' && method === 'POST') {
      const c = { id: `c${rows.length + 1}`, title: 'New conversation', turns: [] }
      rows.unshift(c); result = { conversation: c }
    } else if (path === '/chat' && method === 'GET') {
      if (failRead) return { ok: false, status: 503, json: async () => ({ detail: 'Saved state is not reachable yet' }) }
      const c = cid ? rows.find((c) => c.id === cid && !c.deleted) : rows.find((c) => !c.deleted && !c.read_only)
      if (!c) { status = 404; result = { detail: 'this conversation is not available to you' } }
      else result = { conversation: c, turns: c.turns, running: c.turns.some((t: any) => t.status === 'running') }
    } else if (path === '/chat' && method === 'DELETE') {
      rows.find((c) => c.id === cid).deleted = true
      result = { deleted: { id: cid, server_now: Date.now() / 1000, undo_until: Date.now() / 1000 + 60, undo_token: `receipt-${cid}` } }
    }
    else if (/\/chat\/conversations\/[^/]+\/restore$/.test(path)) {
      if (delayRestore) await delayRestore()
      const c = rows.find((c) => path.includes(c.id)); c.deleted = false; result = { conversation: c }
    } else if (path.startsWith('/chat/conversations/') && method === 'PATCH') {
      const c = rows.find((c) => path.endsWith(c.id)); c.title = body.title; result = { conversation: c }
    } else if (path === '/chat' && method === 'POST' && loseSend) {
      rows.find(c => c.id === cid).turns.push({ id: 'lost-answer', question: body.message, status: 'done', answer: 'The exact request was saved; your claim still waits for review.' })
      status = 503; result = { detail: 'Response lost after saving' }
      failRead = failRecovery
    } else if (path === '/chat' && method === 'POST' && failSend) { status = 503; result = { detail: 'The server is restarting. Try again.' } }
    else throw Error(`Unexpected ${method} ${path}`)
    return { ok: status === 200, status, statusText: 'OK', json: async () => structuredClone(result) }
  }))
  return { rows, calls, fail: () => { failSend = true }, lose: (unknown = false) => { loseSend = true; failRecovery = unknown }, restoreReads: () => { failRead = false }, delaySend: (wait: () => Promise<void>) => { delaySend = wait }, delayRestore: (wait: () => Promise<void>) => { delayRestore = wait } }
}

it('keeps active composition in the unsent question', async () => {
  const srv = server()
  render(<ChatDock />)
  await screen.findByText('Rotate the key.')
  const input = screen.getByPlaceholderText('Ask Orrery…') as HTMLTextAreaElement
  fireEvent.change(input, { target: { value: '変換中の質問' } })
  fireEvent.keyDown(input, { key: 'Enter', keyCode: 13, isComposing: true })
  expect(srv.calls.filter(c => c.path === '/chat' && c.method === 'POST')).toHaveLength(0)
  expect(input.value).toBe('変換中の質問')
})

it('keeps the question during legacy IME confirmation', async () => {
  const srv = server()
  srv.fail()
  render(<ChatDock />)
  await screen.findByText('Rotate the key.')
  const input = screen.getByPlaceholderText('Ask Orrery…') as HTMLTextAreaElement
  fireEvent.change(input, { target: { value: '確定する前の質問' } })
  fireEvent.keyDown(input, { key: 'Enter', keyCode: 229, isComposing: false })
  await waitFor(() => expect(input.disabled).toBe(false))
  expect(srv.calls.filter(c => c.path === '/chat' && c.method === 'POST')).toHaveLength(0)
  expect(input.value).toBe('確定する前の質問')
})

it('sends committed Enter once and keeps one request while it is pending', async () => {
  const srv = server()
  let release: (() => void) | undefined
  srv.fail()
  srv.delaySend(() => new Promise<void>(resolve => { release = resolve }))
  render(<ChatDock />)
  await screen.findByText('Rotate the key.')
  const input = screen.getByPlaceholderText('Ask Orrery…') as HTMLTextAreaElement
  try {
    fireEvent.change(input, { target: { value: 'The committed question' } })
    fireEvent.keyDown(input, { key: 'Enter', keyCode: 13, isComposing: false })
    await waitFor(() => expect(srv.calls.filter(c => c.path === '/chat' && c.method === 'POST')).toHaveLength(1))
    expect(input.disabled).toBe(true)
    fireEvent.keyDown(input, { key: 'Enter', keyCode: 13, isComposing: false })
    expect(srv.calls.filter(c => c.path === '/chat' && c.method === 'POST')).toHaveLength(1)
  } finally {
    release?.()
  }
  await waitFor(() => expect(input.disabled).toBe(false))
})

it('starts a new request clock at Send instead of reusing the clock of a long-idle conversation', async () => {
  const srv = server()
  render(<ChatDock />)
  await screen.findByText('Rotate the key.')
  useStore.getState().set({ liveSince: { [`chat:${KEY}`]: Date.now() - 620_000 }, live: { [`chat:${KEY}:reasoning`]: 'Old reasoning' } })
  let release!: () => void
  srv.delaySend(() => new Promise<void>(resolve => { release = resolve }))
  srv.lose()
  const started = Date.now()
  fireEvent.change(screen.getByPlaceholderText('Ask Orrery…'), { target: { value: 'A fresh request' } })
  fireEvent.click(screen.getByRole('button', { name: 'Send' }))
  expect(await screen.findByText(/no output yet · \d+s/)).toBeTruthy()
  expect(useStore.getState().liveSince[`chat:${KEY}`]).toBeGreaterThanOrEqual(started)
  expect(screen.queryByText('Old reasoning')).toBeNull()
  release()
  await screen.findByText('The exact request was saved; your claim still waits for review.')
})

it('recovers a saved answer after a lost POST response without offering the original request for resend', async () => {
  const srv = server()
  render(<><ChatDock /><Toasts /></>)
  await screen.findByText('Rotate the key.')
  srv.lose()
  fireEvent.change(screen.getByPlaceholderText('Ask Orrery…'), { target: { value: 'Find useful community work' } })
  fireEvent.click(screen.getByRole('button', { name: 'Send' }))
  expect(await screen.findByText('The exact request was saved; your claim still waits for review.')).toBeTruthy()
  expect(screen.getByPlaceholderText('Ask Orrery…')).toHaveProperty('value', '')
  expect(srv.calls.filter(c => c.path === '/chat' && c.method === 'POST')).toHaveLength(1)
  expect(useStore.getState().chatConversations[KEY].id).toBe('c1')
})

it('keeps uncertain delivery until a successful status read and never blindly resends it', async () => {
  const srv = server()
  render(<><ChatDock /><Toasts /></>)
  await screen.findByText('Rotate the key.')
  srv.lose(true)
  fireEvent.change(screen.getByPlaceholderText('Ask Orrery…'), { target: { value: 'Find useful community work' } })
  fireEvent.click(screen.getByRole('button', { name: 'Send' }))
  const check = await screen.findByRole('button', { name: 'Check saved request' })
  fireEvent.click(check)
  await waitFor(() => expect(screen.getByRole('alert').textContent).toContain('Saved state is not reachable'))
  expect(srv.calls.filter(c => c.path === '/chat' && c.method === 'POST')).toHaveLength(1)
  srv.restoreReads()
  fireEvent.click(screen.getByRole('button', { name: 'Check saved request' }))
  expect(await screen.findByText('The exact request was saved; your claim still waits for review.')).toBeTruthy()
  expect(screen.getByPlaceholderText('Ask Orrery…')).toHaveProperty('value', '')
  expect(srv.calls.filter(c => c.path === '/chat' && c.method === 'POST')).toHaveLength(1)
})

it('keeps an earlier conversation through New, rename, reload, deletion and Undo', async () => {
  const srv = server()
  const stop = keepPlace()
  const ui = render(<><ChatDock /><Toasts /></>)
  expect(await screen.findByText('Rotate the key.')).toBeTruthy()
  fireEvent.click(screen.getByRole('button', { name: 'New' }))
  await waitFor(() => expect((screen.getByLabelText('Conversation') as HTMLSelectElement).value).not.toBe('c1'))
  expect(srv.rows.find((c) => c.id === 'c1').turns[0].answer).toBe('Rotate the key.')
  fireEvent.change(screen.getByLabelText('Conversation'), { target: { value: 'c1' } })
  expect(await screen.findByText('Rotate the key.')).toBeTruthy()
  fireEvent.click(screen.getByRole('button', { name: 'Rename' }))
  fireEvent.change(screen.getByLabelText('Conversation name'), { target: { value: 'Monday bridge review' } })
  fireEvent.click(screen.getByRole('button', { name: 'Save name' }))
  await waitFor(() => expect(srv.rows.find((c) => c.id === 'c1').title).toBe('Monday bridge review'))
  stop(); ui.unmount()
  useStore.setState(INITIAL, true)
  useStore.getState().set({ auth: AUTH, orgId: AUTH.org })
  restorePlace(AUTH)
  render(<><ChatDock /><Toasts /></>)
  expect(await screen.findByText('Rotate the key.')).toBeTruthy()
  expect((screen.getByLabelText('Conversation') as HTMLSelectElement).value).toBe('c1')
  fireEvent.click(screen.getByRole('button', { name: 'Delete' }))
  fireEvent.click(await screen.findByRole('button', { name: 'Undo' }))
  expect(await screen.findByText('Rotate the key.')).toBeTruthy()
  expect(srv.calls.filter((c) => c.method === 'DELETE')).toHaveLength(1)
  expect(srv.calls.some((c) => c.path === '/chat/conversations/c1/restore')).toBe(true)
  expect(srv.calls.find((c) => c.path === '/chat/conversations/c1/restore')?.body.undo_token).toBe('receipt-c1')
})

it('recovers an unavailable remembered conversation without losing its unsent draft', async () => {
  const srv = server()
  const ui = render(<ChatDock />)
  await screen.findByText('Rotate the key.')
  fireEvent.change(screen.getByPlaceholderText('Ask Orrery…'), { target: { value: 'Keep this question' } })
  srv.rows.find((c) => c.id === 'c1').deleted = true
  ui.unmount()
  render(<ChatDock />)
  await waitFor(() => expect((screen.getByLabelText('Conversation') as HTMLSelectElement).value).not.toBe('c1'))
  expect(screen.getByPlaceholderText('Ask Orrery…')).toHaveProperty('value', 'Keep this question')
  expect(screen.queryByText('Rotate the key.')).toBeNull()
  expect(screen.queryByRole('alert')).toBeNull()
  expect(srv.calls.filter((c) => c.method === 'POST' && c.path === '/chat/conversations')).toHaveLength(1)
})

it('restores a draft after remount for its person, organization and conversation only', async () => {
  server()
  let ui = render(<ChatDock />)
  await screen.findByText('Rotate the key.')
  fireEvent.change(screen.getByPlaceholderText('Ask Orrery…'), { target: { value: 'My private draft' } })
  ui.unmount()
  useStore.getState().set({ auth: { ...AUTH, subject: 'bob' } })
  ui = render(<ChatDock />)
  await waitFor(() => expect(screen.getByPlaceholderText('Ask Orrery…')).toHaveProperty('disabled', false))
  expect(screen.getByPlaceholderText('Ask Orrery…')).toHaveProperty('value', '')
  ui.unmount()
  useStore.getState().set({ auth: AUTH })
  ui = render(<ChatDock />)
  await waitFor(() => expect(screen.getByPlaceholderText('Ask Orrery…')).toHaveProperty('value', 'My private draft'))
  fireEvent.click(screen.getByRole('button', { name: 'New' }))
  await waitFor(() => expect(screen.getByPlaceholderText('Ask Orrery…')).toHaveProperty('value', ''))
  fireEvent.change(screen.getByLabelText('Conversation'), { target: { value: 'c1' } })
  await waitFor(() => expect(screen.getByPlaceholderText('Ask Orrery…')).toHaveProperty('value', 'My private draft'))
})

it('keeps failed input and shows the old team conversation without active proposals or destructive buttons', async () => {
  const srv = server()
  render(<ChatDock />)
  await screen.findByText('Rotate the key.')
  srv.fail()
  const question = 'Which receipt should we keep?'
  fireEvent.change(screen.getByPlaceholderText('Ask Orrery…'), { target: { value: question } })
  fireEvent.click(screen.getByRole('button', { name: 'Send' }))
  await waitFor(() => expect(screen.getByPlaceholderText('Ask Orrery…')).toHaveProperty('value', question))
  fireEvent.change(screen.getByLabelText('Conversation'), { target: { value: 'organization-before-0.3.1' } })
  expect(await screen.findByText('Earlier shared answer')).toBeTruthy()
  expect(screen.getByText(/This earlier team conversation is read-only/)).toBeTruthy()
  expect(screen.queryByRole('button', { name: 'Approve' })).toBeNull()
  expect(screen.queryByRole('button', { name: 'Delete' })).toBeNull()
  expect(screen.getByPlaceholderText('Ask Orrery…')).toHaveProperty('disabled', true)
  expect(screen.getByRole('button', { name: 'New' })).toHaveProperty('disabled', false)
})

it('restores navigation for the same person only and ignores another conversation’s live answer', () => {
  const s = useStore.getState(), stop = keepPlace()
  s.set({ mode: 'share', shareSection: 'needs', chatOpen: true, chatConversations: { [KEY]: { id: 'c1', title: 'Bridge' } } })
  s.setChat(KEY, [])
  s.onChatEvent({ type: 'chat', key: KEY, conversation: 'c2', turn: { id: 'other', question: 'Other', answer: 'Elsewhere', status: 'done' } })
  expect(useStore.getState().chats[KEY]).toEqual([])
  stop()
  useStore.setState(INITIAL, true)
  restorePlace({ ...AUTH, subject: 'another-person' })
  expect(useStore.getState().mode).toBe('use')
  restorePlace(AUTH)
  expect(useStore.getState().mode).toBe('share')
  expect(useStore.getState().chatConversations[KEY].id).toBe('c1')
})

it('does not steal a later conversation selection when Undo finishes slowly', async () => {
  const srv = server()
  let finish!: () => void
  srv.delayRestore(() => new Promise<void>((resolve) => { finish = resolve }))
  render(<><ChatDock /><Toasts /></>)
  await screen.findByText('Rotate the key.')
  fireEvent.click(screen.getByRole('button', { name: 'New' }))
  await waitFor(() => expect(screen.getByPlaceholderText('Ask Orrery…')).toHaveProperty('disabled', false))
  const removed = (screen.getByLabelText('Conversation') as HTMLSelectElement).value
  fireEvent.click(screen.getByRole('button', { name: 'Delete' }))
  await waitFor(() => expect(screen.getByLabelText('Conversation')).toHaveProperty('value', 'c1'))
  fireEvent.click(screen.getByRole('button', { name: 'Undo' }))
  fireEvent.click(screen.getByRole('button', { name: 'New' }))
  await waitFor(() => expect(screen.getByLabelText('Conversation')).not.toHaveProperty('value', 'c1'))
  const later = (screen.getByLabelText('Conversation') as HTMLSelectElement).value
  finish()
  await waitFor(() => expect(srv.rows.find((c) => c.id === removed).deleted).toBe(false))
  expect(screen.getByLabelText('Conversation')).toHaveProperty('value', later)
})


it.each([null, false, true])('keeps saved nullable pending metadata %s without inventing a Stop acknowledgement', async (pending) => {
  // These are GET-only history records, not a Task, cancellation response or authority fixture.
  const srv = server()
  const history: ChatTurn[] = [
    { id: 'earlier', question: 'Earlier question', status: 'done', answer: 'Earlier saved answer',
      stop_pending: null, task_id: null, context_id: null, session: 'earlier-opaque-session' },
    { id: 'historical', question: 'Saved question', status: 'not-completed', error: 'The earlier answer was not completed',
      stop_pending: pending, task_id: null, context_id: null, session: 'opaque-old-session' },
    { id: 'later', question: 'Later question', status: 'done', answer: 'Later saved answer',
      stop_pending: false, task_id: null, context_id: null, session: null },
  ]
  srv.rows[0].turns = structuredClone(history)
  const legacy = srv.rows.find(c => c.read_only)
  legacy.turns[0] = { ...legacy.turns[0], stop_pending: pending,
    task_id: null, context_id: null, session: 'opaque-shared-session' }
  const beforeLegacy = structuredClone(legacy.turns)

  render(<ChatDock />)
  await screen.findByText(/^— The earlier answer was not completed$/)
  await waitFor(() => expect(screen.getByLabelText('Conversation')).toHaveProperty('disabled', false))
  expect(useStore.getState().chats[KEY]).toEqual(history)
  expect(screen.getByRole('textbox')).toHaveProperty('disabled', pending === true)
  expect(screen.getByRole('textbox')).toHaveProperty('placeholder', pending === true ? 'Stop is not confirmed yet…' : 'Ask Orrery…')
  expect(screen.getByRole('button', { name: 'New' })).toHaveProperty('disabled', pending === true)
  expect(!!screen.queryByRole('button', { name: 'Stop' })).toBe(pending === true)
  expect(screen.queryByText('Stopped')).toBeNull()
  expect(srv.calls.every(call => call.method === 'GET')).toBe(true)

  fireEvent.change(screen.getByLabelText('Conversation'), { target: { value: legacy.id } })
  await screen.findByText('Earlier shared answer')
  expect(screen.getByText(/This earlier team conversation is read-only/)).toBeTruthy()
  expect(screen.getByRole('textbox')).toHaveProperty('disabled', true)
  expect(screen.queryByRole('button', { name: 'Stop' })).toBeNull()
  expect(srv.rows[0].turns).toEqual(history)
  expect(legacy.turns).toEqual(beforeLegacy)
  expect(srv.calls.every(call => call.method === 'GET')).toBe(true)
})
