import { render, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'

import { api } from '../src/api'
import { useStore } from '../src/store'
import { ShareDrafts, ShareEntry, type ShareItem } from '../src/ui/Sharing'

const initial = useStore.getState()
const platform = 'Team platform'
const orgId = 'kairos-pay'
const title = 'Abnormal outflow at Across'

const lacksAnswer = `${platform} does not answer: your agent drafts it once ${platform} answers again (Orrery looks every few seconds)`
const needsAgents = `Waiting for Orrery's agents in ${platform}. Orrery imports them when it starts; the start report says why it could not.`
const willRetry = `${platform} did not answer about Orrery's agents. The draft waits and tries again.`

beforeEach(() => useStore.setState(initial, true))
afterEach(() => vi.restoreAllMocks())

async function displayWaitingDraft(waiting?: string) {
  const draft: ShareItem = {
    id: 'waiting-share', at: '2026-10-15T00:00:00Z', ts: Math.floor(Date.now() / 1000),
    trigger: { kind: 'incident', title }, status: 'waiting', waiting, draft: null,
  }
  const items = [draft]
  useStore.setState({ orgId, shares: { [orgId]: items }, installation: { platform: { name: platform } } })
  const get = vi.spyOn(api, 'get').mockResolvedValue({ items })
  const { container } = render(<><ShareEntry /><ShareDrafts /></>)
  await waitFor(() => expect(get).toHaveBeenCalledTimes(2))
  return container
}

it.each([
  { label: 'parenthesized reason', reason: lacksAnswer, expected: `${lacksAnswer}.` },
  { label: 'missing agents', reason: needsAgents, expected: needsAgents },
  { label: 'unanswered agent check', reason: willRetry, expected: willRetry },
])('ends the $label with one full stop in Use and Share', async ({ reason, expected }) => {
  const view = await displayWaitingDraft(reason)
  expect(view.querySelector('.share-entry .mp-err')?.textContent?.trim()).toBe(`Waiting for ${platform}: ${title}. ${expected}`)
  expect(view.querySelector('.share-card .mp-err')?.textContent).toBe(expected)
})

it('shows no extra punctuation when the server gives no waiting reason', async () => {
  const view = await displayWaitingDraft()
  expect(view.querySelector('.share-entry .mp-err')?.textContent?.trim()).toBe(`Waiting for ${platform}: ${title}.`)
  expect(view.querySelector('.share-card .mp-err')).toBeNull()
})
