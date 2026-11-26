import { fireEvent, render, screen, within } from '@testing-library/react'
import { beforeEach, expect, it, vi } from 'vitest'
import App from '../src/App'
import { useStore } from '../src/store'
import type { Background, InstallationStatus, TrialInstallation } from '../src/types'
import { DivePanel } from '../src/ui/DivePanel'
import { ModelPicker } from '../src/ui/ModelPicker'
import { TrialStatusRows } from '../src/ui/TrialInstallation'
import { SESSION, serve } from './server'

vi.mock('../src/globe/GlobeView', () => ({ GlobeView: () => null, getGlobe: () => null }))

const INITIAL = useStore.getState()
const WARNING = 'Local trial — not protected.'
const LINK_LABEL = 'See what is missing'
const TRIAL: TrialInstallation = {
  banner: `${WARNING} This installation runs on this computer with no platform behind it. Do not enter real or confidential data.`,
  link_label: LINK_LABEL,
  status: [
    ['agent', 'Agent: the mock agent (no model). Answers are fixed examples, not analyses.\n' +
      'Masking: not available in the local trial. No model is called: the agent is a mock.'],
    ['identity', "Sign-in: none (local trial). Anyone using this computer's browser, and any program on this computer, acts as you."],
    ['records', 'Storage: this computer only. Not encrypted by the app, not backed up.'],
    ['knowledge', 'Search over shared records and the provenance graph: not available in the local trial.'],
    ['disclosure', "What is shared is prepared by the trial's provider on this computer."],
    ['models', 'Model: mock.'],
  ].map(([port, description]) => ({ port, description, implementation: 'mock', real: false, lacks: [] })),
}
const PLATFORM = { name: 'Team platform' }
const EMPTY_CATALOG = {
  current: { pinned: true }, allowed: null, providers: {}, configures: false, checks: {},
  models: { names: {}, providers: {} },
}
const TRIAL_CATALOG = {
  ...EMPTY_CATALOG,
  current: { provider: 'mock', model: 'mock', pinned: true, source: 'local trial' },
  providers: { mock: { models: ['mock'] } },
  models: { names: { 'mock:mock': 'Mock examples' }, providers: { mock: 'Local trial' } },
}

beforeEach(() => {
  useStore.setState(INITIAL, true)
  vi.stubGlobal('innerWidth', 1440)
})

function serveInstallation(fields: InstallationStatus, options: {
  signedOut?: boolean; catalog?: object; background?: Background | null
} = {}) {
  serve()
  const scripted = globalThis.fetch
  const requests: string[] = []
  const { signedOut, catalog = fields.trial ? TRIAL_CATALOG : EMPTY_CATALOG, background } = options
  const json = (body: object) => new Response(JSON.stringify(body), { headers: { 'Content-Type': 'application/json' } })
  vi.stubGlobal('fetch', async (input: RequestInfo | URL, init?: RequestInit) => {
    const method = (init?.method ?? 'GET').toUpperCase()
    requests.push(`${method} ${String(input)}`)
    if (method === 'GET') {
      const { pathname } = new URL(String(input), 'http://orrery.test')
      if (pathname === '/api/auth/session' && signedOut) return json({ signedIn: false, ...fields })
      if (pathname === '/api/auth/session' || pathname === '/api/meta') {
        const work = pathname === '/api/auth/session' && background !== undefined ? { background } : {}
        return json({ ...await (await scripted(input, init)).json(), platform: fields.platform, ...fields, ...work })
      }
      if (pathname === '/api/orgs/' + SESSION.org && background !== undefined) {
        return json({ ...await (await scripted(input, init)).json(), background })
      }
      if (pathname === '/api/models') return json({ ...catalog, ...fields })
    }
    return scripted(input, init)
  })
  return requests
}

function expectMockRows(surface: HTMLElement) {
  const list = within(surface)
  const rows = [
    ['Agent', 'mock'], ['Masking', 'not available'], ['Sign-in', 'not available'],
    ['Storage', 'this computer only'], ['Search', 'not available'], ['Sharing', undefined], ['Model', 'mock'],
  ] as const
  expect(list.getAllByRole('term')).toHaveLength(rows.length)
  for (const [label, tag] of rows) {
    const term = list.getByText(label, { selector: 'dt' })
    expect(term.querySelector('.trial-status-tag')?.textContent).toBe(tag)
    expect(term.nextElementSibling?.textContent).toMatch(/^[A-Z]/)
  }
  expect(list.getByText('Not available in the local trial. No model is called: the agent is a mock.')).toBeTruthy()
  expect(list.getByText(TRIAL.status[3].description)).toBeTruthy()
}

const nonTrialServers: { kind: string; fields: InstallationStatus }[] = [
  { kind: 'platform', fields: { platform: PLATFORM } }, { kind: 'legacy', fields: {} },
]

it.each(['1.19.6', 'not found'])('shows the local harness status tag %s on the Agent row', (tag) => {
  render(<TrialStatusRows status={[{ port: 'agent', description: 'Agent: OpenCode.', implementation: 'acp:opencode',
    real: true, lacks: [], tag }]} />)
  const agent = screen.getByText('Agent', { selector: 'dt' })
  expect(within(agent).getByText(tag)).toBeTruthy()
  expect(agent.nextElementSibling?.textContent).toBe('OpenCode.')
})

it.each(nonTrialServers)('keeps the existing model picker for a $kind server', async ({ fields }) => {
  serveInstallation(fields)
  render(<App />)
  const chip = await screen.findByRole('button', { name: /^(Platform|Team platform) .*\. / })
  expect(screen.queryByRole('note', { name: 'Local trial' })).toBeNull()
  fireEvent.click(chip)
  await screen.findByText("Orrery's operator set the model every call uses.")
  const section = screen.queryByRole('region', { name: 'This installation' })
  if (fields.platform) expect(section?.textContent).toContain(fields.platform.name)
  else expect(section).toBeNull()
})

it('shows the trial rows alongside the fixed model list without a separate In use line', async () => {
  serveInstallation({ trial: TRIAL })
  render(<App />)
  const chip = await screen.findByRole('button', { name: 'Local trial models' })
  const banner = screen.getByRole('note', { name: 'Local trial' })
  const share = screen.getByRole('tab', { name: /^Share/ })
  fireEvent.click(share)
  expect(share.getAttribute('aria-selected')).toBe('true')
  expect(screen.getByRole('note', { name: 'Local trial' })).toBe(banner)
  fireEvent.click(chip)
  await screen.findByText('This trial has a fixed model choice.')
  expectMockRows(screen.getByRole('region', { name: 'This installation' }))
  expect(screen.queryByText(/^In use:/)).toBeNull()
  const choice = screen.getByRole<HTMLButtonElement>('button', { name: /^Mock examples/ })
  expect(choice.disabled).toBe(true)
  expect(within(choice).getByText('in use')).toBeTruthy()
})

it('leaves the mock workspace and account menu without a background work notice', async () => {
  serveInstallation({ trial: TRIAL }, { background: null })
  render(<App />)
  await screen.findByText(/sharing drafts are ready — review in Share/)
  expect(document.querySelector('.mp-quiet, .mp-err')).toBeNull()
  fireEvent.click(screen.getByRole('button', { name: /Ana Member/ }))
  expect(screen.getByText('Acting for')).toBeTruthy()
  expect(screen.queryByText('Work no person starts')).toBeNull()
  expect(screen.queryByText("Orrery's own work")).toBeNull()
})

it('shows the ACP background notice quietly in the workspace and account menu', async () => {
  const message = "Orrery's own work (triage of new records, chain watch) does not run on a harness: " +
    "it would use your harness's model without anyone asking. " +
    'An analysis you start uses the shared records your organization has at that moment.'
  const trial = { ...TRIAL, status: [{ ...TRIAL.status[0], implementation: 'acp:example', real: true }] }
  serveInstallation({ trial }, { background: { state: 'stopped', service: null, quiet: true, message } })
  render(<App />)
  const notice = await screen.findByText(message, { selector: 'p' })
  expect(notice.className).toBe('mp-quiet')
  expect(document.querySelector('.mp-err')).toBeNull()
  fireEvent.click(screen.getByRole('button', { name: /Ana Member/ }))
  expect(screen.getByText("Orrery's own work")).toBeTruthy()
  expect(screen.getByText(message, { selector: '.ap-v' })).toBeTruthy()
  expect(screen.queryByText('Work no person starts is stopped')).toBeNull()
})

it('directs a trial browser without an organization to the sample workspaces', () => {
  useStore.setState({ installation: { trial: TRIAL }, auth: { signedIn: true, org: null, trial: TRIAL }, diveOpen: true })
  render(<DivePanel />)
  expect(screen.getByText('Choose a sample workspace on the first screen or in your account menu.')).toBeTruthy()
  expect(screen.queryByText(/administrator|invitation/)).toBeNull()
  fireEvent.click(screen.getByRole('button', { name: 'Close' }))
  expect(useStore.getState().diveOpen).toBe(false)
})

it.each([
  { fields: { platform: PLATFORM }, administrator: "Team platform's platform administrator" },
  { fields: {}, administrator: 'a platform administrator' },
])('retains the membership and invitation guidance for a connected workspace', ({ fields, administrator }) => {
  useStore.setState({ installation: fields, auth: { signedIn: true, org: null } })
  render(<DivePanel />)
  const guidance = screen.getByText(/first screen or in your account menu/)
  expect(guidance.textContent).toContain(`ask ${administrator} to add you`)
  expect(guidance.textContent).toContain('ask an organization administrator for an invitation')
  expect(screen.queryByText(/Choose a sample workspace/)).toBeNull()
})

it.each([
  { implementation: 'mock', detail: TRIAL.status[0].description.split('\n')[0] },
  { implementation: 'acp:example', detail: 'Agent: Example ACP on this computer.' },
])('shows the trial workspace and the reported $implementation agent', ({ implementation, detail }) => {
  const trial = { ...TRIAL, status: [{ ...TRIAL.status[0], implementation, description: `${detail}\nMasking: local status.` }] }
  useStore.setState({ installation: { trial }, auth: { signedIn: true, org: 'kairos-pay', orgName: 'Kairos Pay', trial },
    platformHealth: { ok: true } })
  render(<DivePanel />)
  expect(screen.getByText("Kairos Pay's workspace")).toBeTruthy()
  expect(screen.getByText(/Load the bundled sample files or add your own sample documents/)).toBeTruthy()
  expect(screen.getByText(detail)).toBeTruthy()
  expect(screen.queryByText(/your model not said|private workspace/)).toBeNull()
})

it('only pulls out the ACP Masking line and keeps In use for a selectable trial model', async () => {
  const agent = "Example ACP on this computer, with the model set in its own settings."
  const approvals = 'Approvals: none. The harness is started with this agent’s tools only.'
  const masking = 'not available in the local trial. Text reaches the model provider as written.'
  const limits = 'Temperature and output limit: set in the harness settings.'
  const trial = { ...TRIAL, status: [
    { ...TRIAL.status[0], implementation: 'acp:example', real: true,
      description: `Agent: ${agent}\n${approvals}\nMasking: ${masking}\n${limits}` },
    { ...TRIAL.status[5], implementation: 'acp:example', real: true, description: 'Model: Example model.' },
  ] }
  serveInstallation({ trial }, { catalog: {
    ...EMPTY_CATALOG,
    current: { provider: 'trial', model: 'example', source: 'local trial', pinned: false },
    providers: { trial: { models: ['example'] } },
    models: { names: { 'trial:example': 'Example model' }, providers: { trial: 'Local trial' } },
  } })
  render(<ModelPicker onClose={() => {}} />)
  const rows = within(await screen.findByRole('region', { name: 'This installation' }))
  const agentLabel = rows.getByText('Agent', { selector: 'dt' })
  expect(agentLabel.nextElementSibling?.textContent).toBe([agent, approvals, limits].join('\n'))
  const maskingLabel = rows.getByText('Masking', { selector: 'dt' })
  expect(maskingLabel.nextElementSibling?.textContent).toBe('Not available in the local trial. Text reaches the model provider as written.')
  expect(within(maskingLabel).getByText('not available')).toBeTruthy()
  expect(rows.queryByText('mock', { exact: true })).toBeNull()
  expect(screen.getByText(/^In use: Example model/)).toBeTruthy()
  expect(screen.queryByText('This trial has a fixed model choice.')).toBeNull()
})

it('opens and dismisses the installation dialog on unsigned entry without more requests', async () => {
  // jsdom needs the dialog methods stubbed; verify we use the native modal API rather than setting `open`.
  const showModal = vi.fn(function (this: HTMLDialogElement) { this.setAttribute('open', '') })
  HTMLDialogElement.prototype.showModal = showModal
  HTMLDialogElement.prototype.close = function () { this.removeAttribute('open'); this.dispatchEvent(new Event('close')) }
  sessionStorage.setItem('app-restart.back', '1') // never resume a platform sign-in on a local trial
  const requests = serveInstallation({ trial: TRIAL }, { signedOut: true })
  render(<App />)
  const entry = within(await screen.findByRole('main'))
  expect(entry.getByRole('heading', { name: 'Open this trial from its link.' })).toBeTruthy()
  expect(entry.queryByText('This link was already used.')).toBeNull()
  const command = entry.getByText('python start.py', { selector: 'code' })
  expect(command.closest('p')?.textContent).toBe(
    'Run python start.py in Orrery’s folder. It prints a link that works once, in one browser. Open that link in this browser.',
  )
  expect(entry.queryByRole('link', { name: /sign in/i })).toBeNull()
  const banner = screen.getByRole('note', { name: 'Local trial' })
  expect(banner.textContent).toBe(`${TRIAL.banner} ${LINK_LABEL}`)
  expect(Array.from(banner.querySelectorAll('strong'), (el) => el.textContent)).toEqual([WARNING])
  const trigger = within(banner).getByRole('button', { name: LINK_LABEL })
  expect(trigger.getAttribute('aria-haspopup')).toBe('dialog')
  expect(screen.queryByRole('dialog')).toBeNull()

  fireEvent.click(trigger)
  const dialog = screen.getByRole('dialog', { name: 'This installation' })
  expect(dialog.tagName).toBe('DIALOG')
  expect(dialog.id).toBe(trigger.getAttribute('aria-controls'))
  expect(showModal).toHaveBeenCalledTimes(1)
  expect(document.activeElement).toBe(within(dialog).getByRole('heading', { name: 'This installation' }))
  expectMockRows(dialog)
  fireEvent.click(within(dialog).getByRole('button', { name: 'Close' }))
  expect(screen.queryByRole('dialog')).toBeNull()
  expect(document.activeElement).toBe(trigger)

  fireEvent.click(trigger)
  const reopened = screen.getByRole('dialog', { name: 'This installation' })
  fireEvent(reopened, new Event('cancel', { cancelable: true })) // Escape in the browser
  expect(screen.queryByRole('dialog')).toBeNull()
  expect(document.activeElement).toBe(trigger)

  fireEvent.click(trigger)
  fireEvent.click(screen.getByRole('dialog', { name: 'This installation' })) // the backdrop targets the dialog
  expect(screen.queryByRole('dialog')).toBeNull()
  expect(document.activeElement).toBe(trigger)
  expect(requests).toEqual(['GET /api/auth/session'])
})

it('explains a used trial link before showing how to get a fresh one', async () => {
  serveInstallation({ trial: TRIAL }, { signedOut: true })
  window.history.replaceState(null, '', '/?trial_link=used')
  try {
    render(<App />)
    const entry = await screen.findByRole('main')
    expect(within(entry).getByRole('heading', { name: 'Open this trial from its link.' })).toBeTruthy()
    expect(entry.textContent).toMatch(/This link was already used\.Run python start\.py/)
  } finally {
    window.history.replaceState(null, '', '/')
  }
})

it('leaves the warning readable when a trial server omits the optional link', async () => {
  serveInstallation({ trial: { banner: TRIAL.banner, status: [] } }, { signedOut: true })
  render(<App />)
  const banner = await screen.findByRole('note', { name: 'Local trial' })
  expect(banner.textContent).toBe(TRIAL.banner)
  expect(within(banner).queryByRole('button')).toBeNull()
  expect(document.querySelector('dialog')).toBeNull()
})
