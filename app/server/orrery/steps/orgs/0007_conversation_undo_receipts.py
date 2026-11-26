"""Give outstanding conversation deletions a receipt for retry, without changing their deadline or private text.

New deletions retain their receipt for at most a minute. A successful restore may keep the same small receipt until
its deadline, so a retry cannot reverse a later deletion. Active conversations need no additional fields.
"""
import json
import uuid


def upgrade(root):
    for path in (root / "orgs").glob("*/conversations.json"):
        data = json.loads(path.read_text(encoding="utf-8"))
        changed = False
        for person in data.get("people", {}).values():
            for items in person.values():
                for conversation in items:
                    deleted = conversation.get("deleted")
                    if deleted and "undo_token" not in deleted:
                        deleted["undo_token"] = uuid.uuid4().hex
                        changed = True
        if changed:
            path.write_text(json.dumps(data, indent=1), encoding="utf-8")
