import type { ReactNode } from 'react'

/** What reading or changing failed, as the server said it. */
export function Problem({ text }: { text: string | null }) {
  if (!text) return null
  return (
    <div className="admin-problem" role="alert">
      {text}
    </div>
  )
}

/** Waiting for the first read. */
export function Reading({ what }: { what: string }) {
  return (
    <div className="muted admin-note">
      <span className="spin" /> Reading {what}…
    </div>
  )
}

const TLP_CLASS = (t: string) => `tag tlp ${t.toLowerCase().replace('+', '-')}`

/** TLP levels as tags. */
export function Levels({ tlp }: { tlp: string[] }) {
  return (
    <>
      {tlp.map((t) => (
        <span key={t} className={TLP_CLASS(t)}>
          {t}
        </span>
      ))}
    </>
  )
}

/** A labelled field of a form. */
export function Field({ label, children, hint }: { label: string; children: ReactNode; hint?: string }) {
  return (
    <label className="admin-field">
      <span className="af-l">{label}</span>
      {children}
      {hint && <span className="af-h muted">{hint}</span>}
    </label>
  )
}
