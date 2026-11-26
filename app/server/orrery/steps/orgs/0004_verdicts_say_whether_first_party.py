"""orgs/: what an organization keeps of a result's verdict says whether the result is its provider's own declaration
about what it operates or maintains (``first_party``): an answer it published (shares.json, an item's "published"
"verification"), and the results about a chokepoint's target and its counted loss bound (triage.json, a chokepoint's
"verified_by" and its "loss_bound" when "verified"). What was kept before that was recorded says it was not (None)."""
import json


def _each(root, name, change):
    for path in (root / "orgs").glob(f"*/{name}"):
        d = json.loads(path.read_text(encoding="utf-8"))
        change(d)
        path.write_text(json.dumps(d, indent=1), encoding="utf-8")


def _not_recorded(v):
    if isinstance(v, dict) and "first_party" not in v:
        v["first_party"] = None


def _shares(d):
    for x in d.get("items") or []:
        _not_recorded((x.get("published") or {}).get("verification"))


def _triage(d):
    for c in d.get("chokepoints") or []:
        for v in c.get("verified_by") or []:
            _not_recorded(v)
        if (c.get("loss_bound") or {}).get("status") == "verified":
            _not_recorded(c["loss_bound"])


def upgrade(root):
    _each(root, "shares.json", _shares)
    _each(root, "triage.json", _triage)
