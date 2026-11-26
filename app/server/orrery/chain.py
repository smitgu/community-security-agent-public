"""Live Ethereum mainnet monitor.

Polls public JSON-RPC endpoints, reads every new block with its transactions and
the ERC-20 `Transfer` logs of a few major assets, prices them with Chainlink feeds
read on-chain, and publishes the large value flows between clusters. Nothing here
is simulated: if every RPC endpoint fails, the globe simply stops receiving flows
and the status shows the error.
"""
from __future__ import annotations

import asyncio
import logging
import time
from collections import deque
from dataclasses import dataclass, field

import httpx

from risk_triage import __version__

from .bus import Bus
from .labels import LabelIndex

log = logging.getLogger("orrery.chain")

DEFAULT_RPCS = [
    "https://ethereum-rpc.publicnode.com",
    "https://eth.drpc.org",
]
TRANSFER = "0xddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef"

# symbol -> (address, decimals, price key)
TOKENS: dict[str, tuple[str, int, str]] = {
    "USDC": ("0xa0b86991c6218b36c1d19d4a2e9eb0ce3606eb48", 6, "usd"),
    "USDT": ("0xdac17f958d2ee523a2206206994597c13d831ec7", 6, "usd"),
    "DAI": ("0x6b175474e89094c44da98b954eedeac495271d0f", 18, "usd"),
    "USDe": ("0x4c9edd5852cd905f086c759e8383e09bff1e68b3", 18, "usd"),
    "WETH": ("0xc02aaa39b223fe8d0a0e5c4f27ead9083c756cc2", 18, "eth"),
    "stETH": ("0xae7ab96520de3a18e5e111b5eaab095312d7fe84", 18, "eth"),
    "wstETH": ("0x7f39c581f595b53c5cb19bd0b3f8da6c935e2ca0", 18, "wsteth"),
    "WBTC": ("0x2260fac5e5542a773aa44fbcfedf7c193bc2c599", 8, "btc"),
}
TOKEN_BY_ADDR = {v[0]: k for k, v in TOKENS.items()}
FEEDS = {
    "eth": "0x5f4ec3df9cbd43714fe2740f5e3616155c5b8419",
    "btc": "0xf4030086522a5beea4988f8ca5b36dbc97bee88c",
}
WSTETH_RATE_CALL = ("0x7f39c581f595b53c5cb19bd0b3f8da6c935e2ca0", "0x035faf82")  # stEthPerToken()

MIN_FLOW_USD = 20_000
MAX_FLOWS_PER_BLOCK = 120


@dataclass
class ChainState:
    head: int = 0
    last_block_time: int = 0
    prices: dict[str, float] = field(default_factory=dict)
    rpc: str = ""
    error: str | None = None
    started: float = field(default_factory=time.time)
    blocks_seen: int = 0
    flows_seen: int = 0
    usd_seen: float = 0.0
    recent_blocks: deque = field(default_factory=lambda: deque(maxlen=40))
    recent_flows: deque = field(default_factory=lambda: deque(maxlen=400))
    # rolling link volume: (src, dst) -> deque[(ts, usd)]
    link_window: dict[tuple[str, str], deque] = field(default_factory=dict)
    sanctioned_hits: deque = field(default_factory=lambda: deque(maxlen=50))


class ChainMonitor:
    def __init__(self, labels: LabelIndex, bus: Bus, rpcs: list[str] | None = None) -> None:
        self.labels = labels
        self.bus = bus
        self.rpcs = rpcs or DEFAULT_RPCS
        self.state = ChainState()
        self.ioc: dict[str, str] = {}  # address -> IoC item id
        self.hooks: list = []  # called with (block info, flows) after each block
        self._rpc_i = 0
        self._client = httpx.AsyncClient(timeout=20, headers={"user-agent": f"Community Security Agent (Orrery)/{__version__}"})
        self._price_at = 0.0

    # ----------------------------------------------------------------- rpc
    async def _call(self, method: str, params: list) -> object:
        last: Exception | None = None
        for k in range(len(self.rpcs)):
            url = self.rpcs[(self._rpc_i + k) % len(self.rpcs)]
            try:
                r = await self._client.post(url, json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params})
                body = r.json()
                if "error" in body:
                    raise RuntimeError(f"{method}: {body['error'].get('message')}")
                self._rpc_i = (self._rpc_i + k) % len(self.rpcs)
                self.state.rpc = url
                return body["result"]
            except Exception as e:  # try the next endpoint
                last = e
        raise RuntimeError(f"all RPC endpoints failed: {last}")

    async def _feed_price(self, addr: str) -> float:
        r = await self._call("eth_call", [{"to": addr, "data": "0xfeaf968c"}, "latest"])
        return int(r[2 + 64 : 2 + 128], 16) / 1e8

    async def refresh_prices(self) -> None:
        eth = await self._feed_price(FEEDS["eth"])
        btc = await self._feed_price(FEEDS["btc"])
        r = await self._call("eth_call", [{"to": WSTETH_RATE_CALL[0], "data": WSTETH_RATE_CALL[1]}, "latest"])
        rate = int(r, 16) / 1e18
        self.state.prices = {"eth": eth, "btc": btc, "usd": 1.0, "wsteth": eth * rate}
        self._price_at = time.time()

    # ---------------------------------------------------------------- loop
    async def run(self) -> None:
        backfill = 6
        while True:
            try:
                if time.time() - self._price_at > 60:
                    await self.refresh_prices()
                head = int(await self._call("eth_blockNumber", []), 16)
                if not self.state.head:
                    self.state.head = head - backfill
                # stay one block behind the head: load-balanced RPCs lag slightly
                target = head - 1
                while self.state.head < target:
                    n = self.state.head + 1
                    await self.process_block(n)
                    self.state.head = n
                self.state.error = None
            except Exception as e:
                self.state.error = str(e)[:300]
                log.warning("chain monitor: %s", e)
                await self.bus.publish({"type": "chain_status", **self.status()})
                await asyncio.sleep(8)
                continue
            await asyncio.sleep(3)

    async def process_block(self, n: int) -> None:
        block = await self._call("eth_getBlockByNumber", [hex(n), True])
        if not block:
            return
        logs = await self._call(
            "eth_getLogs",
            [{"blockHash": block["hash"], "address": list(TOKEN_BY_ADDR), "topics": [TRANSFER]}],
        )
        ts = int(block["timestamp"], 16)
        prices = self.state.prices
        flows = []
        # entry contract and sender of each tx, used to attribute unlabeled
        # counterparties inside a router/protocol call to that protocol
        entry = {tx["hash"]: ((tx.get("to") or "").lower(), tx["from"].lower()) for tx in block["transactions"]}
        for tx in block["transactions"]:
            v = int(tx["value"], 16)
            if v <= 0 or not tx.get("to"):
                continue
            amount = v / 1e18
            usd = amount * prices.get("eth", 0)
            if usd >= MIN_FLOW_USD:
                flows.append(self._flow(tx["hash"], "ETH", amount, usd, tx["from"], tx["to"], ts, n))
        for lg in logs or []:
            if len(lg.get("topics", [])) < 3 or lg["data"] in ("0x", ""):
                continue
            sym = TOKEN_BY_ADDR.get(lg["address"].lower())
            if not sym:
                continue
            _, dec, pk = TOKENS[sym]
            amount = int(lg["data"][:66], 16) / 10**dec
            usd = amount * prices.get(pk, 0)
            if usd < MIN_FLOW_USD:
                continue
            frm = "0x" + lg["topics"][1][-40:]
            to = "0x" + lg["topics"][2][-40:]
            flows.append(self._flow(lg["transactionHash"], sym, amount, usd, frm, to, ts, n, token=sym,
                                    entry=entry.get(lg["transactionHash"]), idx=int(lg.get("logIndex", "0x0"), 16)))
        flows.sort(key=lambda f: -f["usd"])
        flows = flows[:MAX_FLOWS_PER_BLOCK]
        now = time.time()
        for f in flows:
            key = (f["src"], f["dst"])
            dq = self.state.link_window.setdefault(key, deque())
            dq.append((now, f["usd"]))
            self.state.recent_flows.append(f)
            if f.get("sanctioned"):
                self.state.sanctioned_hits.append(f)
        self._expire(now)
        binfo = {
            "number": n,
            "timestamp": ts,
            "txCount": len(block["transactions"]),
            "gasUsed": int(block["gasUsed"], 16),
            "baseFeeGwei": round(int(block.get("baseFeePerGas", "0x0"), 16) / 1e9, 3),
            "flowCount": len(flows),
            "flowUsd": round(sum(f["usd"] for f in flows), 2),
        }
        self.state.recent_blocks.append(binfo)
        self.state.blocks_seen += 1
        self.state.flows_seen += len(flows)
        self.state.usd_seen += binfo["flowUsd"]
        self.state.last_block_time = ts
        await self.bus.publish({"type": "block", "block": binfo, "flows": flows, "prices": prices})
        for h in self.hooks:
            try:
                await h(binfo, flows)
            except Exception as e:  # a broken rule must not stop the monitor
                log.warning("flow hook failed: %s", e)

    def _flow(self, txh, asset, amount, usd, frm, to, ts, n, token=None, entry=None, idx=-1) -> dict:
        src = self.labels.cluster_for(frm, token)
        dst = self.labels.cluster_for(to, token)
        inferred = None
        if entry and self.labels.is_labeled(entry[0]):
            via = self.labels.cluster_for(entry[0])
            sender = entry[1]
            # a non-sender, unlabeled party inside a call to a labeled protocol
            # is most likely that protocol's pool or vault
            if not self.labels.is_labeled(frm) and frm.lower() != sender and dst != via:
                src, inferred = via, "src"
            elif not self.labels.is_labeled(to) and to.lower() != sender and src != via:
                dst, inferred = via, "dst"
        f = {
            "id": f"{txh}:{idx}:{asset}",
            "tx": txh,
            "block": n,
            "ts": ts,
            "asset": asset,
            "amount": round(amount, 6),
            "usd": round(usd, 2),
            "from": frm.lower(),
            "to": to.lower(),
            "src": src,
            "dst": dst,
            "srcLabeled": self.labels.is_labeled(frm),
            "dstLabeled": self.labels.is_labeled(to),
        }
        if inferred:
            f["inferred"] = inferred
        hit = self.ioc.get(frm.lower()) or self.ioc.get(to.lower())
        if hit:
            f["sanctioned"] = True
            f["ioc"] = hit
        return f

    def _expire(self, now: float, window: float = 900) -> None:
        for key in list(self.state.link_window):
            dq = self.state.link_window[key]
            while dq and now - dq[0][0] > window:
                dq.popleft()
            if not dq:
                del self.state.link_window[key]

    # ------------------------------------------------------------- queries
    def links(self) -> list[dict]:
        out = []
        for (s, d), dq in self.state.link_window.items():
            out.append({"src": s, "dst": d, "usd": round(sum(x[1] for x in dq), 2), "count": len(dq)})
        out.sort(key=lambda x: -x["usd"])
        return out[:200]

    def cluster_activity(self) -> dict[str, float]:
        act: dict[str, float] = {}
        for (s, d), dq in self.state.link_window.items():
            v = sum(x[1] for x in dq)
            act[s] = act.get(s, 0) + v
            act[d] = act.get(d, 0) + v
        return act

    def status(self) -> dict:
        return {
            "head": self.state.head,
            "lastBlockTime": self.state.last_block_time,
            "prices": self.state.prices,
            "rpc": self.state.rpc,
            "error": self.state.error,
            "blocksSeen": self.state.blocks_seen,
            "flowsSeen": self.state.flows_seen,
            "usdSeen": round(self.state.usd_seen, 2),
            "uptime": round(time.time() - self.state.started),
            "minFlowUsd": MIN_FLOW_USD,
        }

    def snapshot(self) -> dict:
        return {
            "status": self.status(),
            "blocks": list(self.state.recent_blocks),
            "flows": list(self.state.recent_flows)[-160:],
            "links": self.links(),
            "activity": self.cluster_activity(),
            "sanctionedHits": list(self.state.sanctioned_hits),
        }
