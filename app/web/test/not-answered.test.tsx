import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, expect, it, vi } from 'vitest'
import { ChatDock } from '../src/ui/ChatDock'
import { useStore } from '../src/store'
import { SESSION, TEST_PLATFORM } from './server'
import type { AuthSession } from '../src/types'

const INITIAL = useStore.getState()
const AUTH = SESSION as AuthSession

beforeEach(() => {
  useStore.setState(INITIAL, true)
  useStore.getState().set({
    auth: AUTH, orgId: AUTH.org, chatOpen: true, installation: { platform: { name: TEST_PLATFORM } },
  })
})

function server(turns: any[], extra?: (method: string, path: string) => unknown) {
  vi.stubGlobal('fetch', vi.fn(async (input: string, init?: RequestInit) => {
    const u = new URL(input, 'http://localhost'), path = u.pathname.replace('/api', ''), method = init?.method ?? 'GET'
    const conversation = { id: 'c1', title: 'Refused' }
    let result: any
    if (path === '/chat/conversations' && method === 'GET') result = { conversations: [conversation] }
    else if (path === '/chat' && method === 'GET') result = { conversation, turns, running: false }
    else if (extra) result = extra(method, path)
    else throw Error(`Unexpected ${method} ${path}`)
    return { ok: true, status: 200, statusText: 'OK', json: async () => structuredClone(result) }
  }))
}

// A turn the backend did not complete shows the reason in words.
it('says why a turn was not answered without its code or session, and links a paused one to the backend', async () => {
  server([
    { id: 't1', question: 'Where are our payout signing keys kept?', status: 'not-completed', code: 'model_not_allowed',
      session: '20261115_135804_477717', error: 'not completed: Your organization does not allow the model Stand Fast 1B.' },
    { id: 't2', question: 'Run the drill', status: 'not-completed', code: 'intervention_required',
      session: '20261115_140000_000001', resolveInPlatform: true,
      resolveAt: 'https://platform.example.test/bff/oidc/login?organization=kairos-pay&return_to=%2Fuser%2F%3Fsession%3D20261115_140000_000001',
      error: `The run paused for approval (run Python code). Approve or decline it in ${TEST_PLATFORM}, signed in for Kairos Pay.` },
  ])
  render(<ChatDock />)
  await screen.findByText(/does not allow the model Stand Fast 1B/)
  const dock = document.querySelector('.chat-dock')!.textContent!
  for (const hidden of ['model_not_allowed', 'intervention_required', '20261115_135804_477717', '20261115_140000_000001', 'session'])
    expect(dock).not.toContain(hidden)
  const open = screen.getByRole('link', { name: `Open it in ${TEST_PLATFORM}` })
  expect(open.getAttribute('href')).toContain('return_to=%2Fuser%2F%3Fsession%3D20261115_140000_000001')
  expect(open.getAttribute('target')).toBe('_blank')
})

// When nobody could approve a change, the conversation opens in the backend to make the change there.
it('says that a change nobody could approve did not happen, and where it is made', async () => {
  server([
    { id: 't1', question: 'Share the relayer finding with Ashgrove', status: 'not-completed', code: 'approval_unavailable',
      session: '20261117_092001_000777', resolveInPlatform: true,
      resolveAt: 'https://platform.example.test/bff/oidc/login?organization=kairos-pay&return_to=%2Fuser%2F%3Fsession%3D20261117_092001_000777',
      error: `Nobody could approve this change in the run (Manage shared records). Make it in ${TEST_PLATFORM}.` },
  ])
  render(<ChatDock />)
  await screen.findByText(/Manage shared records/)
  const dock = document.querySelector('.chat-dock')!.textContent!
  expect(dock).toContain('the change did not happen.')
  expect(dock).not.toMatch(/waits for a decision|approve or decline it|approval_unavailable|manage_artifact_records/)
  expect(screen.getByRole('link', { name: `Open the conversation in ${TEST_PLATFORM}` }).getAttribute('href'))
    .toContain('return_to=%2Fuser%2F%3Fsession%3D20261117_092001_000777')
})

it('shows the search refusal and uses the same authorized model action beside the answer', async () => {
  const notice = 'Document search is not added, so documents and chats cannot be indexed or searched.'
  const optional = `/orgs/${AUTH.org}/optional-models/document-search`
  const asked: string[] = []
  server([{
    id: 't1', question: 'Search our shared records', status: 'done', answer: 'I could not look up the records.',
    steps: [{ kind: 'observation', optional_model: 'document-search', notice }],
  }], (method, path) => {
    if (path !== optional) throw Error(`Unexpected ${method} ${path}`)
    asked.push(method)
    return { id: 'document-search', name: 'Document search', can_add: true, offer: 'here', what: '',
      state: method === 'POST' ? 'added' : 'not_added' }
  })
  render(<ChatDock />)
  expect(await screen.findByText(notice)).toBeTruthy()
  fireEvent.click(await screen.findByRole('button', { name: 'Add document search' }))
  await waitFor(() => expect(screen.queryByRole('button', { name: 'Add document search' })).toBeNull())
  expect(asked).toEqual(['GET', 'POST'])
  expect(screen.getAllByText(notice)).toHaveLength(1)
})


it.each([
  ['intervention_required', `Resolve it in ${TEST_PLATFORM}, signed in for this organization.`],
  ['approval_unavailable', `It is made in ${TEST_PLATFORM}, signed in for this organization, where you are asked to approve it.`],
])('explains a saved %s decision when it has no link', async (code, instructions) => {
  server([{ id: 'no-link', question: 'Review the record', status: 'not-completed', code,
    resolveInPlatform: true, resolveAt: null, error: 'The review could not finish.' }])
  render(<ChatDock />)
  expect(await screen.findByText(new RegExp(instructions))).toBeTruthy()
  expect(screen.queryByRole('link', { name: /^Open/ })).toBeNull()
})
