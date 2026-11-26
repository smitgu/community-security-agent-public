# Security process (fictional sample)

## Advisories and VEX

- Every release ships with a CycloneDX SBOM and a VEX document in `vex/`, stating for each
  known vulnerability in a dependency whether the release is affected and why.
- A flaw in the engine itself is published as an advisory once a fixed release exists;
  institutions that registered as users are told first, under TLP:AMBER, 72 hours before.

## Answering requirements

- Institutions and supervisors may ask what the engine guarantees. We answer from our own
  records with selective disclosure: what the evaluator checks, and test evidence, without
  other customers' configurations.
- Policy replay: given a policy and a withdrawal pattern, our harness runs the evaluator
  against recorded and synthetic requests and reports each decision.

## Supported releases

- 3.2.x receives security fixes; 3.1.x until 2026-12-31; older releases receive none.
