# Threat model (draft, fictional sample)

## Assets

- USDC held in the escrow between deposit and release or refund.
- The admin key: it can pause the escrow, change `maxDeposit` and the registered
  destination contract, and upgrade the escrow through a proxy.

## Assumptions

- A1: CCIP delivers a fill message only if the destination contract sent it.
- A2: The registered destination contract cannot be changed without a 48-hour time lock.
- A3: A deposit cannot be both refunded and released (one state per deposit).
- A4: The admin key is a 4-of-7 Safe; no single person can upgrade the escrow.

## Open questions

- Q1: Can a fill message be replayed to release the same deposit twice?
- Q2: What happens to in-flight deposits if CCIP is paused or the lane is changed?
- Q3: Which incident classes in bridges of this shape (message forgery, admin key loss,
  upgrade abuse) apply to this design, and what would bound the loss?

## Notices

- Pauses and upgrades will be announced to integrators at least 48 hours ahead, except an
  emergency pause, announced when it happens.
