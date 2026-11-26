import type { Task } from '../types'
import { reachText, useRelations } from '../relations'

const RESULT: Record<string, string> = {
  'no-issue-found': 'No issue found within scope',
  'issue-found': 'Issue found',
  partial: 'Partially verified',
}

/** What a result's form holds, as the confirm step shows it. */
export type ResultForm = { result: string; summary: string; scope: string; evidence: string; addresses: string; tlp: string;
  boundValue: string }

/** The step between **Publish result** and its publication: what will be published (the result, its TLP, its text and
 *  what goes with it), whom it reaches as the community's relationships say now, whether it counts, and that a
 *  the published original and received copies stay when it is later withdrawn or replaced. */
export function PublishConfirm({ t, form, files, busy, onConfirm, onCancel }: {
  t: Task
  form: ResultForm
  files: number // cited files published as their SHA-256 only
  busy: boolean
  onConfirm: () => void
  onCancel: () => void
}) {
  const rel = useRelations()
  const links = form.evidence.split('\n').filter((x) => x.trim()).length
  const counted = t.trusted.status === 'verified'
  return (
    <div className="confirm-step" role="group" aria-label="Before you publish">
      <div className="cs-h">Before you publish</div>
      <ul>
        <li>{RESULT[form.result] ?? form.result} · TLP:{form.tlp}{form.scope ? ` · scope: ${form.scope}` : ''}</li>
        <li>Reaches {reachText(rel, 'answer', form.tlp) ?? '… (reading the relationships)'}</li>
        <li>
          {counted
            ? `Counted: it answers the need${form.result === 'partial' ? ' for the part it covers; the need stays open for the rest' : ''}.`
            : `Not on the list (${t.trusted.why}): not a contribution, and the need stays open.`}
        </li>
        <li>
          Text, with your internal values replaced again as TLP:{form.tlp} requires before it leaves:
          <div className="cs-text">{form.summary}</div>
        </li>
        <li>
          {[form.boundValue && `loss bound: ${form.boundValue}`, `${links} evidence link(s)`,
            files ? `SHA-256 of ${files} cited file(s), not their content` : '',
            form.addresses.trim() ? 'the contract addresses you listed' : ''].filter(Boolean).join(' · ')}
        </li>
      </ul>
      <div className="unfound">
        You can later withdraw or replace this result in Your findings. The original and received copies stay;
        recipients are told of its withdrawal or replacement, and parts it alone answered reopen.
      </div>
      <div className="cs-act">
        <button className="btn gold" disabled={busy} onClick={onConfirm}>
          {busy ? <span className="spin" /> : null} Confirm: publish
        </button>
        <button className="btn sm ghost" disabled={busy} onClick={onCancel}>
          Back to the form
        </button>
      </div>
    </div>
  )
}
