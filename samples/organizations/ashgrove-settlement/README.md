# Ashgrove Settlement — repository (sample)

> Fictional sample. Ashgrove Settlement, its hosted facilitator, its numbers,
> incidents and people are invented for the Orrery demo. Public package names
> (`x402`, `x402-express`) and the Across SpokePool name refer to public software;
> nothing here is a statement about those projects or their operators.

Ashgrove does two things that member institutions depend on:

1. **We operate a hosted x402 facilitator** at `https://facilitator.ashgrove.example`
   (`facilitator/`). Merchants point their x402 middleware at it to verify and settle
   payments on Base. The service code, its settlement limits and its operating records
   are private to us; they are in this repository so Orrery can match them against the
   information needs institutions disclose.
2. **We maintain fork-test harnesses** for bridge integrations (`harness/across/`),
   used in paid reviews of how institutions rebalance through Across.

## What we can answer from our own records

- How `/settle` can fail after `/verify` succeeded **on our facilitator**, how often it
  did, and what bounds the loss (see `facilitator/src/settle.ts`,
  `facilitator/config/settlement.yaml`, `ops/sla.md`, `ops/incidents/`).
- Whether a given Across route's deposit/fill behaviour matches an institution's
  assumptions, by replaying it on a fork (harness only; no results are published yet).

## What we cannot answer

- Anything about facilitators we do not operate (for example `x402.org/facilitator`):
  our records cover our own deployment only.
