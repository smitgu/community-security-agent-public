import { modelName } from './modelNames'
import type { Assessment, By } from './types'

/** A time in UTC, to the minute, with the zone said: how every time on Orrery's screens is written (the server's are
 *  UTC); one that cannot be read is shown as it came. */
export function utc(iso?: string | null): string {
  if (!iso) return ''
  const d = new Date(iso)
  return isNaN(d.getTime()) ? iso : `${d.toISOString().slice(0, 16).replace('T', ' ')} UTC`
}

/** Who decided, in words: a signed-in person (possibly through the agent, at their request), the agent with its model,
 *  Orrery's own rules (its act-by rules, the demo's samples with whose sign-in listed them, what it does again after a
 *  restart), or the team's rule and who set it. */
export function byText(by?: By | null): string {
  if (!by) return 'no one on record'
  if (by.sub) return `${by.name ?? 'a member'}${by.via === 'agent' ? ' (through the agent)' : ''}`
  if (by.rule === 'auto_publish_green')
    return `the rule that publishes GREEN items without approval${by.set_by?.name ? `, set by ${by.set_by.name}` : ', set by no one on record'}`
  if (by.rule) return `the rule ${by.rule}`
  if (by.agent === 'conversation') return `the agent${by.asked_by?.name ? `, asked by ${by.asked_by.name}` : ''}`
  if (by.agent) return `the agent${by.model ? ` (${modelName(by.model)})` : ''}`
  if (by.code === 'act-by rules') return "Orrery's act-by rules"
  if (by.code === 'restart') return 'Orrery, after a restart'
  // the demo's samples, listed when the demo person signed in: whose sign-in it was
  if (by.code) return `Orrery: ${by.code}${by.listed_for?.name ? `, listed at the sign-in of ${by.listed_for.name}` : ''}`
  return 'no one on record'
}

export function reviewedRuleOut(a: Pick<Assessment, 'applicability' | 'review'>): string | null {
  const review = a.review
  if (a.applicability !== 'ruled_out' || review?.status !== 'ruled_out') return null
  return `Ruled out by review: ${review.reason_code || 'no reason recorded'} (${byText(review.by)}).`
}

/** What an execution keeps of its approval, in one line: who approved it and the sign-off they confirmed. */
export function approvalText(ex: {
  approved_by?: { name?: string } | null
  signoff?: { approval?: string | null; alone?: boolean; people?: number | null; runs_as?: { people: number } | null } | null
}): string {
  const s = ex.signoff ?? {}
  const many = s.alone === false ? Math.max(s.people ?? 1, s.runs_as?.people ?? 1) : 0
  return `approved by ${ex.approved_by?.name ?? 'no one on record'} · sign-off confirmed: ${s.approval ?? 'none stated'}${
    many ? ` (needs ${many} people; confirmed by one)` : ''}`
}
