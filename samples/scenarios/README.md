# Head-to-head scenarios

Fixed scenarios for the head-to-head view: a plain agent and Orrery get the same
files and the same model, start at the same time, and are scored by the same judge
against criteria written before any run.

| Scenario | Organization (fictional) | What it tests | Status |
|---|---|---|---|
| `calder-payout-api` | Calder Trust | a payout API credential used from an unknown network; queued releases, stablecoin cool-off, recall by rail | **held out**: written and reviewed independently of the method, fixed before any run |
| `marlow-feed-anomaly` | Marlow Remit | conversions at off-market rates from a manipulated weekend price feed; open quotes, withdrawals, evidence that rolls off | **held out** |
| `tessaly-tainted-deposits` | Tessaly Exchange | stolen funds from a theft elsewhere arriving as deposits; pending withdrawals, screening gaps | **held out** |
| `kairos-now` | Kairos Pay | an alert, minutes to act: the first executable actions, in order, with checks | development: criteria fixed before the first run; same author as the method; one criterion needs the shared incident report |
| `kairos-week` | Kairos Pay | the full triage: what to fix this week, what to rule out | development sample: the method was tuned on it |
| `vantmoor-scanner` | Vantmoor Clearing | a scanner reports many advisories; which apply to this code | development: criteria fixed before the first run; the agent was built while running it |
| `pellridge-loss` | Pellridge Custody | "how much can we lose?" when no verified bound exists | development: criteria fixed before the first run; same author as the skill |
| `pellridge-shared` | Pellridge Custody | the same question after a verifier shared a bound | development; tests access to shared, verified information, not reasoning |

`vantmoor-scanner` and the two Pellridge scenarios were held out for the first version of Orrery (a fixed pipeline, method
`eabd413084`). Orrery is now an agent with a skill; it was developed while running these
scenarios, so they are development scenarios for it. The formal comparison is the three
held-out incident scenarios above.

The three held-out scenarios were each written by a separate author agent and checked by a separate reviewer agent, both told not to open the method (skills, agent code, server, UI, records, development scenarios). Each criterion says what it needs: `files` (the organization's files alone) or `shared` (only with the shared record). Each review is in the scenario's `REVIEW.md`.

Both conditions start a fresh session with the same agent, prompt, inlined files, model and web tools.
The Orrery condition adds what Orrery is:

- it runs as the scenario's community member, and reads the shared records from the
  sources and its scenario's own records (a scenario is a community of its own: it does
  not see what members of the demo's live community publish);
- the configured backend provides shared search and provenance tools for the run;
- its prompt says where that information is, and Orrery's skill (`orrery-response` for an
  incident, `orrery-triage` otherwise) is appended as guidance. Nothing limits what it may
  do or answer.

An incident scenario (`mode: incident`) starts at an alert, which both conditions get as
the same message.

Rules:

- `ground-truth.yaml` is never given to a condition under test.
- The judge is a model; every verdict is stored with its reason so a person can check it.
- Each run stores the full event log, both answers and the verdicts under
  `race/` in Orrery's data directory (`ORRERY_DATA_DIR`; an existing `demo/.data`, else `.data`). A replay of a stored run is labelled as a recording.
- Each run records the method version, the inputs hash and a fingerprint of the shared
  records its member could read.
- Record any changes to the method after held-out runs before running a scenario
  again. Otherwise held-out results become tuned results.

All organizations, the Corvane bridge and the shared record in `pellridge-shared`
are fictional. Package versions and advisories are real (OSV.dev).
