import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { Toasts } from '../src/ui/Toasts'
import { useStore } from '../src/store'
import { receiptDeadline } from '../src/toastQueue'

const INITIAL = useStore.getState()
beforeEach(() => useStore.setState(INITIAL, true))
afterEach(() => { vi.useRealTimers(); vi.restoreAllMocks() })

it('subtracts round-trip delay from the authoritative receipt without trusting the local wall clock', () => {
  vi.spyOn(performance, 'now').mockReturnValue(1200)
  expect(receiptDeadline({ server_now: 100, undo_until: 160 }, 200)).toBe(60200)
  expect(receiptDeadline({ server_now: 100, undo_until: 100.5 }, 200)).toBe(1200)
})

it('keeps Undo through background notifications and lets a failed request be retried', async () => {
  const run = vi.fn().mockRejectedValueOnce(Error('Connection lost. Try again.')).mockResolvedValue(undefined)
  useStore.getState().pushToast('Conversation deleted', 'info', { label: 'Undo', run, expiresAt: performance.now() + 60000 }, 15000)
  for (let i = 0; i < 8; i++) useStore.getState().pushToast(`Alert ${i}`)
  render(<Toasts />)
  fireEvent.click(screen.getByRole('button', { name: 'Undo' }))
  expect(await screen.findByRole('alert')).toHaveProperty('textContent', 'Connection lost. Try again.')
  expect(screen.getByRole('button', { name: 'Undo' })).toHaveProperty('disabled', false)
  fireEvent.click(screen.getByRole('button', { name: 'Undo' }))
  await waitFor(() => expect(screen.queryByText('Conversation deleted')).toBeNull())
  expect(run).toHaveBeenCalledTimes(2)
})

it('keeps an in-flight action visible and prevents duplicate requests', async () => {
  let finish!: () => void
  const run = vi.fn(() => new Promise<void>((resolve) => { finish = resolve }))
  useStore.getState().pushToast('Conversation deleted', 'info', { label: 'Undo', run }, 30)
  render(<Toasts />)
  fireEvent.click(screen.getByRole('button', { name: 'Undo' }))
  expect(screen.getByRole('button', { name: 'Working…' })).toHaveProperty('disabled', true)
  await new Promise((resolve) => setTimeout(resolve, 60))
  expect(screen.getByText('Conversation deleted')).toBeTruthy()
  finish()
  await waitFor(() => expect(screen.queryByText('Conversation deleted')).toBeNull())
  expect(run).toHaveBeenCalledTimes(1)
})

it('gives a late transport failure a real retry interval instead of the original dismissal timer', async () => {
  vi.useFakeTimers()
  useStore.getState().pushToast('Conversation deleted', 'info', {
    label: 'Undo', run: vi.fn().mockRejectedValue(Error('Try again')), expiresAt: performance.now() + 60000,
  }, 15000)
  render(<Toasts />)
  act(() => vi.advanceTimersByTime(14000))
  fireEvent.click(screen.getByRole('button', { name: 'Undo' }))
  await act(async () => {})
  act(() => vi.advanceTimersByTime(2000))
  expect(screen.getByRole('button', { name: 'Undo' })).toHaveProperty('disabled', false)
  act(() => vi.advanceTimersByTime(13000))
  expect(screen.queryByRole('button', { name: 'Undo' })).toBeNull()
})

it('does not offer a retry beyond the server receipt deadline', async () => {
  let fail!: (error: Error) => void
  const now = performance.now()
  useStore.getState().pushToast('Conversation deleted', 'info', {
    label: 'Undo', run: () => new Promise<void>((_, reject) => { fail = reject }), expiresAt: now + 60000,
  }, 15000)
  render(<Toasts />)
  fireEvent.click(screen.getByRole('button', { name: 'Undo' }))
  vi.spyOn(performance, 'now').mockReturnValue(now + 60001)
  fail(Error('Response lost'))
  expect(await screen.findByText(/Undo window has ended/)).toBeTruthy()
  expect(screen.queryByRole('button', { name: 'Undo' })).toBeNull()
})
