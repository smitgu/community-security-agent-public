/** Plain-language descriptions of the actions taken by Orrery and platform tools, used by ``shownStep`` in analysis,
 *  chat and incident progress. Tool discovery returns ``null``. An unlisted tool counts as a lookup. */
const WORDS: Record<string, string> = {
  inventory: 'listing what the files hold',
  list_files: 'listing your files',
  read_file: 'reading a file',
  search_code: 'searching your files',
  advisories: 'checking the shared advisories',
  advisory: 'reading a shared record',
  threat_intel: 'searching threat intelligence',
  relations: "following a record's links",
  check_addresses: 'checking addresses against shared lists',
  resolve: 'looking up names',
  shared_records: "reading verifiers' published results",
  request_information: 'drafting a request for information',
  analysis: 'reading the analysis',
  finding: 'reading a finding',
  workspace: 'reading the workspace',
  profile: 'reading the profile',
  incidents: 'reading the incidents',
  controls: 'reading the response controls',
  countermeasure: 'reading a countermeasure',
  shares: 'reading the share drafts',
  open_needs: 'reading the open needs',
  need: 'reading a need',
  read_capabilities: 'reading what it can do',
  export_links: 'listing links',
  draft_profile: 'drafting the profile',
  draft_share: 'drafting a share',
  draft_need: 'drafting a need',
  draft_result: 'drafting a result',
  plan_verification: 'planning a verification',
  rank_needs: 'ranking the needs',
  // what it prepares for the team to approve, or does at their request
  save_profile: 'saving the profile',
  publish_share: 'preparing a share',
  restore_share: 'restoring a draft',
  dismiss_share: 'setting a draft aside',
  disclose_need: 'preparing a need to share',
  withdraw_need: 'withdrawing a need',
  claim_need: 'taking on a need',
  unclaim_need: 'giving a need back',
  publish_result: 'preparing a result to publish',
  replace_result: 'preparing a corrected result',
  withdraw_result: 'withdrawing a result',
  record_review: 'recording a review',
  report_incident: 'reporting an incident',
  reopen_incident: 'reopening an incident',
  resolve_incident: 'resolving an incident',
  execute_control: 'preparing a response step',
  run_drill: 'running a drill',
  reanalyze: 'asking for a new analysis',
  remove_file: 'preparing to remove a file',
  google_search: 'searching the web',
  web_content_reader: 'reading a web page',
  universal_search: 'searching the shared records',
  prov_light_query: "following the shared records' links",
  prov_browser: "following the shared records' links",
  prov_read_content: 'reading a shared record',
  analyze_prov_graph: "following the shared records' links",
  review: 'checking the answer',
}
const NO_STEP = new Set(['select_tools'])

export function stepWords(tool?: string | null): string | null {
  if (!tool || NO_STEP.has(tool)) return null
  return WORDS[tool] ?? 'looking something up'
}

/** Whether a step of the agent is shown to a person: what it does in words, never what a tool returned (an
 *  ``observation``: its raw result) nor a call of a tool that is no step of the work. */
export function shownStep(kind: string, tool?: string | null): boolean {
  if (kind === 'observation') return false
  return !kind.startsWith('tool') || stepWords(tool) !== null
}
