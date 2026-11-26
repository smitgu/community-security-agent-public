import type { ReactNode } from 'react'
import { useStore } from '../../store'
import { type Job, type UseView, VIEW_LABEL, useViews } from '../../roles'
import { CollapseButton } from '../Collapse'
import { LiveText } from '../LiveText'
import { Receipts } from '../Relations'
import { byText, utc } from '../../decided'
import { AuditView } from './Audit'
import { SupervisionView } from './Supervision'
import { DetectorsView } from './Detectors'
import './roles.css'

const ABOUT: Record<Exclude<UseView, 'analysis'>, string> = {
  audit: 'Evidence on record against criteria catalogues: your own, and that of each institution an audit engagement in force lets you read',
  supervision: 'The reports of the institutions you supervise, consolidated, and de-identified figures across them',
  detectors: 'The detectors in your files, scored on a labelled bench next to the rule Orrery runs live',
}

/** The views of the Use screen this organization has (its analysis, and what its roles look at), one click apart.
 *  Switching shows another view; it changes nothing. */
export function ViewSwitch() {
  const views = useViews()
  const view = useStore((s) => s.useView)
  const set = useStore((s) => s.set)
  if (views.length < 2) return null
  return (
    <div className="view-switch" role="tablist" aria-label="Use views">
      {views.map((v) => (
        <button key={v} role="tab" aria-selected={view === v} className={view === v ? 'on' : ''} onClick={() => set({ useView: v })}>
          {VIEW_LABEL[v]}
        </button>
      ))}
    </div>
  )
}

/** The role of the organization a member acts for, where that role looks first: what it looks at and its first step,
 *  with the step's own button. Shown only on the screen and section the role opens. */
export function RoleStep({ screen, section, children }: { screen: string; section: string; children?: ReactNode }) {
  const auth = useStore((s) => s.auth)
  const here = auth?.organizations?.find((o) => o.alias === auth?.org)
  const r = here?.role
  if (!r || r.screen !== screen || (r.section ?? '') !== section) return null
  return (
    <div className="role-step" role="note" aria-label="This role's first step">
      <span className="kicker">
        {here?.main ? 'Main demo · ' : ''}
        {r.label}
      </span>
      {r.looks_at && <div className="muted">Looks at first: {r.looks_at}</div>}
      {r.first_step && <div>First step: {r.first_step}</div>}
      {children && <div className="rs-act">{children}</div>}
    </div>
  )
}

/** Where an agent's work a role view started stands: being drafted (with what it writes now), or why it failed. */
export function JobLine({ job, live, what, onAgain }: { job: Job<object> | null | undefined; live: string; what: string; onAgain?: () => void }) {
  if (!job) return null
  if (job.status === 'drafting')
    return (
      <div className="job-line">
        <div>
          <span className="spin" /> Your agent is {what}, asked by {byText(job.by)} at {utc(job.at)}.
        </div>
        <LiveText k={live} waiting />
      </div>
    )
  if (job.status === 'error')
    return (
      <div className="mp-err">
        Your agent did not finish {what}: {job.error}
        {onAgain && (
          <div style={{ marginTop: 6 }}>
            <button className="btn sm" onClick={onAgain}>
              Ask again
            </button>
          </div>
        )}
      </div>
    )
  return null
}

/** The Use screen's right panel when it shows what one of the organization's roles looks at, not its own analysis. */
export function RolePanel() {
  const view = useStore((s) => s.useView) as Exclude<UseView, 'analysis'>
  const bundle = useStore((s) => s.bundle)
  const auth = useStore((s) => s.auth)
  const name = bundle?.org?.name ?? bundle?.meta.name ?? auth?.orgName ?? auth?.org ?? 'Your organization'
  return (
    <div className="hud right glass slide-in role-panel">
      <div className="panel-top">
        <div className="org-title">
          <span className="mark" />
          <div style={{ minWidth: 0 }}>
            <h2>{name}</h2>
            <div className="meta">{ABOUT[view]}</div>
          </div>
          <CollapseButton k="panel" />
        </div>
        <ViewSwitch />
      </div>
      <div className="panel-body">
        {!auth?.org ? (
          <div className="empty">You act for no organization now: choose one on the first screen or in your account menu.</div>
        ) : (
          <>
            <Receipts />
            {view === 'audit' && <AuditView />}
            {view === 'supervision' && <SupervisionView />}
            {view === 'detectors' && <DetectorsView />}
          </>
        )}
      </div>
    </div>
  )
}
