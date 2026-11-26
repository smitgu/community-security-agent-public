import { render, screen, waitFor } from '@testing-library/react'
import { beforeEach, expect, it, vi } from 'vitest'
import { keepPlace, restorePlace, restoreReview } from '../src/place'
import { backTo } from '../src/navigate'
import { useStore } from '../src/store'
import { SharePanel } from '../src/ui/Share'
import { loadChat } from '../src/ui/ChatDock'
import { SESSION } from './server'
import type { AuthSession } from '../src/types'

const INITIAL = useStore.getState(), AUTH = SESSION as AuthSession
const KEY = 'verifier:org-kairos-pay'
const approval = { id: 'a1', action: 'publish_result', status: 'pending' as const, summary: 'Cached text must not be trusted',
  args: { need: 'need-1', draft: { summary: 'private cached quote' } } }

beforeEach(() => {
  useStore.setState(INITIAL, true)
  useStore.getState().set({ auth: AUTH, orgId: AUTH.org, mode: 'share', shareSection: 'needs' })
})

function remember() {
  const stop = keepPlace()
  useStore.getState().set({ shareReview: { target: { kind: 'task', need: 'need-1' }, from: { kind: 'chat', key: KEY },
    approval: { key: KEY, conversation: 'original', turn: 'turn-1', approval } } })
  stop()
  const saved = localStorage.getItem(`orrery.place.${AUTH.subject}.${AUTH.org}`)!
  expect(saved).not.toContain('private cached quote')
  expect(saved).not.toContain('Cached text must not be trusted')
  useStore.getState().set({ shareReview: null, chats: {}, chatConversations: { [KEY]: { id: 'later', title: 'Later conversation' } } })
}

function reply(status = 'pending', need = 'need-1') {
  return { conversation: { id: 'original' }, turns: [{ id: 'turn-1', question: 'Original request', status: 'done',
    approvals: [{ ...approval, status, summary: 'Fresh server review', args: { need, draft: { summary: 'Fresh checked result' } } }] }] }
}

it('reloads the exact private proposal before restoring review and returns to its original conversation', async () => {
  remember()
  let finish!: (value: any) => void
  const calls: string[] = []
  vi.stubGlobal('fetch', vi.fn(async (input: string, init?: RequestInit) => {
    calls.push(`${init?.method ?? 'GET'} ${input}`)
    const data = await new Promise(resolve => { finish = resolve })
    return { ok: true, status: 200, json: async () => data }
  }))
  restorePlace(AUTH)
  const ui = render(<SharePanel />)
  expect(await screen.findByText('Restoring the original request for this review')).toBeTruthy()
  expect(screen.queryByRole('button', { name: 'Publish result' })).toBeNull()
  ui.unmount()
  finish(reply())
  await waitFor(() => expect(useStore.getState().shareReview?.approval?.approval.summary).toBe('Fresh server review'))
  expect(calls).toHaveLength(1)
  expect(calls[0]).toContain('conversation=original')
  const from = useStore.getState().shareReview!.from!
  useStore.getState().set({ chatConversations: { [KEY]: { id: 'later', title: 'Later conversation' } },
    chats: { [KEY]: [{ id: 'other', question: 'History of a different conversation', status: 'done' }] },
    live: { [`chat:${KEY}`]: 'Different conversation stream' } })
  backTo(from)
  expect(useStore.getState().chatConversations[KEY].id).toBe('original')
  expect(useStore.getState().chats[KEY]).toEqual([])
  expect(useStore.getState().chatLoading[KEY]).toBe(true)
  expect(useStore.getState().live[`chat:${KEY}`]).toBe('')
  const read = loadChat(KEY)
  await waitFor(() => expect(calls).toHaveLength(2))
  finish(reply())
  await read
  expect(useStore.getState().chats[KEY][0].question).toBe('Original request')
  expect(useStore.getState().chatLoading[KEY]).toBe(false)
})

it('blocks fallback publication on an unavailable or mismatched request and never revives a declined one', async () => {
  remember()
  let value: any = null
  const writes: string[] = []
  vi.stubGlobal('fetch', vi.fn(async (input: string, init?: RequestInit) => {
    if (init?.method && init.method !== 'GET') writes.push(input)
    if (!value) throw Error('Connection unavailable')
    return { ok: true, status: 200, json: async () => value }
  }))
  restorePlace(AUTH)
  await waitFor(() => expect(useStore.getState().shareReview?.restoring?.error).toContain('Connection unavailable'))
  const ui = render(<SharePanel />)
  expect(screen.getByRole('button', { name: 'Read request again' })).toBeTruthy()
  expect(screen.queryByRole('button', { name: 'Publish result' })).toBeNull()
  value = reply('pending', 'other-need')
  await restoreReview(AUTH)
  expect(useStore.getState().shareReview?.restoring?.error).toContain('no longer matches')
  value = reply('declined')
  ui.unmount()
  await restoreReview(AUTH)
  expect(useStore.getState().shareReview?.approval).toBeUndefined()
  expect(useStore.getState().chats[KEY][0].approvals![0].status).toBe('declined')
  expect(writes).toEqual([])
})

it('ignores a late private-review read after the signed-in person changes', async () => {
  remember()
  let finish!: (value: any) => void
  vi.stubGlobal('fetch', vi.fn(async () => ({ ok: true, status: 200, json: () => new Promise(resolve => { finish = resolve }) })))
  restorePlace(AUTH)
  await waitFor(() => expect(finish).toBeTypeOf('function'))
  useStore.getState().set({ auth: { ...AUTH, subject: 'bob' }, shareReview: null, chats: {} })
  finish(reply())
  await new Promise(resolve => setTimeout(resolve, 0))
  expect(useStore.getState().shareReview).toBeNull()
  expect(useStore.getState().chats[KEY]).toBeUndefined()
})

it('migrates an older cached draft to a reference even while its authenticated recovery is unavailable', async () => {
  localStorage.setItem(`orrery.place.${AUTH.subject}.${AUTH.org}`, JSON.stringify({ mode: 'share', shareSection: 'needs',
    shareReview: { target: { kind: 'task', need: 'need-1' },
      approval: { key: KEY, conversation: 'original', turn: 'turn-1', approval } } }))
  vi.stubGlobal('fetch', vi.fn(async () => { throw Error('Offline') }))
  restorePlace(AUTH)
  expect(localStorage.getItem(`orrery.place.${AUTH.subject}.${AUTH.org}`)).not.toContain('private cached quote')
  await waitFor(() => expect(useStore.getState().shareReview?.restoring?.error).toContain('Offline'))
  expect(useStore.getState().shareReview?.approval).toBeUndefined()
})
