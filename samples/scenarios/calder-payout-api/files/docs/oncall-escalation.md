# On-call and escalation

Owner: Payments Operations. Rota published 2026-09-25.

## Week 40: Monday 2026-09-28 06:00 to Monday 2026-10-05 06:00

| Rota | Person | Phone | Access relevant to payments |
|---|---|---|---|
| PayOps primary | R. Okafor | +44 20 7946 0412 | Lumbrook Operator (via `lb-operators`); `coin-operator`; Keyhold requester |
| PayOps secondary | T. Brandt | +44 20 7946 0413 | Same as primary |
| SecOps | D. Lindqvist | +44 20 7946 0420 | Ebbmark SIEM; Keyhold break-glass approver |
| SRE | M. Taveira | +44 20 7946 0431 | kubectl prod-a and prod-b; `payments-secrets-admin` |
| Duty manager | H. Quayle | +44 20 7946 0400 | Incident decisions, communications, regulator |

Page acknowledgement target: 5 minutes. The SIEM pages through the pager services
`PayOps-Primary`, `SecOps` and `SRE`.

## People not on call

| Group | People | Reachability at weekends |
|---|---|---|
| Treasury Approvers (Lumbrook Approver; `coin-approver`) | A. Ferreira, J. Holm, K. Mensah | No weekend rota. The duty manager calls the phone tree. Past weekend incidents took 30 to 90 minutes to reach two Approvers. |
| Lumbrook Admins | E. Varga (Head of Payments Operations), S. Achterberg (IT Security Lead) | Best effort. E. Varga: +44 20 7946 0402. S. Achterberg: through the duty manager. |
| Head of Security | N. Osei | Through the duty manager. |

## Escalation

- SEV1 payments: the SIEM pages PayOps primary and SecOps. PayOps primary is IC until the
  duty manager joins.
- Lumbrook Admin action needed and no Admin answers within 5 minutes: use the break-glass
  account (`docs/access/iam-and-service-accounts.md`).
- Lifting a Lumbrook release hold: Head of Payments Operations or delegate
  (`docs/policy/payout-approval-policy.md`).
- Lumbrook Support P1: `vendor/lumbrook/rails-recall-support.md`. Lumbrook only accepts P1
  calls from a registered Admin contact.
