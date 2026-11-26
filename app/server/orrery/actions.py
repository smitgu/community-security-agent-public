"""Countermeasure generators: patches, VEX statements, CACAO playbooks.

Patches are produced as unified diffs against the uploaded files and are
returned for download; nothing is pushed anywhere.
"""
from __future__ import annotations

import difflib
import json
import re

from risk_triage.extract_org import json_object

from .exports import cacao, csaf_vex


def upgrade_patch(files: dict[str, str], packages: list[str] | str, to: str) -> dict:
    """A patch raising ``packages`` to ``to`` in each package.json and package-lock.json. A lockfile it cannot read is
    left as it is, and the note names it with why."""
    pkgs = [packages] if isinstance(packages, str) else [p for p in packages if p]
    diffs = []
    changed = []
    unread = []
    for path, text in sorted(files.items()):
        name = path.rsplit("/", 1)[-1]
        if name not in ("package.json", "package-lock.json"):
            continue
        new = text
        if name == "package.json":
            for package in pkgs:
                new = re.sub(rf'("{re.escape(package)}"\s*:\s*")[^"]+(")', rf"\g<1>{to}\g<2>", new)
        else:
            lock, why = json_object(text)
            try:
                hit = False
                for k, v in ((lock or {}).get("packages") or {}).items():
                    for package in pkgs:
                        if k == "" and package in (v.get("dependencies") or {}):
                            v["dependencies"][package] = to
                            hit = True
                    if any(k.endswith("node_modules/" + package) for package in pkgs):
                        v["version"] = to
                        if "resolved" in v:
                            v["resolved"] = re.sub(r"-\d+\.\d+\.\d+\.tgz$", f"-{to}.tgz", v["resolved"])
                        v.pop("integrity", None)
                        hit = True
                if hit:
                    new = json.dumps(lock, indent=2) + "\n"
            except (AttributeError, TypeError) as e:  # an entry that is not an object
                why = f"not an npm lockfile: {e}"[:200]
            if why:
                unread.append(f"{path} was not changed: {why}.")
        if new != text:
            changed.append(path)
            diffs.append("".join(difflib.unified_diff(text.splitlines(True), new.splitlines(True), f"a/{path}", f"b/{path}")))
    note = "Regenerate the lockfile with `npm install` and run the test suite before deploying." if changed else \
        "" if unread else f"No manifest in the upload declares {', '.join(pkgs)}."
    return {"kind": "patch", "files": changed, "diff": "\n".join(diffs), "note": " ".join([*unread, note]).strip()}


def pin_patch(files: dict[str, str], component_paths: list[str]) -> dict:
    diffs, changed = [], []
    for path, text in sorted(files.items()):
        if not any(path.startswith(p + "/") for p in component_paths):
            continue
        name = path.rsplit("/", 1)[-1]
        new = text
        if name == "package.json":
            new = re.sub(r'(":\s*")[\^~]([0-9])', r"\g<1>\g<2>", text)
        elif name == "Dockerfile":
            new = re.sub(r"COPY package\.json (\./|\.)", r"COPY package.json package-lock.json \1", text)
            new = re.sub(r"RUN npm install\b", "RUN npm ci --ignore-scripts", new)
        if new != text:
            changed.append(path)
            diffs.append("".join(difflib.unified_diff(text.splitlines(True), new.splitlines(True), f"a/{path}", f"b/{path}")))
    return {"kind": "patch", "files": changed, "diff": "\n".join(diffs),
            "note": "Commit a lockfile generated from a known-good registry snapshot; `--ignore-scripts` blocks install-time scripts."}


def vex(org_name: str, assessment: dict, item: dict, product: str) -> dict:
    vid = item["id"]
    return csaf_vex(org_name, f"{org_name}: {vid} not affected in {product}", [{"name": product, "product_id": "P1"}], [{
        "ids": [{"system_name": "OSV", "text": vid}],
        "product_status": {"known_not_affected": ["P1"]},
        "flags": [{"label": "vulnerable_code_not_in_execute_path", "product_ids": ["P1"]}],
        "threats": [{"category": "impact", "details": assessment.get("downgrade_reason") or "", "product_ids": ["P1"]}],
    }])


def playbook(org_name: str, assessment: dict, component: dict) -> dict:
    steps = [("Confirm applicability", "; ".join(assessment.get("unconfirmed") or ["Confirm the precondition holds"]))]
    for x in assessment.get("actions") or []:
        if x["type"] == "patch":
            steps.append((x["label"], f"Prepare and review the change for {component.get('name')}"))
        if x["type"] == "watch":
            steps.append((x["label"], "Enable on-chain alerting for the affected addresses and dependencies"))
    steps += [("Decision", assessment.get("decision") or "Decide and record"),
              ("Record outcome", "Record the decision, evidence and reviewer; share a structured finding if useful to others")]
    return cacao(org_name, f"{assessment['title']} — {component.get('name')}",
                 [{"name": n, "description": d} for n, d in steps], "remediation")
