"""Keep the former organization conversations as read-only history; new conversations belong to each person.

No old turn, source or approval is rewritten. No one is assigned ownership of the former team's conversation.
"""
import json


def upgrade(root):
    for name in ("chat", "provider-chat"):
        for path in (root / "orgs").glob(f"*/{name}.json"):
            d = json.loads(path.read_text(encoding="utf-8"))
            d.update(read_only=True, title="Organization conversation (before 0.3.1)")
            path.write_text(json.dumps(d, indent=1), encoding="utf-8")
