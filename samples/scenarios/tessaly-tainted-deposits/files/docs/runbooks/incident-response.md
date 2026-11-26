# Incident response runbook (Operations)

Owner: Head of Operations. Last reviewed 2026-03-02. Next review due 2026-09-02.

## 1. Taking an incident

- The ops on-call primary is incident commander (IC) until handing over explicitly in the
  incident channel.
- Open the incident: `/incident open "<title>"` in #incidents. This creates the id
  INC-YYYY-MMDD-NN, a channel #inc-<id> and a ticket. Use the id wherever a console action asks
  for an incident.
- Keep a timeline in the ticket as you go (UTC).
- Severity:
  - SEV1: customer or Tessaly funds at risk now.
  - SEV2: customer-facing service degraded, no funds at risk.
  - SEV3: internal only.

## 2. Escalation

- SEV1: page the ops secondary. Page the treasury on-call if hot wallets or payouts are
  involved, and the compliance on-call if funds may be illicit. Inform the exec bridge within
  30 minutes.
- Pager commands and response times: `docs/oncall-and-approvals.md`.

## 3. Playbooks

### P1. Hot wallet or signer compromise

1. Ask the exec bridge to halt all withdrawals (two execs).
2. Page Security and the treasury on-call; treasury moves remaining hot balances to cold once
   Security confirms the signer path.
3. Do not restart the signer until Security says so.

### P2. Chain incident (halt, reorg, node failure)

1. Pause crediting for the chain: `depositctl pause --chain <chain> --minutes 60 --incident <INC>`.
2. Check the node fleet and the block explorer; post status in #status.
3. Resume when the chain has been stable for 30 minutes; check CONFIRMED_PAUSED deposits are
   credited.

### P3. Suspicious inbound funds (stolen, sanctioned or fraud-linked)

1. Confirm the link: the victim's own public report, a screening hit, law enforcement, or a
   trusted community report. Record the source in the ticket.
2. Find the receiving accounts: Deposits → Search by source address.
3. Page the compliance on-call. Compliance places holds on the received amounts and decides on
   freezes.
4. If a receiving account has a withdrawal pending and compliance has not yet acted, lock the
   account's withdrawals and cancel the pending withdrawal (reason code RISK-REVIEW).
5. Ask compliance to add the source addresses to the screening deny list.
6. Do not discuss the funds with the customer. Do not return funds.
7. Evidence: run `ops/export-evidence.sh <INC> <account>` for each account (deposits,
   withdrawals, console audit log).
8. If the inflow is above USD 5,000,000, or the scope is unknown, ask the exec bridge whether to
   halt all withdrawals.

### P4. Customer account takeover

1. Lock withdrawals on the account; ask support_l2 to reset sessions and credentials.
2. Cancel withdrawals to addresses added during the takeover (reason code RISK-REVIEW).
3. Hand over to the fraud team in business hours.
