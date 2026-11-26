"""orgs/: a step of an incident's plan that a person approved is recorded as prepared, not executed (incidents.json:
an execution's "status"): Orrery prepares what would run and runs nothing, where it was recorded as "executed
(sandbox)". The history (history.jsonl), appended to only, keeps its "executed" events as they are."""
import json


def upgrade(root):
    for path in (root / "orgs").glob("*/incidents.json"):
        d = json.loads(path.read_text(encoding="utf-8"))
        for x in d.get("items") or []:
            for run in x.get("executions") or []:
                if run.get("status") == "executed (sandbox)":
                    run["status"] = "prepared, not executed"
        path.write_text(json.dumps(d, indent=1), encoding="utf-8")
