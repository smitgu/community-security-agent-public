"""Unpaid model port for JR6 UI QA. Real app contexts/tools/reviews; deterministic judgment only.

Never imported by the application. It does not execute a verification scaffold or publish as the person.
"""
from __future__ import annotations

import atexit
import json
from pathlib import Path

from test_agent import ScriptedAgent

_PEERS = []


@atexit.register
def close_peers():
    for peer in list(_PEERS):
        peer.close()
    _PEERS.clear()


class JourneyModel(ScriptedAgent):
    """An outside Task peer for the unpaid UI fixture, reached through the real SDK."""

    def __init__(self, subject: str, *, organization=None):
        super().__init__([], script=self.answer, person="user:" + subject, organization=organization)
        self.readiness = {"model": "scripted:journey-fixture"}
        _PEERS.append(self)

    @staticmethod
    def agent_names():
        root = Path(__file__).resolve().parents[1] / "app" / "agent" / "definitions"
        return json.loads((root / "manifest.json").read_text(encoding="utf-8"))["agents"]

    def answer(self, agent, message, call):
        root = Path(__file__).resolve().parents[1] / "app" / "agent" / "definitions"
        definition = json.loads((root / (agent + ".json")).read_text(encoding="utf-8"))
        tools = {"orrery_" + name for name in definition["tools"]["app"]}

        if " asks: " not in message:
            if "concrete verification plan" in message:
                final = {"scope": "Offline fixture receipt check; no network or verification has run",
                         "assumptions": ["The person authorizes their own checks separately"],
                         "steps": [{"title": "Check the local receipt", "method": "file inspection",
                                    "detail": "Read the authorized local receipt", "evidence_produced": "receipt hash"}],
                         "scaffold": {"language": "python", "filename": "check_receipt.py",
                                      "code": "from pathlib import Path\nimport hashlib, json\ndata = Path('fixture-receipt.txt').read_bytes()\nassert data == b'Authorized offline fixture receipt\\n'\nprint(json.dumps({'scope':'local fixture receipt integrity only','sha256':hashlib.sha256(data).hexdigest(),'passed':True}))\n"},
                         "exit_criteria": ["Attach actual dated output before claiming execution"], "estimated_days": 1}
            elif "Draft its result" in message:
                final = {"result": "partial", "title": "Offline fixture: execution evidence still needed",
                         "scope": "Review of the provider's existing records only", "summary": "No execution result is available.",
                         "share": [], "keep_private": [], "evidence": [], "bound": None, "tlp": "GREEN"}
                listed = call("list_files")
                if any(f["path"] == "journey-verification-result.md" for f in listed["files"]):
                    read = call("read_file", path="journey-verification-result.md", start=1, end=1)
                    quote = read["text"].strip().partition("  ")[2]
                    final.update(title="Offline fixture: scoped local execution evidence", summary=quote,
                                 scope=quote, evidence=["journey-verification-result.md:1"],
                                 share=[{"what": quote, "answers": "only local fixture receipt integrity, not the broader target question",
                                         "source": "journey-verification-result.md:1", "quote": quote}])
            else:
                final = {"summary": "Offline fixture ranking", "recommendations": []}
        elif "orrery_open_needs" in tools and any(word in message.partition(" asks: ")[2].split("\n\n", 1)[0].casefold() for word in ("status", "どうな", "結果確認")):
            workspace = call("workspace")
            final = {"answer": "Saved publication status for this organization: " + json.dumps(workspace["your_results"]) +
                               ". " + workspace["fund_note"] + " Nothing was published again.", "citations": []}
        elif "orrery_open_needs" in tools:
            needs = call("open_needs")
            rows = [n for n in needs.get("needs") or [] if n.get("covers")]
            if not rows:
                final = {"answer": "No eligible open need is visible for this organization. Nothing was claimed or published. "
                                   "The verification fund is simulated; no payout was earned.", "citations": []}
            else:
                chosen = rows[0]
                nid = chosen["need"]
                detail = call("need", id=nid)
                question = message.partition(" asks: ")[2].split("\n\n", 1)[0].casefold()
                if "plan" in question or "計画" in question:
                    plan = call("plan_verification", need=nid)
                    final = {"answer": f"Prepared a verification plan for {nid}. It is a scaffold, not an executed test. "
                                       f"Scope: {(plan.get('plan') or plan).get('scope')}. No result was published. "
                                       "The verification fund is simulated; this is not income.", "citations": []}
                elif "publish" in question or "公開" in question:
                    draft = call("draft_result", need=nid)
                    prepared = call("publish_result", need=nid) if "error" not in draft else draft
                    final = {"answer": f"Prepared the result for {nid}; it waits for your exact Share review. "
                                       f"{prepared.get('note') or prepared.get('error')}. "
                                       "No verification execution or publication is implied. The fund is simulated.", "citations": []}
                else:
                    prepared = call("claim_need", need=nid)
                    final = {"answer": f"A visible need is {nid}: {detail.get('question') or chosen.get('title')}. "
                                       f"Your result counts as verified: {chosen.get('your_answer_counts')}. "
                                       f"{prepared.get('note')}. It has not been claimed or executed. "
                                       "The verification fund is simulated; no actual payout is available.", "citations": []}
        else:
            data = call("analysis")
            files = call("inventory")
            findings = data.get("findings") or []
            title = findings[0].get("title") if findings else "No stored finding"
            final = {"answer": f"This organization's stored risk: {title}. "
                               f"Analysis date: {data.get('analyzed_at') or 'not yet analyzed'}. "
                               f"Read the source and unresolved assumptions before treating it as verified. "
                               f"Asset inventory was read ({', '.join(sorted(files))}). Nothing was published.",
                     "citations": [], "missing": ["The unconfirmed version and relayer key custody still need evidence."]}
        return final
