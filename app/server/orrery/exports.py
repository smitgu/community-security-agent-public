"""Exports in standard formats: CSAF VEX, STIX 2.1, in-toto statements.

They show that the method speaks the existing standards. Where a standard has
no field for what the method produces (a verification request, a loss bound),
the export uses that standard's extension mechanism (``x_orrery_*`` properties,
a custom predicate type) and says so.
"""
from __future__ import annotations

import hashlib
import re
import uuid

from risk_triage.sources import now_iso

from . import tlp as TLP
from .commons import need_tlp
from .formats import stix_pattern
from .share import public_evidence


ECO_PURL = {"npm": "npm", "PyPI": "pypi", "Go": "golang", "crates.io": "cargo"}


def csaf_vex(org_name: str, title: str, products: list[dict], vulnerabilities: list[dict]) -> dict:
    """A CSAF 2.0 VEX document published by the organization (a draft for it to review)."""
    now = now_iso()
    return {
        "document": {
            "category": "csaf_vex", "csaf_version": "2.0", "lang": "en", "title": title,
            "publisher": {"category": "user", "name": org_name,
                          "namespace": "https://example.invalid/" + re.sub(r"\W+", "-", org_name.lower())},
            "tracking": {"id": f"VEX-{uuid.uuid4().hex[:8]}", "status": "draft", "version": "1",
                         "initial_release_date": now, "current_release_date": now,
                         "revision_history": [{"number": "1", "date": now, "summary": "Drafted by Orrery"}]},
        },
        "product_tree": {"full_product_names": products},
        "vulnerabilities": vulnerabilities,
    }


def cacao(created_by: str, title: str, steps: list[dict], playbook_type: str, agents: dict | None = None,
          targets: dict | None = None) -> dict:
    """A CACAO 2.0 playbook whose action steps run in the order given."""
    ids = [f"action--{uuid.uuid4()}" for _ in steps]
    start, end = f"start--{uuid.uuid4()}", f"end--{uuid.uuid4()}"
    flow = {start: {"type": "start", "on_completion": ids[0] if ids else end}}
    for i, (sid, step) in enumerate(zip(ids, steps)):
        flow[sid] = {"type": "action", **step, "on_completion": ids[i + 1] if i + 1 < len(ids) else end}
    flow[end] = {"type": "end"}
    now = now_iso()
    return {"type": "playbook", "spec_version": "cacao-2.0", "id": f"playbook--{uuid.uuid4()}", "name": title,
            "created_by": created_by, "created": now, "modified": now, "playbook_types": [playbook_type],
            "workflow_start": start, "workflow": flow, "agent_definitions": agents or {}, "target_definitions": targets or {}}


def org_vex(org_name: str, org: dict, assessments: list[dict], items: dict) -> dict:
    """The organization's own CSAF 2.0 VEX for every advisory that was assessed."""
    products: list[dict] = []
    pid_of: dict[tuple[str, str], str] = {}
    for c in org.get("components", []):
        for p in c.get("packages", []):
            key = (c["id"], p["name"])
            if key in pid_of:
                continue
            pid = f"CSAFPID-{len(pid_of) + 1:04d}"
            pid_of[key] = pid
            ver = p.get("version") or p.get("spec") or ""
            eco = ECO_PURL.get(p["ecosystem"], str(p["ecosystem"]).lower())
            products.append({"name": f"{c['name']} / {p['name']} {ver}".strip(), "product_id": pid,
                             "product_identification_helper": {"purl": f"pkg:{eco}/{p['name'].replace('@', '%40')}@{ver}"}})
    by_vuln: dict[str, dict] = {}
    for a in assessments:
        it = items.get(a["item_id"])
        if not it or it.kind != "advisory":
            continue
        comp = next((c for c in org.get("components", []) if c["id"] == a["component_id"]), None)
        names = {p.get("name") for p in it.packages}
        pids = [pid_of[(a["component_id"], p["name"])] for p in (comp or {}).get("packages", []) if p["name"] in names]
        if not pids:
            continue
        status = {"confirmed": "known_affected", "ruled_out": "known_not_affected"}.get(a["applicability"], "under_investigation")
        v = by_vuln.setdefault(it.id, {"ids": [{"system_name": "OSV", "text": it.id}], "product_status": {}, "flags": [],
                                       "threats": [], "notes": [{"category": "summary", "text": it.title[:300]}]})
        v["product_status"].setdefault(status, []).extend(pids)
        if status == "known_not_affected":
            reason = a.get("downgrade_reason") or ""
            if "not referenced" in reason:
                label = "vulnerable_code_not_in_execute_path"
            elif "outside" in reason or "cannot resolve" in reason:
                label = "vulnerable_code_not_present"
            else:
                label = "inline_mitigations_already_exist"
            v["flags"].append({"label": label, "product_ids": pids})
            v["threats"].append({"category": "impact", "details": reason[:500], "product_ids": pids})
        elif status == "under_investigation":
            v["threats"].append({"category": "impact", "details": ("; ".join(a.get("unconfirmed") or []) or "being confirmed")[:500],
                                 "product_ids": pids})
        else:
            v["threats"].append({"category": "impact", "details": "; ".join(a.get("because") or [])[:500], "product_ids": pids})
    return csaf_vex(org_name, f"{org_name}: exploitability of known vulnerabilities in its deployed components", products,
                    list(by_vuln.values()))


def _sid(kind: str, key: str) -> str:
    return f"{kind}--{uuid.uuid5(uuid.NAMESPACE_URL, 'orrery:' + kind + ':' + key)}"


TLP_MARKING = {
    "CLEAR": "marking-definition--613f2e26-407d-48c7-9eca-b8e91df99dc9",
    "GREEN": "marking-definition--34098fce-860f-48ae-8e50-ebd3cc5e41da",
    "AMBER": "marking-definition--f88d31f6-486f-44da-b317-01333bde0b82",
    "AMBER+STRICT": "marking-definition--939a9414-2ddd-4d32-a0cd-375ea402b003",
    "RED": "marking-definition--e828b379-4e03-4974-9ac4-e53a884c97c1",
}


def _tlp(value) -> list[str]:
    return [TLP_MARKING[TLP.level(value or "GREEN")]]  # a value that is not a TLP 2.0 label is marked RED


def community_stix(community: dict, name_of) -> dict:
    """Information needs and verification results as a STIX 2.1 bundle.

    STIX has no object for "a question organizations need answered", how many hold
    it, or "a loss bound"; those travel as Notes with ``x_orrery_*`` properties. A
    result's typed indicators become STIX indicators (``formats.stix_pattern``), each
    referenced by the result's Note; a type STIX has no observable for stays in the
    Note (``x_orrery_indicators``).
    """
    now = now_iso()
    objs: list[dict] = []
    for m in community.get("members", []):
        objs.append({"type": "identity", "spec_version": "2.1", "id": _sid("identity", m["id"]), "created": now, "modified": now,
                     "name": m["name"], "identity_class": "organization", "x_orrery_sample": bool(m.get("sample"))})
    for v in community.get("verifiers", []):
        objs.append({"type": "identity", "spec_version": "2.1", "id": _sid("identity", v["id"]), "created": now, "modified": now,
                     "name": v["name"], "identity_class": "organization", "roles": ["verifier"], "x_orrery_sample": bool(v.get("sample"))})
    targets = {r["target"] for r in community.get("needs", [])} | {f["target"] for f in community.get("findings", [])}
    for t in sorted(targets):
        objs.append({"type": "infrastructure", "spec_version": "2.1", "id": _sid("infrastructure", t), "created": now,
                     "modified": now, "name": name_of(t), "x_orrery_target": t})
    for r in community.get("needs", []):
        requesters = r.get("requesters", [])
        objs.append({
            "type": "note", "spec_version": "2.1", "id": _sid("note", r["id"]), "created": now, "modified": now,
            "abstract": r["title"], "content": r["question"], "object_refs": [_sid("infrastructure", r["target"])],
            "labels": ["information-need", r.get("question_type", "need"), r.get("status", "open")],
            "object_marking_refs": _tlp(need_tlp(r)),
            "x_orrery_evidence_needed": r.get("evidence_needed", []),
            "x_orrery_requesters": {"institutions": sum(1 for x in requesters if x.get("role") == "institution"),
                               "supervisors": sum(1 for x in requesters if x.get("role") == "supervisor"),
                               "exposure_bands": [x.get("exposure_band") for x in requesters if x.get("exposure_band")]},
        })
    for f in community.get("findings", []):
        refs = [_sid("infrastructure", f["target"])] + ([_sid("note", f["request_id"])] if f.get("request_id") else [])
        rest = []
        for i in f.get("indicators") or []:
            pat = stix_pattern(i.get("type"), str(i.get("value") or ""))
            if not pat:
                rest.append(i)
                continue
            iid = _sid("indicator", f"{f['id']}:{i.get('value')}")
            objs.append({"type": "indicator", "spec_version": "2.1", "id": iid, "created": f["at"], "modified": f["at"],
                         "created_by_ref": _sid("identity", f["verifier_id"]), "pattern": pat, "pattern_type": "stix",
                         "valid_from": f["at"], "description": i.get("note") or "", "object_marking_refs": _tlp(f.get("tlp"))})
            refs.append(iid)
        objs.append({
            "type": "note", "spec_version": "2.1", "id": _sid("note", f["id"]), "created": f["at"], "modified": f["at"],
            "created_by_ref": _sid("identity", f["verifier_id"]), "abstract": f["title"], "content": f["summary"] or f["title"],
            "object_refs": refs, "labels": ["verification-result", f["result"]], "object_marking_refs": _tlp(f.get("tlp")),
            "x_orrery_scope": f.get("scope"), "x_orrery_methods": f.get("methods", []), "x_orrery_bound": f.get("bound"),
            # whether its provider was on the community's trusted verifier list for the target when it was published
            "x_orrery_verification": _verification(f),
            **({"x_orrery_indicators": rest} if rest else {}),
        })
    return {"type": "bundle", "id": f"bundle--{uuid.uuid4()}", "objects": objs}


def _verification(f: dict) -> dict:
    """A result's verdict as an export carries it: verified (since when its provider's entry holds, and what the
    approval rests on) or unverified (and why), and whether it is its provider's own declaration about what it operates
    or maintains (``first_party``: true, false, or null when it was not recorded). Who approved it stays with the
    operator. Every result keeps its verdict from the moment it is published (``trusted.verdict``): one without is a
    fault where it was made, never exported."""
    v = f["verification"]
    return {k: v[k] for k in ("status", "why", "since", "until", "basis", "first_party") if k in v}


def intoto_statement(f: dict) -> dict:
    """A verification result as an in-toto Statement v1 (unsigned in the demo)."""
    subject = f.get("scope") or f["target"]
    return {
        "_type": "https://in-toto.io/Statement/v1",
        "subject": [{"name": subject[:200], "digest": {"sha256": hashlib.sha256(subject.encode()).hexdigest()}}],
        "predicateType": "https://risk-triage.example/verification-result/v0.1",
        "predicate": {
            "verifier": f["verifier_name"], "request": f.get("request_id"), "target": f["target"], "result": f["result"],
            "scope": f.get("scope"), "methods": f.get("methods", []), "bound": f.get("bound"),
            "evidence": public_evidence(f.get("evidence")), "issued": f["at"], "tlp": f.get("tlp"),
            "verification": _verification(f),
        },
        "x_note": "Unsigned in this demo. In use it would be signed (DSSE, e.g. with Sigstore) and could be registered in a SCITT log.",
    }
