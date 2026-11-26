import { Fragment, useId, useRef } from 'react'
import type { TrialCapability, TrialInstallation } from '../types'

const LABELS = new Map([
  ['agent', 'Agent'], ['identity', 'Sign-in'], ['records', 'Storage'],
  ['knowledge', 'Search'], ['disclosure', 'Sharing'], ['models', 'Model'],
])

function withoutLabel(description: string, ...labels: string[]) {
  const colon = description.indexOf(':')
  if (colon < 0) return description
  const prefix = description.slice(0, colon).toLowerCase()
  return labels.some((label) => label.toLowerCase() === prefix) ? description.slice(colon + 1).trimStart() : description
}

function statusTag(port: string, description: string, implementation?: string) {
  if (/^(?:Search over [^:\n]+:\s*)?not available\b/i.test(description) ||
      (port === 'identity' && /^none\b/i.test(description))) return 'not available'
  if (port === 'records' && /^this computer only\b/i.test(description)) return 'this computer only'
  if ((port === 'agent' || port === 'models') && implementation === 'mock') return 'mock'
}

function StatusRow({ label, description, tag }: { label: string; description: string; tag?: string }) {
  return (
    <div className="trial-status-row">
      <dt>{label}{tag && <span className="tag trial-status-tag">{tag}</span>}</dt>
      <dd>{description.charAt(0).toUpperCase()}{description.slice(1)}</dd>
    </div>
  )
}

/** The session and model catalog report the same status. Masking is a line of the agent's description, not a port. */
export function TrialStatusRows({ status }: { status: TrialCapability[] }) {
  return (
    <dl className="trial-status">
      {status.map((row) => {
        const label = LABELS.get(row.port) ?? row.port
        const lines = row.description.split(/\r?\n/)
        const maskingIndex = row.port === 'agent' ? lines.findIndex((line) => line.startsWith('Masking:')) : -1
        const masking = maskingIndex < 0 ? undefined : withoutLabel(lines.splice(maskingIndex, 1)[0], 'Masking')
        const description = withoutLabel(lines.join('\n'), label, row.port)
        return (
          <Fragment key={row.port}>
            <StatusRow label={label} description={description} tag={row.tag ?? statusTag(row.port, description, row.implementation)} />
            {masking !== undefined && <StatusRow label="Masking" description={masking} tag={statusTag('masking', masking)} />}
          </Fragment>
        )
      })}
    </dl>
  )
}

export function TrialBanner({ trial }: { trial: TrialInstallation }) {
  const id = useId()
  const dialog = useRef<HTMLDialogElement>(null)
  const trigger = useRef<HTMLButtonElement>(null)
  const heading = useRef<HTMLHeadingElement>(null)
  const warning = trial.banner.match(/^.*?[.!?](?=\s|$)/s)?.[0] ?? trial.banner
  const open = () => {
    dialog.current?.showModal()
    heading.current?.focus() // start at the top even when the status rows scroll
  }
  const close = () => dialog.current?.close()

  return (
    <>
      <aside className="trial-banner" role="note" aria-label="Local trial">
        <svg className="trial-banner-icon" viewBox="0 0 24 24" width="16" height="16" fill="none" stroke="currentColor"
          strokeWidth="1.75" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" focusable="false">
          <path d="M12 3 2 21h20L12 3Zm0 6v5m0 3h.01" />
        </svg>
        <div>
          <strong>{warning}</strong>{trial.banner.slice(warning.length)}
          {trial.link_label && (
            <>{' '}<button ref={trigger} type="button" className="trial-banner-link"
              aria-haspopup="dialog" aria-controls={id} onClick={open}>{trial.link_label}</button></>
          )}
        </div>
      </aside>
      {trial.link_label && (
        <dialog id={id} ref={dialog} className="glass strong ask-dialog trial-dialog" aria-labelledby={`${id}-title`}
          onCancel={(e) => { e.preventDefault(); close() }} onClose={() => trigger.current?.focus()}
          onClick={(e) => { if (e.target === e.currentTarget) close() }} onKeyDown={(e) => e.stopPropagation()}>
          <div className="ask-form">
            <h2 id={`${id}-title`} ref={heading} tabIndex={-1}>This installation</h2>
            <TrialStatusRows status={trial.status} />
            <div className="ask-actions"><button type="button" className="btn" onClick={close}>Close</button></div>
          </div>
        </dialog>
      )}
    </>
  )
}

export function TrialEntry() {
  const usedLink = new URLSearchParams(window.location.search).get('trial_link') === 'used'
  return (
    <div className="stage signin-stage">
      <main className="signin glass strong fade-in trial-entry">
        <div className="brand-mark" aria-hidden="true" />
        <h1>Open this trial from its link.</h1>
        {usedLink && <p>This link was already used.</p>}
        <p>Run <code className="mono">python start.py</code> in Orrery’s folder. It prints a link that works once, in one browser. Open that link in this browser.</p>
      </main>
    </div>
  )
}
