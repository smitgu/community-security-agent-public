import { render, screen } from '@testing-library/react'
import { beforeEach, expect, it, vi } from 'vitest'

vi.mock('../src/globe/GlobeView', () => ({ GlobeView: () => null, getGlobe: () => null }))

import { incidentTitle, originText } from '../src/navigate'
import { restorePlace } from '../src/place'
import { useStore } from '../src/store'
import { incidentSource } from '../src/ui/Incidents'
import { SharePanel } from '../src/ui/Share'
import { serve } from './server'

const INIT = useStore.getState()
const ORG = 'kairos-pay'
const AT = '2026-11-25T02:00:00Z'
const SCRIPTED = 'Confirm whether the alert touches your systems before acting'
const REPORTED = 'Payout release job looks stuck'

beforeEach(() => {
  useStore.setState(INIT, true)
  localStorage.clear()
})

const incident = (extra: Record<string, unknown> = {}) => ({
  id: 'i1', ts: Date.now() / 1000, at: AT, status: 'ready', event: { title: REPORTED }, ...extra,
}) as any

it('names an incident by its stored title: a scripted plan headline is never used, a real one is', () => {
  const scripted = incident({ plan: { severity: 'watch', headline: SCRIPTED }, llm: 'mock' })
  const real = incident({ plan: { severity: 'watch', headline: 'Pause the payout release job' }, llm: 'acp:real-model' })
  expect(incidentTitle(scripted)).toBe(REPORTED)
  expect(incidentTitle(real)).toBe('Pause the payout release job')
  expect(incidentTitle(incident())).toBe(REPORTED) // no plan: the reported title
  const from = { kind: 'incident', id: 'i1' } as const
  expect(originText(from, { items: [scripted] })).toBe(`the incident “${REPORTED}” in Use`)
  expect(originText(from, { items: [] })).toBe('the incident in Use') // unknown: no title is invented
  expect(originText(from)).toBe('the incident in Use')
})

it('heads Share with the stored incident title, not the one a saved place recorded', () => {
  serve()
  useStore.setState({
    orgId: ORG, mode: 'share', shareSection: 'drafts',
    shareReview: { target: { kind: 'draft', id: 'x' }, from: { kind: 'incident', id: 'i1' } },
    incidents: { items: [incident({ plan: { severity: 'watch', headline: SCRIPTED }, llm: 'mock' })], controls: null, drills: {} },
  } as any)
  render(<SharePanel />)
  expect(screen.getByText(new RegExp(`Opened from the incident “${REPORTED}” in Use`))).toBeTruthy()
  expect(document.body.textContent).not.toContain(SCRIPTED)
})

it('drops a title a saved place kept with the incident and keeps the rest of the place', () => {
  const auth = { signedIn: true, org: ORG, subject: 'ana', username: 'ana' } as any
  localStorage.setItem(`orrery.place.ana.${ORG}`, JSON.stringify({
    mode: 'share', shareSection: 'drafts',
    shareReview: { target: { kind: 'draft', id: 'x' }, from: { kind: 'incident', id: 'i1', title: SCRIPTED } },
  }))
  restorePlace(auth)
  const s = useStore.getState()
  expect(s.mode).toBe('share')
  expect(s.shareReview?.target).toEqual({ kind: 'draft', id: 'x' })
  expect(s.shareReview?.from).toEqual({ kind: 'incident', id: 'i1' })
  expect(localStorage.getItem(`orrery.place.ana.${ORG}`)).not.toContain(SCRIPTED)
})

it('heads a member\'s own report "reported by you", and a shared record only when one opened the incident', () => {
  const mine = { sub: 'ana', name: 'Ana Member' }
  const team = { kind: 'team-report', source: 'team', title: REPORTED }
  expect(incidentSource({ event: team, reported_by: mine }, 'ana')).toBe('reported by you')
  expect(incidentSource({ event: team, reported_by: mine }, 'bo')).toBe('reported by Ana Member')
  expect(incidentSource({ event: team }, 'ana')).toBe('reported by your team')
  expect(incidentSource({ event: { kind: 'shared-record', source: 'shared', title: 't' } }, 'ana')).toBe('shared record')
  expect(incidentSource({ event: { source: 'chain', title: 't' } }, 'ana')).toBe('live chain alert')
  expect(incidentSource({ event: { source: 'fast-path', title: 't' } }, 'ana')).toBe('new record matched to your files')
  expect(incidentSource({ event: { source: 'drill', drill: true, title: 't' } }, 'ana')).toBe('drill (not a real event)')
  expect(incidentSource({ event: { title: 't' } }, 'ana')).not.toMatch(/shared record/)
})

function information(llm: string) {
  serve()
  useStore.setState({
    orgId: ORG, mode: 'share', shareSection: 'drafts', shareReview: null,
    bundle: {
      meta: { id: ORG, name: 'Kairos Pay', files: [] },
      org: { name: 'Kairos Pay', components: [], unknowns: [] },
      triage: { assessments: [], stats: {}, at: AT, llm,
        chokepoints: [{ id: 'c1', title: 'Scripted payout chokepoint', target: 'payout' }] },
    } as any,
  })
}

it('asks for an agent instead of listing or counting what a scripted analysis found', () => {
  information('mock')
  const { unmount } = render(<SharePanel />)
  expect(screen.getByText('No analysis yet: an agent is needed for one.')).toBeTruthy()
  expect(screen.queryByText(/Scripted payout chokepoint/)).toBeNull()
  expect(screen.queryByText(/found no chokepoint/)).toBeNull()
  unmount()

  information('acp:real-model')
  render(<SharePanel />)
  expect(screen.getByText('Scripted payout chokepoint')).toBeTruthy()
  expect(screen.queryByText('No analysis yet: an agent is needed for one.')).toBeNull()
})
