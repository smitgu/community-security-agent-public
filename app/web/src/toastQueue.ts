export type ToastAction = { label: string; run: () => void | Promise<void>; key?: string; expiresAt?: number }
export type Toast = {
  id: number; text: string; tone: 'info' | 'warn' | 'bad' | 'good'; action?: ToastAction; busy?: boolean; error?: string; dismissAt?: number
}

/** Keep every still-available action; a burst of live alerts only replaces ordinary notifications. */
export function appendToast(queue: Toast[], toast: Toast) {
  const next = [...queue, toast], ordinary = next.filter((t) => !t.action).slice(-5)
  return next.filter((t) => t.action || ordinary.includes(t))
}

/** Both timestamps are server seconds. Subtract the whole round trip rather than trust the browser's wall clock. */
export function receiptDeadline(receipt: { undo_until: number; server_now: number }, started: number) {
  return performance.now() + Math.max(0, (receipt.undo_until - receipt.server_now) * 1000 - (performance.now() - started))
}
