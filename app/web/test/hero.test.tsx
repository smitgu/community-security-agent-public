import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

// the globe draws with WebGL, which jsdom has not: the screens around it are what is tested here
vi.mock('../src/globe/GlobeView', () => ({ GlobeView: () => null, getGlobe: () => null }))

import App from '../src/App'
import { useStore } from '../src/store'
import { serve } from './server'

const INITIAL = useStore.getState()

beforeEach(() => {
  useStore.setState(INITIAL, true) // every test starts from a fresh page
})

describe('The first screen: the main demo large, each other role a small button', () => {
  it('a role button switches the organization by a new sign-in and opens the screen that role looks at first', async () => {
    const srv = serve({ firstScreen: {} })
    render(<App />)
    const main = await screen.findByRole('button', { name: /Act for Kairos Pay →/ })
    expect(main.className).toContain('role-main') // the main demo, large
    expect(main.querySelector('.role-action')).toBeTruthy()
    const auditor = screen.getByRole('button', { name: /^Auditor\s*· Larkspur Assurance/ })
    expect(auditor.className).toContain('role-btn') // another role, a small button
    expect(srv.changes()).toEqual([]) // showing the roles changes nothing

    fireEvent.click(auditor)
    await waitFor(() => expect(srv.changes().map((c) => [c.path, c.body])).toEqual([
      ['/api/auth/organization', { alias: 'larkspur-assurance', next: '/' }]]))
    // the next page load (the new sign-in for it) opens the auditor's first screen, where its first step waits
    await waitFor(() => expect(sessionStorage.getItem('orrery.entered')).not.toBeNull())
    expect(JSON.parse(sessionStorage.getItem('orrery.entered')!)).toEqual({ alias: 'larkspur-assurance', screen: 'use', section: 'audit' })
    await waitFor(() => expect(window.location.hash).toBe('#signed-in-for-larkspur-assurance'))
    expect(srv.unknown).toEqual([])
  })

  it('says which roles are entered by another account, and which roles the platform has yet to list for the person', async () => {
    const srv = serve({ firstScreen: {} })
    render(<App />)
    await screen.findByRole('button', { name: /Act for Kairos Pay →/ })
    // never left out silently: the operator's own organization, and one the demo setup has not made the person a member of
    // the roles another account enters, never read as this sign-in's own
    const summary = await screen.findByText('Demo workspaces', { selector: 'summary' })
    const details = summary.closest('details')!
    expect(details.open).toBe(false)
    fireEvent.click(summary)
    expect(details.open).toBe(true)
    expect(screen.queryByText(/^Signed in as/)).toBeNull()
    expect(screen.getByText('orrery-operator')).toBeTruthy()
    expect(screen.getByText(/Standards body \(Selvane Sharing Council\)/)).toBeTruthy()
    expect(screen.getByText(/Unavailable: Supervisor/)).toBeTruthy()
    expect(screen.queryByRole('button', { name: /Supervisor/ })).toBeNull() // no button for a role it cannot enter
    expect(srv.unknown).toEqual([])
  })

  it("says when the demo's relationships between the sample organizations are not added", async () => {
    const why = "the demo's relationships between the sample organizations are added only where the demo setup ran"
    serve({ firstScreen: { samplesError: why } })
    render(<App />)
    expect(await screen.findByText(why)).toBeTruthy()
  })
})
