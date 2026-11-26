"""Actions offered to the organization for a finding: an upgrade patch, a VEX record, a
watch rule on the live chain, a response playbook. Offering them decides nothing; the
person running the analysis chooses."""
from __future__ import annotations

from .model import Component, Item


def fixed_version(it: Item) -> str | None:
    for p in it.packages:
        for r in p.get("ranges") or []:
            for ev in r.get("events", []):
                if "fixed" in ev:
                    return ev["fixed"]
    return None


def actions_for(it: Item | None, c: Component | None, state: str) -> list[dict]:
    if state == "ruled_out":
        return [{"type": "vex", "label": "Record VEX: not_affected"}] if it is not None and it.kind == "advisory" else []
    acts = []
    fx = fixed_version(it) if it is not None and it.kind == "advisory" else None
    if fx and c is not None:
        pks = [p["name"] for p in it.packages if any(pp.name == p["name"] for pp in c.packages)]
        acts.append({"type": "patch", "label": f"Generate upgrade patch ({', '.join(pks)} → {fx})", "package": pks[0] if pks else None,
                     "packages": pks, "to": fx})
    if c is not None and any(p.spec and not p.locked and not p.version for p in c.packages):
        acts.append({"type": "patch", "label": "Pin exact versions and build with npm ci", "pin": True})
    if c is not None and c.depends_on:
        acts.append({"type": "watch", "label": "Watch dependencies for abnormal outflows", "targets": c.depends_on[:4]})
    if c is not None and c.addresses:
        acts.append({"type": "watch", "label": "Alert on flows touching this component's addresses", "addresses": c.addresses[:6]})
    acts.append({"type": "playbook", "label": "Draft response playbook (CACAO)"})
    return acts
