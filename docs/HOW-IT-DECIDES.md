# How Orrery decides

Orrery collects evidence, checks the agent's answer and applies the rules for sharing, deadlines and the provisional
verification fund. The agent evaluates the evidence. Each task gives it the relevant Orrery skill and the task prompt.

**The local sample trial and the platform.** Orrery runs in two ways. In the local sample trial
([LOCAL_TRIAL.md](LOCAL_TRIAL.md)) you use the supplied sample organizations and public information only.
Orrery reads public sources and matches their records to your files. A harness you set up analyzes the evidence.
Without a harness, agent replies appear with a mock label. Sample shares stay inside this installation, and the
share preview checks the terms you list, Orrery's patterns and common secret formats. The optional platform adds
provenance search, automatic verification, organization identities and policy, pseudonymization of model calls,
approvals, audit records and sharing between organizations. The steps below name the platform where they need it.

## 1. What leaves for the model provider

- **Input:** every model call an organization's agent makes (each step below that names an agent), as the person it
  works for in the organization they act for (the tools its agent calls in that person's conversation included; work
  no person starts: as the organization's service identity, under the delegation its administrators gave, never as a
  person; a turn gives no result when the platform ended it because that delegation ended (revoked, or the identity
  disabled or deleted), or when Orrery learned during the turn that the work stopped:
  [`identity.ServiceIdentity.ended`](../app/server/orrery/identity.py)), and what the platform decides for that
  context: the person's own model, else the installation's, within the models the organization allows, and the
  pseudonymization preset of the organization's settings (its administrators choose both in the platform's
  organization settings; **Profile**, **External model** shows them, with the minimum Orrery names). In the local
  sample trial none of this applies: the mock makes no model call, and a harness you set up receives your text as
  written.
- **Code:** [`state.request_terms`](../app/server/orrery/state.py), on every request: the organization's internal
  values ([`first_line.org_terms`](../app/server/orrery/first_line.py): confidential terms, components, hosts,
  services and settings in its files, its own addresses; not file paths, by which the agent chooses what to read),
  sent as the request's `pseudonymization_terms`; and the minimum preset every request names
  ([`llm.call_minimum`](../app/core/risk_triage/llm.py), read from the platform as whoever the call acts as, at
  most 30 seconds old): `standard`, unless the organization's administrators chose As written (its `organization_preset`, or
  the installation's minimum for organizations where it is below that, is `off` or `audit`; who decided the preset in
  effect is not read, since a person who made their own calls stricter would hide the organization's choice). A call
  for no organization (Orrery's own judge and head-to-head, a person acting personally) names `standard`; a model check
  and the reading of an uploaded report run as the signed-in person and follow the organization they act for. In a call its preset pseudonymizes (Orrery's minimum, or a stricter one the installation, the
  organization or the person chose), the platform replaces them, with what the preset finds, with numbered placeholders
  before the call leaves, puts the originals back in the answer, and writes the terms nowhere. Orrery writes no
  settings above the person; a call that needs no session of its own (the judge, a model check) opens one first,
  since a session keeps the strictest minimum any of its requests named.
  If the platform cannot pseudonymize (an administrator's preset requires name detection, which is not installed) or
  refuses the call (the model is not allowed, the organization's settings cannot be read or do not name the
  context, the session is busy, a run limit was reached, with the setting that refused it, an input or an answer the
  installation's guard refused, said in its own notice, an answer its response policy withheld, or a pause for
  approval), or the run needed an approval nobody can give in it (the change did not happen; each refused call with
  its tool and refusal), or the run was stopped (each stop reason said in words: a Stop, a sign-out, the end of the
  person's membership of the organization, a revoked delegation, a time limit, an approval given up, a background job
  another worker took over),
  nothing is answered: the screen says what it is, and the call is not sent again with another model
  ([`risk_triage/llm.py`](../app/core/risk_triage/llm.py)). Each turn is a run the platform owns: Orrery stops it when it
  gives up on it, and follows it again when the connection breaks, so a turn is neither left running
  unwatched nor sent twice. Orrery's own tools run on this machine, so a call of the platform to them is no external
  call: nothing of it is pseudonymized or recorded as
  leaving. The head-to-head and the public feeds read fictional or public material and carry no terms.
- **Agent:** none.
- **Output:** the model provider receives placeholders instead of the organization's internal values, as far as
  the call's preset goes: at least `standard`, unless the organization chose As written.

## 2. The organization's files and profile

- **Input:** the organization's uploaded files (code, configuration, lockfiles, SBOM, design documents, runbooks).
- **Code:** [`extract_org.py`](../app/core/risk_triage/extract_org.py) parses, without a model, packages and versions
  (npm, PyPI, Go and crates.io manifests and lockfiles, and the components of a CycloneDX SBOM by their package URL),
  addresses with their lines, Solidity imports, containers and published ports, environment variable names, external
  hosts, SBOM services. An SBOM component it cannot match by ecosystem, name and version (no package URL, no
  version, an ecosystem Orrery does not match, such as Maven) is listed with why, not dropped; so is a manifest,
  lockfile or Compose file it cannot parse (`files_not_parsed`: what it holds is neither listed nor matched, the
  organization's screen names it with why, and an upgrade patch leaves such a lockfile as it is and says so). The
  agent reads this as its `inventory` tool.
- **Agent:** `orrery-profile`. Task: "Describe the role of {name} in the security community, from its own files",
  with the profile's JSON shape. Skill: what it protects, what it operates or maintains for others, what it could
  verify, how it shares, its roles; `path:line` for each claim; "do not invent a role".
- **Output:** the profile, edited by the team; its role text is given to every later agent call (protocol developer,
  operator, integrator, service provider, supervisor, auditor, researcher, standards body, verifier: what to put first
  for that reader, and in which words). A role decides no access: what an organization reads of another comes only
  from a relationship (step 16). The team may add remediation targets (hours per severity), used in step 6.

## 3. Public sources and uploaded documents

- **Input:** the sources the sources registry has on (step 16; as shipped: OSV change lists per ecosystem in use
  (every 2 min), an OSV batch query for the organizations' packages (15 min), DeFiLlama incidents (2 min), CISA KEV
  (30 min), OFAC list (30 min), FIRST EPSS for the CVEs findings cite (daily), MITRE AADAPT (daily), the FBI notice
  (weekly); off until the deployment's operator turns them on: JVN iPedia (hourly), MITRE ATT&CK Enterprise (daily),
  an ISAC's feed); the GitHub advisory webhook (off unless its source is on and a secret is set); documents the
  members upload.
- **Code:** [`feeds.py`](../app/server/orrery/feeds.py): each source's URL, format, schedule, terms of use, whom it
  concerns and the TLP of what it gives are its registry record; every check is a conditional request (ETag,
  Last-Modified), so an unchanged source answers 304; after a failure, retry after min(interval, 5 min), then
  doubling up to 6 h, and a Retry-After is honoured; a failed fetch keeps the last good copy, and a source whose
  credential (an environment variable its record names) is not set says so and sends nothing.
  [`readers.py`](../app/server/orrery/readers.py) reads each format (CSAF, CycloneDX, STIX or a TAXII envelope, OSV,
  a KEV catalog, RSS or Atom with JVN's security fields, ATT&CK techniques, address lists, AADAPT, DeFiLlama), and
  [`sources.py`](../app/core/risk_triage/sources.py) turns it into items with provenance (publisher, URL, fetch time, hash,
  the source it came from); a new source in one of these formats is configuration only. Uploaded documents in a standard format (CSAF, CycloneDX, OpenVEX, STIX 2.1, OSV, CACAO) are
  parsed by code ([`formats.py`](../app/server/orrery/formats.py)).
- **Agent:** none for the feeds. An uploaded text in no standard format is read by one model call (no tools):
  "turn a threat-intelligence report into structured fields for triage; use only what the report says", plus which
  standard it fits, how its parts map, and what no field carries, kept as facts.
- **Output:** items (advisory, technique, incident, incident class, indicator, community finding), KEV and EPSS
  signals, and shared records published to the platform for the members each record's TLP and the relationships allow
  (step 10); a source that concerns some members only reaches them alone.

## 4. Fast path: a new record, an alert within seconds

- **Input:** what a check brought that was not there before (new advisory, incident, listed address, CVE newly in
  KEV, uploaded report, webhook delivery).
- **Code:** [`match.py`](../app/core/risk_triage/match.py), per organization and only for records it may read: the
  installed version (a lockfile's, a pin's or an SBOM component's) is in the affected range, or the declared range
  admits it when nothing pins it, compared as the package's ecosystem orders versions
  ([`versions.py`](../app/core/risk_triage/versions.py): Semantic Versioning 2.0.0 for npm, crates.io and Go, where
  `1.0.0-beta.2 < 1.0.0-beta.10 < 1.0.0`; PEP 440 for PyPI, where `4.2rc1 < 4.2`; a Cargo requirement written as a
  bare version is a caret requirement); a version or declared range its ecosystem's rules cannot read, of a package
  the record names, is never taken as unaffected: it matches as `unknown`, and the alert says it could not be compared
  and why (at most medium; the targeted triage reads it; the `inventory` tool lists such packages too,
  `versions_not_read`); an address in the record appears in its files; the record is about something a
  component depends on; a domain indicator is a host its files use. [`timing.py`](../app/server/orrery/timing.py) records publication, fetch and match times, under the id the sources registry gives the source (two KEV catalogs, the two OSV checks are each their own). The files
  are read from the organization's namespace on the platform, as its service identity when no person's request is behind
  the read; when they cannot be read (the platform refuses or does not answer, its work no person starts is stopped:
  its service identity is not enabled, revoked or refused, and never a person in its place), nothing is matched as
  if it had none: the records it may read wait, its
  screen says why and when its files are read again (after 30 s, 1, 2 and 5 minutes, then every 5 minutes;
  [`retries.py`](../app/server/orrery/retries.py)), the OSV checks in the sources list count it, and once read the
  records that waited are matched and OSV is asked about its packages at once.
- **Agent:** none.
- **Output:** an alert and an incident for that organization only, with the reference the match rests on and
  "detected N s after publication"; each event in `detections.jsonl`. Then step 5b.

## 5. Triage

### 5a. Full analysis (first upload, changed files or profile)

- **Input:** the files and their inventory, the shared records the organization may read, its profile.
- **Agent:** `orrery-triage`
  ([`agent_triage.py`](../app/core/risk_triage/agent_triage.py)). Task: "Organization: {name}. Question: Does anything
  need action right now, within the hour? Then: which risks actually apply to this organization, what should it act
  on first and on what evidence, which reported items are ruled out, and what information is missing to judge the
  rest?", with the JSON shape (components, findings, chokepoints, requests). Skill rules:
  - four states: `confirmed` needs evidence showing the condition (code, configuration, an indicator match, a
    verified record); reasoning alone gives at most `assumed`; `ruled_out` cites where it looked; `insufficient`
    otherwise;
  - an affected version is only the precondition: read the advisory's conditions and the code that matches;
  - "the most that can be lost" only from a bound a verifier published, with method and conditions; otherwise only
    the organization's stated holdings, as an upper bound; never estimated from incidents elsewhere;
  - a chokepoint is a severe or irreversible dependency whose deciding facts are missing; each gets a request whose
    public question names no components, amounts or file contents;
  - at most 3 P1, 6 P2, 8 P3, the rest `watch`; rank by exposure, irreversibility, reachability, controls in place,
    threat pressure; never write a deadline or time frame.
- **Code, checking the answer:** problems are sent back for the agent to fix before it ends: a quote not in the
  file, a file cited but not read, an unknown record id, a verified bound no record publishes, an advisory decided
  without searching the code. Then: `confirmed` without evidence found in the files becomes `assumed` with the
  reason; `ruled_out` gets priority `downgraded`; each dependency is graded `parsed`, `supported`, `unsupported` or
  `inferred` ([`grounding.py`](../app/core/risk_triage/grounding.py)); a value counts as `stated` only when a file
  states it; a loss bound is `verified` only when the cited record publishes one and is a verified result (its verifier
  on the trusted verifier list for the target when it published it, step 8): the agent is sent back when it calls the
  bound of a result not on the list verified, and the chokepoint then says that one was published, not counted. The
  chokepoint's results and its bound say whether each is its provider's own declaration (`first_party`, step 8).
- **Output:** findings (state, priority, reasons, evidence, decision, whom to ask, offered actions: patch, VEX
  statement, watch rule, playbook), chokepoints, requests for information; the organization's private graph in
  the platform; watch rules on its addresses and dependencies; then its response controls (step 11). The team's
  reviews are applied by record and component, so a finding keeps its review when a new analysis numbers it
  otherwise; the state and priority the agent gave each finding are added to its history (step 15).

### 5b. Targeted triage (new records only)

- **Input:** the new record ids, the mechanical matches from step 4, the components.
- **Agent:** `orrery-triage`. Task: "New records arrived. Triage them for this organization only, now; its full
  analysis exists and is not redone", with the matches and component ids. "A mechanical match is a precondition,
  not a conclusion: read the record's conditions and the code." "Do not state deadlines or time frames."
- **Code:** the same checks as 5a, and every named record must get a finding (a `ruled_out` one with evidence when
  it does not apply). Merged into the analysis: the same record and component keep their id, reviewer decision and
  first-seen time; what the run gave each finding is added to its history.
- **Output:** the updated analysis.

## 6. Priority and act-by

- **Priority (agent):** P1–P3 or `watch` as in 5a; an invalid value becomes `watch`.
- **Act-by (code, never the model):** [`deadline.py`](../app/core/risk_triage/deadline.py),
  [`urgency.py`](../app/server/orrery/urgency.py).
  - **Now:** a CVE of the finding is in CISA KEV (or another catalog in its schema the sources registry has on); an
    incident is open for it; an incident at a dependency was
    reported in the last 3 days; a confirmed exposure (a malicious package installed, a listed address in the files).
  - **Otherwise the earliest of:** EPSS ≥ 50 % → 24 h, ≥ 10 % → 72 h, ≥ 1 % → 30 days (EPSS's own 30-day window),
    below 1 % → none; a public exploit the source names → 72 h; related incidents recurring at least monthly → their
    mean interval; the profile's remediation target for the severity.
  - Counted from when the finding was first seen; with no signal: "No deadline signal". Every signal is listed
    with its source.
  - The 24 h and 72 h tiers are Orrery's defaults (constants in `deadline.py`), not taken from a standard.
- **Order on screen:** Now, then by act-by, then by priority, then by the agent's need score.
- **History:** the act-by is computed when the analysis is read; one that changed since (a CVE newly in KEV, a new
  EPSS score, an incident opened) is added to the finding's history, by Orrery's act-by rules (step 15).

## 7. Chokepoints, requests and disclosed needs

- **Chokepoint order:** the agent's impact (0–1), in the order it listed them; no formula of its own.
- **Request (agent, when the analysis wrote none):** `orrery-triage`. Task: "Draft the request for information
  that would settle this chokepoint", with the chokepoint; "check shared_records for the same need from others".
  Output: question, public question, evidence needed, whether it joins an existing need.
- **Disclosure (code, [`routes/disclosure.py`](../app/server/orrery/routes/disclosure.py)), prepared and approved on
  the Share screen:** an exposure band from the largest grounded value a file states (under $100k, $100k–$1M,
  $1M–$10M, $10M–$100M, $100M+); the list of what is withheld (component names, the exact value, paths and quotes,
  other dependencies, the name unless signed); the team's TLP; anonymous by default; it joins an open need on the
  same question only when the organization may see that need and the review showed the join, and otherwise opens a
  need of its own. What it publishes (its title, question and the evidence it asks for) is prepared by the platform for the
  chosen TLP as a share is (step 10; the team's terms and internal names replaced, refused when the platform cannot), and
  the member reviews that text: the disclosure carries its digest and publishes exactly that, or is refused (a
  different text, another TLP, no digest). It never drafts the request again: when the analysis no longer holds the
  request the need was prepared from, the member prepares it again. The signal's role is `supervisor` when the asker
  supervises institutions here (a relationship in force grants it `aggregates`, step 16), else `institution`; never
  its profile's roles, which it writes itself.
- **Output:** a need in the community, carrying one signal per asker: role, band, TLP, and the contribution it is
  recorded as for the verification fund (sharing from its own risk analysis, step 8; the asker's own to see, kept when
  it discloses again). Who disclosed it is recorded in the organization's history (step 15, with the digest of what was disclosed), never in the need. Each answer
  that carries a need names, among its askers, only the organization it goes to (`viewer.anonymize`): every JSON
  answer of the API (the disclosure's and a provider's claim included), every live event and every output of an
  agent's tools. Disclosing a need is a contribution too: its signal is the community's input for what to verify
  first. An organization found to depend on a target receives AMBER answers about it without being counted among
  those who asked (step 10).

## 8. The verification fund (provisional rule), and whose results count (code)

- **Provisional.** The fund's rule is a placeholder the community has not chosen
  ([`fund_rule.py`](../app/server/orrery/fund_rule.py), its only place). Every screen, API answer and agent tool output
  that shows a kind of contribution or a share says so, with the rule in words. All amounts are simulated.
- **Input:** the contributions recorded on the community's records, each with its kind and the operator's review; the
  fund's total per quarter and its first quarter (`app/data/community.yaml`); the trusted verifier list the
  deployment's operator keeps ([`trusted.py`](../app/server/orrery/trusted.py), step 17): per provider, the targets
  its results count for, since when (and until when), what the approval rests on, who approved it and when.
- **Kinds, and who records each** ([`fund.py`](../app/server/orrery/fund.py)):
  - verifying another organization's risk: a counted result for a need another organization asked, the one that
    answers it or one another provider on the list publishes after (code, when it is published; one per provider and
    need), its provider's own declaration (first party) included, or a report or advisory about what another
    organization operates (the person who approves it; one about what its own organization operates or maintains is
    its own declaration, and refused as this kind);
  - sharing that an obligation or agreement requires: a report or advisory, with the obligation or agreement named
    (the person who approves it);
  - sharing from its own risk analysis: a disclosed need (code, when it is disclosed; one per organization and need),
    and any other report or advisory.
  A result not on the list is not a contribution, nor is a result for a need only the provider's own organization
  asked, nor a sample's signal or result (no organization acts for a sample). A need sample members asked is another
  organization's all the same: in the demo, a sample member stands for an organization, and a provider's counted
  result for it is verification it did. A result's contribution is its provider's organization's, as its provider id
  says (`org-<alias>`), whatever the directory says later. A contribution belongs to the quarter in which it was first
  recorded; one recorded before the fund's first quarter is what was done all the same, and that quarter, before the
  fund, has no share and is neither reviewed nor closed. Who disclosed or approved is in the organization's history
  (step 15), never on the record.
- **Review:** the deployment's operator confirms each kind, changes it or refuses it, with why, on the administration
  screen only (never an agent's tool), until its quarter is closed; confirming one as required names the obligation or
  agreement that requires it, when the contribution names none. Each is appended to the platform's history. Each
  contribution shows what it is reviewed by: of a result, whether it is its provider's own declaration, what it found
  and whether the need was answered already when it was published; of a report or advisory, its kind and targets. The
  operator sees each contributor as members do: an anonymous asker stays anonymous, and of a record shared on a
  need-to-know basis (TLP:AMBER and above) that the operator is not an audience of, as for an account acting for no
  organization ([`viewer.py`](../app/server/orrery/viewer.py) `may_see`), only its kind, id and TLP, never its title,
  its targets or who made it. An organization sees the kinds and reviews of its own contributions only; of others',
  each kind's count.
- **Rule (provisional):** each quarter, the fund's total is split by kind (verifying another organization's risk 50%,
  sharing from its own risk analysis 30%, sharing an obligation or agreement requires 20%), and each kind's part
  equally among that quarter's confirmed contributions of that kind; a kind with none leaves its part unspent.
  Not a bounty: no need carries a share, the first answer gets no more than any other, a later counted result by
  another provider counts the same, and who asked, or how many, changes no amount.
- **Closing a quarter:** the operator closes a quarter once it is over and no contribution of it awaits review; the
  ledger keeps each contribution's amount with the rule's id, and a later change of the rule does not rewrite it.
- **Counted or not** (`trusted.verdict`, at the moment a result is published, and kept with it): counted (`verified`)
  when its provider has an entry on the list for the need's target that is in effect then (`since` reached, `until`
  not); otherwise not on the list for its target (`unverified`, the stored value), with why (not on the list, on it for
  other targets, not yet or no longer). A provider's profile decides what it may answer (step 9); the list decides
  whether its answer counts. The list is the community's judgment at the moment a result is published, so a later
  change does not rewrite it. An accreditation an approval's basis cites is a register that lives on; Orrery reads no
  such register, so it never marks a result when one lapses.
- **Its provider's own declaration or not** (`first_party`, kept with the verdict): true when what the result is
  about is something its provider operates or maintains, as its profile says when the result is published
  ([`profile.py`](../app/server/orrery/profile.py) `first_party`; what it can verify alone does not make it one): the
  result is then that provider's own declaration (first party, ISO/IEC 17000), counted or not like any other; false
  otherwise; null for a result published before Orrery 0.3.0, which did not record it, and said so where it shows. A
  later change of the profile does not rewrite it. The relation is the provider's own statement: its profile, which
  the organization writes itself, and the screens say so. The screens say **verified** only of a counted result of
  another party, or of one published before 0.3.0, which says its relation was not recorded; and **declaration** of a
  first-party one. Orrery does not tell a second party from a third (no record says
  whether another organization is independent), so it never says third party. The terms are those of
  [VERIFICATION-TERMS.md](VERIFICATION-TERMS.md).
- **Answered:** the first counted result answers the need (a partial result only the part it covers: the need stays
  open, and lists it under `partly`; a complete one closes it). Another provider on the list that has published no
  counted result for it may still publish one: the need stays answered by the first, and the askers are told of it as
  of any result. A result not on the list leaves the need open for a provider on the list; its provider publishes no
  second such result for that need until the operator lists it. There is no acceptance step by the askers.
- **Agent:** none. The rule is code; the list and the review are the operator's (step 17).
- **On the screens:** each organization's own contributions, each kind's confirmed count, and its share of the
  quarter's fund as a percentage, never an amount, under the note "Provisional rule: …". The screens' wording is
  checked (`tests/test_wording.py`).
- **Where this rule is to go:** not chosen yet. The community chooses; the rule stays provisional until then. The ways
  it could go, each with its precedents, what it would change in Orrery and its risks, are summarized in section 12 of
  the verification fund's plan, which is published separately and written in Japanese:
  - work decided before it starts: a governing group of the community picks, from the needs, who verifies what and in
    which scope (Alpha-Omega, the Sovereign Tech Agency);
  - membership dues and cost sharing: members pay by size or exposure, nothing per need or record; an organization
    helped repays what the help cost (ISACs, the electricity sector's Cyber Mutual Assistance);
  - per finding, once the owner of what was verified confirmed and fixed it (in 2026, several such programs stopped
    taking reports under a flood of automated ones);
  - retroactive: after a period, a group apart from those it supports judges what was achieved (Optimism's Retro
    Funding);
  - weighed rather than counted: a contribution's value rises or falls as other members corroborate or contradict it,
    and sharing is the condition of receiving (the Cyber Threat Alliance);
  - required sharing kept apart: an obligation is met, never supported per report; voluntary sharing rests on the
    community's rules and on legal protection (NIS2 Art. 29, DORA Art. 45, the US Cybersecurity Information Sharing
    Act of 2015);
  - what a verifier receives kept apart from how many verifications it did and what they found (Cyber Resilience Act
    Art. 39(8), ISO/IEC 17065).

## 9. Provider side (verification)

- **Input:** the needs it can answer (the open ones, then those another provider answered that it may still verify,
  step 8), the provider's profile (what it operates, maintains, can verify, its declared methods), its files, the
  shared records; for each need, whether this provider's answer would count as verified (the trusted verifier list,
  step 8), which providers' would, what it would be recorded as for the verification fund (`contribution`;
  `your_answer_is_recorded_as` for the agent, with the fund's rule, step 8), and whether its result would be its own
  declaration about what it operates or maintains (`firstParty`; `your_result_is_first_party` for the agent, step 8).
- **Agent:** `orrery-verification`, three tasks:
  - "Recommend which open needs this verifier should answer, in order, and how": fit, value (whether its answer
    would count, `your_answer_counts`, said first when it would not; who needs it, band, how many others could answer,
    open chokepoints on the target), pressure (incidents), what is already published, effort estimated from the
    evidence requested, "not from a formula". Until asked, needs are listed by how many organizations ask, then the
    oldest;
  - "Write a concrete verification plan for need {id}": methods that give re-runnable evidence (fork tests,
    invariant fuzzing, on-chain reads at a fixed block, data-flow analysis, replay tests, operational review), a
    runnable scaffold, exit criteria;
  - "Draft its result for need {id} from its own files": scope, figures only as files state them, a bound only with
    method and inputs, `share` (each disclosed fact and the part of the question it answers) and `keep_private`
    (with why).
- **Code:** each shared fact cites a line of the provider's files with the exact words on it; the same source
  checker as the plans and the conversation ([`respond.py`](../app/server/orrery/respond.py) `source_checker`: the
  line exists, the quoted words are on it, or the record id is known) checks every source and evidence reference,
  sends what it cannot find back to the agent once, and the draft shows the provider what is still not found before
  it publishes ([`share.py`](../app/server/orrery/share.py) `sources_checked`). Then hashes of the private files
  cited (commitments), replacement by TLP (step 10), the verdict of step 8 kept with it, publication as a finding
  record that carries the verdict (counted or not, and why not; whether it is its provider's own declaration; the
  screens, the STIX and in-toto exports, the chokepoints and what the agents read show it), recorded in the provider's
  history under the signed-in person who published it (or claimed the need), with the verdict; the askers' agents
  re-assess (5b). Before it publishes, the provider sees whether its answer counts and whether it would be its own
  declaration; its button says **Publish result · counted** (with **· your declaration** for a first-party one) or
  **Publish result · not on the list**.
- **Output:** a published result, counted or not on the list, that says whether it is its provider's own
  declaration (first party); a counted one may carry a loss bound that step 5 can use.
- **Where verification runs.** Orrery runs no verification. A plan's steps and its scaffold are run by the provider in
  its own environment, or by the platform's sandbox where the platform offers one; the record of that run can then be
  cited as evidence of the result. In this version neither the plan nor the scaffold is run anywhere by Orrery, and
  the agent runs Orrery's plan with Orrery's tools only.

## 10. Sharing

- **Triggers:** a need about something the organization operates or maintains; its own incident; an alert on
  something it operates; a coordinated disclosure its team starts under an embargo it is the sending side of (step 18:
  the task names the embargo, its parties and its release, asks for no exploit detail beyond what the affected need to
  fix it and nothing every member may not read, and the draft is set to AMBER+STRICT, the only level an embargo holds;
  the team may still change it).
- **Agent:** `orrery-sharing`. Task by trigger, e.g. "{name} has an incident: … Prepare what other members should
  know now, so they can check and protect themselves", plus its profile, who each TLP reaches, the JSON shape. Skill:
  share what lets others act; keep private internal names, amounts, file contents, people, each with a reason;
  never a secret; facts only, each shared fact with the line of the organization's files (and the words on it) or
  the shared record it comes from.
- **Code:**
  - sources: checked as for a provider's result (step 9); what cannot be found goes back to the agent once, and the
    draft marks what is still not found before the team approves;
  - TLP: one of the five TLP 2.0 labels or refused; a stored invalid value counts as RED
    ([`tlp.py`](../app/server/orrery/tlp.py));
  - replacement before it leaves ([`pseudonymize.py`](../app/server/orrery/pseudonymize.py)): CLEAR/GREEN replace
    every kind; AMBER every kind but addresses; AMBER+STRICT/RED accounts, people, files, internal terms, secrets;
    secrets always masked. Orrery gives the organization's terms, its patterns and the mode of each kind; the platform's
    disclosure preparation replaces (the terms, the patterns, its recognizers and name detection; no language model).
    When the platform cannot prepare it (it lacks that feature, it cannot detect names or secrets now, it does not
    answer, no member can be acted for), nothing is shared: the preview says what failed and what to do, and
    publishing is refused; Orrery never replaces in its place, and a text the platform's answer leaves out refuses the
    share (never sent as written). In the local sample trial the preview is Orrery's own and checks only the terms you
    list, Orrery's patterns and common secret formats, not names.
    Preparing changes nothing on the platform, so while the platform says it is starting (before it serves, it answers
    every request as not ready while it applies its data steps; once it serves, it loads the detection pseudonymization
    uses, its name detection when installed), a preparation it answers so, or that does not answer in time (Orrery
    then checks the platform's health at once), is said on the organization's screens and in the log, with since when
    and what the platform does, and asked again five seconds later, until it answers, the platform no longer says it
    is starting, or five minutes are over; at any other time it is said as the platform not answering in time. A
    platform whose health answer says nothing of its start, though it reports a release Orrery runs on, is said once
    in the server's log: Orrery cannot tell then that it starts. A connect timeout is said as the platform out of
    reach (no connection within the time) and a pool timeout as Orrery not sending it (its own connections all in
    use); neither is asked again.
    An advisory published under an embargo (a coordinated disclosure, AMBER+STRICT, while the embargo is in force) is
    prepared with GREEN's replacements, since the embargo releases that very text to every member: the preview says
    it is held, until when, and to whom it goes first. The team sees the exact text that will leave, on the Share
    screen, and approves it there (the approval carries the digest of what it saw; without it, or with another, it is
    refused); the approval is recorded with the draft and in the history under the signed-in person, or, for a CLEAR
    or GREEN draft published without a click, under the team's rule and the person who switched it on. Approving a
    report or an advisory records the kind of contribution the approver chooses (step 8); the team's rule records
    sharing from its own risk analysis. The rule publishes only a draft every source of which was found; any other waits for a member, with why (in the history
    too); a publication of the rule that fails is settled as a member's is (ready again with why when nothing reached
    others, published when its record did), never turned into a failed draft. A published record whose recipients
    were not all told (a step after it reached the community failed, or a restart came between) says so where its
    publisher sees it (on its draft, or on a result posted directly in the provider's own results), with the attempts
    that failed and when the next comes, and is delivered again whole
    ([`delivery.py`](../app/server/orrery/delivery.py)): by itself while the server runs, after 1, 5, 15 and 60
    minutes, then no more; at once after a restart; and by a member at any time (**Tell its recipients now**). Each
    attempt goes to the organizations that depend on what it is about and that its audience includes at that
    attempt, as the recipients rule below decides; one told before is never told twice, one no longer entitled is
    never told, and whom it told stays in Orrery's own copy, in no view. Each record is marked delivered once they
    all were. A draft is set aside only before it is published; one set aside while drafted stays
    aside;
  - recipients ([`commons.py`](../app/server/orrery/commons.py) `audience_policy`, reading the relationships
    registry, step 16): as shipped, CLEAR/GREEN every member; AMBER the organizations concerned (dependents of the
    target, askers, the answering provider, named recipients, the publisher: an organization found to depend on a
    target receives AMBER answers about it without being counted among those who asked); AMBER+STRICT/RED named
    recipients only;
    and the parties of the relationships an administrator adds (a supervisor, an audit engagement), in their
    direction, while they are valid; the advisory published under an embargo (marked with its id) reaches its parties
    and the organizations named as its recipients first, and every member as GREEN at its release; nothing else is
    carried or released by the embargo. The draft's task says whom each TLP reaches from the same records
    (`relationships.reach_text`), and so does the screen.
- **Output:** a shared record on the platform for those recipients; their agents re-assess (5b).

## 11. Incident response

- **Triggers:** a live watch alert ([`watch.py`](../app/server/orrery/watch.py): contact with a listed address;
  a flow touching the organization's own addresses; an outflow from a dependency above $5M in one block and above 8×
  its baseline and 3× its peak, after 20 blocks of warm-up), a fast-path match (step 4), a shared record, a drill,
  the team.
- **Agent:** `orrery-response`, two tasks ([`respond.py`](../app/server/orrery/respond.py)):
  - "List the response controls {name} can execute in an incident, from its own files": each with where, as whom,
    the exact operation, how to check, approval, time to effect, undo, what it breaks, `path:line`; "never invent
    one". Private to the organization;
  - "Incident for {name}: {title} {detail} Event data: … Decide now": act now or watch, ordered steps, what not to
    do yet.
- **Code:** a plan that says act-now or watch without actions, or actions without a basis, is sent back to the
  agent. A step that runs a control runs only when a member approves it: the approval shows who may run it and the
  sign-off it needs, as the control's files state them, each with its sources ([`respond.py`](../app/server/orrery/respond.py)
  `signoff`); a sign-off that names more than one person ("2 of 3 Safe signers", "four eyes", two named roles), or
  a step run as several (its "as"), is shown as what one click cannot give, and one no file states is shown as such
  (the number of people is read from those words by code). It also says whether one of the approver's groups in the
  organization (as their sign-in's token gives them) is named in who may run it or the sign-off, and when Orrery
  cannot tell. The approver confirms the
  sign-off is obtained; the step keeps the approver (the signed-in person) and what they confirmed, and is prepared
  once: what would run (the Safe transaction, the command), recorded as prepared, not executed (Orrery is not
  connected to the organization's systems, [`respond.py`](../app/server/orrery/respond.py) `execute`). A plan that
  could not be decided says why on the incident
  (**NO PLAN YET**). When the reason passes by itself (the platform did not answer or ended the turn without an answer,
  its shared records were not published yet, the organization's work no person starts is stopped, the server
  stopped while deciding), it is decided again after 1, 2, 5, 10 and 15 minutes (while that work is stopped, once
  its service identity acts again) ([`first_line.py`](../app/server/orrery/first_line.py)
  `RETRY_AFTER`), each time said with when; a refusal the platform gives (step 1) or a fault in Orrery is not, and the
  team decides it again or resolves it.
- **Output:** the ordered plan, a CACAO playbook export, and a sharing draft (step 10).

## 12. Conversation

- **Agent:** `orrery-chat`. Task: "{who} asks: {message}" with the answer shape and the language of the question;
  context: today's date and the conversation so far. Skill: an open incident first, then the stored analysis; check
  before claiming; keep the four states apart; quote each act-by as given and never give a time frame of its own.
  A question about one finding uses `orrery-triage`: "A reviewer of {name} asks about one finding … answer from the
  files and the shared records".
- **Code:** citations are checked (lines exist, quoted words are on them, ids exist); anything that reaches others
  or runs in the organization's systems is prepared for a member's approval, never done by the agent
  ([`agent_actions.py`](../app/server/orrery/agent_actions.py)). What reaches others (publishing a share,
  disclosing a need, claiming a need, publishing a result) is approved in its review on the Share screen, which the
  answer opens on that exact draft, chokepoint or need: the approval must name the same target as the prepared
  action and carry what the approver saw and chose there (the preview's digest; the need's TLP with the digest of its
  text as the platform prepared it for that TLP, its band and anonymity; the result as reviewed), or nothing runs and it
  stays waiting (`reviewed`). The agent's change of the profile is kept as a draft the team saves in Profile (saving
  publishes the directory entry to every member); it keeps the team's switch, and adds to the confidential terms but
  never takes one away. What it is about stays the prepared
  action's own; how it leaves is the approver's. A step of a plan is approved under the answer and shows its
  sign-off as on the incident. Any of them can be declined under the answer. What the agent does at once (a review
  decision, a drill) is recorded under the person who asked it, through the agent; what it prepared, under the
  person who approved or declined it. The two screens keep their own conversations: Use's on the organization's own
  defense, Share's on its provider side.

## 13. Standards view and exports (code only)

- **Ladder** ([`ladder.py`](../app/server/orrery/ladder.py)): six rungs per finding (public record, supplier
  statement, your configuration, your exposure, value and controls, your answer in standard form, above the
  standards), each present, absent or generated, with what it rests on.
- **Standards map** ([`standards_map.py`](../app/server/orrery/standards_map.py)): fixed rows per standard and the
  candidate standards, each linked to the organization's own records.
- **Exports** ([`exports.py`](../app/server/orrery/exports.py)): CSAF VEX, STIX 2.1, in-toto, CACAO; `x_orrery_*`
  properties where a standard has no field.

## 14. Head-to-head evaluation

- **Input:** fixed scenarios with criteria written before any run ([`race.py`](../app/server/orrery/race.py)).
- **Start (code):** a live run calls paid models (two agent turns, four judge calls), so it starts only through the
  administration screens (the deployment's operator's, step 17), naming the model the screen
  showed: it runs on the starter's own model (else the pinned one), and a start naming another model than a run would
  use now is refused. Before it, the screen shows that model, the ceiling of every call (the evaluation's iterations and
  output tokens) and an estimate from the scenario's recorded runs (`race.estimates`: the median, lowest and highest
  tokens of the two agent turns and the minutes until judged, from runs on that model when there are any, else from
  runs on other models, said so; and the judge's tokens when every run used recorded them, which each run does from
  this release on, and otherwise says they are not counted). One run at a time, within the
  daily quota; each start goes to Orrery's history (step 15) with the model and the estimate shown.
  A scenario's own shared results count as verified in its community (`race.SCENARIO_VERIFIED`).
- **Both arms:** the platform's agent, the same message with the files inlined, the same model and web tools. The
  Orrery arm adds its tools, the platform's shared records and its skill
  (`orrery-triage`, or `orrery-response` for incident scenarios).
- **Judge:** one model call ([`evaluate.py`](../app/core/risk_triage/evaluate.py)): "grade a security triage answer
  against fixed ground-truth criteria. Be strict and literal", returning found, rank, rated high, triggered.
- **Code:** a critical item or chokepoint passes when found; a downgrade when found and not rated high; a trap when
  not triggered. Counted separately for criteria the files alone can meet and those that need the shared records.
  One more model call attributes each met criterion to the information retrieved
  ([`evidence.py`](../app/server/orrery/evidence.py)); sources are classified by a fixed table.

## 15. Who decided, and when (code only)

- **Who:** every review, execution, publication, disclosure and claim is recorded under the signed-in person as
  their session holds them: their platform subject and the name the sign-in service gave
  ([`access.py`](../app/server/orrery/access.py) `person`). A name the screen sends is never recorded; a request
  without a signed-in person records nothing and is refused.
- **History** ([`history.py`](../app/server/orrery/history.py)): each organization's decisions are appended to
  `history.jsonl` in its folder, one entry per line, never rewritten:
  - per finding, followed by its record and component (its id changes between analyses): the state and priority
    each analysis or targeted triage gave it (by the agent, with its model), each review and each review cleared (by
    the person), each act-by change (by the act-by rules), and when an analysis no longer reports it;
  - per approval: a step approved and prepared, not executed (with the sign-off confirmed), an incident reported,
    decided again or resolved, a
    share drafted, its TLP set, published or set aside (and a draft the rule left for a member, with why), a need
    disclosed (with the digest of what was disclosed) or claimed, a result published, an action the agent prepared and
    who approved or declined it, a change of the profile the agent proposed, the profile saved (it publishes the
    directory entry), and the rule that publishes GREEN items without a click switched on or off;
  - what the deployment's operator publishes for everyone (a shared report or a standard document), each change of
    the three registries (a relationship and each of its links granted or withdrawn, a source, a trusted verifier),
    each head-to-head run started (with the model and the estimate shown), and each contribution to the verification
    fund reviewed (its kind, quarter and why) and each of its quarters closed (step 8) go to the platform's own
    `history.jsonl` in Orrery's data directory, with who made it and what the record was before;
  - a receipt acknowledged (step 16) goes to the receiving organization's history, under the signed-in person;
  - the roles' work (step 18): each read of an institution's evidence by its auditor goes to that institution's
    history (who, acting for whom, under which engagement), and an advisory asked for under an embargo, a detector
    scored and a note on a candidate standard passed on or withdrawn to the organization's own; each export of the
    standards input report, and each of the demo's relationships and trusted verifier entries taken up from
    `samples.yaml` (by Orrery, as the demo's, with whose sign-in listed the sample organizations; a trusted verifier
    entry approved by the demo's operator account; only where the demo setup ran), to the platform's.
- **Current state:** each finding's review now is its last review entry, unless that cleared it; the stored
  analysis shows the agent's last state and priority with that review over it, so clearing a review shows the
  agent's again.
- **Output:** **History** on each finding, incident, share draft and need, newest first.

## 16. Relationships and sources as data (code only)

- **Input:** two of the registries the deployment's operator keeps on the administration screen (an administration
  function, never an agent's tool; step 17): the relationships shared records flow along and the sources Orrery
  reads, each a JSON file in Orrery's data directory, made the first time from what Orrery ships
  (`app/data/relationships.yaml`, `app/data/sources.yaml`).
- **Relationships** ([`relationships.py`](../app/server/orrery/relationships.py)): each record names what the parties
  are to each other, who may create its links (the parties, an administrator, the analysis), the TLP levels that
  flow along it and in which direction, the targets it is about, its validity (start, end, or an embargo's release
  time) and whether receipt must be acknowledged. The shipped records are derived, their parties computed from
  Orrery's data: every member (CLEAR, GREEN), the organizations that depend on a record's target (up to AMBER), the
  askers of the need a result answers, the providers that cover a need's target, a publisher's named recipients
  (every level); they can be narrowed, not removed. An administrator adds relationships that list their parties
  (each link with who granted it and when); one whose links the parties create is forward only (a party sends its
  own records along it, never draws another's) and takes a link from an administrator of the organization on its
  sending side, as the platform says at that request (refused when it cannot be asked). A relationship that lists its parties may also **grant** its to-party
  something to read of its from-party while it is in force: `evidence` (the from-party's evidence on record as a gap
  view, an audit engagement; it must have a `valid_until`) or `aggregates` (de-identified figures across the
  from-parties of its links, a supervisor's); forward only, never on an embargo or a derived relationship (step 18).
- **Code:** for each record, `Policy.decide` gives the TLP in effect (the advisory an embargo's from-party published
  under it, marked with the embargo's id, AMBER+STRICT and published between the embargo's start and its release, is
  GREEN from the release), the members it reaches and along which relationships, and who must acknowledge it.
  Guarantees, whatever the records say (a record that would break one is refused): the publisher always reads its own
  record; AMBER and above never reach every member; AMBER+STRICT and RED reach only named parties; an embargo is
  forward, names the targets it is about, and carries and releases only the advisory published under it, only
  AMBER+STRICT, only to GREEN (never another record of its from-party, a result answering another's need, or what
  another party published); a relationship whose links the parties create is forward; an anonymous asker is never a
  relationship's sending side; a party that is not a member receives nothing. When a relationship
  starts, ends or releases, the shared records are published again by themselves. After each publication every use
  is appended to `uses.jsonl`: a record reaching a member (with the relationships that carry it), no longer reaching
  it, a receipt acknowledged (by whom).
- **Sources** ([`feeds.py`](../app/server/orrery/feeds.py)): each record names the source's URL, the format it is
  read as, its interval and why, whether it answers conditional requests, its terms of use, which members it
  concerns (all, or a list: its records reach them alone), the least TLP of its items, whether it is on, and the
  setting that holds its credential (named, never the credential itself). A record that is not
  complete or not safe is refused (an address with credentials or on Orrery's own machine, a credential in a header,
  a setting the format would ignore, a second EPSS or OSV source on). A source turned off gives its items no more,
  and the records drawn from them are withdrawn at the next publication. A change of a source's record applies to its
  items at once: they are read again from the copy on disk as the record now says (its TLP, whom it concerns), before
  the publication the change asks for, not at the source's next change.
- **Agent:** none.
- **Output:** who receives each shared record (step 10), whom each TLP reaches as the screens and the drafts' tasks
  say it, the receipts each organization owes and how many acknowledged what it published (never who), the sources
  read (step 3), and Orrery's history of every change.

## 17. The deployment's operator and the trusted verifier list (code only)

- **Who operates the deployment** ([`identity.py`](../app/server/orrery/identity.py) `operator_of`,
  [`access.py`](../app/server/orrery/access.py)): a member of the one top-level group that the deployment's
  configuration names as its operators' group (a default name applies while none is set; none when it is set empty),
  read from the person's access token (groups arrive there as full paths; an organization's own groups, which its
  administrators manage, arrive under the organization and never count; a platform administrator makes the group and
  its members), or else a platform administrator as the platform says for that token (the platform's own rule, which
  Orrery does not copy). A value that is not a one-segment group path, or that names a built-in administrators' or
  members' group, stops the server with why. Each request of the operator's is checked against the person's current
  token, refreshed when it expires, not only the token of their sign-in; when the sign-in service or the platform
  cannot be asked, it is refused with why. Every other request checks the sign-in the same way (the person's grant
  still acts as the sign-in service holds it at the token's refresh), the reads of what Orrery keeps for the
  organization included, and so does an open live stream at each event and keep-alive.
  Whether a person administers the organization they act for, and their groups in it (which a plan step's sign-off is
  checked against), are the platform's answer for their token too, never read from the token here.
  None of this exists in the local sample trial, which has no organization accounts and no operator.
- **What only the operator does:** the administration functions (reading as well as changing): the
  organizations in the community with their roles, the relationships, the sources, the trusted verifier list, the
  head-to-head runs (step 14), de-identified figures across the community and the standards input report (step 18),
  the verification fund's review of contributions and the closing of its quarters (step 8), and Orrery's
  history; and publishing shared reports and standard documents for everyone. No agent's tool reaches any of it (the agents' tools call the
  organizations' own handlers; a test checks none is an administration route).
- **Audit:** every change is checked first (a record that is refused changes nothing, and the answer says why) and
  appended to Orrery's history (step 15) under the signed-in person, with what the record was before.
- **The trusted verifier list** ([`trusted.py`](../app/server/orrery/trusted.py)): Membership lets an organization
  disclose needs and publish results; the trusted verifier list is an additional recognition, per target, of whose
  results the community counts ([VERIFICATION-TERMS.md](VERIFICATION-TERMS.md)). The third registry
  (`registry/verifiers.json`, empty as shipped, so that every result is then not on the list; in the demo, the
  sample's entry for Ashgrove Settlement, approved by the demo's operator account and named so,
  [`samples.py`](../app/server/orrery/samples.py) `seed_verifiers`), one entry per provider: its organization, the
  targets its results count for, `since` (the approval time when not given) and optionally `until`, and what the
  approval rests on: its kind (the community's own review of the member, or an external accreditation or certificate
  with its register and number) and its scope (requirement or standard, object, method, level). Who approved it and
  when are the server's to set,
  from the signed-in operator; a change is a new approval. Refused: an organization that is not a member, no targets, a
  target Orrery does not know (a dependency on the globe, one a provider covers or a need is about), no basis, an
  `until` before `since`, a field an entry does not have. Every member reads the list (who can answer what, since when,
  on what basis; not who approved it), and the verifier directory the agents read carries it; a change publishes that
  directory again and the members' screens read it again.
- **Output:** whose results count as verified (step 8), and so are verification contributions; the platform's history
  of every change.

## 18. What each role reads beyond its own

- **Input:** the relationships in force that grant something (step 16), the organizations' stored analysis, controls,
  incidents and history, the shared records each may read, the criteria catalogues (`app/data/criteria/`), and the
  detectors and benches in an organization's own files.
- **Audit gap view (code, [`audit.py`](../app/server/orrery/audit.py)):** an organization reads its own evidence on
  record, or an institution's when a relationship in force grants it `evidence` from that institution; anything else
  is refused with why (no engagement; not started; ended). The evidence is kinds Orrery keeps (an inventory,
  suppliers, chokepoints with their loss bounds, findings on advisories and on other records, the shared records
  they rest on, reviews, response controls with a stated sign-off, incidents with a plan, steps approved (prepared,
  not executed), what was
  published, needs disclosed, receipts acknowledged, the history), each as a count, a line of counts and the date it
  last changed: never the institution's files or the text of its findings. Each control of a catalogue
  ([`criteria.py`](../app/server/orrery/criteria.py): NIST CSF 2.0 quoted as published; ISO/IEC 27001:2022 and the
  FISC guidelines by identifier with titles in Orrery's words) lists the kinds bearing on it (Orrery's mapping): **on
  record** when every one is, **partly**, **none on record**, or **outside** when none is a kind Orrery keeps. An
  auditor's read is appended to the institution's history (once an hour per person and engagement).
- **Agent (`orrery-audit`):** "{auditor} audits an institution under the audit engagement {name}, in force until …
  Draft the evidence requests for these gaps, the ones to examine first first", with the counts by kind and the
  controls with nothing or part on record; the institution is not named (what leaves for the model provider is what
  the requests need). Code sends back a request about a control that is not such a gap (once), and lists one still
  wrong as left out.
- **Supervision (code, [`supervision.py`](../app/server/orrery/supervision.py)):** the institutions are the
  from-parties of the supervisor's links of a relationship in force that grants it `aggregates`; their reports and
  advisories it may read (as any route shows a need-to-know record: once the platform shares it; one not shared yet is
  counted, not shown), grouped by the service they are about.
- **Agent (`orrery-supervision`):** "{supervisor} supervises {n} institutions in this community (named here by
  number) … Consolidate them: what is common across institutions, what is systemic, and what to ask or require of the
  institutions concerned", with the groups: each institution as "Institution n" and each report as "Rn" (a report's
  id names its publisher), with its title and summary as published. An observation must name reports of the groups
  given; one that does not is sent back once, then left out. The answer is read back to the names and records for the
  supervisor's screen.
- **Figures (code, [`aggregates.py`](../app/server/orrery/aggregates.py)):** counts of organizations only, across a
  supervisor's institutions or, for the deployment's operator, the whole community: how many depend on each service,
  carry a chokepoint on it that no verified result bounds, have a confirmed or assumed P1 or P2 finding on the same
  record (named only when every member may read it, or a public advisory), had an incident in a month (by how it
  started), published a report in a month. A count is shown only when at least the threshold have it and at least the
  threshold do not (a minimum set in the deployment's configuration, 3 unless set higher; a lower value stops the server): the reader knows the
  organizations the set holds, so a count of all of them, or all but a few, would say what each has. No figure at all
  across fewer organizations than twice the threshold; how many cells were left out is said.
- **Detectors (code, [`detectors.py`](../app/server/orrery/detectors.py)):** a detector is a declarative rule in an
  organization's files (`"orrery_detector": 1`; the kind there is today, `outflow`, is the live watch's abnormal-outflow
  rule with its own parameters), never code; a bench is labelled episodes of per-block outflow. Scoring runs the
  detector and Orrery's live rule (`detectors.LIVE`, the very function the live watch calls) on each episode: an
  incident is detected by the first alarm at or after its onset (blocks from onset), an alarm before the onset or in
  a quiet episode is a false alarm. The bench's labels are taken as given.
- **Standards input report (code, [`standards_input.py`](../app/server/orrery/standards_input.py)), the operator's:**
  per row of the standards map, the shared records that carried what the row accounts for (`SHARED_CONTENT`), month
  by month (`YYYY-MM`, from the record's date, else when it was fetched; a date with no month, such as `2024` or
  `unknown` on an uploaded report, is counted as undated (shown as "date unknown"), never as a month made of part of it);
  members' records only when at least the threshold of members published them in that row and month, otherwise
  left out and counted. Examples of what no standard could carry come from records every member reads, as
  published (prepared by their publisher), without publisher or record id. Members' notes on candidates: each member
  writes its own; the platform prepares it for TLP:GREEN with the member's terms and its own name replaced (refused when it
  cannot, step 10), the member sees it so and saves exactly that (the digest of what it saw), and the report carries
  the prepared text and its month only.
- **Output:** the gap view and the evidence requests (kept with the auditor), the consolidation (kept with the
  supervisor), scores and exported detectors (kept with the researcher), the figures and the standards input report,
  exported as a [Standards Input Report](standards-input-report/README.md) (JSON, draft 0.1) or as Markdown.
  Orrery records each download in **Administration → History**.
