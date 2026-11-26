"""Check the cluster address labels against Ethereum mainnet.

For every listed address this reports whether code exists at it, and for
contracts it tries `symbol()` and `name()` so a mislabeled token or pool is easy
to spot. It never edits clusters.yaml; it prints a report for a human to read.

    python app/launcher/scripts/verify_labels.py [--rpc URL]
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import urllib.request
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]  # app/, which holds data/clusters.yaml


def rpc(url: str, batch: list[dict]) -> list[dict]:
    req = urllib.request.Request(
        url,
        data=json.dumps(batch).encode(),
        headers={"content-type": "application/json", "user-agent": "risk-triage-demo/0.1"},
    )
    out = json.load(urllib.request.urlopen(req, timeout=30))
    return sorted(out, key=lambda r: r["id"])


def decode_string(hexdata: str | None) -> str:
    if not hexdata or hexdata == "0x" or len(hexdata) < 130:
        return ""
    raw = bytes.fromhex(hexdata[2:])
    try:
        length = int.from_bytes(raw[32:64], "big")
        return raw[64 : 64 + length].decode("utf-8", "replace")
    except Exception:
        return raw.rstrip(b"\0").decode("utf-8", "replace")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--rpc", default="https://ethereum-rpc.publicnode.com")
    args = ap.parse_args()
    data = yaml.safe_load((ROOT / "data" / "clusters.yaml").read_text(encoding="utf-8"))
    rows = []
    for c in data["clusters"]:
        for a in c.get("addresses") or []:
            rows.append((c["id"], a))
    bad = 0
    for i in range(0, len(rows), 20):
        chunk = rows[i : i + 20]
        batch = []
        for j, (_, a) in enumerate(chunk):
            if not re.fullmatch(r"0x[0-9a-fA-F]{40}", a):
                print(f"MALFORMED {a}")
                bad += 1
            batch.append({"jsonrpc": "2.0", "id": j * 3, "method": "eth_getCode", "params": [a, "latest"]})
            batch.append({"jsonrpc": "2.0", "id": j * 3 + 1, "method": "eth_call", "params": [{"to": a, "data": "0x95d89b41"}, "latest"]})
            batch.append({"jsonrpc": "2.0", "id": j * 3 + 2, "method": "eth_call", "params": [{"to": a, "data": "0x06fdde03"}, "latest"]})
        res = rpc(args.rpc, batch)
        for j, (cid, a) in enumerate(chunk):
            code = res[j * 3].get("result") or "0x"
            sym = decode_string(res[j * 3 + 1].get("result"))
            name = decode_string(res[j * 3 + 2].get("result"))
            kind = "contract" if len(code) > 2 else "EOA"
            print(f"{cid:14} {a} {kind:8} {len(code)//2:6}B  {sym[:12]:12} {name[:40]}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
