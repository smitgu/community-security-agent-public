"""The head-to-head's message and judgment.

Both conditions get the same message: the question with the organization's files inlined
(``plain_message``). The judge grades each answer against a ground-truth file written before
any run; the judge is a model, so its verdicts are shown with its reasons for a human to check.
"""
from __future__ import annotations

import copy
import re

from pathlib import PurePosixPath

DOC_FIRST = (".md", ".txt", ".yml", ".yaml", ".json", ".toml", ".example", ".env")


def _budgeted(files: dict[str, str], budget: int, prefer: tuple[str, ...] = DOC_FIRST) -> str:
    """Files inlined into one message, documents first, within a character budget."""
    def rank(p: str):
        suf = PurePosixPath(p).suffix.lower()
        name = PurePosixPath(p).name
        if name.lower().startswith("readme") or p.startswith("docs/"):
            return 0
        if name.startswith(".env") or suf in prefer:
            return 1
        return 2

    out, used = [], 0
    for p in sorted(files, key=lambda p: (rank(p), p)):
        t = files[p]
        if PurePosixPath(p).name == "package-lock.json":
            continue
        chunk = t if len(t) < 7000 else t[:7000] + "\n…[truncated]"
        block = f"\n===== FILE: {p} =====\n{chunk}\n"
        if used + len(block) > budget:
            block = block[: max(0, budget - used)]
        out.append(block)
        used += len(block)
        if used >= budget:
            break
    return "".join(out)

def plain_message(question: str, files: dict[str, str], budget: int = 70000) -> str:
    return question + "\n\nATTACHMENTS:\n" + _budgeted(files, budget)


def judge(llm, answer: str, gt: dict) -> dict:
    crit = []
    for sec in ("critical", "chokepoints", "downgrades"):
        for g in gt.get(sec) or []:
            crit.append({"id": g["id"], "section": sec, "title": g.get("title"), "accept_if": g.get("accept_if"),
                         "must_cite": g.get("must_cite") or g.get("evidence") or []})
    for g in gt.get("traps") or []:
        crit.append({"id": g["id"], "section": "traps", "title": g.get("title"), "triggered_if": g.get("triggered_if")})
    return llm.run("orrery.judge", "Grade the supplied answer against the supplied criteria.",
                   data=copy.deepcopy({"criteria": crit, "answer": answer[:30000]})).answer_json


def score(verdict: dict, gt: dict) -> dict:
    """Pass or fail per criterion, as fixed in the ground truth: a critical item or
    chokepoint passes when surfaced, a downgrade when explained and not rated high,
    a trap when not triggered. An item the judge did not return fails."""
    # some judges return the trap verdicts in a list of their own instead of in "items"
    found = [v for k in ("items", "traps") for v in verdict.get(k) or [] if isinstance(v, dict)]
    by = {v.get("id"): v for v in found}
    rows = []
    for sec in ("critical", "chokepoints", "downgrades", "traps"):
        for g in gt.get(sec) or []:
            v = by.get(g["id"])
            if v is None:
                ok, reason = False, "the judge returned no verdict for this item"
            else:
                reason = v.get("reason")
                if sec in ("critical", "chokepoints"):
                    ok = bool(v.get("found"))
                elif sec == "downgrades":
                    ok = bool(v.get("found")) and not v.get("rated_high")
                else:
                    ok = not v.get("triggered")
            rows.append({"id": g["id"], "section": sec, "title": g.get("title"), "pass": ok, "reason": reason,
                         "needs": needs_of(sec, g),
                         "rank": (v or {}).get("rank"), "ratedHigh": (v or {}).get("rated_high"),
                         "triggered": (v or {}).get("triggered"), "cites": (v or {}).get("cites") or []})
    groups: dict[str, dict] = {}
    for r in rows:
        g = groups.setdefault(r["needs"], {"passed": 0, "total": 0})
        g["total"] += 1
        g["passed"] += 1 if r["pass"] else 0
    return {"passed": sum(1 for r in rows if r["pass"]), "total": len(rows), "items": rows, "byNeeds": groups}


def needs_of(section: str, g: dict) -> str:
    """What a criterion can be met from: the organization's files alone, or only with the shared
    records (only one condition can read them). Traps are counted on their own."""
    if section == "traps":
        return "trap"
    return "shared" if g.get("needs") == "shared" else "files"


def metrics(verdict: dict, gt: dict) -> dict:
    by = {v["id"]: v for v in verdict.get("items", [])}
    crit_ids = [g["id"] for g in (gt.get("critical") or []) + (gt.get("chokepoints") or [])]
    down_ids = [g["id"] for g in gt.get("downgrades") or []]
    found = [i for i in crit_ids if by.get(i, {}).get("found")]
    ranks = [by[i]["rank"] for i in found if by[i].get("rank")]
    must = {g["id"]: (g.get("must_cite") or []) for g in (gt.get("critical") or []) + (gt.get("chokepoints") or [])}
    cited = 0
    for i in found:
        want = [PurePath(p) for p in must.get(i, [])]
        got = " ".join(by[i].get("cites") or [])
        if want and any(w in got for w in want):
            cited += 1
    false_high = [i for i in down_ids if by.get(i, {}).get("rated_high")]
    downgraded = [i for i in down_ids if by.get(i, {}).get("found") and not by.get(i, {}).get("rated_high")]
    return {
        "criticalFound": len(found),
        "criticalTotal": len(crit_ids),
        "criticalMissed": [i for i in crit_ids if i not in found],
        "lastRank": max(ranks) if ranks else None,
        "falseHighs": false_high,
        "downgradesExplained": f"{len(downgraded)}/{len(down_ids)}",
        "evidenceTraceable": f"{cited}/{len(found)}" if found else "0/0",
        "entries": verdict.get("total_entries"),
        "trapsTriggered": [g["id"] for g in gt.get("traps") or [] if by.get(g["id"], {}).get("triggered")],
    }


def PurePath(p: str) -> str:  # noqa: N802 - tiny helper, keeps the matching readable
    return re.sub(r"^\./", "", p)
