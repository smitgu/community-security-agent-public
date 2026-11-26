import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { beforeEach, expect, it, vi } from 'vitest'

vi.mock('../src/globe/GlobeView', () => ({ GlobeView: () => null, getGlobe: () => null }))

import App from '../src/App'
import { useStore } from '../src/store'
import type { Assessment } from '../src/types'
import { CapabilitiesTab } from '../src/ui/Capabilities'
import { Detail } from '../src/ui/Detail'
import { ContributionCard, Contributions } from '../src/ui/Contributions'
import { NowSection } from '../src/ui/Incidents'
import { ProfileTab } from '../src/ui/Profile'
import { ShareDrafts } from '../src/ui/Sharing'
import { TriagePanel } from '../src/ui/TriagePanel'
import { serve, TASK } from './server'

const INIT = useStore.getState()
const ORG = 'kairos-pay'
const AT = '2026-11-25T02:00:00Z'
const BADGE = 'MOCK · fixed text, not an analysis'

beforeEach(() => useStore.setState(INIT, true))

function workspace(analysis: Record<string, unknown> = {}) {
  useStore.setState({
    orgId: ORG,
    bundle: {
      meta: { id: ORG, name: 'Kairos Pay', files: [] },
      org: { name: 'Kairos Pay', components: [], unknowns: [] },
      triage: { assessments: [], chokepoints: [], stats: {}, at: AT, ...analysis },
    } as any,
  })
}

function respond(path: string, body: unknown) {
  const previous = globalThis.fetch
  vi.stubGlobal('fetch', (input: RequestInfo | URL, init?: RequestInit) => {
    const request = new URL(String(input), 'http://orrery.test')
    if (request.pathname !== path) return previous(input, init)
    return Promise.resolve({ ok: true, status: 200, json: async () => body } as Response)
  })
}

it('labels the fixed analysis answer and omits result counts', () => {
  workspace({ llm: 'mock', answer: 'The sample inventory is a starting point.', stats: { agentSteps: 7 } })
  const { container, unmount } = render(<TriagePanel />)
  const result = container.querySelector('.agent-answer') as HTMLElement
  expect(within(result).getByText(BADGE)).toBeTruthy()
  expect(within(result).getByText('The sample inventory is a starting point.')).toBeTruthy()
  expect(container.querySelector('.summary-row')).toBeNull()
  expect(screen.queryByText('Nothing above the watch line.')).toBeNull()
  expect(screen.queryByText(/7 steps/)).toBeNull()
  unmount()

  workspace({ llm: 'acp:real-model', answer: 'The evidence supports one observation.' })
  render(<TriagePanel />)
  expect(screen.getByText("The agent's answer")).toBeTruthy()
  expect(screen.queryByText(BADGE)).toBeNull()
})

it('marks each fixed chat reply at the start of its answer', async () => {
  serve({ chats: { [`org:${ORG}`]: [
    { id: 'x', question: 'What did you find?', answer: 'First fixed reply', status: 'done', llm: 'mock', seconds: 1.2 },
    { id: 'y', question: 'What next?', answer: 'Second fixed reply', status: 'done', llm: 'default:mock' },
  ] } })
  render(<App />)
  await waitFor(() => expect(useStore.getState().bundle?.meta.id).toBe(ORG))
  fireEvent.click(screen.getByRole('button', { name: /Ask Orrery/ }))
  for (const reply of ['First fixed reply', 'Second fixed reply']) {
    const card = (await screen.findByText(reply)).closest('.a') as HTMLElement
    expect(card.firstElementChild?.textContent).toBe(BADGE)
  }
  expect(screen.queryByText(/1\.2s/)).toBeNull()
})

it('marks a fixed plan where the workspace shows its headline', () => {
  workspace()
  useStore.setState({ incidents: {
    items: [{ id: 'i', status: 'ready', at: AT, ts: Date.now() / 1000,
      event: { title: 'An example incident', drill: true },
      plan: { severity: 'watch', headline: 'Fixed incident plan' }, llm: 'mock' }],
    controls: null,
    drills: {},
  } })
  render(<NowSection />)
  const card = screen.getByText('Fixed incident plan').closest('.now-card') as HTMLElement
  expect(within(card).getByText(BADGE)).toBeTruthy()
})

it('marks a fixed sharing verdict inside its draft card', async () => {
  serve()
  workspace()
  const draft = {
    id: 'share-mock', at: AT, ts: Date.now() / 1000,
    trigger: { kind: 'incident', title: 'A trial incident' },
    status: 'nothing', draft: { worth_sharing: false, why_now: 'Fixed sharing verdict' },
    llm: 'mock', seconds: 1.2,
  }
  respond(`/api/orgs/${ORG}/shares`, { items: [draft] })
  useStore.setState({ shares: { [ORG]: [draft] } } as any)
  render(<ShareDrafts />)
  const card = (await screen.findByText('Fixed sharing verdict')).closest('.share-card') as HTMLElement
  expect(card.firstElementChild?.textContent).toBe(BADGE)
  expect(card.textContent).not.toContain('drafted in 1.2s')
})

it('marks the response capabilities returned by a scripted agent', () => {
  workspace()
  useStore.setState({ incidents: { items: [], controls: { at: AT, llm: 'mock', controls: [] }, drills: {} } })
  render(<CapabilitiesTab />)
  expect(screen.getByText(BADGE)).toBeTruthy()
})

it('marks a profile draft before its fixed summary', async () => {
  serve()
  workspace()
  const draft = {
    llm: 'mock', at: AT, kind: '', summary: 'Fixed profile summary', roles: [], protects: [],
    operates: [], maintains: [], can_verify: [], sharing: {}, remediation_targets: {},
  }
  respond(`/api/orgs/${ORG}/profile`, { profile: null, draft })
  render(<ProfileTab />)
  const field = await screen.findByDisplayValue('Fixed profile summary')
  expect(field.closest('.pf')?.firstElementChild?.textContent).toBe(BADGE)
})

it('attributes a human rule-out to its reviewer and reserves the evidence wording for agent rule-outs', async () => {
  serve()
  const finding = {
    id: 'A1', item_id: 'GHSA-test', title: 'A finding', applicability: 'ruled_out', priority: 'downgraded',
    component_id: 'gateway', general_importance: 0.5, user_need: 0.5, because: [], evidence: [], unconfirmed: [],
    whom_to_ask: '', decision: '', actions: [], merged: [], review: null, downgrade_reason: 'reviewer: accepted-risk',
  } as Assessment
  const review = { status: 'ruled_out', reason_code: 'accepted-risk', by: { sub: 'local', name: 'Local trial user' }, at: AT }
  workspace({ assessments: [{ ...finding, review }] })
  useStore.setState({ selection: { kind: 'assessment', id: 'A1' } })
  const { unmount } = render(<Detail />)
  expect(screen.getByText('Ruled out by review: accepted-risk (Local trial user).')).toBeTruthy()
  expect(screen.queryByText(/Evidence shows the precondition/)).toBeNull()
  unmount()

  workspace({ assessments: [{ ...finding, downgrade_reason: 'The affected module is unused.' }] })
  render(<Detail />)
  expect(screen.getByText(/Evidence shows the precondition/)).toBeTruthy()
  expect(screen.getByText('The affected module is unused.')).toBeTruthy()
})


async function verification(model: string) {
  serve({ provider: true })
  workspace()
  const verifier = `org-${ORG}`
  const response = await fetch(`/api/verifiers/${verifier}`)
  const view = await response.json()
  useStore.setState({
    verifierId: verifier,
    verifierView: { ...view, recommendation: { at: AT, llm: model, summary: 'Verification recommendation', steps: 1 } },
    shareReview: { target: { kind: 'task', need: TASK.need.id } },
  })
  respond(`/api/verifiers/${verifier}/plan`, { llm: model, plan: { scope: 'Verification scope', steps: [] } })
  respond(`/api/verifiers/${verifier}/draft`, { llm: model, draft: { result: 'partial', summary: 'Verification draft' } })
}

it('labels a mock verification recommendation and leaves a real recommendation unlabelled', async () => {
  await verification('mock')
  const { unmount } = render(<Contributions />)
  const summary = screen.getByText('Verification recommendation')
  const warning = screen.getByText(BADGE)
  expect(warning.compareDocumentPosition(summary) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
  unmount()

  await verification('acp:real-model')
  render(<Contributions />)
  expect(screen.getByText('Verification recommendation')).toBeTruthy()
  expect(screen.queryByText(BADGE)).toBeNull()
})

it('labels the mock verification plan in the plan block', async () => {
  await verification('mock')
  render(<ContributionCard />)
  fireEvent.click(screen.getByRole('button', { name: 'Draft verification plan & scaffold' }))
  const scope = await screen.findByText(/Verification scope/)
  const block = scope.parentElement as HTMLElement
  expect(block.firstElementChild?.textContent).toBe(BADGE)
})

it('labels the mock verification draft in the review form', async () => {
  await verification('mock')
  render(<ContributionCard />)
  fireEvent.click(screen.getByRole('button', { name: 'Draft from our files' }))
  const summary = await screen.findByDisplayValue('Verification draft')
  const warning = screen.getByText(BADGE)
  expect(warning.parentElement?.contains(summary)).toBe(true)
})


it('marks the record preview when its extraction used a mock reply', async () => {
  serve()
  workspace()
  const id = 'reported-incident'
  const report = {
    id, kind: 'incident', title: 'A locally uploaded report', summary: 'Fixed extracted summary',
    targets: [], related: [], stats: {}, addressCount: 0,
    provenance: { publisher: 'Local trial user', fetched_at: AT, content_sha256: '1'.repeat(64),
      tlp: 'GREEN', extraction: { method: 'llm', model: 'mock' } },
  }
  respond(`/api/items/${id}`, report)
  useStore.setState({ selection: { kind: 'item', id }, items: [report] } as any)
  render(<Detail />)
  const sourceHeading = await screen.findByText('Source & provenance')
  expect(sourceHeading.parentElement?.firstElementChild?.textContent).toBe(BADGE)
})
