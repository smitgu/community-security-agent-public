"""Record an unknown model for earlier information requests that lack one."""
import json


def upgrade(root):
    for path in (root / "orgs").glob("*/triage.json"):
        triage = json.loads(path.read_text(encoding="utf-8"))
        missing = [row for row in triage.get("requests") or [] if not isinstance(row.get("llm"), str)]
        if missing:
            for row in missing:
                row["llm"] = ""
            path.write_text(json.dumps(triage, indent=1) + "\n", encoding="utf-8")
