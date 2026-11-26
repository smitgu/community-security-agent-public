"""Mark needs published before Orrery started storing a private topic hash."""
import json


def upgrade(root):
    path = root / "community.json"
    if not path.exists():
        return
    community = json.loads(path.read_text(encoding="utf-8"))
    for need in community.get("needs") or []:
        # The disclosed title may have been redacted. Keep matching legacy IDs.
        need.setdefault("topic_hash", None)
    path.write_text(json.dumps(community, indent=1), encoding="utf-8")
