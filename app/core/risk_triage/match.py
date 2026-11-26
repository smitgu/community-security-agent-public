"""Mechanical matching of one new item against one organization's inventory, without a model.

The inventory is what can be parsed from the organization's files (``extract_org``: packages with their
installed or declared versions, every address and host with the lines it is on) and what its analysis
established (its components, their own addresses and what they depend on). An item matches when:

* it names an affected package version range that contains the installed version (``installed``), or that the
  declared range admits when nothing pins the version (``declared``), checked as the ``advisories`` tool checks; or
  it names a package the organization uses whose installed version or declared range cannot be read under its
  ecosystem's rules (``unknown``: never taken as unaffected, the alert says it was not compared and why);
* it lists an address that the organization's files reference (``listed``);
* it is about something one of the organization's components depends on (``depends``);
* it names a domain indicator that the organization's files use as a host (``host``).

Each match carries the reference it rests on, so the alert can be checked by a person in seconds. Nothing here
decides whether the item applies: that is the agent's triage, which follows.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from . import extract_org as ex
from .model import Item, PackageRef
from .tools import ECO, _fixed, _version_check


@dataclass
class Inventory:
    org: str
    packages: list[PackageRef] = field(default_factory=list)
    addresses: dict[str, list[str]] = field(default_factory=dict)  # address -> "path:line" refs in the files
    hosts: dict[str, list[str]] = field(default_factory=dict)  # host -> refs
    targets: dict[str, list[str]] = field(default_factory=dict)  # dependency target -> component ids
    paths: dict[str, list[str]] = field(default_factory=dict)  # component id -> its directories

    def component_of(self, path: str | None) -> str | None:
        if not path:
            return None
        f = path.rsplit(":", 1)[0] if path.rsplit(":", 1)[-1].isdigit() else path
        best = None
        for cid, ps in self.paths.items():
            for p in ps:
                p = p.rstrip("/")
                if p and (f == p or f.startswith(p + "/")) and (best is None or len(p) > best[1]):
                    best = (cid, len(p))
        return best[0] if best else None

    def ecosystems(self) -> set[str]:
        return {p.ecosystem for p in self.packages if p.ecosystem}


def inventory(org_id: str, facts: ex.MechanicalFacts, org: dict | None = None) -> Inventory:
    inv = Inventory(org_id, packages=list(facts.packages))
    inv.addresses = {a: [f"{h.file}:{h.line}" for h in hs][:4] for a, hs in facts.addresses.items()}
    inv.hosts = {h: [f"{x.file}:{x.line}" for x in hs][:4] for h, hs in facts.hosts.items()}
    for c in (org or {}).get("components") or []:
        cid = c.get("id")
        if not cid:
            continue
        inv.paths[cid] = [str(p) for p in c.get("paths") or []]
        for a in c.get("addresses") or []:
            inv.addresses.setdefault(str(a).lower(), [])
        for t in c.get("depends_on") or []:
            inv.targets.setdefault(t, []).append(cid)
    return inv


def match(it: Item, inv: Inventory, new_addresses: list[str] | None = None) -> list[dict]:
    """How ``it`` touches the organization, mechanically; empty when it does not."""
    out: list[dict] = []
    for ap in it.packages or []:
        eco = ECO.get(str(ap.get("ecosystem")).lower(), ap.get("ecosystem"))
        for p in inv.packages:
            if p.ecosystem != eco or p.name != ap.get("name"):
                continue
            chk = _version_check(p, ap)
            if chk.get("in_affected_range"):
                strength, what = "installed", f"{p.name} {p.version} ({chk['source']}) is in the affected range {chk.get('range')}"
            elif chk.get("range_admits_affected"):
                strength, what = "declared", (f"{p.name} is declared as {p.spec} with no lockfile; the range admits "
                                              f"affected versions ({chk.get('range')})")
            elif chk.get("not_compared"):
                strength, what = "unknown", (f"{p.name} {p.version or p.spec} could not be compared with the affected "
                                             f"range, so it may be affected: {chk['not_compared']}")
            else:
                continue
            fixed = _fixed(ap)
            out.append({"kind": "package", "strength": strength, "what": p.name, "ref": p.file,
                        "component": inv.component_of(p.file),
                        "detail": what + (f"; fixed in {', '.join(fixed)}" if fixed else "")})
    for a in (new_addresses if new_addresses is not None else it.addresses) or []:
        refs = inv.addresses.get(str(a).lower())
        if refs is not None:
            ref = refs[0] if refs else None
            out.append({"kind": "address", "strength": "listed", "what": str(a).lower(), "ref": ref,
                        "component": inv.component_of(ref),
                        "detail": f"{a} is listed in {it.title}" + (f" and referenced at {ref}" if ref else
                                                                    " and is one of your components' addresses")})
    for t in it.targets or []:
        if t in inv.targets:
            comps = sorted(set(inv.targets[t]))
            out.append({"kind": "target", "strength": "depends", "what": t, "ref": None,
                        "component": comps[0] if comps else None,
                        "detail": f"{', '.join(comps)} depend{'s' if len(comps) == 1 else ''} on {t}, which {it.title} is about"})
    for ind in (it.stats or {}).get("indicators") or []:
        if not isinstance(ind, dict) or str(ind.get("type")).lower() not in ("domain", "domain-name", "hostname", "url"):
            continue
        v = str(ind.get("value") or "").lower().removeprefix("https://").removeprefix("http://").split("/")[0]
        for h, refs in inv.hosts.items():
            if v and (h == v or h.endswith("." + v)):
                ref = refs[0] if refs else None
                out.append({"kind": "host", "strength": "host", "what": h, "ref": ref, "component": inv.component_of(ref),
                            "detail": f"{h} is named in {it.title} and used at {ref}"})
    return out


def worth_an_incident(it: Item, matches: list[dict]) -> bool:
    """Whether a match opens an incident (the first line: a response plan at once), or only raises the alert
    and the targeted triage: an address or host contact, an incident at a dependency, a malicious package, or a
    critical or high advisory whose affected range holds the installed version. A report or a result that is only
    about a dependency raises the alert and the triage (a member's result showing an issue opens its own incidents,
    ``first_line``)."""
    for m in matches:
        if m["kind"] in ("address", "host"):
            return True
        if m["kind"] == "target" and it.kind == "incident":
            return True
        if m["kind"] == "package" and (it.id.startswith("MAL-") or (m["strength"] == "installed"
                                                                     and (it.severity in ("critical", "high")))):
            return True
    return False
