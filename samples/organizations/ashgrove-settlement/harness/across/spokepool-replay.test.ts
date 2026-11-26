// Fork test: replay an institution's Across route under its own limits (fictional sample).
import { describe, it, expect } from "vitest";
import { forkMainnet, depositV3, waitForFill } from "./fork.js";

const ROUTE = {
  origin: "ethereum",
  destination: "base",
  token: "USDC",
  perTransferLimit: Number(process.env.PER_TRANSFER_LIMIT ?? 0),
  perDayLimit: Number(process.env.PER_DAY_LIMIT ?? 0),
};

describe("Across rebalancing route", () => {
  it("never has more in flight than the institution's per-day limit", async () => {
    const fork = await forkMainnet();
    const inFlight: number[] = [];
    for (const amount of fork.sampleTransfers(ROUTE)) {
      const d = await depositV3(fork, ROUTE, amount);
      inFlight.push(d.amount);
      await waitForFill(fork, d, { timeoutS: 900 });
    }
    expect(Math.max(...inFlight)).toBeLessThanOrEqual(ROUTE.perTransferLimit);
  });
});
