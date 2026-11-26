"""Grounding: how each fact about the user is known, decided without a model.

A model can extract a dependency with a quote, but a quote that exists in a file
does not by itself support the claim. These checks are deliberately simple and
transparent, so that a reader (or another agent) can see why a fact counts:

* a dependency is *parsed* when it was read from code or configuration;
* *supported* when the quoted passage names the dependency and either names the
  component or sits in the component's own files;
* *unsupported* when a quote exists but does not connect the two;
* *inferred* when there is no quote at all;
* *verified* when a party attested it (set elsewhere, never here).

A value figure is *stated* when the uploaded files contain that amount,
*unsupported* when they do not, and *missing* when no figure was given.
Nothing here estimates a loss: a loss bound is either shared by someone who
verified it, or reported as missing.
"""
from __future__ import annotations

import re
from collections.abc import Callable

from .extract_org import CodeIndex
from .model import Component, Dependency, OrgContext

GENERIC = {"service", "worker", "monitor", "contract", "contracts", "wallet", "system", "the", "and", "infra", "node", "kairos", "pay"}


def _words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9]+", text.lower()) if len(w) >= 4 and w not in GENERIC}


def _mentions_component(c: Component, text: str) -> bool:
    t = text.lower()
    names = _words(c.name) | _words(c.id.replace("-", " "))
    return any(re.search(r"(?<![a-z0-9])" + re.escape(n), t) for n in names)


def _mentions_target(target: str, text: str, resolve_text: Callable[[str], list[str]], target_name: str) -> bool:
    if target in (resolve_text(text) or []):
        return True
    words = _words(target_name) | _words(target.split(":")[-1].replace("-", " "))
    t = text.lower()
    return any(re.search(r"(?<![a-z0-9])" + re.escape(w), t) for w in words)


def dependency_support(d: Dependency, c: Component | None, resolve_text, target_name: str) -> tuple[str, str]:
    if d.support == "verified":
        return "verified", d.support_note
    if d.origin == "mechanical":
        ref = d.evidence[0].ref if d.evidence else ""
        return "parsed", f"read from {ref}" if ref else "read from code or configuration"
    quotes = [e for e in d.evidence if e.origin == "quoted" and e.excerpt]
    if not quotes:
        return "inferred", "no quote supports this dependency"
    for e in quotes:
        path = e.ref.split(":")[0]
        in_own_files = bool(c) and any(cp and (path == cp or path.startswith(cp + "/")) for cp in c.paths)
        names_target = _mentions_target(d.target, e.excerpt, resolve_text, target_name)
        names_component = bool(c) and (in_own_files or _mentions_component(c, e.excerpt))
        if names_target and names_component:
            return "supported", f"{e.ref} names both"
    missing = []
    e = quotes[0]
    if not _mentions_target(d.target, e.excerpt, resolve_text, target_name):
        missing.append(target_name)
    if c and not _mentions_component(c, e.excerpt):
        missing.append(c.name)
    return "unsupported", f"the quote at {e.ref} does not mention {' or '.join(missing) or 'the relation'}"


def _amount_patterns(v: float) -> list[str]:
    pats = []
    if v >= 1e6:
        m = v / 1e6
        pats += [f"{m:g}m", f"{m:g} m", f"{m:g} million", f"{int(v):,}"]
    elif v >= 1e3:
        k = v / 1e3
        pats += [f"{k:g}k", f"{k:g} k", f"{int(v):,}", f"{k:g},000"]
    else:
        pats += [f"{v:g}"]
    return pats


def value_basis(c: Component, index: CodeIndex) -> dict:
    if c.value_at_risk_usd is None:
        return {"status": "missing", "note": "no value figure for this component"}
    for pat in _amount_patterns(c.value_at_risk_usd):
        rx = re.compile(r"(?<![\d.])\$?" + re.escape(pat).replace(r"\ ", r"\s*") + r"(?![\d])", re.I)
        hits = index.search(rx, limit=3)
        if hits:
            h = hits[0]
            return {"status": "stated", "ref": f"{h.file}:{h.line}", "excerpt": h.text.strip()[:200]}
    return {"status": "unsupported", "note": f"no uploaded file states ~{_fmt(c.value_at_risk_usd)}"}


def _fmt(v: float) -> str:
    return f"${v/1e6:,.1f}M" if v >= 1e6 else f"${v/1e3:,.0f}k" if v >= 1e3 else f"${v:,.0f}"


def ground_org(org: OrgContext, index: CodeIndex, resolve_text, name_of) -> OrgContext:
    for d in org.dependencies:
        c = org.component(d.component)
        d.support, d.support_note = dependency_support(d, c, resolve_text, name_of(d.target))
    for c in org.components:
        c.value_basis = value_basis(c, index)
    return org


GROUNDED = ("verified", "parsed", "supported")
