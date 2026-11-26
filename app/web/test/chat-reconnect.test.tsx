import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

// the globe draws with WebGL, which jsdom has not: the screens around it are what is tested here
vi.mock('../src/globe/GlobeView', () => ({ GlobeView: () => null, getGlobe: () => null }))

import App from '../src/App'
import { useStore } from '../src/store'
import { LiveEvents, liveEvents } from './live'
import { serve } from './server'

const INITIAL = useStore.getState()
const KEY = 'org:kairos-pay'
// the server's first event on each connection, with the chain's state
const hello = () => LiveEvents.send('hello', { type: 'hello', status: { head: 1, error: null } })

beforeEach(() => {
  useStore.setState(INITIAL, true)
  liveEvents()
})

describe('A conversation after the live stream was down', () => {
  it('shows the answer that ended meanwhile and offers Send again', async () => {
    const asked = { id: 't1', question: 'What must we do right now?', steps: [] }
    const chats: Record<string, any[]> = { [KEY]: [{ ...asked, status: 'running' }] }
    const srv = serve({ chats })
    render(<App />)
    await waitFor(() => expect(useStore.getState().bundle?.meta.id).toBe('kairos-pay'))
    await hello() // the stream is open
    fireEvent.click(screen.getByRole('button', { name: /Ask Orrery/ }))
    expect(await screen.findByRole('button', { name: 'Stop' })).toBeTruthy()
    useStore.getState().appendLive(`chat:${KEY}`, 'Looking at') // what the model wrote before the stream dropped

    // the stream drops; the answer ends on the server meanwhile, and its event never reaches the page
    chats[KEY] = [{ ...asked, status: 'done', answer: 'Rotate the relayer key.' }]
    const reads = srv.calls.filter((c) => c.path === '/api/chat').length
    await hello() // connected again

    expect(await screen.findByText('Rotate the relayer key.')).toBeTruthy()
    expect(srv.calls.filter((c) => c.path === '/api/chat').length).toBe(reads + 1)
    expect(screen.queryByRole('button', { name: 'Stop' })).toBeNull()
    fireEvent.change(screen.getByPlaceholderText('Ask Orrery…'), { target: { value: 'And then?' } })
    expect(screen.getByRole('button', { name: 'Send' })).toHaveProperty('disabled', false)
    expect(useStore.getState().live[`chat:${KEY}`] ?? '').toBe('')
    expect(srv.unknown).toEqual([])
  })
})


it('shows the decision link from a live turn and restores it from saved history after reconnecting', async () => {
  const platform = 'Test installation'
  const started = { id: 't1', question: 'Review this record', steps: [] }
  const chats: Record<string, any[]> = { [KEY]: [{ ...started, status: 'running' }] }
  const srv = serve({ chats, platformName: platform })
  render(<App />)
  await waitFor(() => expect(useStore.getState().bundle?.meta.id).toBe('kairos-pay'))
  await hello()
  fireEvent.click(screen.getByRole('button', { name: /Ask Orrery/ }))
  expect(await screen.findByRole('button', { name: 'Stop' })).toBeTruthy()
  const conversation = useStore.getState().chatConversations[KEY]?.id
  const link = 'https://platform.example.test/decision/record'
  const paused = { ...started, status: 'not-completed', code: 'intervention_required',
    error: 'The record awaits a decision.', resolveInPlatform: true, resolveAt: link }
  const action = { name: `Open it in ${platform}` }
  await LiveEvents.send('chat', { type: 'chat', key: KEY, conversation, turn: paused })
  expect((await screen.findByRole('link', action)).getAttribute('href')).toBe(link)

  const afterDisconnect = 'https://platform.example.test/decision/review'
  chats[KEY] = [{ ...paused, resolveAt: afterDisconnect }]
  const reads = srv.calls.filter((call) => call.path === '/api/chat').length
  await hello()

  await waitFor(() => expect(screen.getByRole('link', action).getAttribute('href')).toBe(afterDisconnect))
  expect(srv.calls.filter((call) => call.path === '/api/chat')).toHaveLength(reads + 1)
  expect(screen.queryByRole('button', { name: 'Stop' })).toBeNull()
})
