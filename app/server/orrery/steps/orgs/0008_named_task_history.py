"""Keep unknown historical Task metadata explicit without changing retained private history."""
import json


def _object(value, name):
    if not isinstance(value, dict):
        raise ValueError(f"{name} must be a JSON object")
    return value


def upgrade(root):
    for path in sorted((root / "orgs").glob("*/conversations.json")):
        data = _object(json.loads(path.read_text(encoding="utf-8")), "conversations")
        people = _object(data.get("people", {}), "conversation owners")
        changed = False
        for owner in people.values():
            owner = _object(owner, "conversation owner")
            for kind in ("org", "verifier"):
                if kind not in owner:
                    continue
                rows = owner[kind]
                if not isinstance(rows, list):
                    raise ValueError("conversations must be a JSON list")
                for row in rows:
                    turns = _object(row, "conversation").get("turns", [])
                    if not isinstance(turns, list):
                        raise ValueError("conversation turns must be a JSON list")
                    for turn in turns:
                        turn = _object(turn, "conversation turn")
                        for field in ("context_id", "task_id", "stop_pending"):
                            if field not in turn:
                                turn[field] = None
                                changed = True
        if changed:
            path.write_text(json.dumps(data, indent=1) + "\n", encoding="utf-8")
