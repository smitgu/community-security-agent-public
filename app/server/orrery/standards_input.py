"""The standards input report: what the community's operation says for the next standards, for the deployment's
operator (a standards body or sharing broker) to export for a standards assessment.

It holds, never naming a member:

* **use per row over time**: for each row of the standards map (``standards_map.STANDARDS_MAP``), existing standards
  and candidates alike, how many shared records carried what the row accounts for (``SHARED_CONTENT``), month by
  month (``YYYY-MM``, from the record's date, else when it was fetched); a record with no such month (an uploaded
  report dated ``2024`` or ``unknown``) is counted under ``date unknown``, never under a month made of part of its
  date. Records from public sources are counted as they are; those members published only when at least the
  threshold of members (``aggregates.threshold``) published them in that row and month, else they are left out and
  counted as left out;
* **examples of what no standard could carry**, from records every member reads (already prepared for sharing by
  their publisher, as published): facts an uploaded document stated that no field of its format carries, indicators
  of no standard type, and the per-fact disclosure of answers (which part of a question each fact answers); without
  their publisher or record id;
* **members' notes** on why a candidate matters to them: each member writes its own on the standards view; it passes
  on as the selected disclosure provider prepares it for TLP:GREEN (its internal names and its own name replaced,
  shown before it is saved), without the member's name, with the month only.

Members' notes are kept in each organization's own folder (``standards-notes.json``); saving and withdrawing one is in
its history.
"""
from __future__ import annotations

import hashlib
import json
import re
import uuid

from risk_triage import __version__
from risk_triage.sources import now_iso

from . import aggregates
from .standards_map import ROWS, SHARED_CONTENT, STANDARDS_MAP, is_candidate

FIELDS = [k.removeprefix("field:") for k in SHARED_CONTENT if k.startswith("field:")]
NOTE_MAX = 600
EXAMPLES = 6  # per kind
DATE_UNKNOWN = "date unknown"  # where a record with no month of its own is counted
_MONTH = re.compile(r"([0-9]{4})-(0[1-9]|1[0-2])(?:$|[-T ])")
_KIND_LABELS = {
    "unmapped-fact": "facts no field of the format carries",
    "untyped-indicator": "indicators of no standard type",
    "question-bound-fact": "facts disclosed with the part of the question each answers",
}


def _rows_of(it) -> set[str]:
    """The map's rows an item's content is accounted for by."""
    keys = {f"item:{it.kind}"} | {f"field:{f}" for f in FIELDS if getattr(it, f, None)}
    keys |= {f"stats:{k}" for k, v in (it.stats or {}).items() if v not in (None, "", [], {})}
    return {SHARED_CONTENT[k] for k in keys if k in SHARED_CONTENT}


def _member_publisher(it) -> str | None:
    """The member that published an item (None for a public source)."""
    st = it.stats or {}
    if st.get("publisher_org"):
        return st["publisher_org"]
    if it.kind == "finding":
        return st.get("verifier") or it.provenance.publisher
    if it.kind in ("need", "verifier") or it.provenance.source_kind == "community":
        return it.provenance.publisher or it.id
    return None


def month_of(it) -> str | None:
    """The month (``YYYY-MM``) an item is of: its date's, else, when it has no date, the month it was fetched; None
    when the one it has is no date with a month (``2024``, ``unknown``, ``Q3 2024``)."""
    value = str((it.date or it.provenance.fetched_at or "")).strip()
    m = _MONTH.match(value)
    return f"{m.group(1)}-{m.group(2)}" if m else None


def use_per_row(records, k: int) -> list[dict]:
    """Per row of the map, the shared records that carried it, by month or under ``undated``."""
    public: dict[tuple[str, str], int] = {}
    member: dict[tuple[str, str], list[set[str]]] = {}  # (row, month) -> the publishers of each member's record
    for r in records:
        rows: set[str] = {"prov", "tlp"} | ({"distribution"} if getattr(r, "restricted", False) else set())
        month, who = None, set()
        for it in r.items:
            rows |= _rows_of(it)
            month = month or month_of(it)
            p = _member_publisher(it)
            if p:
                who.add(p)
        month = month or DATE_UNKNOWN
        for row in rows:
            if who:
                member.setdefault((row, month), []).append(who)
            else:
                public[(row, month)] = public.get((row, month), 0) + 1
    out = []
    for row in STANDARDS_MAP:
        months: dict[str, int] = {}
        left_out = 0
        keys = {m for (rid, m) in list(public) + list(member) if rid == row["id"]}
        for m in sorted(keys):
            n = public.get((row["id"], m), 0)
            recs = member.get((row["id"], m), [])
            if recs and len(set().union(*recs)) >= k:
                n += len(recs)
            elif recs:
                left_out += 1
            if n:
                months[m] = n
        undated = months.pop(DATE_UNKNOWN, 0)
        entry = {"id": row["id"], "standard": row["standard"].removeprefix("(candidate) "),
                 "candidate": is_candidate(row), "fit": row["fit"], "says": row["says"], "cannot": row["cannot"],
                 "months": months, "left_out": left_out}
        if undated:
            entry["undated"] = undated
        out.append(entry)
    return out


def _example_facts(values: list, *keys: str) -> list[dict[str, str]]:
    """Keep the report's string fields even when older records omit one."""
    facts = [{key: value[key] for key in keys if isinstance(value.get(key), str)}
             for value in values[:5] if isinstance(value, dict)]
    return [fact for fact in facts if fact]


def examples(records) -> list[dict]:
    """What no standard could carry, from records every member reads, without who published them."""
    facts, other, answers = [], [], []
    for r in records:
        if getattr(r, "restricted", False) or getattr(r, "tlp", "GREEN") not in ("CLEAR", "GREEN"):
            continue
        for it in r.items:
            st = it.stats or {}
            std = st.get("standard") if isinstance(st.get("standard"), dict) else None
            if std and std.get("fit") in ("partial", "outside") and std.get("facts") and len(facts) < EXAMPLES:
                row = std.get("row")
                detail = _example_facts(std["facts"], "what", "value")
                if detail:
                    source_format = std.get("format")
                    example = {"kind": "unmapped-fact", "entry": row if isinstance(row, str) and row in ROWS else None,
                               "facts": detail}
                    if isinstance(source_format, str) and source_format.strip().casefold() not in ("", "none"):
                        example["format"] = source_format
                    facts.append(example)
            loose = [i for i in st.get("indicators") or [] if isinstance(i, dict) and i.get("type") in ("other", "", None)]
            if loose and len(other) < EXAMPLES:
                detail = _example_facts(loose, "value", "note")
                if detail:
                    other.append({"kind": "untyped-indicator", "entry": "stix", "facts": detail})
            shared = (st.get("disclosure") or {}).get("share") if isinstance(st.get("disclosure"), dict) else None
            if it.kind == "finding" and shared and len(answers) < EXAMPLES:
                detail = _example_facts(shared, "what", "answers")
                if detail:
                    answers.append({"kind": "question-bound-fact", "entry": "answers", "facts": detail})
    return facts + other + answers


# ------------------------------------------------------------------ members' notes
def _notes(S, oid: str):
    return S.orgs.doc(oid, "standards-notes", {"notes": []})


def notes_of(S, oid: str) -> list[dict]:
    return list(_notes(S, oid).read().get("notes") or [])


def candidate(row: str) -> dict:
    r = ROWS.get(row)
    if r is None or not is_candidate(r):
        raise LookupError(f"{row!r} is not a candidate standard of the map: "
                          + ", ".join(x["id"] for x in STANDARDS_MAP if is_candidate(x)))
    return r


def prepare(S, oid: str, row: str, text: str) -> dict:
    """A note as it would pass on: prepared by the selected disclosure provider for TLP:GREEN, with the organization's
    internal names and its own name replaced (``first_line.org_terms``, ``pseudonymize.outgoing``); refused when the
    provider cannot."""
    from . import pseudonymize as ps
    from .first_line import org_terms, share_engine

    candidate(row)
    text = str(text or "").strip()
    if not text:
        raise ValueError("write why this candidate matters to you")
    if len(text) > NOTE_MAX:
        raise ValueError(f"a note is at most {NOTE_MAX} characters")
    name = (S.orgs.meta(oid).read() or {}).get("name") or oid
    terms = [*org_terms(oid), ps.Term(name, "TERM", "your organization's name: a note passes on without it")]
    if oid != name:
        terms.append(ps.Term(oid, "TERM", "your organization's alias"))
    o = ps.outgoing({"note": text}, terms, "GREEN", engine=share_engine(oid))
    return {"row": row, "text": o["view"]["note"], "replacements": o["replacements"], "digest": o["digest"],
            "engine": o["engine"], "note": o["note"]}


def save(S, oid: str, row: str, text: str, seen: str, by: dict) -> dict:
    """Keep the note as it was shown (``seen``: the digest of that preview); refused when it would pass on otherwise."""
    from . import history

    p = prepare(S, oid, row, text)
    if p["digest"] != seen:
        raise PermissionError("the note as it would pass on changed since you saw it: preview it again")
    note = {"id": uuid.uuid4().hex[:10], "row": row, "text": p["text"], "written": str(text).strip(), "at": now_iso(),
            "by": by, "digest": p["digest"]}
    _notes(S, oid).update(lambda d: d.setdefault("notes", []).append(note))
    history.append(oid, "standards note", note["id"], "passed on", by, row=row, digest=p["digest"])
    return note


def withdraw(S, oid: str, nid: str, by: dict) -> dict:
    from . import history

    def drop(d):
        before = list(d.get("notes") or [])
        d["notes"] = [n for n in before if n["id"] != nid]
        if len(d["notes"]) == len(before):
            raise LookupError(f"no note {nid}")
        return next(n for n in before if n["id"] == nid)

    gone = _notes(S, oid).update(drop)
    history.append(oid, "standards note", nid, "withdrawn", by, row=gone["row"])
    return gone


def all_notes(S) -> list[dict]:
    """Every member's notes as they pass on: the entry, the prepared text and the month."""
    out = [{"entry": n["row"], "text": n["text"], "month": str(n.get("at") or "")[:7]}
           for m in S.orgs.list() for n in notes_of(S, m["id"]) if n.get("row") in ROWS]
    return sorted(out, key=lambda x: (x["entry"], x["text"]))


# ------------------------------------------------------------------ the report
def report(S) -> dict:
    k = aggregates.threshold()
    records = S.member_records()
    return {"format": "standards-input-report", "version": "0.1",
            "generator": {"name": "Orrery", "version": __version__}, "tlp": "GREEN",
            "generated": now_iso(), "threshold": k,
            "about": "What the community's operation says for the next standards: use of each row of the standards map "
                     "over time, examples of what no standard could carry, and members' notes on the candidates; no "
                     "member is named, and no count of members' records below the threshold is shown.",
            "entries": use_per_row(records, k), "examples": examples(records), "notes": all_notes(S)}


def markdown(rep: dict) -> str:
    out = ["# Standards input report", "", f"Generated {rep['generated']} by Orrery. {rep['about']}", "",
           f"Threshold: {rep['threshold']} members.", "", "## Use of each row, by month", "",
           "| Row | Fit | Records by month | Left out |", "|---|---|---|---|"]
    titles = {r["id"]: r["standard"] for r in rep["entries"]}
    labels = {r["id"]: ("(candidate) " if r["candidate"] else "") + r["standard"] for r in rep["entries"]}
    for r in rep["entries"]:
        months = [f"{m}: {n}" for m, n in r["months"].items()]
        if r.get("undated"):
            months.append(f"{DATE_UNKNOWN}: {r['undated']}")
        out.append(f"| {labels[r['id']]} | {r['fit']} | {', '.join(months) or 'none'} | {r['left_out'] or ''} |")
    out += ["", "## Examples of what no standard could carry", ""]
    for e in rep["examples"] or []:
        out.append(f"- **{_KIND_LABELS[e['kind']]}** ({labels.get(e['entry'], 'no row')}): "
                   + "; ".join(" — ".join(v for v in x.values() if v) for x in e["facts"]))
    if not rep["examples"]:
        out.append("None in the records every member reads.")
    out += ["", "## Members' notes on the candidates", ""]
    for n in rep["notes"] or []:
        out.append(f"- **{titles[n['entry']]}** ({n['month']}): {n['text']}")
    if not rep["notes"]:
        out.append("No member has written one.")
    return "\n".join(out) + "\n"


def digest(rep: dict) -> str:
    return hashlib.sha256(json.dumps({k: v for k, v in rep.items() if k != "generated"}, sort_keys=True).encode()).hexdigest()
