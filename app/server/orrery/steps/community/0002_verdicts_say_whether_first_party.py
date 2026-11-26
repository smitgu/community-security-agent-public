"""community.json: a result's verdict says whether its provider operates or maintains what it is about, its own
declaration (``first_party``); for a result published before that was recorded, it says it was not (None)."""
import json


def upgrade(root):
    path = root / "community.json"
    if not path.exists():
        return
    d = json.loads(path.read_text(encoding="utf-8"))
    for f in d.get("findings") or []:
        v = f.get("verification")
        if isinstance(v, dict) and "first_party" not in v:
            v["first_party"] = None
    path.write_text(json.dumps(d, indent=1), encoding="utf-8")
