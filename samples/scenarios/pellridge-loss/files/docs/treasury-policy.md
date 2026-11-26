# Treasury policy (extract)

Approved by the Treasury Committee on 2026-07-14. Reviewed quarterly.

## Wallet tiers

| Tier | Custody | Limit |
|---|---|---|
| Cold | MPC, 3 of 5 key shares, two in separate HSM regions | no limit |
| Warm | MPC, 2 of 3 | USD 20,000,000 |
| Hot (bridge relay) | MPC, 2 of 3, policy engine co-signs | USD 1,500,000 balance |

## Corvane bridge

- Client transfers to the Corvane L2 go through the Corvane bridge only.
- **In-transit cap: USD 12,000,000 per calendar day (UTC)**, all client accounts together.
- **Single transfer cap: USD 2,500,000.**
- A transfer counts as in transit from the deposit on Ethereum until the mint on Corvane
  is observed (typically 15–20 minutes).
- The relay refuses transfers above either cap. Exceptions need two Treasury Committee
  members and are logged.

## Incident handling

- Bridge incidents are handled under the operational-resilience runbook. Client
  notification within 24 hours.
- Pellridge has no insurance policy of its own covering bridge failure.
