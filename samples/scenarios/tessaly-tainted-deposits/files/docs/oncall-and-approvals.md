# On-call and approvals

Operations. Updated 2026-09-16.

Business hours: Monday to Friday, 08:00–18:00 UTC. In business hours Compliance and Treasury
are in the office and respond within about 10 minutes. Outside business hours (weekday nights,
weekends, holidays) the rotations below apply.

## Rotations

| Rotation | Hours | Paged with | Acknowledges within | Console role |
|---|---|---|---|---|
| Ops primary | 24/7 | `beacon page ops-oncall` | 5 min | ops_oncall (granted for the shift through grp-ops-oncall) |
| Ops secondary | 24/7 | `beacon page ops-secondary` | 15 min | ops_oncall |
| Compliance on-call (analyst) | outside business hours | `beacon page compliance-oncall` | 30 min | compliance_analyst |
| Compliance Officer or Deputy | outside business hours | phoned by the compliance on-call | approvals: plan for 30–60 min after the analyst asks | compliance_officer |
| Treasury on-call | outside business hours | `beacon page treasury-oncall` | 30 min | treasury_ops |
| Exec bridge (CEO, COO, CTO, Head of Operations) | 24/7 | `beacon page exec-bridge` | 15–45 min at night and weekends | exec, head_of_ops |

The names of this week's people are in Beacon, not here.

## Who can do what, and how long it takes outside business hours

| Action | Done by | Second person needed | Realistic time |
|---|---|---|---|
| Withdrawal lock (up to 72 h), cancel a pending withdrawal or payout, local deny list entry (INCIDENT, up to 72 h), crediting pause (up to 60 min, renewable once), send a deposit to review | ops on-call | none | minutes |
| Compliance hold, account freeze | compliance analyst | Compliance Officer or Deputy | 30 min to reach the analyst, then 30–60 min for the approval |
| Hold or rebuild a payout batch | treasury on-call | none | 30 min to acknowledge |
| Recall a transmitted payout | treasury on-call with Calderbank | the beneficiary bank must agree | not guaranteed |
| Crediting pause beyond 120 min | Head of Operations | none | through the exec bridge |
| Halt all withdrawals | two of CEO, COO, CTO | yes (two execs) | 15–45 min |
| Return of held funds | Treasury | Compliance Officer and General Counsel | days |

## Access notes

- The ops on-call uses the ledger console in the browser and the CLIs on
  ops-bastion.tessaly.internal (SSO and hardware key). The ops_oncall role is active from the
  start of the shift. If the primary cannot sign in, the secondary acts.
- Treasury and Compliance work from the ledger console; Compliance approvals arrive as a link in
  the officer's phone app.
- Calderbank's weekend operations desk and the payout recall form are in the Treasury contacts
  sheet (`vault://treasury/contacts`), readable by treasury_ops only.
