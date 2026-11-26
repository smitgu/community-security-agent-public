"""A slot to plug in a detector and score it: a detector an organization keeps in its own files, scored by code on a
labelled bench of episodes (also in its files), next to the rule Orrery's live watch runs (``LIVE``), with the same
numbers for both.

A detector is a declarative rule, never code Orrery would run: a JSON document with ``"orrery_detector": 1``, an
``id``, a ``name`` and a ``kind`` with its parameters. The kind there is today is ``outflow``, the shape of the live
watch's abnormal-outflow rule (``fires``): one block's outflow from a service above ``min_usd``, above
``over_baseline`` times its recent per-block rate and above ``over_peak`` times its recent peak, after
``warmup_blocks`` blocks. A bench is a JSON document with ``"orrery_bench": 1``: episodes of per-block outflow (US
dollars, block by block), each labelled ``incident`` (with the block index of its ``onset``) or ``quiet``.

A score says, for the detector and for the live rule: the incidents detected (at or after their onset) and missed,
how many blocks after the onset each was detected, and the false alarms (an alarm in a quiet episode, or before an
incident's onset). The bench's own labels are the ground truth; Orrery does not check them. A detector or a bench that
is not complete is refused with what is wrong, never scored in part.
"""
from __future__ import annotations

import hashlib
import json
import statistics

# the live watch's abnormal-outflow rule (``watch.flow_hook``), the baseline every score is compared with
LIVE = {"id": "orrery-live-outflow", "name": "Orrery's live outflow rule", "kind": "outflow",
        "params": {"min_usd": 5e6, "over_baseline": 8.0, "over_peak": 3.0, "warmup_blocks": 20}}
PARAMS = {"min_usd": (0.0, 1e12), "over_baseline": (1.0, 1000.0), "over_peak": (0.0, 1000.0), "warmup_blocks": (0, 1000)}
KINDS = ("outflow",)
BASELINE_KEEP, PEAK_KEEP = 0.95, 0.995  # how the recent rate and the recent peak follow each block, as the live watch


class Invalid(ValueError):
    """A detector or bench that is not scored, with what is wrong."""


def fires(v: float, base: float, peak: float, blocks: int, p: dict) -> bool:
    """Whether an ``outflow`` detector with parameters ``p`` fires on a block's outflow ``v``, given the recent per-block
    rate ``base``, the recent peak ``peak`` and how many blocks it has seen (this one included)."""
    return (blocks > p["warmup_blocks"] and v > p["min_usd"] and v > p["over_baseline"] * max(base, 1.0)
            and v > p["over_peak"] * peak)


def follow(v: float, base: float, peak: float) -> tuple[float, float]:
    """The recent rate and peak after a block's outflow ``v``."""
    return BASELINE_KEEP * base + (1 - BASELINE_KEEP) * v, max(peak * PEAK_KEEP, v)


def check_detector(d) -> dict:
    if not isinstance(d, dict) or d.get("orrery_detector") != 1:
        raise Invalid('a detector is a JSON object with "orrery_detector": 1')
    did, name = str(d.get("id") or "").strip(), str(d.get("name") or "").strip()
    if not did or not name:
        raise Invalid("a detector has an id and a name")
    if d.get("kind") not in KINDS:
        raise Invalid(f"{did}: kind is one of {', '.join(KINDS)} (a new kind is written in Orrery's code)")
    p = d.get("params") if isinstance(d.get("params"), dict) else {}
    out = {}
    for k, (lo, hi) in PARAMS.items():
        v = p.get(k)
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not lo <= v <= hi:
            raise Invalid(f"{did}: params.{k} is a number from {lo:g} to {hi:g}")
        out[k] = int(v) if k == "warmup_blocks" else float(v)
    unknown = sorted(set(p) - set(PARAMS))
    if unknown:
        raise Invalid(f"{did}: params {', '.join(unknown)} mean nothing to an {d['kind']} detector")
    return {"id": did, "name": name, "kind": d["kind"], "params": out, "about": str(d.get("about") or "")[:400]}


def check_bench(b) -> dict:
    if not isinstance(b, dict) or b.get("orrery_bench") != 1:
        raise Invalid('a bench is a JSON object with "orrery_bench": 1')
    bid = str(b.get("id") or "").strip()
    eps = b.get("episodes")
    if not bid or not isinstance(eps, list) or not eps:
        raise Invalid("a bench has an id and its episodes")
    out, seen = [], set()
    for i, e in enumerate(eps):
        eid = str((e or {}).get("id") or "").strip() if isinstance(e, dict) else ""
        if not eid or eid in seen:
            raise Invalid(f"{bid}: episode {i} needs an id of its own")
        seen.add(eid)
        blocks = e.get("out")
        if not isinstance(blocks, list) or not blocks or not all(isinstance(v, (int, float)) and not isinstance(v, bool)
                                                                 and v >= 0 for v in blocks):
            raise Invalid(f"{bid} {eid}: out is the outflow of each block, in US dollars (numbers, at least one)")
        if e.get("label") not in ("incident", "quiet"):
            raise Invalid(f"{bid} {eid}: label is incident or quiet")
        onset = e.get("onset")
        if e["label"] == "incident" and (not isinstance(onset, int) or isinstance(onset, bool)
                                         or not 0 <= onset < len(blocks)):
            raise Invalid(f"{bid} {eid}: an incident has its onset, the index of a block of its episode")
        out.append({"id": eid, "label": e["label"], "onset": onset if e["label"] == "incident" else None,
                    "out": [float(v) for v in blocks], "note": str(e.get("note") or "")[:300]})
    return {"id": bid, "name": str(b.get("name") or bid), "about": str(b.get("about") or "")[:600], "episodes": out}


def run(detector: dict, episode: dict) -> list[int]:
    """The blocks (indexes) at which ``detector`` fires on ``episode``."""
    p = detector["params"]
    base, peak, alarms = episode["out"][0], 0.0, []
    for i, v in enumerate(episode["out"]):
        if fires(v, base, peak, i + 1, p):
            alarms.append(i)
        base, peak = follow(v, base, peak)
    return alarms


def score(detector: dict, bench: dict) -> dict:
    """``detector`` on ``bench``: per episode, its alarms and what they mean; in all, the incidents detected and
    missed, the blocks from onset to detection, and the false alarms."""
    rows, latencies, false_alarms, false_episodes = [], [], 0, 0
    for e in bench["episodes"]:
        alarms = run(detector, e)
        if e["label"] == "incident":
            before = [a for a in alarms if a < e["onset"]]
            after = [a for a in alarms if a >= e["onset"]]
            latency = after[0] - e["onset"] if after else None
            if latency is not None:
                latencies.append(latency)
            rows.append({"episode": e["id"], "label": "incident", "onset": e["onset"], "alarms": alarms,
                         "detected": latency is not None, "latency": latency, "false_alarms": len(before)})
            false_alarms += len(before)
            false_episodes += bool(before)
        else:
            rows.append({"episode": e["id"], "label": "quiet", "alarms": alarms, "false_alarms": len(alarms)})
            false_alarms += len(alarms)
            false_episodes += bool(alarms)
    incidents = sum(1 for e in bench["episodes"] if e["label"] == "incident")
    return {"detector": detector["id"], "name": detector["name"], "params": detector["params"],
            "incidents": incidents, "detected": len(latencies), "missed": incidents - len(latencies),
            "median_latency": statistics.median(latencies) if latencies else None,
            "false_alarms": false_alarms, "episodes_with_false_alarms": false_episodes,
            "quiet": sum(1 for e in bench["episodes"] if e["label"] == "quiet"), "episodes": rows}


def digest(doc: dict) -> str:
    return hashlib.sha256(json.dumps(doc, sort_keys=True).encode()).hexdigest()


def found(files: dict[str, str]) -> tuple[list[dict], list[dict], list[dict]]:
    """The detectors and benches in an organization's files (JSON documents that say they are one), each with its
    path; and the ones refused, with why."""
    detectors, benches, refused = [], [], []
    for path, text in sorted(files.items()):
        if not path.lower().endswith(".json") or ('"orrery_detector"' not in text and '"orrery_bench"' not in text):
            continue
        try:
            doc = json.loads(text)
        except ValueError as e:
            refused.append({"path": path, "why": f"not JSON: {e}"[:200]})
            continue
        try:
            if isinstance(doc, dict) and "orrery_detector" in doc:
                detectors.append({**check_detector(doc), "path": path, "sha256": digest(doc)})
            else:
                b = check_bench(doc)
                benches.append({**{k: v for k, v in b.items() if k != "episodes"}, "path": path, "sha256": digest(doc),
                                "episodes": len(b["episodes"]),
                                "incidents": sum(1 for e in b["episodes"] if e["label"] == "incident")})
        except Invalid as e:
            refused.append({"path": path, "why": str(e)})
    return detectors, benches, refused


def bench_of(files: dict[str, str], path: str) -> dict:
    try:
        return check_bench(json.loads(files[path]))
    except KeyError:
        raise LookupError(f"no file {path}") from None
    except ValueError as e:
        raise Invalid(f"{path}: {e}") from None


def detector_of(files: dict[str, str], path: str) -> dict:
    try:
        return check_detector(json.loads(files[path]))
    except KeyError:
        raise LookupError(f"no file {path}") from None
    except ValueError as e:
        raise Invalid(f"{path}: {e}") from None
