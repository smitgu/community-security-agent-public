import { useStore } from '../store'
import type { Toast } from '../toastQueue'

async function act(t: Toast) {
  const update = (change: Partial<Toast>) => useStore.getState().set({ toast: useStore.getState().toast.map((x) => x.id === t.id ? { ...x, ...change } : x) })
  const remove = () => useStore.getState().set({ toast: useStore.getState().toast.filter((x) => x.id !== t.id) })
  if (!t.action || useStore.getState().toast.find((x) => x.id === t.id)?.busy) return
  const expired = () => t.action?.expiresAt !== undefined && performance.now() >= t.action.expiresAt
  const ended = () => { update({ action: undefined, busy: false, error: 'The Undo window has ended.' }); setTimeout(remove, 6500) }
  if (expired()) { ended(); return }
  update({ busy: true, error: undefined })
  try { await t.action.run(); remove() }
  catch (e: any) {
    if (expired()) { ended(); return }
    const delay = Math.max(0, Math.min(15000, (t.action.expiresAt ?? performance.now() + 15000) - performance.now()))
    update({ busy: false, error: String(e.message ?? e), dismissAt: performance.now() + delay,
      ...([404, 409].includes(e.status) ? { action: undefined } : {}) })
    setTimeout(() => {
      const current = useStore.getState().toast.find((x) => x.id === t.id)
      if (current && !current.busy && (current.dismissAt ?? 0) <= performance.now()) remove()
    }, delay)
  }
}

export function Toasts() {
  const toast = useStore((s) => s.toast)
  return (
    <div className="toasts">
      {toast.map((t) => (
        <div key={t.id} className={`toast glass strong ${t.tone}`}>
          <span className={`dot ${t.tone === 'bad' ? 'bad' : t.tone === 'warn' ? 'warn' : ''}`} />
          {t.text}
          {t.action && <button className="btn sm ghost" disabled={t.busy} onClick={() => act(t)}>{t.busy ? 'Working…' : t.action.label}</button>}
          {t.error && <span role="alert">{t.error}</span>}
        </div>
      ))}
    </div>
  )
}
