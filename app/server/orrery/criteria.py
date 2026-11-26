"""The criteria catalogues an audit's gap view is read against (``app/data/criteria/*.yaml``): each control by its
identifier and a title, never more of a standard's text than its terms allow. NIST CSF 2.0, a US government work, is
quoted as published; ISO/IEC 27001:2022 and the FISC Security Guidelines are listed by identifier with a short title in
Orrery's own words (their text is copyrighted and stays in the institution's licensed copy).

Each control lists the kinds of evidence on record that bear on it (``audit.EVIDENCE``): Orrery's mapping, not the
standard's. A deployment adds a catalogue as one more file in that folder; a catalogue that is not complete, or names
a kind of evidence Orrery does not keep, stops the server with why (``load``), never half-read.
"""
from __future__ import annotations

import functools

import yaml

from .paths import APP_DATA

DIR = APP_DATA / "criteria"
FIELDS = ("id", "name", "publisher", "url", "terms", "covers", "items")


class Invalid(ValueError):
    """A catalogue that is not read, with what is wrong."""


def check(raw: dict, kinds) -> dict:
    """``raw`` as Orrery reads it, or Invalid: every field, unique control ids, each with a title, and evidence only of
    the ``kinds`` Orrery keeps."""
    if not isinstance(raw, dict):
        raise Invalid("a catalogue is an object")
    missing = [k for k in FIELDS if raw.get(k) in (None, "", [])]
    if missing:
        raise Invalid(f"{raw.get('id') or '?'}: missing {', '.join(missing)}")
    seen, items = set(), []
    for x in raw["items"]:
        cid, title = str((x or {}).get("id") or "").strip(), str((x or {}).get("title") or "").strip()
        if not cid or not title or cid in seen:
            raise Invalid(f"{raw['id']}: each control has its own id and a title ({cid or '?'})")
        ev = list(x.get("evidence") or [])
        unknown = [k for k in ev if k not in kinds]
        if unknown:
            raise Invalid(f"{raw['id']} {cid}: no such kind of evidence: {', '.join(map(str, unknown))}")
        seen.add(cid)
        items.append({"id": cid, "title": title, "evidence": ev})
    return {**{k: str(raw.get(k) or "").strip() for k in FIELDS if k != "items"},
            "published": str(raw.get("published") or ""), "items": items}


@functools.cache
def load() -> dict[str, dict]:
    """Every catalogue, by its id (read once)."""
    from .audit import EVIDENCE

    out: dict[str, dict] = {}
    for f in sorted(DIR.glob("*.yaml")):
        c = check(yaml.safe_load(f.read_text(encoding="utf-8")), EVIDENCE)
        if c["id"] in out:
            raise Invalid(f"two catalogues are {c['id']}")
        out[c["id"]] = c
    return out


def get(cid: str) -> dict:
    c = load().get(cid)
    if c is None:
        raise LookupError(f"no criteria catalogue {cid!r}: one of {', '.join(load())}")
    return c


def listing() -> list[dict]:
    """The catalogues as the screen lists them: what each is, its terms and how many controls it covers."""
    return [{**{k: v for k, v in c.items() if k != "items"}, "controls": len(c["items"])} for c in load().values()]
