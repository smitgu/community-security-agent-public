"""Run head-to-head scenarios through the demo server, several times each, and print a pooled summary.

    python app/launcher/scripts/race_runs.py --status held-out --runs 3
    python app/launcher/scripts/race_runs.py kairos-now --runs 1

Each run calls paid models (two agent turns and the judge). Before the first one the script prints the model the
runs would use and what each scenario's recorded runs took (the server's administration API, the same the
administration screen shows), and asks before it starts any (``--yes`` does not ask). Each start names that model:
the server refuses a run on another one. Runs are sequential; every run is stored by the server with its events,
answers and verdicts, and each start is recorded in the platform's history. A run that fails for an infrastructure
reason is reported as such, never dropped.
"""
from __future__ import annotations

import argparse
import json
import os
import statistics
import time
import urllib.error
import urllib.request
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import data_location  # noqa: E402

BASE = "http://127.0.0.1:8787/api"
# the server's operator key for scripts on this machine, in the data folder start.py uses (scripts/data_location.py)
KEY = data_location.data_dir(os.environ) / "identity" / "cli-key"


def call(method: str, path: str, body: dict | None = None, timeout: float = 60):
    headers = {"Content-Type": "application/json"}
    if KEY.exists():
        headers["Authorization"] = f"Bearer {KEY.read_text(encoding='utf-8').strip()}"
    req = urllib.request.Request(BASE + path, method=method, data=json.dumps(body or {}).encode() if method == "POST" else None,
                                 headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read())


def wait_idle() -> None:
    while True:
        try:
            if not call("GET", "/backend").get("syncing") and not call("GET", "/race/runs").get("active"):
                return
        except Exception:  # noqa: BLE001 - the server may be starting
            pass
        time.sleep(3)


def one(sid: str, model: str) -> dict:
    while True:
        try:
            run = call("POST", "/admin/race/runs", {"scenario": sid, "model": model})
            break
        except urllib.error.HTTPError as e:
            if e.code != 409:
                raise
            time.sleep(10)
    rid = run["id"]
    while True:
        time.sleep(10)
        d = call("GET", f"/race/runs/{rid}")
        if d["status"] in ("done", "error"):
            return d


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("scenarios", nargs="*", help="scenario ids (default: all with --status)")
    ap.add_argument("--status", default=None, help="only scenarios with this status, e.g. held-out")
    ap.add_argument("--runs", type=int, default=1)
    ap.add_argument("--yes", action="store_true", help="start the runs without asking")
    a = ap.parse_args()
    wait_idle()
    info = call("GET", "/admin/race")
    scs = [s for s in info["scenarios"] if (not a.scenarios or s["id"] in a.scenarios) and (not a.status or s["status"] == a.status)]
    print(f"method {info['method']} · model {info['model']} · scenarios {[s['id'] for s in scs]} · runs {a.runs}", flush=True)
    c = info["ceiling"]
    print(f"each run: {c['agentTurns']} agent turns and {c['judgeCalls']} judge calls, each call at most {c['iterations']} "
          f"iterations and {c['outputTokens']:,} output tokens", flush=True)
    for s in scs:
        e = s.get("estimate")
        print(f"  {s['id']}: " + (f"{e['tokens']['median']:,} tokens for the two turns (from {e['runs']} recorded run(s)"
                                  f"{'' if e['sameModel'] else ' on ' + ', '.join(e['models'])}; up to {e['tokens']['high']:,}), "
                                  f"about {e['minutes']['median']} min" if e else "no recorded run to estimate from"), flush=True)
    q = info["quota"]
    if q.get("left") is not None:
        print(f"quota: {q['left']} of {q['perDay']} runs left in the last 24 hours", flush=True)
    if not a.yes and input(f"Start {a.runs * len(scs)} run(s) on {info['model']}? [y/N] ").strip().lower() not in ("y", "yes"):
        print("nothing started", flush=True)
        return
    pooled: dict[str, dict] = {"plain": {}, "orrery": {}}
    seconds: dict[str, list] = {"plain": [], "orrery": []}
    for i in range(a.runs):
        for sc in scs:
            d = one(sc["id"], info["model"])
            j = d.get("judge") or {}
            line = {"scenario": sc["id"], "run": d["id"], "round": i + 1, "status": d["status"], "winner": j.get("winner"),
                    "method": d.get("method"), "inputs": d.get("inputs")}
            for arm in ("plain", "orrery"):
                s = ((j.get("arms") or {}).get(arm) or {}).get("score") or {}
                sec = d["arms"][arm].get("seconds")
                line[arm] = {"passed": s.get("passed"), "total": s.get("total"), "seconds": sec, "byNeeds": s.get("byNeeds"),
                             "error": (d["arms"][arm].get("error") or ((j.get("arms") or {}).get(arm) or {}).get("error") or "")[:200]}
                if d["status"] == "done":
                    seconds[arm].append(sec)
                    for k, v in (s.get("byNeeds") or {}).items():
                        g = pooled[arm].setdefault(k, [0, 0])
                        g[0] += v["passed"]
                        g[1] += v["total"]
            print(f"[{time.strftime('%H:%M:%S')}] RESULT {json.dumps(line, ensure_ascii=False)}", flush=True)
    print("POOLED (judged runs only):", flush=True)
    for arm in ("plain", "orrery"):
        groups = {k: f"{p}/{t}" for k, (p, t) in pooled[arm].items()}
        med = statistics.median(seconds[arm]) if seconds[arm] else None
        print(f"  {arm}: {groups} · median seconds {med}", flush=True)
    print("ALL DONE", flush=True)


if __name__ == "__main__":
    main()
