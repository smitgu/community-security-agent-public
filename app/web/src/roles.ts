import { api } from './api'
import { useStore } from './store'
import type { By } from './types'

/** What the Use screen's right panel shows: the organization's own analysis, or what one of its roles looks at (the
 *  gap view of an institution it audits, or its own; the reports of the institutions it supervises; the detectors in
 *  its files). */
export type UseView = 'analysis' | 'audit' | 'supervision' | 'detectors'

/** An audit engagement this organization holds: a relationship that grants it an institution's evidence on record. */
export interface Engagement {
  relationship: string
  name: string
  institution: string
  institutionName: string
  valid_from?: string
  valid_until?: string
  state: 'in force' | 'not started' | 'ended'
}

/** An auditor that holds an engagement over this organization, and how often it read its evidence. */
export interface EvidenceOver {
  relationship: string
  name: string
  auditor: string
  auditorName: string
  valid_until?: string
  reads: number
  last: string | null
}

/** A criteria catalogue: what it is, its terms (what of its text may be shown) and how many controls it covers. */
export interface Catalogue {
  id: string
  name: string
  publisher: string
  url: string
  terms: string
  covers: string
  published: string
  controls?: number
}

/** An embargo this organization discloses under (it is its sending side), with the advisory drafted for it. */
export interface Embargo {
  relationship: string
  name: string
  about: string[]
  aboutNames: string[]
  parties: { id: string; name: string }[]
  valid_from?: string
  release_at: string
  acknowledge: boolean
  state: 'in force' | 'not started' | 'released'
  drafts: { id: string; status: string; at: string; error?: string | null }[]
}

export interface RoleWork {
  audit: { engagements: Engagement[]; over: EvidenceOver[] }
  supervision: { institutions: { id: string; name: string; relationships: string[] }[] }
  disclosures: Embargo[]
  criteria: Catalogue[]
  threshold: number
}

/** An agent's work a role view started: being drafted, ready with what it gave, or failed with why. */
export type Job<T> =
  | { status: 'drafting'; at: string; by?: By }
  | ({ status: 'ready'; at: string; by?: By; llm?: string; seconds?: number } & T)
  | { status: 'error'; at: string; by?: By; error: string; failed_at?: string }

export interface Criterion {
  id: string
  title: string
  evidence: string[]
  on_record: string[]
  missing: string[]
  status: 'on record' | 'partly' | 'none on record' | 'outside'
}

export interface Evidence {
  count: number
  latest: string | null
  detail: string
  what: string
}

export type Requests = { first: string; requests: { criterion: string; title: string; ask: string; why: string }[]; dropped: { criterion: string | null; why: string }[] }

export interface GapView {
  institution: { id: string; name: string; analysed: string | null }
  catalogue: Catalogue
  criteria: Criterion[]
  counts: Record<Criterion['status'], number>
  evidence: Record<string, Evidence>
  engagement: { id: string; name: string; valid_from?: string; valid_until?: string } | null
  own: boolean
  requests: Job<Requests> | null
}

export interface Figures {
  threshold: number
  population: number | null
  analysed?: number | null
  note?: string
  tables: { id: string; title: string; unit: string; rows: { key: string; label: string; count: number }[]; left_out: number }[]
}

export interface SupervisedReport {
  id: string
  title: string
  at: string
  tlp: string
  institution: string
  kind: string | null
  severity: string | null
  target: string
  targetName: string | null
  summary: string
}

export type Consolidation = {
  systemic: string
  observations: { about: string; reports: string[]; common: string; ask: string; severity: string }[]
  dropped: { about: string | null; why: string }[]
}

export interface SupervisionView {
  institutions: { id: string; name: string; relationships: string[] }[]
  groups: { target: string | null; name: string; institutions: string[]; reports: SupervisedReport[]; first: string | null;
    last: string | null; across: boolean }[]
  reports: number
  waiting: number
  figures: Figures
  consolidation: Record<string, Job<Consolidation>> | null
}

export interface Score {
  detector: string
  name: string
  params: Record<string, number>
  incidents: number
  detected: number
  missed: number
  median_latency: number | null
  false_alarms: number
  episodes_with_false_alarms: number
  quiet: number
  episodes: { episode: string; label: 'incident' | 'quiet'; onset?: number; alarms: number[]; detected?: boolean; latency?: number | null;
    false_alarms: number }[]
}

export interface Scored {
  id: string
  at: string
  by?: By
  detector_path: string
  bench_path: string
  bench: { id: string; name: string; about: string; sha256: string }
  score: Score
  live: Score
}

export interface DetectorsView {
  detectors: { id: string; name: string; kind: string; params: Record<string, number>; about: string; path: string }[]
  benches: { id: string; name: string; about: string; path: string; episodes: number; incidents: number }[]
  refused: { path: string; why: string }[]
  live: { id: string; name: string; params: Record<string, number> }
  scores: Scored[]
}

/** What this organization's roles hold now (its engagements and who holds one over it, the institutions it supervises,
 *  the embargoes it discloses under, the criteria catalogues). */
export async function loadWork(oid: string) {
  const d = await api.get<RoleWork>(`/orgs/${oid}/work`)
  useStore.getState().set({ roleWork: { ...useStore.getState().roleWork, [oid]: d } })
  return d
}

export const useWork = () => useStore((s) => (s.orgId ? s.roleWork[s.orgId] : undefined))

/** The views of the Use screen this organization has: its analysis (once there is one), the gap view (its own, and
 *  of each institution it audits), the reports of the institutions it supervises (when it supervises some), and the
 *  detectors in its files (for a researcher, or when its files hold one). */
export function useViews(): UseView[] {
  const work = useWork()
  const triage = useStore((s) => !!s.bundle?.triage)
  const roles = useStore((s) => (s.orgId ? s.profiles[s.orgId]?.roles : undefined))
  const files = useStore((s) => s.bundle?.meta.files)
  const out: UseView[] = []
  if (triage) out.push('analysis')
  out.push('audit')
  if (work?.supervision.institutions.length) out.push('supervision')
  if (roles?.includes('researcher') || files?.some((f) => /^(detectors|bench)\//.test(f))) out.push('detectors')
  return out
}

export const VIEW_LABEL: Record<UseView, string> = {
  analysis: 'Analysis',
  audit: 'Audit',
  supervision: 'Supervision',
  detectors: 'Detectors',
}

/** The state of an agent's work a role view started, as the live stream last said it (``role-work``). */
export const jobKey = (what: string, key: string) => `${what}:${key}`
