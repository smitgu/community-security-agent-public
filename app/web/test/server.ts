import { vi } from 'vitest'

/** One request a screen made: its method, path (without the query), query and body. */
export type Call = { method: string; path: string; query: URLSearchParams; body: any }

const OID = 'kairos-pay'
const NOW = Math.round(Date.now() / 1000)

export const TEST_PLATFORM = 'Test installation'

export const ANA = { sub: 'sub-ana', name: 'Ana Member' }

/** The session: Ana, signed in as herself, acting for Kairos Pay. */
export const SESSION = {
  signedIn: true,
  subject: ANA.sub,
  username: 'ana',
  name: ANA.name,
  email: 'ana@kairos.example',
  org: OID,
  orgName: 'Kairos Pay',
  admin: false,
  operator: false,
  csrf: 'csrf-1',
  organizations: [{ alias: OID, name: 'Kairos Pay', main: true, role: { label: 'Payment provider', screen: 'use', looks_at: null, first_step: null } }],
  background: { service: `service:${OID}/orrery`, state: 'acting', since: '2026-10-15T00:00:00Z', panel: null },
}

export const CHOKEPOINT = {
  id: 'CP:across',
  target: 'across',
  target_kind: 'cluster',
  title: 'Across rebalancing route',
  blast_radius: 0.8,
  irreversible: true,
  uncertainty: ['the route limit is not known'],
  pressure: [],
  score: 0.8,
  question: 'What is the most that can be lost through the Across route?',
  evidence_needed: ['the route limit at a fixed block'],
  who_can_verify: 'a bridge verifier',
  related_assessments: [],
  verified_by: [],
  exposures: [],
  loss_bound: { status: 'missing', note: 'no verified bound' },
}

const BUNDLE = {
  meta: { id: OID, name: 'Kairos Pay', created: 0, files: ['README.md'], storage: {} },
  org: { org_id: OID, name: 'Kairos Pay', version: '1', components: [], dependencies: [], unknowns: [], files: ['README.md'], extraction: {} },
  triage: { mode: 'agent', orgVersion: '1', assessments: [], chokepoints: [CHOKEPOINT], stats: {}, llmCalls: [], at: '2026-10-15T00:00:00Z',
    llm: null, answer: '', requests: [] },
  job: 'done',
  profileDraft: false,
  filesUnread: null,
  background: SESSION.background,
}

/** The status is unknown because the sign-in service returned HTTP 503. */
export const UNANSWERED = { service: `service:${OID}/orrery`, state: 'unknown', reason: null, message: null,
  since: '2026-10-15T00:00:00Z', checked: '2026-10-15T00:01:00Z',
  unanswered: `Sign-in service at http://localhost:8080/realms/demo could not confirm service:${OID}/orrery: HTTP 503, no JSON`,
  panel: 'http://127.0.0.1:7200/bff/oidc/login?organization=kairos-pay' }
type AdminBackground = { service: string | null; state: string; since?: string; checked?: string; unanswered?: string;
  reason?: string; message?: string }

/** Kairos Pay's work no person starts, stopped: its administrators revoked the delegation of its service identity. */
export const STOPPED = { service: `service:${OID}/orrery`, state: 'stopped', reason: 'delegation_revoked',
  message: "Kairos Pay's work no person starts is stopped: an administrator of Kairos Pay revoked the delegation of " +
    `service:${OID}/orrery: an administrator enables it again in ${TEST_PLATFORM}'s Organization panel (Services)`,
  since: '2026-10-15T00:00:00Z', panel: 'http://127.0.0.1:7200/bff/oidc/login?organization=kairos-pay' }

/** File retry status for stopped background work or an unavailable backend. */
function unreadFor(why: 'stopped' | 'unavailable', member: boolean) {
  const base = { since: '2026-10-15T00:00:00Z', tries: 2, waiting: 1 }
  if (why === 'stopped') return member ? null : { ...base, error: STOPPED.message, next: null, stopped: true }
  return { ...base, next: '2026-10-15T00:05:00Z', stopped: false,
    error: member ? null : `${TEST_PLATFORM} answered 503: service 'storage_service' is unavailable on this Gateway` }
}

/** The organization's administrator sees the service as it appears in the platform's Organization panel. */
export const YOURS_TO_TURN_ON = { ...STOPPED, message: "Orrery's own work for Kairos Pay, such as triaging new " +
  `advisories as they arrive, is off since an administrator revoked it: you turn it on again in ${TEST_PLATFORM}'s ` +
  `Organization panel, under Services (service:${OID}/orrery)`, detail: null }

/** The same, as a member reads it (the server's ``background_for``): one plain sentence, nothing of the service. */
export const OFF = { service: null, state: 'stopped', reason: null, checked: null, unanswered: null, quiet: true,
  message: "Orrery's own work for Kairos Pay, such as triaging new advisories as they arrive, is off; an administrator " +
    `can turn it on in ${TEST_PLATFORM}'s Organization panel.`,
  since: '2026-10-15T00:00:00Z', panel: 'http://127.0.0.1:7200/bff/oidc/login?organization=kairos-pay' }

const draft = (id: string, title: string, trigger: any, tlp: string) => ({
  id,
  at: '2026-10-15T00:00:00Z',
  ts: NOW - 120,
  trigger,
  status: 'ready',
  draft: {
    kind: trigger.kind === 'incident' ? 'incident-report' : 'advisory',
    title,
    summary: `${title}: what others can check`,
    why_now: 'Others route through the same dependency.',
    tlp,
    share: [{ what: 'the outflow at block 1', answers: '', source: 'README.md:3' }],
    keep_private: [{ what: 'our settlement float', why: 'internal' }],
    checked: { share: [null], evidence: [] },
    unfound: 0,
    keep: [],
  },
})

/** A published report whose recipients were not all told (``undelivered``: what followed its publication failed), or,
 *  once they were told again, told. */
const UNDELIVERED = 'It reached the community, but what follows failed (RuntimeError: the shared records could not be ' +
  'indexed): its recipients may not all have been told'
const published = (told: boolean) => ({
  ...draft('s3', 'Relay drained at Halden', { kind: 'incident', incident: 'i3', title: 'Relay drained' }, 'GREEN'),
  status: 'published',
  published: { report: 'RPT:3', record: 'RPT:3', at: '2026-10-15T00:01:00Z', approved_by: ANA, reached: told ? 2 : null,
    undelivered: told ? null : UNDELIVERED, attempts: 2, delivering: null,
    retry: told ? null : { at: '2026-10-15T00:06:00Z', ts: 0, attempt: 3, of: 5 },
    delivered_by: told ? { by: ANA, at: '2026-10-15T00:02:00Z' } : null },
})

/** Kairos Pay's result for a need, posted directly: its recipients not all told after its last attempt by itself, until
 *  a member tells them (``undeliveredResult``). */
export const RESULT_ID = 'FND:n-1:1792000000-abc123'
const result = (told: boolean) => ({
  id: RESULT_ID, request_id: 'n-1', target: 'across', verifier_id: `org-${OID}`, verifier_name: 'Kairos Pay', result: 'partial',
  title: 'Across route bound', summary: 'bounded at the route limit', scope: '', methods: [], evidence: [], tlp: 'GREEN',
  at: '2026-10-15T00:01:00Z',
  verification: { status: 'verified', entry: `org-${OID}`, since: '2026-10-01T00:00:00Z', basis: 'its route harness was reviewed',
    first_party: false },
  delivery: { undelivered: told ? null : UNDELIVERED, attempts: 5, retry: null, delivering: null, reached: told ? 1 : null,
    delivered_by: told ? { by: ANA, at: '2026-10-15T00:09:00Z' } : null },
})

/** Two drafts ready for review: a report on Kairos Pay's incident, and an advisory from an alert. */
export const DRAFTS = [
  draft('s1', 'Abnormal outflow at Across', { kind: 'incident', incident: 'i1', title: 'Outflow at Across' }, 'GREEN'),
  draft('s2', 'Advisory: facilitator replay', { kind: 'alert', title: 'Replay at the facilitator', target: 'across' }, 'AMBER'),
]

/** The verification fund's rule as the server says it: provisional, in words (the screens never write it). */
export const FUND_RULE = {
  provisional: true,
  rule: 'provisional-1',
  text: 'Provisional rule: a placeholder the community has not chosen. Each quarter the fund is split by kind of contribution.',
  types: { verification: "verifying another organization's risk", 'own-analysis': 'sharing from its own risk analysis',
    required: 'sharing an obligation or agreement requires' },
  shares: { verification: 0.5, 'own-analysis': 0.3, required: 0.2 },
}

/** What Kairos Pay sees of the fund this quarter: one result confirmed, one disclosure waiting for the operator. */
export const ORG_FUND = {
  name: 'Community verification fund', funded_by: 'member subscriptions (simulated)', since: '2026-Q4',
  quarter: { quarter: '2026-Q4', closed: null, total: 250000, unspent: 0.2, your_share: 0.25,
    kinds: [
      { type: 'verification', share: 0.5, confirmed: 2, each: 0.25, unspent: false, yours: { confirmed: 1, pending: 0, refused: 0 } },
      { type: 'own-analysis', share: 0.3, confirmed: 1, each: 0.3, unspent: false, yours: { confirmed: 0, pending: 1, refused: 0 } },
      { type: 'required', share: 0.2, confirmed: 0, each: null, unspent: true, yours: { confirmed: 0, pending: 0, refused: 0 } },
    ] },
  contributions: [
    { id: 'CT-1', type: 'verification', at: '2026-10-15T00:01:00Z', quarter: '2026-Q4', share: 0.25,
      record: { kind: 'result', id: 'FND:n-1:1', title: 'Across route bound' },
      review: { status: 'confirmed', type: 'verification', at: '2026-10-16T00:00:00Z' } },
    { id: 'CT-2', type: 'own-analysis', at: '2026-10-15T00:02:00Z', quarter: '2026-Q4', share: null,
      record: { kind: 'need', id: 'n-across', title: 'Across route loss bound' } },
  ],
  ledger: [],
  fund_rule: FUND_RULE,
}

/** The operator's view of a quarter that is over: three contributions waiting for review (one anonymous asker's, and
 *  one on a report shared with its audience only, which the operator reads nothing of). */
const adminFund = () => ({
  name: 'Community verification fund', funded_by: 'member subscriptions (simulated)', since: '2026-Q3',
  quarters: ['2026-Q4', '2026-Q3'],
  quarter: { quarter: '2026-Q3', closed: null, total: 250000, unspent: 0, over: true, pending: 3,
    kinds: [
      { type: 'verification', share: 0.5, confirmed: 0, each: null, unspent: true, pending: 1, refused: 0 },
      { type: 'own-analysis', share: 0.3, confirmed: 0, each: null, unspent: true, pending: 1, refused: 0 },
      { type: 'required', share: 0.2, confirmed: 0, each: null, unspent: true, pending: 1, refused: 0 },
    ] },
  contributions: [
    { id: 'CT-a', type: 'verification', at: '2026-09-01T00:00:00Z', quarter: '2026-Q3', share: null, from: 'Ashgrove Settlement',
      record: { kind: 'result', id: 'FND:n-1:1', title: 'Across route bound', tlp: 'GREEN', first_party: true,
        result: 'no-issue-found', after_answered: true } },
    { id: 'CT-b', type: 'own-analysis', at: '2026-09-02T00:00:00Z', quarter: '2026-Q3', share: null, from: 'anonymous institution',
      record: { kind: 'need', id: 'n-1', title: 'Bound of the Across route', tlp: 'GREEN' } },
    { id: 'CT-c', type: 'required', at: '2026-09-03T00:00:00Z', quarter: '2026-Q3', share: null,
      basis: "the supervisor's incident-reporting order",
      record: { kind: 'report', id: 'REPORT:1', tlp: 'AMBER', report_kind: 'incident-report', restricted: true } },
  ],
  fund_rule: FUND_RULE,
})

export const NEED_DRAFT = {
  chokepoint: CHOKEPOINT.id,
  target: 'across',
  targetName: 'Across',
  question_type: 'agent-drafted',
  title: 'Across route loss bound',
  question: 'What is the most an institution can lose through an Across route?',
  evidence_needed: ['the route limit'],
  exposure_band: '$1M–$10M',
  withheld: ['component names (Rebalancer)'],
  joins: null,
  providers: [],
  contribution: { type: 'own-analysis' },
  fund_rule: FUND_RULE,
  drafted_from: "the agent's request",
  role: 'institution',
}
/** An open need this organization may see that a disclosure would join. */
export const NEED_JOINS = { id: 'n-across-route', title: 'Bound of an Across route', question: 'What bounds an Across route?',
  tlp: 'AMBER', institutions: 2, supervisors: 1 }
/** The need as the backend prepares it for ``tlp``: what disclosing it publishes, with the digest it must carry back. */
export const needOutgoing = (tlp: string) => ({
  tlp,
  view: { title: NEED_DRAFT.title, question: 'What is the most an institution can lose through [[NAME:1]]?', evidence_needed: NEED_DRAFT.evidence_needed },
  replacements: [{ placeholder: '[[NAME:1]]', type: 'NAME', value: 'an Across route', source: 'your components', where: ['question'] }],
  engine: TEST_PLATFORM,
  note: 'replaced as its TLP requires',
  digest: `need-dg-${tlp}`,
})

/** A need of another member that Kairos Pay's profile covers. */
export const TASK = {
  need: { id: 'n-1', target: 'across', question_type: 'q', title: 'Bound of the Across route', question: 'What bounds a route?',
    evidence_needed: ['the route limit'], requesters: [], status: 'open' },
  target: 'across',
  targetName: 'Across',
  category: null,
  covers: true,
  institutions: 2,
  supervisors: 0,
  band: '$1M–$10M',
  contribution: 'verification',
  signals: [],
  providers: ['Kairos Pay'],
  dependents: [],
  orgChokepoints: [],
  related: [],
  flowUsd: 0,
  agent: null,
  // Kairos Pay is on the community's trusted verifier list for Across: its answer counts
  trusted: { status: 'verified', entry: `org-${OID}`, since: '2026-10-01T00:00:00Z', basis: 'its route harness was reviewed' },
  countsFrom: ['Kairos Pay'],
  firstParty: false,
  unverified: 0,
  answeredUnverified: false,
}

/** A need another provider's counted result answered, which Kairos Pay may still verify (listed after the open ones). */
export const ANSWERED_TASK = {
  ...TASK,
  need: { ...TASK.need, id: 'n-2', title: 'Across relayer key custody', status: 'answered', finding: 'FND:n-2:1' },
  institutions: 3,
  supervisors: 1,
  band: '$10M–$100M',
}

/** The trusted verifier list as every member sees it: Kairos Pay, for Across. */
export const TRUSTED = [{ verifier: `org-${OID}`, organization: OID, name: 'Kairos Pay', targets: [{ id: 'across', name: 'Across' }],
  since: '2026-10-01T00:00:00Z', basis: 'its route harness was reviewed', inEffect: true }]

const PROVIDER = {
  verifier: { id: `org-${OID}`, name: 'Kairos Pay', sample: false, modules: [{ target: 'across', name: 'Across route harness' }], methods: ['fork test'] },
  tasks: [TASK],
  usage: [],
  findings: [],
  fund_rule: FUND_RULE,
  trusted: TRUSTED,
  recommendation: null,
}

// ------------------------------------------------------------------ the administration API (the operator's)
export const MODEL = 'vertex:model-x'
export const RACE_VIEW = {
  model: MODEL,
  method: 'abc123',
  ceiling: { agentTurns: 2, judgeCalls: 4, iterations: 300, outputTokens: 64000 },
  quota: { perDay: 30, used: 1, left: 29 },
  active: [],
  unreadable: [],
  scenarios: [{ id: 'kairos-now', title: 'Kairos Pay: what now?', status: 'held-out', mode: 'incident', order: 1, last: null,
    estimate: { runs: 3, sameModel: true, models: [MODEL], tokens: { median: 240000, low: 63000, high: 650000 }, minutes: { median: 3.8, high: 4.1 } } }],
}
const ADMIN_ORGS = {
  operators: { platformAdministrators: true, group: '/orrery-operators' },
  organizations: [
    { id: OID, name: 'Kairos Pay', kind: 'Payment provider', roles: ['operator', 'verifier'], demoRole: 'Payment provider',
      provides: [{ id: 'across', name: 'Across' }], trusted: null, results: 0, files: 12, analysed: '2026-10-15T00:00:00Z',
      background: { service: `service:${OID}/orrery`, state: 'acting', since: '2026-10-15T00:00:00Z' } as AdminBackground },
    { id: 'ashgrove-settlement', name: 'Ashgrove Settlement', kind: null, roles: [], demoRole: 'Verifier', provides: [],
      trusted: null, results: 0, files: 0, analysed: null,
      background: { service: null, state: 'stopped', reason: 'not_set_up', message: 'Orrery holds no service identity for Ashgrove Settlement' } },
  ],
}

/** Kairos Pay's relationships as the server's registry gives them: whom each TLP reaches (the shipped records, and its
 *  supervisor for AMBER+STRICT and RED), and, when `receipt`, an order that reached it and waits for its receipt. */
export const REACH = {
  report: {
    CLEAR: ['every member'], GREEN: ['every member'],
    AMBER: ['the organizations that depend on what it is about', 'the recipients it names', 'you'],
    'AMBER+STRICT': ['the organizations that depend on what it is about, named as its recipients', 'Meridia FSA (Supervisor of)', 'you'],
    RED: ['the organizations that depend on what it is about, named as its recipients', 'Meridia FSA (Supervisor of)', 'you'],
  },
  answer: { CLEAR: ['every member'], GREEN: ['every member'], AMBER: ['those who asked', 'you'], 'AMBER+STRICT': ['those who asked', 'you'], RED: ['those who asked', 'you'] },
  need: {
    CLEAR: ['every member'], GREEN: ['every member'],
    AMBER: ['the organizations that depend on what it is about', 'the providers that cover what it is about', 'you and the others who asked'],
    'AMBER+STRICT': ['the providers that cover what it is about', 'you and the others who asked'],
    RED: ['the providers that cover what it is about', 'Meridia FSA (Supervisor of; when you sign it)', 'you and the others who asked'],
  },
}
export const RECEIPT = { record: 'commons-incident-meridia-fsa-1', title: 'Order: halt settlement retries', tlp: 'AMBER+STRICT',
  acknowledge: ['supervisor-of'], at: '2026-10-15T00:00:00Z', items: ['REPORT:meridia:1'] }
const relations = (receipts: unknown[]) => ({
  reach: REACH, receipts, sent: [],
  relationships: [
    { id: 'membership', name: 'Member of the community', from_role: 'member', to_role: 'member', created_by: 'administrator',
      derived: 'members', connects: 'every member of the community', tlp: ['CLEAR', 'GREEN'], direction: 'forward', acknowledge: false },
    { id: 'supervisor-of', name: 'Supervisor of', from_role: 'institution', to_role: 'supervisor', created_by: 'administrator',
      derived: null, tlp: ['AMBER+STRICT', 'RED'], direction: 'both', acknowledge: true,
      links: [{ from: OID, fromName: 'Kairos Pay', to: 'meridia', toName: 'Meridia FSA', at: '2026-10-14T00:00:00Z' }] },
  ],
})

// ------------------------------------------------------------------ what each role looks at first
const CRITERIA = [{ id: 'nist-csf-2.0', name: 'NIST Cybersecurity Framework 2.0', publisher: 'NIST', url: 'https://doi.org/10.6028/NIST.CSWP.29',
  terms: 'quoted as published', covers: '22 of 106 subcategories', published: '2024-02-26', controls: 22 }]
/** What Kairos Pay's roles hold: an audit engagement with Thornbury Trust Bank, three institutions it supervises, and an
 *  embargo it discloses under (one organization plays every role in these tests; the server decides each by a
 *  relationship, never by the role). */
export const WORK = {
  audit: { engagements: [{ relationship: 'larkspur-thornbury-engagement', name: 'Audit engagement', institution: 'thornbury-bank',
    institutionName: 'Thornbury Trust Bank', valid_from: '2026-10-15T00:00:00Z', valid_until: '2027-01-13T00:00:00Z', state: 'in force' }], over: [] },
  supervision: { institutions: [{ id: 'thornbury-bank', name: 'Thornbury Trust Bank', relationships: ['Supervisor of'] }] },
  disclosures: [{ relationship: 'wrenfield-wl-2026-007-embargo', name: 'Embargo WL-2026-007', about: ['custody'], aboutNames: ['Custody'],
    parties: [{ id: 'quillon-systems', name: 'Quillon Systems' }], valid_from: '2026-10-15T00:00:00Z', release_at: '2026-11-14T00:00:00Z',
    acknowledge: true, state: 'in force', drafts: [] }],
  criteria: CRITERIA,
  threshold: 3,
}
const NO_WORK = { audit: { engagements: [], over: [] }, supervision: { institutions: [] }, disclosures: [], criteria: CRITERIA, threshold: 3 }
const ev = (count: number, detail: string) => ({ count, latest: count ? '2026-10-14T09:00:00Z' : null, detail, what: detail })
export const GAP = {
  institution: { id: 'thornbury-bank', name: 'Thornbury Trust Bank', analysed: '2026-10-14T09:00:00Z' },
  catalogue: CRITERIA[0],
  criteria: [
    { id: 'ID.AM-02', title: 'Inventories of software, services, and systems managed by the organization are maintained', evidence: ['inventory'],
      on_record: ['inventory'], missing: [], status: 'on record' },
    { id: 'GV.SC-07', title: 'The risks posed by a supplier are understood', evidence: ['supplier-risk', 'needs'], on_record: ['supplier-risk'],
      missing: ['needs'], status: 'partly' },
  ],
  counts: { 'on record': 1, partly: 1, 'none on record': 0, outside: 0 },
  evidence: { inventory: ev(2, '2 components found in its files'), 'supplier-risk': ev(1, '1 chokepoints'), needs: ev(0, '0 information needs disclosed') },
  engagement: { id: 'larkspur-thornbury-engagement', name: 'Audit engagement', valid_until: '2027-01-13T00:00:00Z' },
  own: false,
  requests: null,
}
const FIGURES = { threshold: 3, population: 6, analysed: null, tables: [{ id: 'dependencies', title: 'Depend on it',
  unit: 'organizations whose components depend on the service', rows: [{ key: 'base', label: 'Base', count: 3 }], left_out: 2 }] }
export const SUPERVISION = {
  institutions: WORK.supervision.institutions,
  groups: [{ target: 'across', name: 'Across', institutions: ['Thornbury Trust Bank', 'Kairos Pay'], first: '2026-10-14T12:00:00Z',
    last: '2026-10-14T13:00:00Z', across: true, reports: [{ id: 'REPORT:thornbury-bank:1', title: 'Across route held', at: '2026-10-14T12:00:00Z',
      tlp: 'AMBER+STRICT', institution: 'Thornbury Trust Bank', kind: 'incident-report', severity: 'high', target: 'across', targetName: 'Across',
      summary: 'held' }] }],
  reports: 1,
  waiting: 1,
  figures: FIGURES,
  consolidation: null,
}
const REPORT_IN = { format: 'standards-input-report', version: '0.1', generator: { name: 'Orrery', version: '0.6.1' },
  generated: '2026-10-15T00:00:00Z', tlp: 'GREEN', threshold: 3, about: 'What operation says for the next standards.',
  entries: [{ id: 'answers', standard: 'Answers bound to the question', candidate: true, fit: 'outside',
    says: 'Which part of a question a fact answers.', cannot: 'Bind an answer to a question.',
    months: { '2026-10': 4 }, undated: 2, left_out: 1 }],
  examples: [{ kind: 'question-bound-fact', entry: 'answers', facts: [{ what: 'key rotation interval', answers: 'time to revoke a key' }] }],
  notes: [{ entry: 'answers', text: 'it would let [[TERM:1]] answer', month: '2026-10' }] }

/** What a conversation's answer prepared, waiting for a member. */
export const approval = (id: string, action: string, args: Record<string, any>, summary: string) => ({ id, action, args, summary, status: 'pending' })

export interface Options {
  /** The open need a disclosure would join, as ``need-draft`` says it; a function: asked at each preparation. */
  needJoins?: typeof NEED_JOINS | (() => typeof NEED_JOINS | null)
  /** What the review showed no longer holds: the first disclosure is refused, as the server refuses it. */
  needChanged?: boolean
  /** The stored analysis holds these requests of the agent (``triage.requests``), in place of none. */
  agentRequests?: { id: string; target: string; question: string; public_question: string; evidence_needed: string[]; why: string }[]
  /** Ana operates the deployment (a platform administrator). */
  operator?: boolean
  /** The connected platform's name in the installation status. */
  platformName?: string | null
  /** Kairos Pay's profile names something it operates, maintains or can verify (it has a provider side). */
  provider?: boolean
  /** The conversations, by key. */
  chats?: Record<string, any[]>
  /** An order of Kairos Pay's supervisor reached it along a relationship that asks for its receipt. */
  receipt?: boolean
  /** The role Kairos Pay shows in the demo (the screen it opens first, and where on it), in place of the payment
   *  provider's, and what its roles hold (``WORK``). */
  role?: { label: string; screen: 'use' | 'share' | 'admin'; section?: string; looks_at: string; first_step: string }
  /** The first screen: the demo person, signed in as themselves for no organization, a member of the main demo's and the
   *  auditor's sample organizations (``FIRST_SCREEN``); ``samplesError``: what the session says of the demo's
   *  relationships. */
  firstScreen?: { samplesError?: string }
  /** Kairos Pay's work no person starts is stopped (``STOPPED``; as a member reads it with ``member``: ``OFF``). */
  stopped?: boolean
  member?: boolean
  organizationAdmin?: boolean
  /** Kairos Pay's files could not be read, when background work stopped or the backend failed, as the
   *  server's ``unread_for`` gives it to a member (``member``) or an administrator (``unreadFor``). */
  unread?: 'stopped' | 'unavailable'
  /** Orrery runs on this PC from its start.py, so its account menu offers Restart; once asked, it finishes running work. */
  restart?: boolean
  /** The sign-in service or backend gave no answer about Kairos Pay's work no person starts (``UNANSWERED``). */
  unanswered?: boolean
  /** What the server's sign-out answers besides ``ok`` (``runs_ended``, ``runs_error``, ``keycloak_session_ended``,
   *  ``keycloak_session_error``, ``ended_before``). */
  signOut?: Record<string, unknown>
  /** Ana's sign-in acts no more, for this reason: the session says so (and its CSRF token, for the sign-out). */
  ended?: string
  /** The session cannot be told: the server answers 503 with this, as when the sign-in service gives no answer to a refresh. */
  sessionUnanswered?: string
  /** A published draft (s3) whose recipients were not all told, until a member tells them (``published``). */
  undelivered?: boolean
  /** A result of Kairos Pay posted directly whose recipients were not all told, until a member tells them (``result``). */
  undeliveredResult?: boolean
  /** A web page of Kairos Pay's the reader refuses, left out of what its agents read (``NOT_READ``). */
  notRead?: boolean
  /** A lockfile of Kairos Pay's that could not be parsed: new records are matched without it (``NOT_PARSED``). */
  notParsed?: boolean
  /** Paths a proxy answers with 503 and a page of its own, as while Orrery's server restarts: no answer of the server's. */
  notAnswering?: string[]
  /** A file in the runs folder that is not a run (``NOT_A_RUN``). */
  notARun?: boolean
  /** Kairos Pay's provider side lists a need another provider answered, after the open one (``ANSWERED_TASK``). */
  answered?: boolean
  /** The operator's fund view is of a quarter before the fund's first one. */
  beforeFund?: boolean
  /** The platform's history, as the operator's History section reads it. */
  history?: any[]
  /** A draft Ana set aside with Not now while it was ready (``ASIDE``), until it is brought back. */
  aside?: boolean
  /** An incident Ana resolved (``RESOLVED``), until it is reopened. */
  resolved?: boolean
  /** Orrery on a hosted platform. The Gateway reports that it runs on the server. */
  hosted?: boolean
}

/** A ready draft Ana set aside with Not now. */
export const ASIDE = { ...draft('s9', 'Keeper paused at Halden', { kind: 'incident', incident: 'i9', title: 'Keeper paused' }, 'GREEN'),
  status: 'dismissed', dismissed: { by: ANA, at: '2026-10-15T00:03:00Z', was: 'ready' } }
/** An incident Ana resolved, with its plan. */
export const RESOLVED = { id: 'i7', ts: NOW - 600, at: '2026-10-15T00:00:00Z', event: { title: 'Outflow at Across' }, status: 'resolved',
  plan: { severity: 'watch', headline: 'Watch the Across route', actions: [] }, executions: [], resolved_by: ANA,
  resolved_at: '2026-10-15T00:04:00Z' }

/** A file in the head-to-head runs folder that is not a run, and why. */
export const NOT_A_RUN = { file: '20261020-101500-cut.json', why: 'not JSON: Expecting value: line 1 column 120 (char 119)' }

/** Kairos Pay's web page the reader refuses (stored before Orrery read HTML as it does now), and why. */
export const NOT_READ = { path: 'docs.test_runbook-0123456789abcdef.html',
  why: 'the HTML cannot be read whole (Excessive depth in document: 256 use XML_PARSE_HUGE option); add a text version instead' }

/** Kairos Pay's lockfile that could not be parsed (cut short), and why. */
export const NOT_PARSED = { file: 'web/package-lock.json', why: 'not JSON: Expecting value: line 1 column 38 (char 37)' }

/** The demo's samples as ``/api/meta`` lists them, and the organizations the demo person is a member of: the main demo
 *  and the auditor's; the platform has not listed the supervisor's for them yet, and the standards body's member is the
 *  operator. */
const AUDITOR = { label: 'Auditor', screen: 'use' as const, section: 'audit', looks_at: 'each audited institution’s evidence on record',
  first_step: 'open Thornbury Trust Bank’s gap view' }
export const FIRST_SCREEN = {
  samples: [
    { id: OID, name: 'Kairos Pay', summary: 's', main: true, account: 'orrery-demo',
      role: { label: 'Payment provider', screen: 'use', looks_at: 'its own systems', first_step: 'load its files' } },
    { id: 'larkspur-assurance', name: 'Larkspur Assurance', summary: 's', account: 'orrery-demo', role: AUDITOR },
    { id: 'corriden-authority', name: 'Corriden Financial Authority', summary: 's', account: 'orrery-demo',
      role: { label: 'Supervisor', screen: 'use', section: 'supervision', looks_at: 'its institutions’ reports', first_step: 'consolidate' } },
    { id: 'selvane-council', name: 'Selvane Sharing Council', summary: 's', account: 'orrery-operator',
      role: { label: 'Standards body', screen: 'admin', section: 'aggregates', looks_at: 'figures', first_step: 'export' } },
  ],
  organizations: [
    { alias: OID, name: 'Kairos Pay', sample: OID, main: true,
      role: { label: 'Payment provider', screen: 'use', section: 'analysis', looks_at: 'its own systems', first_step: 'load its files' } },
    { alias: 'larkspur-assurance', name: 'Larkspur Assurance', sample: 'larkspur-assurance', main: false, role: AUDITOR },
  ],
}

/** A scripted Orrery server for the screens: it answers what they ask with fixed data and records every request.
 *  A request it has no answer for is recorded as unknown (a test checks there is none) and refused with 404. */
export function serve(opts: Options = {}) {
  const calls: Call[] = []
  const unknown: string[] = []
  let restarting = false
  const chats = opts.chats ?? {}
  let receipts: unknown[] = opts.receipt ? [RECEIPT] : []
  const fund = adminFund()
  if (opts.beforeFund) Object.assign(fund.quarter, { before_fund: true, pending: 0 })
  let told = false
  let resultTold = false
  let aside = !!opts.aside
  let resolved = !!opts.resolved
  // Kairos Pay's files a member removed (``DELETE /api/orgs/<id>/files/<path>``), as the bundle then says them
  const removed: { path: string; at: string; by: typeof ANA }[] = []
  const trustEntries: any[] = []
  const json = (status: number, body: unknown) =>
    ({ ok: status >= 200 && status < 300, status, statusText: status === 404 ? 'Not Found' : 'OK', json: async () => body,
      blob: async () => new Blob([JSON.stringify(body)]) }) as Response
  const answer = (c: Call): [number, unknown] | null => {
    const { method, path, query, body } = c
    const get = method === 'GET'
    if (get && path === '/api/auth/session') {
      if (opts.ended) return [200, { signedIn: false, ended: opts.ended, csrf: SESSION.csrf }]
      if (opts.sessionUnanswered) return [503, { error: opts.sessionUnanswered }]
      if (opts.firstScreen)
        return [200, { ...SESSION, username: 'orrery-demo', org: null, orgName: null, organizations: FIRST_SCREEN.organizations,
          samplesError: opts.firstScreen.samplesError ?? null }]
      const role = opts.role ? { ...SESSION, organizations: [{ ...SESSION.organizations[0], main: false, role: opts.role }] } : SESSION
      const session = opts.stopped ? { ...role, background: opts.member ? OFF : opts.organizationAdmin ? YOURS_TO_TURN_ON : STOPPED }
        : opts.unanswered ? { ...role, background: UNANSWERED } : role
      return [200, opts.operator ? { ...session, operator: true, operatorAs: 'platform administrator' } : session]
    }
    if (get && path === '/api/meta')
      return [200, { version: '0.4.6', categories: {}, clusters: [], orgs: [], samples: opts.firstScreen ? FIRST_SCREEN.samples : [], intel: { sources: [] },
        platform: opts.platformName === null ? null : { name: opts.platformName ?? TEST_PLATFORM },
        backend: { ok: true, url: opts.hosted ? 'http://127.0.0.1:17103' : 'http://127.0.0.1:7101', local: !opts.hosted,
          version: '0.10.20', agent: { ready: true, provider: 'vertex', model: 'model-x' },
          commons: { commons: 'orrery-commons', collection: 'c', graph: 'g', manifest: null, last: null } } }]
    // switching the organization acted for is a new sign-in, which the browser follows (here: to a fragment of this page)
    if (method === 'POST' && path === '/api/auth/organization') return [200, { redirect: `#signed-in-for-${body?.alias}` }]
    if (method === 'POST' && path === '/api/auth/logout' && opts.signOut) return [200, { ok: true, ...opts.signOut }]
    if (get && path === '/api/chain') return [200, { status: null, blocks: [], alerts: [], flows: [] }]
    if (get && path === '/api/intel') return [200, { items: [], classes: [], techniques: [] }]
    if (get && path === '/api/community')
      return [200, { members: [], needs: [], verifiers: [], findings: [], trusted: TRUSTED, fund_rule: FUND_RULE }]
    if (get && path === `/api/orgs/${OID}/fund`) return [200, ORG_FUND]
    // the standards dialog: the map of the standards, and what of Kairos Pay's own records each carries
    if (get && path === '/api/standards') return [200, { map: [], counts: {}, documents: [] }]
    if (get && path === `/api/orgs/${OID}/standards`) return [200, { yours: {} }]
    if (get && path === `/api/orgs/${OID}/standards/notes`) return [200, { notes: [] }]
    // the administration API answers the operator only, as the server does
    if (path.startsWith('/api/admin/') && !opts.operator) return [403, { error: "only the deployment's operator can do this" }]
    if (get && path === '/api/admin/organizations')
      return [200, opts.unanswered ? { ...ADMIN_ORGS, organizations: ADMIN_ORGS.organizations.map((o) =>
        o.id === OID ? { ...o, background: UNANSWERED } : o) } : ADMIN_ORGS]
    if (get && path === '/api/admin/verifiers')
      return [200, { records: trustEntries, members: ADMIN_ORGS.organizations.map((o) => ({ id: o.id, name: o.name })),
        providers: [{ id: `org-${OID}`, name: 'Kairos Pay', organization: OID, sample: false, targets: [{ id: 'across', name: 'Across' }] }],
        names: { across: 'Across' } }]
    if (method === 'POST' && path === '/api/admin/verifiers') {
      if (!body?.basis?.trim() || !body?.targets?.length) return [400, { detail: 'basis: what the approval rests on' }]
      const e = { id: `org-${body.organization}`, organization: body.organization, targets: body.targets, since: '2026-10-15T00:00:00Z',
        basis: body.basis, approved_by: ANA, approved_at: '2026-10-15T00:00:00Z' }
      trustEntries.push(e)
      return [200, e]
    }
    if (get && path === '/api/admin/race') return [200, opts.notARun ? { ...RACE_VIEW, unreadable: [NOT_A_RUN] } : RACE_VIEW]
    if (method === 'POST' && path === '/api/admin/race/runs')
      return body?.model === MODEL ? [200, { id: 'run-1', scenario: body.scenario, started: '2026-10-15T00:00:00Z', model: MODEL }]
        : [409, { detail: `a run started now uses ${MODEL}` }]
    if (get && path === '/api/admin/history') return [200, { entries: opts.history ?? [] }]
    // the operator's review of the fund: each review changes the quarter it is in; a quarter is closed once none waits
    if (get && path === '/api/admin/fund') return [200, fund]
    const reviewed = /^\/api\/admin\/fund\/contributions\/([^/]+)$/.exec(path)
    if (method === 'PUT' && reviewed) {
      const c: any = fund.contributions.find((x) => x.id === decodeURIComponent(reviewed[1]))
      if (!c) return [404, { detail: 'unknown contribution' }]
      if ((body?.status === 'refused' || (body?.type && body.type !== c.type)) && !body?.why?.trim())
        return [400, { detail: 'why: say why you change its kind or refuse it' }]
      if (body?.status === 'confirmed' && body?.type === 'required' && !c.basis && !body?.basis?.trim())
        return [400, { detail: 'basis: which obligation or agreement requires it' }]
      c.review = { status: body.status, type: body.type ?? c.type, why: body.why, basis: body.basis, by: ANA,
        at: '2026-10-15T00:00:00Z' }
      fund.quarter.pending = fund.contributions.filter((x: any) => !x.review).length
      return [200, c]
    }
    if (method === 'POST' && path === '/api/admin/fund/quarters/2026-Q3/close') {
      if (fund.quarter.pending) return [409, { detail: 'contributions still wait for your review' }]
      fund.quarter.closed = { at: '2026-10-15T00:00:00Z', rule: 'provisional-1' } as any
      return [200, { quarter: '2026-Q3', rule: 'provisional-1' }]
    }
    if (get && path === '/api/admin/aggregates') return [200, FIGURES]
    if (get && path === '/api/admin/standards-input') return [200, REPORT_IN]
    if (get && path === '/api/race/runs') return [200, { runs: [], active: [], unreadable: opts.notARun ? [NOT_A_RUN] : [] }]
    if (get && path === '/api/race/scenarios') return [200, { scenarios: [], method: 'abc123', model: MODEL }]
    if (get && path === '/api/race/shipped') return [200, { ids: [] }]
    if (get && path === `/api/orgs/${OID}`) {
      const b: any = opts.stopped ? { ...BUNDLE, background: opts.member ? OFF : STOPPED,
          filesUnread: opts.unread ? unreadFor(opts.unread, !!opts.member) : null }
        : opts.unread ? { ...BUNDLE, filesUnread: unreadFor(opts.unread, !!opts.member) }
        : opts.unanswered ? { ...BUNDLE, background: UNANSWERED }
        : opts.notRead ? { ...BUNDLE, meta: { ...BUNDLE.meta, files: [...BUNDLE.meta.files, NOT_READ.path] }, filesNotRead: [NOT_READ] }
        : opts.notParsed ? { ...BUNDLE, meta: { ...BUNDLE.meta, files: [...BUNDLE.meta.files, NOT_PARSED.file] }, filesNotParsed: [NOT_PARSED] }
        : BUNDLE
      if (opts.agentRequests) b.triage = { ...b.triage, requests: opts.agentRequests }
      return [200, removed.length ? { ...b, filesRemoved: removed,
        meta: { ...b.meta, files: b.meta.files.filter((f: string) => !removed.some((r) => r.path === f)) } } : b]
    }
    const file = /^\/api\/orgs\/kairos-pay\/files\/(.+)$/.exec(path)
    if (method === 'DELETE' && file) {
      removed.unshift({ path: decodeURIComponent(file[1]), at: '2026-10-15T00:05:00Z', by: ANA })
      return [200, { removed: removed[0].path, record: 'deleted', at: removed[0].at, by: ANA }]
    }
    if (get && opts.notParsed && path === `/api/orgs/${OID}/file` && query.get('path') === NOT_PARSED.file)
      return [200, { path: NOT_PARSED.file, text: '{"packages": {"node_modules/lodash": ' }]
    if (get && opts.notRead && path === `/api/orgs/${OID}/file` && query.get('path') === NOT_READ.path)
      return [200, { path: NOT_READ.path, text: '', source: { kind: 'url', source_url: 'https://docs.test/runbook',
        fetched_at: '2026-10-01T00:00:00Z', sha256: 'ab'.repeat(32), content_type: 'text/html' }, notRead: NOT_READ.why }]
    if (get && path === `/api/verifiers/org-${OID}`)
      return opts.provider ? [200, opts.undeliveredResult ? { ...PROVIDER, findings: [result(resultTold)] }
        : opts.answered ? { ...PROVIDER, tasks: [TASK, ANSWERED_TASK] } : PROVIDER]
        : [404, { detail: 'unknown verifier' }]
    if (method === 'POST' && opts.undeliveredResult
        && path === `/api/verifiers/org-${OID}/findings/${encodeURIComponent(RESULT_ID)}/deliver`) {
      resultTold = true
      return [200, { record: RESULT_ID, reached: 1 }]
    }
    if (get && path === `/api/orgs/${OID}/incidents`)
      return [200, { items: opts.resolved ? [resolved ? RESOLVED : { ...RESOLVED, status: 'ready', resolved_by: undefined }] : [],
        controls: null, drills: {} }]
    if (method === 'POST' && opts.resolved && path === `/api/orgs/${OID}/incidents/${RESOLVED.id}/reopen`) {
      resolved = false
      return [200, { ...RESOLVED, status: 'ready' }]
    }
    if (get && path === `/api/orgs/${OID}/shares`)
      return [200, { items: [...(opts.undelivered ? [...DRAFTS, published(told)] : DRAFTS),
        ...(opts.aside ? [aside ? ASIDE : { ...ASIDE, status: 'ready', dismissed: undefined }] : [])] }]
    if (method === 'POST' && opts.aside && path === `/api/orgs/${OID}/shares/s9/restore`) {
      aside = false
      return [200, { ...ASIDE, status: 'ready', dismissed: undefined }]
    }
    if (method === 'POST' && opts.undelivered && path === `/api/orgs/${OID}/shares/s3/deliver`) {
      told = true
      return [200, { record: 'RPT:3', reached: 2 }]
    }
    const out = /^\/api\/orgs\/kairos-pay\/shares\/(s\d)\/outgoing$/.exec(path)
    if (get && out)
      return [200, { tlp: 'GREEN', view: { title: `published ${out[1]}`, summary: 'as it leaves' }, replacements: [], kinds: [],
        engine: TEST_PLATFORM, note: 'replaced as its TLP requires', digest: `dg-${out[1]}` }]
    if (get && path === `/api/orgs/${OID}/history`) return [200, { entries: [] }]
    if (get && path === `/api/orgs/${OID}/relationships`) return [200, relations(receipts)]
    if (method === 'POST' && path === `/api/orgs/${OID}/receipts/acknowledge` && body?.record === RECEIPT.record && receipts.length) {
      receipts = []
      return [200, { event: 'acknowledged', record: RECEIPT.record, by: ANA }]
    }
    if (get && path === `/api/orgs/${OID}/ladder`) return [200, { rungs: [] }]
    if (get && path === `/api/orgs/${OID}/work`) return [200, opts.role ? WORK : NO_WORK]
    if (get && path === `/api/orgs/${OID}/audit/thornbury-bank`) return [200, GAP]
    if (get && path === `/api/orgs/${OID}/audit/${OID}`)
      return [200, { ...GAP, institution: { id: OID, name: 'Kairos Pay', analysed: null }, own: true, engagement: null }]
    if (method === 'POST' && path === `/api/orgs/${OID}/audit/thornbury-bank/requests`)
      return [200, { status: 'drafting', at: '2026-10-15T00:00:00Z', by: ANA }]
    if (get && path === `/api/orgs/${OID}/supervision`) return [200, SUPERVISION]
    if (method === 'POST' && path === `/api/orgs/${OID}/supervision/consolidate`)
      return [200, { status: 'drafting', at: '2026-10-15T00:00:00Z', by: ANA }]
    if (method === 'POST' && path === `/api/orgs/${OID}/disclosures`)
      return [200, { id: 'd1', at: '2026-10-15T00:00:00Z', ts: 0, status: 'drafting', draft: null,
        trigger: { kind: 'disclosure', relationship: body?.relationship, name: 'Embargo WL-2026-007', target: 'custody' } }]
    if (get && path === '/api/chat') return [200, { key: query.get('key'),
      conversation: { id: query.get('conversation') ?? `fixture-${query.get('key')}`, title: 'Fixture conversation' },
      turns: chats[query.get('key') ?? ''] ?? [], running: (chats[query.get('key') ?? ''] ?? []).some((t) => t.status === 'running') }]
    if (get && path === '/api/chat/conversations') return [200, {
      conversations: [{ id: `fixture-${query.get('key')}`, title: 'Fixture conversation' }], deleted: [], server_now: Date.now() / 1000 }]
    if (method === 'POST' && path === `/api/orgs/${OID}/need-draft`) {
      const joins = typeof opts.needJoins === 'function' ? opts.needJoins() : opts.needJoins ?? null
      const outgoing = needOutgoing(body?.tlp ?? 'GREEN')
      return [200, { ...NEED_DRAFT, joins, outgoing: joins ? { ...outgoing, digest: `${outgoing.digest}-joins-${joins.id}` } : outgoing }]
    }
    if (method === 'POST' && path === '/api/chat/approve') {
      const a = Object.values(chats).flat().flatMap((t) => t.approvals ?? []).find((x) => x.id === body.approval)
      return a ? [200, { ...a, status: body.decision === 'approve' ? 'done' : 'declined', decided_by: ANA }] : [404, { detail: 'no such prepared action' }]
    }
    if (method === 'POST' && /^\/api\/orgs\/kairos-pay\/shares\/s\d\/publish$/.test(path)) return [200, { report: 'RPT:1', reached: 3 }]
    if (method === 'POST' && path === `/api/orgs/${OID}/disclose`) {
      if (opts.needChanged && calls.filter((x) => x.path === path).length === 1)
        return [409, { detail: 'what would be disclosed has changed since you reviewed it: review it again' }]
      return [200, { need: { id: 'n-across' } }]
    }
    if (method === 'POST' && path === '/api/community/needs/n-1/claim') return [200, { ...TASK.need, status: 'in-progress' }]
    if (method === 'POST' && path === '/api/community/findings')
      return [200, { finding: { id: 'FND:n-1:2', result: body?.result }, answers: 2, replaced: [],
        verification: { status: 'verified', first_party: false }, contribution: { type: 'verification' }, delivery: {} }]
    return null
  }
  const fetch = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = new URL(String(input), 'http://orrery.test')
    const c: Call = { method: (init?.method ?? 'GET').toUpperCase(), path: url.pathname, query: url.searchParams,
      body: typeof init?.body === 'string' ? JSON.parse(init.body) : undefined }
    calls.push(c)
    if (c.path === '/api/local-updates') return json(404, { detail: 'team catalog not configured in this standalone fixture' })
    if (c.path === '/api/health') return json(200, { version: '0.4.6', started: 1 }) // when this server started
    if (c.path.startsWith('/api/local-restart')) {
      if (!opts.restart) return json(404, { detail: 'no start.py runs this fixture' })
      restarting ||= c.method === 'POST'
      return json(200, { execution: restarting ? { stage: 'finishing_work', waiting_for: null, action: 'restart' } : {},
        log: 'demo/.data/updates/update.log' })
    }
    if (opts.notAnswering?.includes(c.path))
      return { ok: false, status: 503, statusText: 'Service Unavailable', json: async () => { throw new Error('not JSON') } } as unknown as Response
    const r = answer(c)
    if (!r) {
      unknown.push(`${c.method} ${c.path}`)
      return json(404, { detail: `not in the scripted server: ${c.method} ${c.path}` })
    }
    return json(r[0], r[1])
  })
  vi.stubGlobal('fetch', fetch)
  return {
    calls,
    unknown,
    /** Every request that changes something (anything but a GET). */
    changes: () => calls.filter((c) => c.method !== 'GET'),
  }
}
