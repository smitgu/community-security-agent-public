"""The live watch rules, run on each block the chain monitor reads: contact with a listed address, flows
touching an analysed organization's own addresses, and abnormal outflows from what it depends on. An alert
about an organization opens its incident; one about a target goes to those who operate it.

The addresses a record lists are watched as its record is shared (``list_ioc``): those of a record every member
reads mark the chain's flows for everyone; those of a record shared on a need-to-know basis (AMBER and above, or from
a source that concerns some members only) are matched here only, and the alert goes only to the members who may read
that record (``viewer.event_view``)."""
from __future__ import annotations

import threading
import time

from . import detectors
from .first_line import _open_incident, _operators_of, _start_share
from .state import S
from .viewer import shared_openly

RESTRICTED_IOC: dict[str, str] = {}  # address -> id of the need-to-know record that lists it


def list_ioc(it, *, replace: bool = False) -> None:
    """Watch the addresses a record lists: on the chain monitor (every member sees the flows it marks) when every
    member reads the record, here only when it is shared on a need-to-know basis."""
    restricted = not shared_openly(S, it)
    for a in it.addresses:
        a = a.lower()
        if restricted:
            if replace or a not in RESTRICTED_IOC:
                RESTRICTED_IOC[a] = it.id
        elif replace:
            S.monitor.ioc[a] = it.id
        else:
            S.monitor.ioc.setdefault(a, it.id)


async def flow_hook(block: dict, flows: list[dict]) -> None:
    """Watch rules: org addresses, abnormal outflows from dependencies, IoC contact."""
    out_by_cluster: dict[str, float] = {}
    for f in flows:
        if f["src"] != f["dst"]:
            out_by_cluster[f["src"]] = out_by_cluster.get(f["src"], 0) + f["usd"]
    alerts = []
    for f in flows:
        if f.get("ioc"):  # a CLEAR or GREEN record: everyone may see it
            it = S.intel.items.get(f["ioc"])
            alerts.append({"kind": "ioc", "title": f"Flow touches {it.title if it is not None else f['ioc']}", "flow": f,
                           "severity": "high"})
        hit = RESTRICTED_IOC.get(f["from"]) or RESTRICTED_IOC.get(f["to"])
        if hit:  # a need-to-know record: the alert names it and goes only to those who may read it
            it = S.intel.items.get(hit)
            tlp = it.provenance.tlp if it is not None else "RED"
            alerts.append({"kind": "ioc", "title": f"Flow touches an address listed in {it.title if it is not None else hit}",
                           "flow": {**f, "ioc": hit}, "severity": "high", "record": hit, "tlp": tlp})
    for oid, w in S.watch.items():
        for f in flows:
            if f["from"] in w["addresses"] or f["to"] in w["addresses"]:
                alerts.append({"kind": "org-address", "org": oid, "title": f"{f['asset']} ${f['usd']:,.0f} touches an address referenced in your files",
                               "flow": f, "severity": "medium"})
        w["blocks"] = w.get("blocks", 0) + 1
        for t in w["targets"]:
            v = out_by_cluster.get(t, 0)
            if t not in w["baseline"]:
                w["baseline"][t] = _window_baseline(t)
            base = max(w["baseline"].get(t, 0), 1)
            peak = w.get("peak", {}).get(t, 0)
            # alert on a single-block outflow far above this entity's own recent rate,
            # after a warm-up so routine large movers (issuers, exchanges) are learned first; the same rule a
            # researcher's detector is scored against (``detectors.LIVE``)
            if detectors.fires(v, base, peak, w["blocks"], detectors.LIVE["params"]):
                top = sorted((f for f in flows if f["src"] == t and f["dst"] != t), key=lambda f: -f["usd"])[:5]
                alerts.append({"kind": "dependency-outflow", "org": oid, "target": t,
                               "title": f"Abnormal outflow from {S.resolver().name(t)}: ${v/1e6:,.1f}M in one block",
                               "severity": "high",
                               "flows": [{k: f.get(k) for k in ("tx", "asset", "usd", "to", "dst")} for f in top],
                               "rule": {"outflow_usd": round(v), "recent_per_block_usd": round(base),
                                        "fires_when": "one block's outflow is over $5M, over 8x the recent per-block rate "
                                                      "and over 3x the recent peak"}})
            w["baseline"][t], w.setdefault("peak", {})[t] = detectors.follow(v, w["baseline"].get(t, 0), peak)
    for a in alerts:
        a["ts"] = time.time()
        a["block"] = block["number"]
        S.alerts.append(a)
        await S.bus.publish({"type": "alert", **a})
        if oid := a.get("org"):  # it touches an analysed organization: the first line takes over
            event = {**a, "source": "chain"}
            stopped = S.work_stopped(oid)
            if isinstance(stopped, str):  # keep the alert and its incident, but do not start a plan
                _open_incident(oid, event, waiting=stopped)
            else:
                threading.Thread(target=_open_incident, args=(oid, event), daemon=True).start()
        if a.get("target"):  # the organizations that operate it are the ones to tell the others
            for oid in _operators_of(a["target"]):
                trigger = {"kind": "alert", "target": a["target"], "title": a["title"],
                           "detail": f"severity {a.get('severity')}, block {a['block']}"}
                stopped = S.work_stopped(oid)
                if isinstance(stopped, str):
                    _start_share(oid, trigger, waiting=stopped)
                else:
                    _start_share(oid, trigger)
    S.alerts = S.alerts[-200:]


def _window_baseline(target: str) -> float:
    """Average per-block outflow of a cluster over the monitor's 15-minute window."""
    total = sum(sum(x[1] for x in dq) for (src, dst), dq in S.monitor.state.link_window.items() if src == target and dst != target)
    blocks = max(1, len(S.monitor.state.recent_blocks))
    return total / blocks
