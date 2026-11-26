const base = '/api'
import type { RestartState } from './ui/RestartDialog'

export const localUpdateApi = {
  health: () => api.get<{ started: number; version: string }>('/health'),
}

// Restart from the account menu, on this PC (the update worker's, team_update_ui.py): its stage; start it; end its wait,
// or cut it short
export const localRestartApi = {
  status: () => api.get<RestartState>('/local-restart'),
  start: () => api.post<RestartState>('/local-restart'),
  cancel: () => api.post<RestartState>('/local-restart/cancel'),
  now: () => api.post<RestartState>('/local-restart/now'),
}

// with sign-in, every change carries the session's CSRF token (never stored in the browser)
let csrf = ''
export function setCsrf(t: string) {
  csrf = t
}
const changes = (h: Record<string, string> = {}) => (csrf ? { ...h, 'x-orrery-csrf': csrf } : h)

// what the page says when Orrery's server gave no answer of its own (a proxy's 502/503/504, or no connection at all)
const UNANSWERED = (what: string) =>
  `Orrery's server did not answer (${what}): it may be restarting. What you asked for may not have been done: look at it again once it answers`

/** A request that failed: what the server said (or that it did not answer), and its HTTP status (none: no connection). */
export class ApiError extends Error {
  status: number | null
  data?: Record<string, any>
  constructor(message: string, status: number | null, data?: Record<string, any>) {
    super(message)
    this.status = status
    this.data = data
  }
}

async function j<T>(r: Response): Promise<T> {
  if (r.status === 401) window.dispatchEvent(new Event('orrery:signin'))
  if (!r.ok) {
    let msg = [502, 503, 504].includes(r.status) ? UNANSWERED(`HTTP ${r.status} ${r.statusText}`) : `${r.status} ${r.statusText}`
    let data: Record<string, any> | undefined
    try {
      const b = await r.json()
      data = b
      msg = b.error || b.detail || msg
    } catch {
      /* not json: a proxy's page, not the server's answer */
    }
    throw new ApiError(msg, r.status, data)
  }
  return r.json()
}

/** ``fetch``, with a connection that failed said as the server not answering. */
const call = (input: string, init?: RequestInit) =>
  fetch(input, init).catch((e) => {
    throw new ApiError(UNANSWERED(String(e?.message ?? e)), null)
  })

export const api = {
  get: <T,>(path: string) => call(base + path).then((r) => j<T>(r)),
  post: <T,>(path: string, body?: unknown) =>
    call(base + path, {
      method: 'POST',
      headers: changes({ 'content-type': 'application/json' }),
      body: JSON.stringify(body ?? {}),
    }).then((r) => j<T>(r)),
  del: <T,>(path: string) => call(base + path, { method: 'DELETE', headers: changes() }).then((r) => j<T>(r)),
  put: <T,>(path: string, body?: unknown) =>
    call(base + path, {
      method: 'PUT',
      headers: changes({ 'content-type': 'application/json' }),
      body: JSON.stringify(body ?? {}),
    }).then((r) => j<T>(r)),
  patch: <T,>(path: string, body?: unknown) =>
    call(base + path, {
      method: 'PATCH',
      headers: changes({ 'content-type': 'application/json' }),
      body: JSON.stringify(body ?? {}),
    }).then((r) => j<T>(r)),
  upload: <T,>(path: string, files: File[], paths: string[], extra?: Record<string, string>) => {
    const fd = new FormData()
    files.forEach((f) => fd.append('files', f))
    fd.append('paths', JSON.stringify(paths))
    for (const [k, v] of Object.entries(extra ?? {})) fd.append(k, v)
    return call(base + path, { method: 'POST', body: fd, headers: changes() }).then((r) => j<T>(r))
  },
  uploadOne: <T,>(path: string, file: File, extra: Record<string, string>) => {
    const fd = new FormData()
    fd.append('file', file)
    for (const [k, v] of Object.entries(extra)) fd.append(k, v)
    return call(base + path, { method: 'POST', body: fd, headers: changes() }).then((r) => j<T>(r))
  },
}

// ms without any event (the server's ``alive`` comes every 15 s) after which the stream is taken for dead
const SILENT_FOR = 50000

/** The live event stream. After a dropped connection it reconnects and, once connected again, sends
 *  `reconnected` so the screen can fetch what it missed. When the session has ended (sign-in needed),
 *  it stops and asks for sign-in instead of retrying. */
export function stream(onEvent: (type: string, data: any) => void): () => void {
  let es: EventSource | null = null
  let closed = false
  let opened = 0
  let wait = 2500
  // every event the server sends by name must be listened to by name (tests/test_screens.py checks the server's against
  // this list)
  const types = ['hello', 'block', 'chain_status', 'progress', 'alert', 'triage', 'finding', 'community', 'intel', 'storage', 'race',
    'incident', 'incident-step', 'share', 'share-step', 'profile', 'profile-step', 'controls', 'chat', 'chat-step',
    'backend', 'report', 'org-graph', 'model', 'intel-sources', 'targeted', 'files-unread', 'receipts', 'role-work',
    'role-work-step', 'background', 'delivery', 'evidence-read', 'alive']
  // the server says it is alive at least every 15 s (``alive``): a stream that hears nothing for longer is dead (a proxy
  // may hold it open while the server restarts), and is dropped as a failed one
  let heard = Date.now()
  const watch = window.setInterval(() => {
    if (es && !closed && Date.now() - heard > SILENT_FOR) es.onerror?.(new Event('error'))
  }, 5000)
  const open = () => {
    if (closed) return
    heard = Date.now()
    es = new EventSource(base + '/stream?backend_events=1')
    for (const t of types)
      es.addEventListener(t, (e) => {
        heard = Date.now()
        const data = JSON.parse((e as MessageEvent).data)
        if (t === 'hello') {
          wait = 2500
          if (opened++ > 0) onEvent('reconnected', data)
        }
        onEvent(t, data)
      })
    es.onerror = () => {
      es?.close()
      es = null
      if (closed) return
      // a stream refused for want of a session is not retried: sign in again
      fetch(base + '/auth/session')
        .then((r) => r.json())
        .then((s) => {
          if (s && s.signedIn === false) {
            closed = true
            window.dispatchEvent(new Event('orrery:signin'))
          } else setTimeout(open, wait)
        })
        .catch(() => setTimeout(open, wait))
        .finally(() => (wait = Math.min(wait * 2, 30000)))
    }
  }
  open()
  return () => {
    closed = true
    window.clearInterval(watch)
    es?.close()
  }
}

export const fmtUsd = (v: number | null | undefined, digits = 1) => {
  if (v == null || isNaN(v)) return '—'
  const a = Math.abs(v)
  if (a >= 1e9) return `$${(v / 1e9).toFixed(digits)}B`
  if (a >= 1e6) return `$${(v / 1e6).toFixed(digits)}M`
  if (a >= 1e3) return `$${(v / 1e3).toFixed(0)}k`
  return `$${v.toFixed(0)}`
}

export const ago = (ts: number) => {
  const s = Math.max(0, Date.now() / 1000 - ts)
  if (s < 60) return `${Math.round(s)}s ago`
  if (s < 3600) return `${Math.round(s / 60)}m ago`
  if (s < 86400) return `${Math.round(s / 3600)}h ago`
  return `${Math.round(s / 86400)}d ago`
}

export const short = (a: string) => (a ? `${a.slice(0, 6)}…${a.slice(-4)}` : '')
