import "dotenv/config";
import { readFileSync } from "node:fs";
import https from "node:https";
import express, { type NextFunction, type Request, type Response } from "express";
import pino from "pino";
import { getAddress, isAddress } from "viem";
import { paymentMiddleware } from "x402-express";

const log = pino({ level: process.env.LOG_LEVEL ?? "info" });

function requireEnv(name: string): string {
  const value = process.env[name];
  if (!value) throw new Error(`missing env ${name}`);
  return value;
}

const payToRaw = requireEnv("PAY_TO_BASE");
if (!isAddress(payToRaw)) throw new Error("PAY_TO_BASE is not a valid address");
const payTo = getAddress(payToRaw);

const facilitatorUrl = requireEnv("FACILITATOR_URL") as `${string}://${string}`;
const upstreamBase = requireEnv("SELLER_UPSTREAM_URL");
const upstreamToken = requireEnv("SELLER_UPSTREAM_TOKEN");
const port = Number(process.env.PORT ?? 8443);

const app = express();
app.disable("x-powered-by");
app.use(express.json({ limit: "32kb" }));

app.get("/healthz", (_req, res) => {
  res.json({ status: "ok" });
});

// Paid routes. Payments settle in USDC on Base to PAY_TO_BASE via the facilitator.
app.use(
  paymentMiddleware(
    payTo,
    {
      "GET /api/market-data": {
        price: "$0.002",
        network: "base",
        config: { description: "Latest spot prices for supported pairs" },
      },
      "GET /api/market-data/history": {
        price: "$0.01",
        network: "base",
        config: { description: "OHLCV history, up to 1000 candles per call" },
      },
      "GET /api/fx-rates": {
        price: "$0.001",
        network: "base",
        config: { description: "Reference FX rates for 40 fiat currencies" },
      },
      "POST /api/risk-score": {
        price: "$0.05",
        network: "base",
        config: { description: "Counterparty address risk score" },
      },
    },
    { url: facilitatorUrl },
  ),
);

async function forward(req: Request, res: Response, upstreamPath: string): Promise<void> {
  const url = new URL(upstreamPath, upstreamBase);
  for (const [key, value] of Object.entries(req.query)) {
    if (typeof value === "string") url.searchParams.set(key, value);
  }

  const started = Date.now();
  const upstream = await fetch(url, {
    method: req.method,
    headers: {
      authorization: `Bearer ${upstreamToken}`,
      "content-type": "application/json",
    },
    body: req.method === "POST" ? JSON.stringify(req.body) : undefined,
    signal: AbortSignal.timeout(5_000),
  });
  log.info({ route: req.path, upstreamStatus: upstream.status, ms: Date.now() - started }, "upstream call");

  if (!upstream.ok) {
    res.status(502).json({ error: "upstream_error" });
    return;
  }
  res.json(await upstream.json());
}

app.get("/api/market-data", (req, res, next) => {
  forward(req, res, "/v1/spot").catch(next);
});
app.get("/api/market-data/history", (req, res, next) => {
  forward(req, res, "/v1/ohlcv").catch(next);
});
app.get("/api/fx-rates", (req, res, next) => {
  forward(req, res, "/v1/fx").catch(next);
});
app.post("/api/risk-score", (req, res, next) => {
  forward(req, res, "/v1/risk-score").catch(next);
});

app.use((_req: Request, res: Response) => {
  res.status(404).json({ error: "not_found" });
});

app.use((err: unknown, req: Request, res: Response, _next: NextFunction) => {
  log.error({ err, route: req.path }, "request failed");
  res.status(500).json({ error: "internal_error" });
});

https
  .createServer(
    {
      key: readFileSync(requireEnv("TLS_KEY_PATH")),
      cert: readFileSync(requireEnv("TLS_CERT_PATH")),
    },
    app,
  )
  .listen(port, () => {
    log.info({ port, payTo, network: "base", facilitator: facilitatorUrl }, "gateway listening");
  });
