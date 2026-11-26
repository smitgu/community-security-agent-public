/** Who a decision is recorded under: a signed-in person (possibly through the agent, at their request), the agent with
 *  its model, Orrery's own rules, or the team's rule and who set it. */
export type By = {
  sub?: string
  name?: string
  via?: string
  agent?: string
  model?: string | null
  asked_by?: { name?: string } | null
  code?: string
  rule?: string
  set_by?: { name?: string } | null
  set_at?: string | null
  // Orrery's own (``code``) on behalf of a sign-in: the demo's samples, listed when this person signed in
  listed_for?: { sub?: string; name?: string } | null
}
export interface Category {
  name: string
  color: string
}
export interface Cluster {
  id: string
  name: string
  category: string
  layer: 'chain' | 'orbit'
  position: [number, number, number]
  addressCount: number
  aliases: string[]
}
export interface Flow {
  id: string
  tx: string
  block: number
  ts: number
  asset: string
  amount: number
  usd: number
  from: string
  to: string
  src: string
  dst: string
  srcLabeled: boolean
  dstLabeled: boolean
  inferred?: 'src' | 'dst'
  sanctioned?: boolean
  ioc?: string
}
export interface BlockInfo {
  number: number
  timestamp: number
  txCount: number
  gasUsed: number
  baseFeeGwei: number
  flowCount: number
  flowUsd: number
}
export interface ChainStatus {
  head: number
  lastBlockTime: number
  prices: Record<string, number>
  rpc: string
  error: string | null
  blocksSeen: number
  flowsSeen: number
  usdSeen: number
  uptime: number
  minFlowUsd: number
}
export interface Provenance {
  source_kind: string
  publisher: string
  url: string | null
  fetched_at: string
  content_sha256: string
  published_at?: string | null
  tlp: string
  extraction: Record<string, unknown>
}
export interface ItemBrief {
  id: string
  kind: string
  title: string
  summary: string
  severity: string | null
  targets: string[]
  date: string | null
  lossUsd: number | null
  stats: Record<string, any>
  related: string[]
  actors: string[]
  addressCount: number
  provenance: Provenance
}
export interface SourceInfo {
  name: string
  kind: string
  url: string
  fetchedAt: string
  sha256: string
  count: number
  note: string
  // how often it is fetched again, and whether the last fetch failed (the copy shown is then the last good one)
  ttlHours?: number
  stale?: boolean
  error?: string
  // its own schedule: the interval and why, whether it answers conditional requests, how many checks cost a 304,
  // when it was last checked and is checked next, and how long after publication its last new item was fetched
  feed?: string
  intervalSeconds?: number
  refreshOff?: boolean
  why?: string
  checkedAt?: string
  conditional?: boolean | null
  notModified?: number
  checks?: number
  nextCheck?: number
  failures?: number
  detection?: Timing
  // a source that pushes (a signed webhook) rather than being checked, and whether it is turned on
  push?: boolean
  enabled?: boolean
  // the OSV checks: how many organizations' files could not be read (their packages are not in them now)
  unread?: { organizations: number }
  // as the sources registry says: the format it is read as, its terms of use, whom it concerns (all, or how many
  // members: never who), the TLP of what it gives, and whether it is one Orrery ships
  format?: string
  formatTitle?: string
  terms?: string
  termsUrl?: string | null
  concerns?: 'all' | { members: number }
  tlp?: string
  builtIn?: boolean
  declaredConditional?: boolean | null
}
/** When an item was published or modified at its source, fetched, matched and triaged, with the delays (seconds)
 *  from the earliest time the source states to the second (``basis``), else from the fetch. */
export interface Timing {
  item?: string
  source?: string
  published?: string | null
  modified?: string | null
  fetched?: string | null
  matched?: string
  triaged?: string
  basis?: 'modified' | 'publication' | 'fetch'
  fetchedAfter?: number
  detectedAfter?: number
  triagedAfter?: number
}
/** When to act on a finding and why, derived from cited signals (never by the model). */
export interface ActBy {
  when: 'now' | string | null
  at: number | null
  label: string
  basis: { signal: string; text: string; deadline: string | null; source?: string | null }[]
  rank: number
  set_by?: string
}
export interface Evidence {
  kind: string
  ref: string
  excerpt: string
  origin: 'declared' | 'mechanical' | 'quoted' | 'inferred'
}
interface PackageRef {
  ecosystem: string
  name: string
  version: string | null
  spec: string | null
  locked: boolean
  file: string
}
export interface Component {
  id: string
  name: string
  kind: string
  description: string
  paths: string[]
  exposure: string
  holds_value: boolean | null
  value_at_risk_usd: number | null
  irreversible: boolean | null
  owner: string | null
  packages: PackageRef[]
  addresses: string[]
  depends_on: string[]
  controls: { name: string; covers: string[]; evidence: Evidence[]; origin: string }[]
  unknowns: string[]
  evidence: Evidence[]
  origin: string
  value_basis?: { status: 'stated' | 'unsupported' | 'missing'; ref?: string; excerpt?: string; note?: string }
}
export type Support = 'verified' | 'parsed' | 'supported' | 'unsupported' | 'inferred'
interface Dependency {
  component: string
  target: string
  relation: string
  evidence: Evidence[]
  origin: string
  support?: Support
  support_note?: string
}
export interface OrgContext {
  org_id: string
  name: string
  version: string
  components: Component[]
  dependencies: Dependency[]
  unknowns: string[]
  files: string[]
  extraction: Record<string, any>
}
type Applicability = 'confirmed' | 'assumed' | 'ruled_out' | 'insufficient'
interface Action {
  type: 'patch' | 'watch' | 'request' | 'playbook' | 'vex' | 'ticket'
  label: string
  [k: string]: any
}
export interface Assessment {
  id: string
  item_id: string
  component_id: string
  title: string
  applicability: Applicability
  because: string[]
  evidence: Evidence[]
  unconfirmed: string[]
  general_importance: number
  user_need: number
  priority: 'P1' | 'P2' | 'P3' | 'watch' | 'downgraded'
  whom_to_ask: string
  decision: string
  actions: Action[]
  downgrade_reason: string | null
  // the team's decision now (derived from the history), by the signed-in person who made it
  review: { status: string; reason_code: string; note: string; by: By; at: string } | null
  merged: string[]
  act_by?: ActBy
  timing?: Timing
  seen_at?: string
  // set when a targeted triage of new records wrote it (not the full analysis)
  targeted?: { at: string; records: string[] }
  // what the agent gave it, before the team's review
  assessed?: { applicability: Applicability; priority: string; downgrade_reason?: string | null }
  // the files of its evidence a member removed since the analysis gave it (it stays as given until the next one)
  sources_removed?: string[]
}
export interface Chokepoint {
  id: string
  target: string
  target_kind: string
  title: string
  blast_radius: number
  irreversible: boolean
  uncertainty: string[]
  pressure: string[]
  score: number
  question: string
  evidence_needed: string[]
  who_can_verify: string
  related_assessments: string[]
  // the results published about its target; ``verified``: its verifier was on the trusted verifier list for it;
  // ``first_party``: it is its provider's own declaration about what it operates or maintains (null: not recorded)
  verified_by: { id: string; by: string; result: string; scope: string; verified?: boolean; first_party: boolean | null }[]
  exposures?: {
    component: string
    name: string
    relation: string
    support: Support
    support_note: string
    evidence: string | null
    excerpt: string
    value: number | null
    value_basis: 'stated' | 'unsupported' | 'missing'
    value_ref?: string | null
  }[]
  loss_bound?: { status: 'verified' | 'missing'; note?: string; value?: string; by?: string; item?: string; first_party?: boolean | null }
}
export interface Triage {
  mode: string
  orgVersion: string
  assessments: Assessment[]
  chokepoints: Chokepoint[]
  stats: Record<string, any>
  llmCalls: { purpose: string; model: string; seconds: number; ok: boolean; tokens: Record<string, number>; error?: string }[]
  at: string
  llm: string | null
  answer?: string
  requests?: { id: string; target: string; question: string; public_question: string; evidence_needed: string[]; why: string }[]
}
/** An organization's workspace in Orrery. Its id is the organization's platform alias. */
export interface OrgMeta {
  id: string
  name: string
  created: number
  files: string[]
  storage: Record<string, any>
  sources?: Record<string, { kind: string; source_url?: string | null; final_url?: string | null; fetched_at: string; sha256: string; content_type: string }>
  sample?: string
}
/** A file of the organization a member removed: who, and when (from its history). */
export interface RemovedFile {
  path: string
  at: string
  by: By
}
export interface OrgBundle {
  filesRestorable?: { tombstone_id: string; path: string; checksum: string; restorable_until: string }[]
  meta: OrgMeta
  org: OrgContext | null
  triage: Triage | null
  // the analysis job as the server has it: running, done, error, or null (none since it started)
  job: string | null
  jobStartedAt?: string | null
  jobError?: string | null
  jobStopPending?: boolean
  jobTaskId?: string | null
  jobContextId?: string | null
  profileDraft?: boolean
  // its files could not be read from the backend: why (an administrator only), since when, how often, when they are read
  // again (none while its work no person starts is stopped), and how many new records wait to be matched against them
  filesUnread?: { error: string | null; since: string; tries: number; next: string | null; waiting: number; stopped: boolean } | null
  // its documents the reader refuses (a web page nested too deep or in a charset browsers refuse, a PDF that cannot be
  // read or has no text layer), left out of what its agents read, each with why, as its files were last read
  filesNotRead?: { path: string; why: string }[]
  // its manifests, lockfiles and Compose files that could not be parsed, each with why, as its files were last read: new
  // records are matched without what could not be parsed of them (one file may be listed with several reasons)
  filesNotParsed?: { file: string; why: string }[]
  // its files a member removed and no one stored again, newest first: what cites one says its source was removed
  filesRemoved?: RemovedFile[]
  // its background work: the service identity it acts as and whether the platform currently accepts it
  background?: Background | null
  // the sample this organization is, and the role it shows in the demo
  sample?: string
  main?: boolean
  role?: DemoRole
}
interface Member {
  id: string
  name: string
  sample: boolean
  kind: string
  tlp: string
  depends_on: string[]
  role?: 'institution' | 'supervisor'
  interests?: string[]
}
/** One institution's or supervisor's "we need to know this" — no money attached. */
interface Requester {
  from: string
  role: 'institution' | 'supervisor'
  exposure_band?: string | null
  scope?: string
  at: string
  tlp?: string
  anonymous?: boolean
  // what this signal is recorded as for the verification fund: on the asker's own signal only
  contribution?: Contribution
  name?: string
  sample?: boolean
  kind?: string
}
export interface Need {
  id: string
  target: string
  question_type: string
  title: string
  question: string
  evidence_needed: string[]
  requesters: Requester[]
  status: 'open' | 'in-progress' | 'answered' | 'withdrawn'
  claimed_by?: string
  // the providers working on it (their verifier ids), each until it unclaims it
  claims?: string[]
  // the counted result that answered it; ``partly``: counted partial results, which leave it open for the rest;
  // ``unverified``: results from providers not on the trusted verifier list for its target
  finding?: string
  partly?: string[]
  unverified?: string[]
}
export interface NeedDraft {
  llm?: string | null
  chokepoint: string
  target: string
  targetName: string
  question_type: string
  title: string
  question: string
  evidence_needed: string[]
  exposure_band: string | null
  withheld: string[]
  // the open need its signal would join, a need this organization may see, in the words those it reaches read
  joins: { id: string; title: string; question: string; tlp: string; institutions: number; supervisors: number } | null
  providers: string[]
  // what disclosing it is recorded as for the verification fund (the operator confirms it), under the fund's rule
  contribution: { type: ContributionType }
  fund_rule: FundRuleText
  drafted_from: string
  // the role its signal carries: a supervisor's when it supervises institutions here (a relationship), never its profile
  role: 'institution' | 'supervisor'
  /** The title, question and evidence requested, prepared for the selected TLP. Disclosing sends back the digest
   *  so the published content matches the preview. */
  outgoing: {
    tlp: string
    view: { title: string; question: string; evidence_needed: string[] }
    replacements: import('./ui/Outgoing').Replacement[]
    engine: string
    note: string
    warning?: string // name detection was unavailable, and the share may go ahead
    digest: string
  }
}
interface VerifierProfile {
  id: string
  name: string
  sample: boolean
  modules: { target: string; name: string; packages?: string[] }[]
  methods: string[]
}
/** Whether a result counts as verification: its provider was on the community's trusted verifier list for its target
 *  when it was published (``since``, ``until``: that entry's; ``basis``: what its approval rests on), or why not; and
 *  whether it is its provider's own declaration about what it operates or maintains (``first_party``; null: not recorded,
 *  published before Orrery 0.3.0). */
export interface Verification {
  status: 'verified' | 'unverified'
  why?: string
  entry?: string
  since?: string
  until?: string
  basis?: string
  first_party?: boolean | null
}
/** What a published record's delivery says to its publisher (the server's ``delivery.shown``): why its recipients may
 *  not all have been told, how many attempts failed, when it is tried again by itself (none after the last), who tells
 *  them now, who told them after an attempt had failed, and how many organizations it reached (never who). */
export type Delivery = {
  undelivered?: string | null
  attempts?: number | null
  retry?: { at: string; attempt: number; of: number; after?: string } | null
  delivering?: { by: By; at: string } | null
  delivered_by?: { by: By; at: string } | null
  reached?: number | null
}
export interface Finding {
  id: string
  request_id: string
  bound?: { value: string; method: string; inputs: string }
  target: string
  verifier_id: string
  verifier_name: string
  result: string
  title: string
  summary: string
  scope: string
  methods: string[]
  evidence: string[]
  tlp: string
  at: string
  verification?: Verification
  // what it is recorded as for the verification fund: on its provider's own results only
  contribution?: Contribution
  // a result of this provider's own: what its delivery says (in its own results only)
  delivery?: Delivery | null
  withdrawal?: { at: string; superseded_by?: string }
  supersedes?: string
  withdrawal_reason?: string
  changes?: { pending: number; told: number; error?: string | null; retry_at?: number | null } | null
}
/** One provider of the trusted verifier list, as every member sees it: who can answer what, since when. */
export interface TrustedVerifier {
  verifier: string
  organization: string
  name: string
  targets: { id: string; name: string }[]
  since: string
  until?: string
  basis?: string
  inEffect: boolean
}
export interface Community {
  withdrawn_needs?: { id: string; title: string; at: string }[]
  members: Member[]
  needs: Need[]
  verifiers: VerifierProfile[]
  findings: Finding[]
  trusted?: TrustedVerifier[]
  // the verification fund's rule, provisional: said wherever a kind of contribution or a share shows
  fund_rule?: FundRuleText
}
/** The kinds of contribution the verification fund pays by (``fund_rule.TYPES``). */
export type ContributionType = 'verification' | 'own-analysis' | 'required'
/** The verification fund's rule as the server says it (``fund_rule.described``): provisional, in words. */
export interface FundRuleText {
  provisional: boolean
  rule: string
  text: string
  types: Record<ContributionType, string>
  shares: Record<ContributionType, number>
}
/** A contribution recorded on a signal, a result or a report, with the operator's review (never who reviewed it). */
export interface Contribution {
  id: string
  type: ContributionType
  at: string
  basis?: string
  review?: { status: 'confirmed' | 'refused'; type: ContributionType; why?: string; basis?: string; at: string; by?: By }
}
/** The record a contribution is on, and what the operator reviews it by: of a result, whether it is its provider's own
 *  declaration, what it found and whether the need was answered already when it was published; of a report or advisory,
 *  its kind and targets. ``restricted``: shared with its audience only, which the operator is not: no title, no targets. */
export interface ContributionRecord {
  kind: 'need' | 'result' | 'report'
  id: string
  title?: string
  tlp?: string
  restricted?: boolean
  first_party?: boolean | null
  result?: string
  after_answered?: boolean
  report_kind?: string
  targets?: string[]
}
/** One quarter of the fund: each kind's share and confirmed count, what one confirmed contribution is, what is unspent
 *  (shares of the quarter's fund); closed, as it was closed; before the fund's first quarter, no share at all. */
export interface FundQuarter {
  quarter: string
  closed: { at: string; rule: string } | null
  before_fund?: boolean
  total: number
  kinds: { type: ContributionType; share: number | null; confirmed: number; each: number | null; unspent: boolean;
    yours?: { confirmed: number; pending: number; refused: number }; pending?: number; refused?: number }[]
  unspent: number
  your_share?: number
  over?: boolean
  pending?: number
}
/** What an organization sees of the fund (``GET /api/orgs/{oid}/fund``). */
export interface OrgFund {
  name: string
  funded_by: string
  since: string
  quarter: FundQuarter
  contributions: (Contribution & { quarter: string; record: ContributionRecord; share: number | null })[]
  ledger: { quarter: string; contribution: string; type: ContributionType; share: number; amount: number; rule: string }[]
  fund_rule: FundRuleText
}
/** The operator's view of one quarter (``GET /api/admin/fund``). */
export interface AdminFund {
  name: string
  funded_by: string
  since: string
  quarter: FundQuarter
  quarters: string[]
  contributions: (Contribution & { quarter: string; record: ContributionRecord; from?: string; share: number | null })[]
  fund_rule: FundRuleText
}
interface AgentRecommendation {
  need: string
  rank: number
  fit: 'covers' | 'adjacent' | 'outside' | string
  why: string[]
  effort_days?: number
  methods: { name: string; tool: string; why: string; declared?: boolean }[]
}
export interface Task {
  need: Need
  target: string
  targetName: string
  category: string | null
  covers: boolean
  institutions: number
  supervisors: number
  // the strongest exposure band among its signals
  band: string | null
  // what this provider's answer would be recorded as for the verification fund, if counted
  contribution: ContributionType | null
  signals: Requester[]
  providers: string[]
  dependents: { id: string; name: string; sample?: boolean }[]
  orgChokepoints: { org: string; orgId: string | null; title: string; question?: string; evidence_needed?: string[] }[]
  related: string[]
  flowUsd: number
  agent: AgentRecommendation | null
  // whether this provider's answer would count as verified now, and whose would
  trusted: Verification
  countsFrom: string[]
  // whether this provider's result would be its own declaration about what it operates or maintains (first party)
  firstParty: boolean | null
  unverified: number
  answeredUnverified: boolean
}
export interface VerifierView {
  verifier: VerifierProfile
  tasks: Task[]
  usage: {
    module: { target: string; name: string }
    targetName: string
    category: string | null
    dependents: { id: string; name: string; sample?: boolean; tlp?: string; uploaded?: boolean; components?: string[] }[]
    flowUsd: number
    incidents: ItemBrief[]
  }[]
  findings: Finding[]
  // the verification fund's rule, provisional: what each task's answer would be recorded as is under it
  fund_rule: FundRuleText
  // what the trusted verifier list says of this provider: the targets its results count for, since when
  trusted: TrustedVerifier[]
  recommendation: { at: string; summary: string; llm: string; steps: number } | null
}
export interface Alert {
  kind: string
  title: string
  severity: string
  org?: string
  target?: string
  flow?: Flow
  ts: number
  block: number | null
  // a record matched against the organization's files without a model (the fast path)
  record?: string
  source?: string
  timing?: Timing
}

// ------------------------------------------------------------------ head-to-head
interface RaceCriterion {
  id: string
  section: 'critical' | 'chokepoints' | 'downgrades' | 'traps'
  title: string
  needs?: 'files' | 'shared' | 'trap'
}
export interface RaceScenario {
  id: string
  order: number
  title: string
  org: string
  summary: string
  question: string
  tests: string[]
  status: 'development' | 'held-out'
  caveat: string
  files: string[]
  criteria: RaceCriterion[]
  groundTruthFixedAt: string
  shared: { title: string; verifier_name: string; result: string; summary: string; bound?: any; methods?: string[]; at: string }[]
  // an incident scenario starts at an alert: minutes count
  urgency?: 'now'
  mode?: 'incident'
  alert?: { title: string; detail?: string }
}
export interface RaceEvent {
  t: number
  arm: 'plain' | 'orrery' | 'judge'
  kind: string
  run?: string
  scenario?: string
  [k: string]: any
}
interface RaceScoreItem extends RaceCriterion {
  pass: boolean
  reason?: string
  rank?: number | null
  ratedHigh?: boolean
  triggered?: boolean
  cites?: string[]
}
/** A sample organization a new organization can start from (samples/organizations). */
/** The model the platform selects for the person in their current context (GET /v1/agent/model), within the limits
 *  the organization sets. ``source`` distinguishes the person's choice from the installation's. ``name`` and
 *  ``models`` give the display names of the selected model, the available models and their providers (modelNames.ts). */
export interface AgentModel {
  ready: boolean
  provider?: string
  model?: string
  name?: string | null
  models?: { names?: Record<string, string>; providers?: Record<string, string> } | null
  source?: string
  allowed?: string[] | null
  problem?: string
  pseudonymization?: { preset?: string; decided_by?: string } | null
}

/** The role a sample organization shows in the demo: the screen it looks at first (Use; Share for a role that answers
 *  others' needs or discloses; Administration for the deployment's operator) and where on it (``section``), what it
 *  looks at there and the first step it takes. */
export interface DemoRole {
  label: string | null
  screen: 'use' | 'share' | 'admin'
  section?: string
  looks_at: string | null
  first_step: string | null
}

export interface Sample {
  id: string
  name: string
  summary: string
  main?: boolean
  role?: DemoRole
  /** The demo account that is a member of it (the demo person, or the operator for the operator's own organization). */
  account?: string
}

/** An organization the platform allows this person to act for, with its demo sample when available. */
export interface OrgChoice {
  alias: string
  name: string | null
  sample?: string
  main?: boolean
  role?: DemoRole
}

/** An organization's work no person starts (the OSV and KEV watch's alerts, targeted triage, incident plans, share
 *  drafts, retries): the service identity it acts as (``service:<alias>/<name>``; null when Orrery holds none), whether
 *  the platform currently accepts it (``acting``), or why it is ``stopped`` and what to do (``message``), since when,
 *  when Orrery last asked (``checked``), why the identity provider or the platform gave no answer (``unanswered``),
 *  and the Organization panel where administrators enable it. It acts as a service identity. Members see the
 *  ``quiet`` message appropriate to the role the platform gives them. */
export interface Background {
  service: string | null
  state: 'acting' | 'stopped' | 'unknown'
  reason?: string | null
  message?: string | null
  since?: string | null
  checked?: string | null
  unanswered?: string | null
  panel?: string | null
  quiet?: boolean
}

export interface TrialCapability {
  port: string
  implementation: string
  real: boolean
  description: string
  lacks: string[]
  tag?: string
}

export interface TrialInstallation {
  banner: string
  link_label?: string | null
  status: TrialCapability[]
}

/** The installation described by Orrery. Older servers do not report either field. */
export interface InstallationStatus {
  trial?: TrialInstallation | null
  platform?: { name: string; modelRecordPrefix?: string } | null
}

/** The person using this browser and the organization they act for now. */
export interface AuthSession extends InstallationStatus {
  signedIn: boolean
  /** A local trial's public, random installation id (one per data folder); the saved place is keyed by it. */
  installation?: string
  /** Why this browser's sign-in acts no more, when it does not (``signedIn`` is false): its sign-out still ends it. */
  ended?: string | null
  /** A restart of Orrery's server ended it (sign-ins are kept in memory only): nothing of it is left to sign out. */
  restarted?: boolean
  /** Earlier Tasks stopped at this person's first verified sign-in after an ungraceful Orrery restart. */
  restarted_tasks?: number
  /** Why whether this browser is signed in could not be told (the server, or the identity provider it asks, did not
   *  answer): set here, never by the server. */
  unanswered?: string
  /** The person's user id at the identity provider, kept for internal use. */
  subject?: string
  /** The person's username, for display. */
  username?: string | null
  name?: string
  email?: string
  /** The local trial browser, or on the platform a platform administrator or a member of the deployment's operator
   *  group; ``operatorAs`` says which. */
  operator?: boolean
  operatorAs?: string | null
  /** Why the person's operator status could not be determined when the platform did not answer at sign-in. */
  operatorUnknown?: string | null
  /** The organization this sign-in acts for (its alias), or null when the person acts for none. */
  org?: string | null
  orgName?: string | null
  /** Whether the person administers the organization and can choose its platform settings. */
  admin?: boolean | null
  organizations?: OrgChoice[]
  csrf?: string
  /** What the organization's work no person starts acts as, and whether it acts now. */
  background?: Background | null
  /** The platform's Organization panel for this organization. */
  organizationPanel?: string | null
  /** Why the demo's relationships between the sample organizations could not be added, if they could not. */
  samplesError?: string | null
}

export interface RaceScore {
  passed: number
  total: number
  items: RaceScoreItem[]
  // files: met from the organization's files alone · shared: only with the shared records · trap
  byNeeds?: Record<string, { passed: number; total: number }>
}
export interface RaceRun {
  id: string
  scenario: string
  title: string
  started: string
  status: 'running' | 'done' | 'error'
  method?: string
  // recorded with another method version than the current one (shown and replayed, labelled as such)
  earlier_method?: boolean
  arms: Record<'plain' | 'orrery', any>
  judge: { model?: string; winner?: 'plain' | 'orrery' | 'tie'; arms?: Record<'plain' | 'orrery', { score: RaceScore; metrics?: any; error?: string }> }
  events: RaceEvent[]
}
/** A file in the head-to-head runs folder that is not a run, and why: the server leaves it out of what it pools. */
export interface NotARun {
  file: string
  why: string
}
export interface RaceSummary {
  id: string
  scenario: string
  started: string
  method?: string
  // recorded with another method version than the current one (shown and replayed, labelled as such)
  earlier_method?: boolean
  inputs?: string
  model?: string
  status: string
  winner?: 'plain' | 'orrery' | 'tie'
  plain: Partial<RaceScore> & { seconds?: number; attribution?: Attribution | null }
  orrery: Partial<RaceScore> & { seconds?: number; attribution?: Attribution | null }
}
// which information each met criterion rests on, as the judge found it
interface Attribution {
  items: { id: string; sources: { type: string; ref: string; fact: string; info: string; title?: string }[]; reason?: string }[]
  error?: string
}
export interface EvidenceRow {
  info: string
  label: string
  standard: string
  position: string
  plain: number
  orrery: number
  scenarios: string[]
  examples: { scenario: string; run: string; arm: 'plain' | 'orrery'; criterion: string; title?: string; needs?: string; ref?: string; source_title?: string; fact?: string }[]
}
