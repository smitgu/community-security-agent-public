# Across fork-test harness (fictional sample)

Replays an institution's rebalancing route on a mainnet fork: deposit into the Across
SpokePool on the origin chain, observe the fill on the destination, and record the
in-flight value and time per transfer under the institution's own limits.

Inputs we need from the institution (under NDA or as an AMBER disclosure):
- origin and destination chains, token, and the SpokePool addresses it calls;
- its per-transfer and per-day rebalancing limits;
- whether it waits for the fill before releasing funds downstream.

Status: harness implemented (`spokepool-replay.test.ts`); no results published.
A loss bound would be stated for the institution's limits only, with this method.
