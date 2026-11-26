import { api } from './api'
import { useStore } from './store'

/** What a record of each kind is, for whom each TLP reaches: a report or an advisory, an answer to a need, a need. */
export type ReachKind = 'report' | 'answer' | 'need'

/** A relationship as the organization a member acts for sees it: one Orrery derives whole (``connects`` says whom), one
 *  an administrator or the parties created with only this organization's own links. */
export interface Relationship {
  id: string
  name: string
  from_role: string
  to_role: string
  created_by: 'parties' | 'administrator' | 'analysis'
  derived: string | null
  connects?: string
  tlp: string[]
  direction: 'forward' | 'backward' | 'both'
  about?: string[]
  valid_from?: string
  valid_until?: string
  release_at?: string
  acknowledge: boolean
  note?: string
  links?: { from: string; fromName: string; to: string; toName: string; at?: string }[]
  /** What its to-party may read of its from-party while it is in force: ``evidence`` (an audit engagement),
   *  ``aggregates`` (a supervisor's de-identified figures). */
  grants?: string[]
  /** For an organization that grants its evidence: how often it was read under this relationship. */
  reads?: { reads: number; last: string | null }
}

/** A record that reached the organization along a relationship that asks for a receipt, not acknowledged yet. */
export interface Receipt {
  record: string
  title: string
  tlp: string
  acknowledge: string[]
  at: string
  items?: string[]
}

/** For a record the organization published along such a relationship: how many acknowledged (never who). */
export interface Sent {
  record: string
  title: string
  items?: string[]
  awaiting: number
  acknowledged: number
}

export interface OrgRelations {
  reach: Record<ReachKind, Record<string, string[]>>
  relationships: Relationship[]
  receipts: Receipt[]
  sent: Sent[]
}

/** The organization's relationships, whom each TLP reaches for what it publishes, and its receipts, as the server's
 *  relationships registry says now. */
export async function loadRelations(oid: string) {
  const d = await api.get<OrgRelations>(`/orgs/${oid}/relationships`)
  useStore.getState().set({ relations: { ...useStore.getState().relations, [oid]: d } })
  return d
}

/** Acknowledge receipt of a record that reached the organization, as the signed-in person. */
export async function acknowledgeReceipt(oid: string, record: string) {
  await api.post(`/orgs/${oid}/receipts/acknowledge`, { record })
  return loadRelations(oid)
}

/** Whom a record of ``kind`` at ``tlp`` reaches, in words; null until the relationships are loaded. */
export function reachText(rel: OrgRelations | undefined, kind: ReachKind, tlp: string | undefined): string | null {
  const parts = rel?.reach?.[kind]?.[String(tlp ?? '').toUpperCase()]
  return parts ? parts.join('; ') : null
}

/** The relationships of the organization a member acts for (undefined until loaded). */
export const useRelations = () => useStore((s) => (s.orgId ? s.relations[s.orgId] : undefined))
