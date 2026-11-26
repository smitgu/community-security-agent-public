"""orgs/: a sharing draft set aside keeps what it was when it was set aside (shares.json: an item's "dismissed" "was":
"ready", "nothing", "error" or "drafting"), so that it can be brought back as it was. A draft set aside before says it
from what it holds: its draft (ready, or nothing worth sharing when the draft says so), else its error, else none (it
was set aside while it was drafted, and no draft was kept)."""
import json


def _was(x):
    if x.get("draft"):
        return "nothing" if x["draft"].get("worth_sharing") is False else "ready"
    return "error" if x.get("error") else "drafting"


def upgrade(root):
    for path in (root / "orgs").glob("*/shares.json"):
        d = json.loads(path.read_text(encoding="utf-8"))
        for x in d.get("items") or []:
            if x.get("status") == "dismissed" and "was" not in (x.get("dismissed") or {}):
                x["dismissed"] = {**(x.get("dismissed") or {}), "was": _was(x)}
        path.write_text(json.dumps(d, indent=1), encoding="utf-8")
