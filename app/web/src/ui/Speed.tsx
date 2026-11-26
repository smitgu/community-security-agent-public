import type { ActBy, Timing } from '../types'

/** A delay in seconds, in words a responder reads at a glance: 42 s, 3 min 10 s, 2 h 5 min. */
export function fmtSecs(s: number): string {
  if (s < 90) return `${Math.round(s * 10) / 10} s`.replace('.0 s', ' s')
  if (s < 3600) return `${Math.floor(s / 60)} min${s % 60 >= 1 ? ` ${Math.round(s % 60)} s` : ''}`
  if (s < 86400) return `${Math.floor(s / 3600)} h${s % 3600 >= 60 ? ` ${Math.round((s % 3600) / 60)} min` : ''}`
  return `${Math.round(s / 86400)} d`
}

/** Carry a rounded remainder to the next unit in a source countdown. */
export function fmtCountdown(s: number): string {
  if (s >= 90 && s < 3600 && s % 60 >= 59.5) return fmtSecs(Math.ceil(s))
  if (s >= 3600 && s < 86400 && s % 3600 >= 3570) return `${Math.ceil(s / 3600)} h`
  return fmtSecs(s)
}

const AFTER: Record<string, string> = {
  publication: 'after publication',
  modified: "after the source's latest change",
  fetch: 'after fetch',
}

/** "detected 42 s after publication · triaged 2 min 17 s after", or null without timings. */
export function detectedText(t?: Timing | null): string | null {
  if (!t) return null
  const after = AFTER[t.basis ?? 'fetch']
  const parts: string[] = []
  if (t.detectedAfter != null) parts.push(`detected ${fmtSecs(t.detectedAfter)} ${after}`)
  else if (t.fetchedAfter != null) parts.push(`fetched ${fmtSecs(t.fetchedAfter)} ${after}`)
  if (t.triagedAfter != null) parts.push(`triaged ${fmtSecs(t.triagedAfter)} after`)
  return parts.length ? parts.join(' · ') : null
}

function timingTitle(t: Timing): string {
  const rows: [string, string | null | undefined][] = [
    ['published at the source', t.published],
    ['modified at the source', t.modified],
    ['fetched by Orrery', t.fetched],
    ['matched to your files (no model)', t.matched],
    ['triaged by your agent', t.triaged],
  ]
  return rows
    .filter(([, v]) => v)
    .map(([k, v]) => `${k}: ${String(v).replace('T', ' ').replace('Z', ' UTC')}`)
    .concat(t.basis === 'fetch' ? ['the source gives no time of day: measured from the fetch'] : [])
    .join('\n')
}

/** How fast Orrery saw it, with each moment on hover. */
export function Detected({ t, className }: { t?: Timing | null; className?: string }) {
  const text = detectedText(t)
  if (!t || !text) return null
  return (
    <span className={`detected ${className ?? ''}`} title={timingTitle(t)}>
      ⏱ {text}
    </span>
  )
}

/** When to act, as a tag: "Now", "Act by …", or "No deadline signal". */
export function ActByTag({ a }: { a?: ActBy | null }) {
  if (!a) return null
  const kind = a.when === 'now' ? 'now' : a.when ? 'dated' : 'none'
  return (
    <span className={`tag actby ${kind}`} title={a.basis.map((b) => `• ${b.text}`).join('\n') || 'no signal sets a deadline'}>
      {a.label}
    </span>
  )
}

/** When to act and every signal behind it, each with its source. */
export function ActByBasis({ a }: { a?: ActBy | null }) {
  if (!a) return null
  return (
    <div className="section actby-basis">
      <div className="h">
        When to act · <ActByTag a={a} />
      </div>
      {a.basis.length ? (
        <ul className="because">
          {a.basis.map((b, i) => (
            <li key={i} className={b.deadline ? '' : 'muted'}>
              {b.text}
              {b.source && /^https?:/.test(b.source) ? (
                <>
                  {' '}
                  <a href={b.source} target="_blank" rel="noreferrer">
                    source
                  </a>
                </>
              ) : null}
            </li>
          ))}
        </ul>
      ) : (
        <div className="muted" style={{ fontSize: 11.5 }}>
          {a.when === null && a.label.startsWith('Ruled')
            ? 'Ruled out: nothing to act on.'
            : 'No deadline signal: no exploitation listing, EPSS score, public exploit, related incident or remediation target applies. Orrery does not guess one.'}
        </div>
      )}
    </div>
  )
}
