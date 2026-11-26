# Quillon Systems — policy engine (sample)

> Fictional sample. Quillon Systems, its product, releases, customers and people are
> invented for the Orrery demo. Public names (Safe, MPC custody, npm, CycloneDX) refer to
> public software and formats; nothing here is a statement about their projects or operators.

Quillon develops and maintains the **Quillon policy engine** (`policy-engine/`), which
institutions put in front of their MPC custody and Safe signers: every withdrawal request is
checked against the institution's policy (allow lists, limits, approvals, time locks) before
a signer sees it. Banks and payment firms in the community run it in their own systems.

## What others depend on us for

- The policy engine's decision on each withdrawal: a request it wrongly allows reaches the
  signers (`policy-engine/src/evaluate.ts`).
- Timely notice of flaws in the engine and in what it ships, as advisories and VEX for each
  release (`docs/security.md`, `vex/`).

## What we can answer from our own records

- Whether a given policy, as an institution configured it, blocks a given withdrawal pattern:
  we replay it against the engine's evaluator with our test harness (`docs/security.md`).
- Which releases are affected by a published vulnerability in a dependency, with a VEX
  statement for each (`vex/policy-engine-3.2.vex.json`).

## What we cannot answer

- Anything about a custody provider's or Safe's own systems: the engine only decides what
  reaches them.
- How an institution configured its policy, unless it shares that configuration with us.
