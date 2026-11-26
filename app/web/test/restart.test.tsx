import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { RestartDialog } from '../src/ui/RestartDialog'
import { askRestart, signInEndedByRestart, useRestartOffered } from '../src/ui/stopping'

const api = vi.hoisted(() => ({ status: vi.fn(), start: vi.fn(), cancel: vi.fn(), now: vi.fn(), health: vi.fn() }))
vi.mock('../src/api', () => ({
  localRestartApi: { status: api.status, start: api.start, cancel: api.cancel, now: api.now },
  localUpdateApi: { health: api.health },
}))

const offline = Object.assign(Error('Orrery’s server did not answer'), { status: null })
// as the update worker's restart says it (team_updates.Controller.restart_status)
const run = (execution: Record<string, unknown>) => ({ execution: { action: 'restart', ...execution }, log: 'demo/.data/updates/update.log' })
const finishing = (waiting_for: Record<string, number> | null) => run({ stage: 'finishing_work', waiting_for })
beforeEach(() => {
  vi.resetAllMocks()
  sessionStorage.clear()
  api.health.mockResolvedValue({ started: 100, version: '0.4.6' })
  api.start.mockResolvedValue(finishing(null))
  api.status.mockResolvedValue(finishing(null))
  HTMLDialogElement.prototype.showModal = function () { this.setAttribute('open', '') }
  HTMLDialogElement.prototype.close = function () { this.removeAttribute('open'); this.dispatchEvent(new Event('close')) }
})
afterEach(() => { vi.useRealTimers(); vi.unstubAllGlobals() })
const tick = (ms: number) => act(() => vi.advanceTimersByTimeAsync(ms))
const dialog = () => render(<RestartDialog app="Orrery" />)
const restart = () => act(async () => { askRestart() })

it('restarts at once from the menu, and says what it waits for while running work finishes', async () => {
  dialog()
  expect(screen.queryByRole('dialog')).toBeNull() // nothing until it is asked
  await restart()
  expect(screen.getByRole('dialog', { name: 'Restart' })).toBeTruthy()
  expect(api.health).toHaveBeenCalledTimes(1) // this server's start, known before the restart stops it
  expect(api.start).toHaveBeenCalledTimes(1)
  expect(screen.getByText('Finishing running work')).toBeTruthy()
  expect(screen.getByText('Orrery lets what is running finish; nothing new starts meanwhile.')).toBeTruthy()
  expect(screen.getByText('Checking what is still running…')).toBeTruthy()
  expect(document.body.textContent).not.toMatch(/[\p{Script=Hiragana}\p{Script=Katakana}\p{Script=Han}]/u)
  api.status.mockResolvedValue(finishing({ turns: 2, background_agents: 1, scheduled: 0 }))
  await screen.findByText('2 conversation turns', undefined, { timeout: 2000 })
  expect(screen.getByText('1 background agent')).toBeTruthy()
  // nothing left: Orrery stops by itself, and a cancel could no longer keep it running
  api.status.mockResolvedValue(run({ stage: 'finishing_work', waiting_for: {}, stopping: true }))
  await screen.findByText('Stopping Orrery…', undefined, { timeout: 2000 })
  expect(screen.queryByRole('button', { name: 'Cancel' })).toBeNull()
  expect(screen.getByRole('button', { name: 'Restarting…' })).toHaveProperty('disabled', true)
})

it('Cancel and Restart now wait until the worker has asked running work to finish', async () => {
  api.start.mockResolvedValue(run({ stage: 'queued', message: 'Finishing running work; nothing new starts.' }))
  dialog()
  await restart()
  expect(screen.getByText('Finishing running work')).toBeTruthy()
  expect(screen.getByRole('button', { name: 'Cancel' })).toHaveProperty('disabled', true)
  expect(screen.getByRole('button', { name: 'Restart now (stops what is running)' })).toHaveProperty('disabled', true)
  await waitFor(() => expect(screen.getByRole('button', { name: 'Cancel' })).toHaveProperty('disabled', false), { timeout: 2000 })
  expect(screen.getByRole('button', { name: 'Restart now (stops what is running)' })).toHaveProperty('disabled', false)
})

it('Cancel ends the wait and Orrery goes on; it can be asked again', async () => {
  dialog()
  await restart()
  api.cancel.mockResolvedValue(finishing({ turns: 1 }))
  fireEvent.click(screen.getByRole('button', { name: 'Cancel' }))
  await screen.findByText('Cancelling…')
  expect(screen.getByRole('button', { name: 'Cancel' })).toHaveProperty('disabled', true)
  api.status.mockResolvedValue(run({ stage: 'cancelled', message: 'The restart was cancelled; the app goes on.' }))
  await screen.findByText('Restart cancelled', undefined, { timeout: 2000 })
  expect(screen.getByText('Nothing was stopped; Orrery goes on as before.')).toBeTruthy()
  fireEvent.click(screen.getByRole('button', { name: 'Restart Orrery' }))
  await waitFor(() => expect(api.start).toHaveBeenCalledTimes(2))
})

it('asked from another page while it runs, it shows the restart under way', async () => {
  api.start.mockRejectedValue(Object.assign(Error('The app is already restarting.'), { status: 409 }))
  api.status.mockResolvedValue(finishing({ turns: 1 }))
  dialog()
  await restart()
  expect(screen.getByText('Finishing running work')).toBeTruthy()
  expect(screen.getByText('1 conversation turn')).toBeTruthy()
  expect(screen.queryByText('The app is already restarting.')).toBeNull()
})

it('Restart now stops what is running instead of waiting for it, and leaves nothing to cancel', async () => {
  api.status.mockResolvedValue(finishing({ turns: 1 }))
  dialog()
  await restart()
  api.now.mockResolvedValue(run({ stage: 'finishing_work', waiting_for: { turns: 1 }, stopping: true }))
  fireEvent.click(screen.getByRole('button', { name: 'Restart now (stops what is running)' }))
  await waitFor(() => expect(api.now).toHaveBeenCalledTimes(1))
  await screen.findByText('Stopping Orrery…')
  expect(screen.getByText('Then it starts again by itself.')).toBeTruthy()
  expect(screen.queryByText('1 conversation turn')).toBeNull()
  expect(screen.queryByRole('button', { name: 'Cancel' })).toBeNull()
  expect(screen.queryByRole('button', { name: /Restart now/ })).toBeNull()
  expect(screen.getByRole('button', { name: 'Restarting…' })).toHaveProperty('disabled', true)
})

const stopping = Object.assign(Error('The app is already stopping, so this can no longer be cancelled: it starts again by itself.'),
  { status: 409 })

it('a Cancel refused as Orrery began to stop goes straight to the stop, with no refusal on screen', async () => {
  api.status.mockResolvedValue(finishing({ turns: 1 }))
  dialog()
  await restart()
  api.cancel.mockRejectedValue(stopping) // pressed just after the last turn finished
  api.status.mockResolvedValue(run({ stage: 'finishing_work', waiting_for: {}, stopping: true }))
  fireEvent.click(screen.getByRole('button', { name: 'Cancel' }))
  await screen.findByText('Stopping Orrery…')
  expect(screen.queryByRole('alert')).toBeNull()
  expect(screen.queryByText('Cancelling…')).toBeNull()
  expect(screen.queryByRole('button', { name: 'Cancel' })).toBeNull()
  expect(screen.getByRole('button', { name: 'Restarting…' })).toHaveProperty('disabled', true)
})

it('a refusal while running work still finishes is said, and gone once the status reads again', async () => {
  api.status.mockResolvedValue(finishing({ turns: 1 }))
  dialog()
  await restart()
  api.now.mockRejectedValue(Object.assign(Error('Only a restart that waits for running work can stop it.'), { status: 409 }))
  fireEvent.click(screen.getByRole('button', { name: 'Restart now (stops what is running)' }))
  expect((await screen.findByRole('alert')).textContent).toBe('Only a restart that waits for running work can stop it.')
  api.status.mockResolvedValue(run({ stage: 'finishing_work', waiting_for: {}, stopping: true }))
  await screen.findByText('Stopping Orrery…', undefined, { timeout: 2000 })
  expect(screen.queryByRole('alert')).toBeNull()
})

it('while it follows the restart, a refused sign-in on a new start loads the page again, and on the same one is a lost sign-in', async () => {
  const reload = vi.fn()
  vi.stubGlobal('location', { ...window.location, reload })
  expect(await signInEndedByRestart()).toBe(false) // no restart followed: nothing asked
  expect(api.health).not.toHaveBeenCalled()
  dialog()
  await restart()
  expect(await signInEndedByRestart()).toBe(false) // the server this page knew still answers: the sign-in ended otherwise
  expect(reload).not.toHaveBeenCalled()
  api.health.mockResolvedValue({ started: 200, version: '0.4.6' })
  expect(await signInEndedByRestart()).toBe(true)
  expect(reload).toHaveBeenCalledTimes(1)
  expect(sessionStorage.getItem('app-restart.back')).toBe('1') // signed in again by itself (restart-sign-in.test)
})

it('once Orrery stops answering it says it starts again, and loads the page again on the new start', async () => {
  vi.useFakeTimers()
  const reload = vi.fn()
  vi.stubGlobal('location', { ...window.location, reload })
  dialog()
  await restart()
  api.status.mockRejectedValue(offline)
  api.health.mockRejectedValue(offline)
  await tick(1100)
  expect(screen.getByText('Starting Orrery again…')).toBeTruthy()
  expect(screen.getByText('This page comes back by itself.')).toBeTruthy()
  expect(screen.getByRole('button', { name: 'Restarting…' })).toHaveProperty('disabled', true)
  expect(screen.queryByRole('button', { name: 'Cancel' })).toBeNull()
  // from here a load of the page by anything comes back from the restart: the web app's development server loads the
  // page again as soon as it is back, which may come before this page sees the new start
  expect(sessionStorage.getItem('app-restart.back')).toBe('1')
  api.health.mockResolvedValue({ started: 100, version: '0.4.6' }) // the old server, still stopping: no reload
  await tick(4000)
  expect(reload).not.toHaveBeenCalled()
  api.health.mockResolvedValue({ started: 200, version: '0.4.6' })
  await tick(2100)
  expect(reload).toHaveBeenCalled()
  expect(sessionStorage.getItem('app-restart.back')).toBe('1') // the page signs in again by itself (restart-sign-in.test)
})

it('a status refused while the same server still answers is not taken for the restart', async () => {
  vi.useFakeTimers()
  dialog()
  await restart()
  api.status.mockRejectedValue(Object.assign(Error('Bad gateway'), { status: 502 }))
  await tick(1100)
  expect(screen.queryByText('Starting Orrery again…')).toBeNull()
  expect(screen.getByText('Finishing running work')).toBeTruthy()
  expect(sessionStorage.getItem('app-restart.back')).toBeNull() // a load of the page now is an ordinary one
})

it('a page that missed the stop (a background tab) loads again once the new start answers', async () => {
  vi.useFakeTimers()
  const reload = vi.fn()
  vi.stubGlobal('location', { ...window.location, reload })
  dialog()
  await restart()
  api.status.mockResolvedValue(run({ stage: 'complete', message: 'The app started again.' }))
  api.health.mockResolvedValue({ started: 200, version: '0.4.6' })
  await tick(1100)
  expect(reload).toHaveBeenCalledTimes(1)
})

it('after five minutes away it says where the restart log is and how to start Orrery', async () => {
  vi.useFakeTimers()
  vi.stubGlobal('location', { ...window.location, reload: vi.fn() })
  dialog()
  await restart()
  api.status.mockRejectedValue(offline)
  api.health.mockRejectedValue(offline)
  await tick(1100)
  expect(screen.queryByText('This is taking longer than usual')).toBeNull()
  await tick(5 * 60 * 1000 + 2100)
  expect(screen.getByText('This is taking longer than usual')).toBeTruthy()
  expect(screen.getByText('demo/.data/updates/update.log')).toBeTruthy()
  expect(screen.getByText('If it ends with a failure, start Orrery as you usually do.')).toBeTruthy()
  expect(document.body.textContent).not.toMatch(/start\.py/) // a command a member would type
})

it('a restart that cannot begin or fails says why and offers to try again', async () => {
  api.start.mockRejectedValue(Object.assign(Error('An update is already queued or running: see its progress.'), { status: 409 }))
  api.status.mockResolvedValue({ execution: {}, log: 'demo/.data/updates/update.log' }) // a restart's status leaves an update out
  dialog()
  await restart()
  expect(screen.getByText('Orrery could not be restarted')).toBeTruthy()
  expect(screen.getByText('An update is already queued or running: see its progress.')).toBeTruthy()
  api.start.mockResolvedValue(run({ stage: 'failed', message: 'The app could not be stopped: The Gateway on port 7101 refused (HTTP 401).' }))
  fireEvent.click(screen.getByRole('button', { name: 'Try again' }))
  await screen.findByText('The app could not be stopped: The Gateway on port 7101 refused (HTTP 401).')
  expect(screen.getByText('Orrery could not be restarted')).toBeTruthy()
  fireEvent.click(screen.getByRole('button', { name: 'Close' }))
  expect(screen.queryByRole('dialog')).toBeNull()
})

it('offers Restart only where the server says so, showing the last answer at once when a menu opens again', async () => {
  api.status.mockResolvedValue({ execution: {}, log: 'demo/.data/updates/update.log' }) // no restart under way
  const Item = () => <span>{useRestartOffered() ? 'Restart Orrery' : 'no restart'}</span>
  const first = render(<Item />)
  await screen.findByText('Restart Orrery')
  first.unmount()
  api.status.mockRejectedValue(Object.assign(Error('Not offered here'), { status: 404 }))
  render(<Item />) // the menu opened again: the last answer at once, then the new one
  expect(screen.getByText('Restart Orrery')).toBeTruthy()
  await screen.findByText('no restart')
  expect(api.status).toHaveBeenCalledTimes(2)
})
