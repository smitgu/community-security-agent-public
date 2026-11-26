"""Prepare result and disclosure withdrawal history without changing any published verdict or contribution.

Existing results remain active. Old requester signals, recipients, delivery retries and closed fund ledgers stay as
they were; future withdrawals preserve their original signals in the private withdrawn_requesters container.
"""
import json


def upgrade(root):
    path = root / "community.json"
    if not path.exists():
        return
    d = json.loads(path.read_text(encoding="utf-8"))
    for n in d.get("needs") or []:
        n.setdefault("withdrawn_requesters", [])
    for f in d.get("findings") or []:
        f.setdefault("withdrawal", None)
    path.write_text(json.dumps(d, indent=1), encoding="utf-8")
