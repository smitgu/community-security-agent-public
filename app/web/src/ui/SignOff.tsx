import { useState } from 'react'
import { BasisRow, type Basis } from './Refs'

/** What a control's own files say it needs before it runs (the server's ``respond.signoff``): who may run it and the
 *  sign-off it needs, each with its sources as checked; how many people that sign-off names (``alone``: false when
 *  one person's click cannot give it); what the approver should know; and the digest the execution sends back. */
export type SignOffInfo = {
  who?: string | null
  who_sources?: Basis[]
  approval?: string | null
  approval_sources?: Basis[]
  people?: number | null
  people_words?: string | null
  // how many people a step is run as, when its files say more than one ("as": "2 of 3 Safe signers")
  runs_as?: { people: number; words: string } | null
  alone: boolean
  limits: string[]
  digest: string
  // whether your groups in the organization (from your sign-in) are named in who may run it or the sign-off
  you?: { groups: string[] | null; named: string[]; met: boolean; note: string }
}

/** The approval of one step: the stated runner and sign-off with their sources, what one click cannot give, and the
 *  approver's confirmation that the sign-off is obtained. Nothing runs before it is ticked. */
export function SignOff({ s, busy, drill, onConfirm, onCancel }: {
  s: SignOffInfo
  busy?: boolean
  drill?: boolean
  onConfirm: (digest: string) => void
  onCancel: () => void
}) {
  const [ok, setOk] = useState(false)
  const runner = s.who ?? 'those your files name'
  return (
    <div className="signoff">
      <div className="so-row">
        <b>Who may run it:</b> {s.who ?? <span className="muted">no file states it</span>}
        <BasisRow list={s.who_sources} label="" />
      </div>
      <div className="so-row">
        <b>Sign-off it needs:</b> {s.approval ?? <span className="muted">no file states it</span>}
        <BasisRow list={s.approval_sources} label="" />
      </div>
      {!!s.people_words && (
        <div className="so-alone">
          Needs {s.people} people ({s.people_words}): your click alone cannot give it. Confirm only once each of them has
          signed off; the record says it was confirmed by you alone.
        </div>
      )}
      {!!s.runs_as && (
        <div className="so-alone">
          A step is run as {s.runs_as.people} people ({s.runs_as.words}): you alone cannot run it; confirm only once they
          will.
        </div>
      )}
      {s.you && <div className={s.you.met ? 'so-row muted' : 'so-limit'}>{s.you.note}</div>}
      {s.limits.map((l) => (
        <div key={l} className="so-limit">
          {l}
        </div>
      ))}
      <label>
        <input type="checkbox" checked={ok} disabled={busy} onChange={(e) => setOk(e.target.checked)} />
        <span>
          {s.approval
            ? `I confirm the sign-off above is obtained${s.people_words ? ` from ${s.people === 2 ? 'both' : `all ${s.people}`} of them` : ''}, and that ${runner} runs it.`
            : `No file states a sign-off: I decide that it runs, and that ${runner} runs it.`}
          {drill ? ' (A drill.)' : ''} Orrery prepares what would run and executes nothing: it is not connected to your systems.
        </span>
      </label>
      <div className="row" style={{ gap: 6, justifyContent: 'flex-end' }}>
        <button className="btn sm ghost" disabled={busy} onClick={onCancel}>
          Cancel
        </button>
        <button className="btn sm primary" disabled={!ok || busy} onClick={() => onConfirm(s.digest)}>
          {busy ? <span className="spin" /> : null} Prepare
        </button>
      </div>
      <div className="muted" style={{ fontSize: 10.5 }}>
        Recorded with the approval: you as its approver, and the sign-off you confirmed.
      </div>
    </div>
  )
}
