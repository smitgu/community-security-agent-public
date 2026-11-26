# Wrenfield Lab — security research (sample)

> Fictional sample. Wrenfield Lab, its findings, its detectors and its people are invented
> for the Orrery demo. The Quillon policy engine is the demo's own fictional sample; public
> names (Safe, MPC custody) refer to public software and services, and nothing here is a
> statement about their projects or operators.

Wrenfield finds vulnerabilities in the software institutions depend on, builds detection
for attacks on what they run, and designs safer architectures.

## What we look at first

- A finding we disclose in coordination: to the vendor and the affected parties first,
  under an embargo, and to every member at its release (`disclosure/policy.md`,
  `findings/WL-2026-007.md`).
- How well a detector we build would have caught past attacks, on a labelled bench
  (`detectors/fast-drain.json`, `bench/bridge-outflows.json`).

## How we work in Orrery

- The embargo is a relationship the community's operator records: the vendor is its
  party, and the institutions that depend on what it is about are named as recipients.
- A detector is a rule, never code: Orrery scores it on our bench next to its own live
  rule, and we export it with its score.
