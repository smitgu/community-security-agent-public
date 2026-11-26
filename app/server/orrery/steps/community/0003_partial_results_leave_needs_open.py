"""community.json: a counted partial result answers only the part it covers, and the need stays open for the rest
(``partly``: the counted partial results). A need such a result closed is open again, with it under ``partly`` and no
``finding``: in progress when a provider claimed it, else open. The ledger stays as it is."""
import json


def upgrade(root):
    path = root / "community.json"
    if not path.exists():
        return
    d = json.loads(path.read_text(encoding="utf-8"))
    findings = {f.get("id"): f for f in d.get("findings") or []}
    for n in d.get("needs") or []:
        f = findings.get(n.get("finding")) if n.get("status") == "answered" else None
        if f and f.get("result") == "partial" and (f.get("verification") or {}).get("status") == "verified":
            n["partly"] = [n.pop("finding")]
            n["status"] = "in-progress" if n.get("claims") else "open"
    path.write_text(json.dumps(d, indent=1), encoding="utf-8")
