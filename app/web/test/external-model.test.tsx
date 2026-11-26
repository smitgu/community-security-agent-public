import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

// the globe draws with WebGL, which jsdom has not: the screens around it are what is tested here
vi.mock('../src/globe/GlobeView', () => ({ GlobeView: () => null, getGlobe: () => null }))

import App from '../src/App'
import { useStore } from '../src/store'
import { serve } from './server'

const INITIAL = useStore.getState()
const OID = 'kairos-pay'
const PROFILE = {
  summary: 'Payments for small merchants', kind: 'payment provider', roles: ['service provider'], protects: [],
  operates: [], maintains: [], can_verify: [],
  sharing: { default_tlp: 'AMBER', approval: 'a member approves', auto_publish_green: false, confidential_terms: [] },
  remediation_targets: {}, at: '2026-10-15T00:00:00Z',
}

beforeEach(() => {
  useStore.setState(INITIAL, true)
})

/** Open the profile with the selected model and its pseudonymization preset. */
async function external(pseudonymization: Record<string, unknown> | null, minimum: string | null) {
  serve()
  const scripted = globalThis.fetch as typeof fetch
  vi.stubGlobal('fetch', async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = new URL(String(input), 'http://orrery.test')
    const body = (b: unknown) => ({ ok: true, status: 200, statusText: 'OK', json: async () => b }) as Response
    if (url.pathname === '/api/meta') {
      const response = await scripted(input, init)
      return body({ ...(await response.json()), platform: { name: 'Team platform' } })
    }
    if (url.pathname === `/api/orgs/${OID}/profile`) return body({ profile: PROFILE, draft: null, directory: null, replaced_in_shares: [] })
    if (url.pathname === `/api/orgs/${OID}/external-model`)
      return body({ panel: 'http://127.0.0.1:7200/bff/oidc/login?organization=kairos-pay', terms: 10, admin: true, settings: null,
        minimum, readiness: { ready: true, provider: 'vertex', model: 'gemini-3.8-flash::global', allowed: null, pseudonymization } })
    return scripted(input, init)
  })
  render(<App />)
  await waitFor(() => expect(useStore.getState().bundle?.meta.id).toBe(OID))
  fireEvent.click(screen.getByRole('button', { name: /^Profile/ }))
  const terms = await screen.findByText(/confidential terms derived from the files/)
  expect(screen.getByRole('link', { name: 'Choose in Team platform’s Organization panel' }).getAttribute('href'))
    .toContain('organization=kairos-pay')
  return (terms.closest('.external-model') as HTMLElement).textContent ?? ''
}

describe('What the profile says the external model sees', () => {
  it('says Orrery’s minimum governs where the organization chose no preset and the installation sends as written', async () => {
    const said = await external({ preset: 'off', decided_by: 'installation', organization_preset: null }, 'standard')
    expect(said).toMatch(/pseudonymization standard · Orrery’s minimum for each call/)
    expect(said).toMatch(/Pseudonymization replaces those terms for this run/)
    expect(said).toMatch(/unless the organization’s administrators choose to send its calls as written/)
    expect(said).not.toMatch(/preset sends the files’ text as written/)
  })

  it.each(['off', 'audit'])('reports the files go as written when the organization chose %s', async (preset) => {
    const said = await external({ preset, decided_by: 'organization:kairos-pay', organization_preset: preset }, null)
    expect(said).toMatch(new RegExp(`pseudonymization ${preset} · decided by organization:kairos-pay`))
    expect(said).toMatch(/preset sends the files’ text as written/)
    expect(said).not.toMatch(/Pseudonymization replaces those terms/)
  })

  it('says who decided a preset that pseudonymizes, which Orrery’s minimum never lowers', async () => {
    const said = await external({ preset: 'strict', decided_by: 'organization:kairos-pay', organization_preset: 'strict' }, 'standard')
    expect(said).toMatch(/pseudonymization strict · decided by organization:kairos-pay/)
    expect(said).toMatch(/Pseudonymization replaces those terms for this run/)
    expect(said).not.toMatch(/Orrery’s minimum/)
  })

  it('says Orrery’s minimum when the current preset is unknown', async () => {
    const said = await external(null, 'standard')
    expect(said).toMatch(/pseudonymization standard · Orrery’s minimum for each call/)
    expect(said).not.toMatch(/preset sends the files’ text as written/)
  })
})
