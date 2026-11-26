import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

// the globe draws with WebGL, which jsdom has not: the screens around it are what is tested here
vi.mock('../src/globe/GlobeView', () => ({ GlobeView: () => null, getGlobe: () => null }))

import App from '../src/App'
import { useStore } from '../src/store'
import { CHOKEPOINT, serve, TEST_PLATFORM } from './server'

const INITIAL = useStore.getState()

beforeEach(() => {
  useStore.setState(INITIAL, true) // every test starts from a fresh page
})

/** A window ``width`` px wide: the layout's media queries answer for it (jsdom lays nothing out). */
function windowOf(width: number) {
  vi.stubGlobal('matchMedia', (media: string) => {
    const below = /width < (\d+)px/.exec(media)
    return { media, matches: below ? width < Number(below[1]) : false, onchange: null, addEventListener() {}, removeEventListener() {},
      addListener() {}, removeListener() {}, dispatchEvent: () => false }
  })
}

/** The app on a window ``width`` px wide, signed in as Ana for Kairos Pay, once its analysis is on screen. */
async function start(width: number) {
  windowOf(width)
  render(<App />)
  await screen.findByText(/sharing drafts are ready — review in Share/)
}

const menuButton = () => screen.getByRole('button', { name: 'Menu' })
const openMenu = () => {
  fireEvent.click(menuButton())
  return screen.getByRole('navigation', { name: 'Menu' })
}

describe('On a phone or a tablet, the top bar folds into a menu', () => {
  it('on a phone the bar keeps the brand and the menu, which holds the screens, the backend, the standards, the sources and the account', async () => {
    const srv = serve({ platformName: TEST_PLATFORM, operator: true })
    await start(375)
    expect(menuButton().textContent).toContain('Use') // the menu button names the screen shown
    expect(menuButton().getAttribute('aria-expanded')).toBe('false')
    expect(screen.queryByRole('tablist', { name: 'Screens' })).toBeNull()
    expect(screen.queryByRole('button', { name: /Ana Member/ })).toBeNull() // no account chip in the bar

    const nav = openMenu()
    expect(menuButton().getAttribute('aria-expanded')).toBe('true')
    for (const name of [/^Use/, /^Share/, /^Head-to-head/, /^Administration/]) expect(within(nav).getByRole('tab', { name })).toBeTruthy()
    expect(within(nav).getByRole('tab', { name: /^Use/ }).getAttribute('aria-selected')).toBe('true')
    expect(within(nav).getByRole('button', { name: new RegExp(`^${TEST_PLATFORM}`) })).toBeTruthy()
    expect(within(nav).getByRole('button', { name: /^Standards/ })).toBeTruthy()
    expect(within(nav).getByRole('button', { name: /^Sources/ })).toBeTruthy()
    expect(within(nav).getByText('Signed in as yourself')).toBeTruthy()
    expect(within(nav).getByText('service:kairos-pay/orrery')).toBeTruthy() // what its work no person starts acts as
    expect(within(nav).getByRole('button', { name: 'Sign out' })).toBeTruthy()
    // the menu footer shows the account and the application and backend versions
    expect(within(nav).getByText('ana@kairos.example · Platform administrator')).toBeTruthy()
    // what a member reads names no sign-in service, as well-known apps' account menus do
    expect(nav.textContent).not.toMatch(/Keycloak|identity provider|OIDC/)
    expect(within(nav).getByText('Signing out also signs you out of the other apps you signed in to.')).toBeTruthy()
    expect(within(nav).getByText('Orrery 0.4.6')).toBeTruthy()
    expect(within(nav).getByText(`${TEST_PLATFORM} 0.10.20 · on this PC`)).toBeTruthy() // not a host and port

    // a screen chosen in the menu is shown, and the menu closes
    fireEvent.click(within(nav).getByRole('tab', { name: /^Administration/ }))
    expect(screen.queryByRole('navigation', { name: 'Menu' })).toBeNull()
    expect(useStore.getState().mode).toBe('admin')
    expect(menuButton().textContent).toContain('Administration')
    await screen.findByRole('tablist', { name: 'Administration' })
    openMenu()
    fireEvent.click(screen.getByRole('button', { name: 'Return to Orrery Use' }))
    expect(screen.queryByRole('navigation', { name: 'Menu' })).toBeNull()
    expect(useStore.getState().mode).toBe('use')
    expect(menuButton().textContent).toContain('Use')
    expect(srv.changes()).toEqual([]) // opening the menu and choosing a screen change nothing
    expect(srv.unknown).toEqual([])
  })

  it('on this PC the menu offers Restart at its foot, which closes the menu and restarts at once', async () => {
    const srv = serve({ platformName: TEST_PLATFORM, restart: true })
    HTMLDialogElement.prototype.showModal = function () { this.setAttribute('open', '') }
    await start(375)
    fireEvent.click(await within(openMenu()).findByRole('button', { name: 'Restart Orrery' }))
    expect(screen.queryByRole('navigation', { name: 'Menu' })).toBeNull()
    expect(await screen.findByRole('dialog', { name: 'Restart' })).toBeTruthy()
    await screen.findByText('Checking what is still running…')
    await waitFor(() => expect(srv.changes().map((c) => `${c.method} ${c.path}`)).toEqual(['POST /api/local-restart']))
    expect(srv.unknown).toEqual([])
  })

  it('without a start.py of this folder running Orrery, as on a hosted page, there is no Restart', async () => {
    const srv = serve({ platformName: TEST_PLATFORM })
    await start(375)
    const nav = openMenu()
    await waitFor(() => expect(srv.calls.some((c) => c.path === '/api/local-restart')).toBe(true))
    await waitFor(() => expect(within(nav).queryByRole('button', { name: 'Restart Orrery' })).toBeNull())
  })

  it('a tap outside the menu, or Escape, closes it', async () => {
    serve({ platformName: TEST_PLATFORM })
    await start(375)
    openMenu()
    fireEvent.click(document.querySelector('.tb-scrim')!)
    expect(screen.queryByRole('navigation', { name: 'Menu' })).toBeNull()
    openMenu()
    fireEvent.keyDown(window, { key: 'Escape' })
    expect(screen.queryByRole('navigation', { name: 'Menu' })).toBeNull()
  })

  it('on a tablet the screens stay in the bar, and the menu holds the rest', async () => {
    serve({ platformName: TEST_PLATFORM })
    await start(768)
    expect(screen.getByRole('tablist', { name: 'Screens' })).toBeTruthy()
    expect(menuButton().textContent).toContain('Menu')
    const nav = openMenu()
    expect(within(nav).queryByRole('tab')).toBeNull()
    expect(screen.getAllByRole('tablist', { name: 'Screens' })).toHaveLength(1)
    expect(within(nav).getByRole('button', { name: /^Sources/ })).toBeTruthy()
    expect(within(nav).getByRole('button', { name: 'Sign out' })).toBeTruthy()
  })

  it('a wide window keeps the one-row bar: no menu, the screens and the account chip in the bar', async () => {
    serve({ platformName: TEST_PLATFORM })
    await start(1280)
    expect(screen.queryByRole('button', { name: 'Menu' })).toBeNull()
    expect(screen.getByRole('tablist', { name: 'Screens' })).toBeTruthy()
    expect(screen.getByRole('button', { name: /Ana Member/ })).toBeTruthy()
    // the rail and the side panel are both open, side by side
    expect(screen.getByText('Layers')).toBeTruthy()
    expect(screen.getByRole('button', { name: /^Priorities/ })).toBeTruthy()
  })
})

describe('On a phone, the side panels are full-width sheets', () => {
  it('the side panel comes first; the rail opens in its place, and the side panel again in the rail’s', async () => {
    serve({ platformName: TEST_PLATFORM })
    await start(375)
    expect(screen.getByRole('button', { name: /^Priorities/ })).toBeTruthy()
    expect(screen.queryByText('Layers')).toBeNull() // the rail is folded to its button

    fireEvent.click(screen.getByRole('button', { name: 'Expand the chain and layers rail' }))
    expect(screen.getByText('Layers')).toBeTruthy()
    expect(screen.queryByRole('button', { name: /^Priorities/ })).toBeNull()

    fireEvent.click(screen.getByRole('button', { name: 'Expand the side panel' }))
    expect(screen.getByRole('button', { name: /^Priorities/ })).toBeTruthy()
    expect(screen.queryByText('Layers')).toBeNull()
  })

  it('a selection opens its detail card over the side panel; folded, the card is a bar over the map until it is closed', async () => {
    serve({ platformName: TEST_PLATFORM })
    await start(375)
    const tabs = screen.getByRole('button', { name: /^Priorities/ }).closest('.tabs') as HTMLElement
    fireEvent.click(within(tabs).getByRole('button', { name: /^Chokepoints/ }))
    fireEvent.click(screen.getByText(CHOKEPOINT.question, { selector: '.q' }))
    expect(screen.getByRole('button', { name: 'Close the detail card' })).toBeTruthy()
    expect(screen.getByRole('button', { name: /^Priorities/ })).toBeTruthy() // the side panel stays under the card

    // looked at on the map: the sheets give way, and their buttons too
    fireEvent.click(screen.getByRole('button', { name: 'Collapse the detail card' }))
    expect(screen.queryByRole('button', { name: /^Priorities/ })).toBeNull()
    expect(screen.queryByRole('button', { name: 'Expand the side panel' })).toBeNull()
    expect(screen.queryByRole('button', { name: 'Expand the chain and layers rail' })).toBeNull()

    // closed: back to the side panel; the next selection opens its card whole
    fireEvent.click(screen.getByRole('button', { name: 'Close the detail card' }))
    expect(screen.getByRole('button', { name: /^Priorities/ })).toBeTruthy()
    fireEvent.click(screen.getByText(CHOKEPOINT.question, { selector: '.q' }))
    expect(screen.getByRole('button', { name: 'Collapse the detail card' }).getAttribute('aria-expanded')).toBe('true')
    expect(screen.getByRole('button', { name: /^Priorities/ })).toBeTruthy()
  })

  it('the first screen is a sheet of its own: the rail opens in its place', async () => {
    serve({ platformName: TEST_PLATFORM, firstScreen: {} })
    windowOf(375)
    render(<App />)
    await screen.findByRole('button', { name: /Act for Kairos Pay →/ })
    expect(screen.queryByText('Layers')).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: 'Expand the chain and layers rail' }))
    expect(screen.getByText('Layers')).toBeTruthy()
    expect(screen.queryByRole('button', { name: /Act for Kairos Pay →/ })).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: 'Collapse the chain and layers rail' }))
    expect(screen.getByRole('button', { name: /Act for Kairos Pay →/ })).toBeTruthy()
  })

  it("a role's view is reached in the side panel's sheet", async () => {
    const srv = serve({ platformName: TEST_PLATFORM, role: { label: 'Auditor', screen: 'use', section: 'audit', looks_at: 'each audited institution’s evidence on record',
      first_step: 'open Thornbury Trust Bank’s gap view and draft the evidence requests' } })
    sessionStorage.setItem('orrery.entered', JSON.stringify({ alias: 'kairos-pay', screen: 'use', section: 'audit' }))
    windowOf(375)
    render(<App />)
    await screen.findByRole('note', { name: "This role's first step" })
    expect(screen.getByRole('tab', { name: 'Audit' }).getAttribute('aria-selected')).toBe('true')
    expect(screen.queryByText('Layers')).toBeNull()
    await screen.findByText('GV.SC-07')
    expect(srv.unknown).toEqual([])
  })
})

describe('On a phone, the conversation and the dialogs are sheets with their own close button', () => {
  it('the conversation opens from its button and closes with its own', async () => {
    serve({ platformName: TEST_PLATFORM })
    await start(375)
    fireEvent.click(screen.getByRole('button', { name: /Ask Orrery/ }))
    fireEvent.click(await screen.findByRole('button', { name: 'Close the conversation' }))
    expect(screen.getByRole('button', { name: /Ask Orrery/ })).toBeTruthy()
  })

  it('a dialog opened from the menu closes the menu, has its own close button, and its table scrolls inside its section', async () => {
    const srv = serve({ platformName: TEST_PLATFORM })
    await start(375)
    useStore.setState({ sources: [{
      name: 'Example feed', kind: 'rss', url: 'https://source.example.test/news',
      fetchedAt: '2026-11-17T00:00:00Z', sha256: 'abc123', count: 0, note: '',
      intervalSeconds: 900, conditional: false, why: 'This feed omits a change marker',
    }] })
    fireEvent.click(within(openMenu()).getByRole('button', { name: /^Sources/ }))
    expect(screen.queryByRole('navigation', { name: 'Menu' })).toBeNull()
    await screen.findByText('Where everything comes from')
    expect(screen.getByText(/Nothing on the globe is simulated/).textContent).toContain(
      'Nothing on the globe is simulated. Each item keeps its publisher, source link, and when it was last fetched. ' +
      'Sources are checked on their own schedules. Hover over a schedule to see why.',
    )
    expect(screen.getByText(/A source only some members can see reaches only them/)).toBeTruthy()
    const row = screen.getByRole('row', { name: /Example feed/ })
    const cells = within(row).getAllByRole('cell')
    expect(cells[2].textContent).toBe('every 15 min · checked less often (no change marker)')
    expect(cells[2].getAttribute('title')).toBe('This feed omits a change marker')
    expect(row.getAttribute('title')).toBeNull()
    expect(cells[0].getAttribute('title')).toBeNull()
    for (const table of screen.getAllByRole('table')) expect(table.parentElement?.classList.contains('scroll-x')).toBe(true)
    fireEvent.click(screen.getByRole('button', { name: 'Close the sources' }))
    await waitFor(() => expect(screen.queryByText('Where everything comes from')).toBeNull())

    fireEvent.click(within(openMenu()).getByRole('button', { name: /^Standards/ }))
    fireEvent.click(await screen.findByRole('button', { name: 'Close the standards' }))
    expect(screen.queryByText('What each standard carries, and where it stops')).toBeNull()
    expect(srv.unknown).toEqual([])
  })
})
