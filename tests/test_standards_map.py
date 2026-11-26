"""The standards map: every row says how well the standard fits, every limit of a standard is carried by another
row or is Orrery's own method, the candidate standards are written as security and assurance records, everything
Orrery shares is accounted for by a row, the map exports for standards discussions, and each row leads to the
organization's own records."""
from __future__ import annotations

import ast
import dataclasses
import json
import sys
from pathlib import Path

import pytest
import yaml

from risk_triage.model import Component, Item, OrgContext, PackageRef, Provenance, sha256_text, to_dict

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app" / "server"))

from orrery import commons  # noqa: E402
from orrery.standards_map import ROWS, SHARED_CONTENT, STANDARDS_MAP, is_candidate, map_document  # noqa: E402
from orrery.standards_yours import yours  # noqa: E402

CANDIDATES = ["requirements", "answers", "loss", "applicability", "distribution", "register"]


# ------------------------------------------------------------------ the rows
def test_every_row_says_how_well_the_standard_fits():
    for r in STANDARDS_MAP:
        assert set(r) >= {"id", "standard", "says", "used", "cannot", "fit"}, r["standard"]
        assert r["fit"] in ("inside", "partial", "outside"), r["standard"]
    assert len(ROWS) == len(STANDARDS_MAP), "row ids repeat"
    assert not any(r["standard"].startswith("(none)") for r in STANDARDS_MAP)


def test_the_six_candidates_each_stand_as_a_standard_of_their_own():
    cands = [r for r in STANDARDS_MAP if is_candidate(r)]
    assert [r["id"] for r in cands] == CANDIDATES
    assert STANDARDS_MAP[-len(cands):] == cands, "the candidates come after the existing standards"
    # outside, or partial where they extend an existing standard (VEX, TLP/IEP, in-toto/SCITT/OSCAL)
    assert {r["id"]: r["fit"] for r in cands} == {"requirements": "outside", "answers": "partial", "loss": "outside",
                                                  "applicability": "partial", "distribution": "partial", "register": "outside"}


def test_each_limit_of_a_standard_is_carried_by_another_row_or_is_orrerys_own():
    for r in STANDARDS_MAP:
        if is_candidate(r):
            continue
        assert r.get("next") or r.get("own"), f"{r['standard']}: which row carries what it cannot say?"
        assert all(n in ROWS and n != r["id"] for n in r.get("next") or []), r["standard"]
    # every candidate is the answer to some standard's limit
    carried = {n for r in STANDARDS_MAP for n in r.get("next") or []}
    assert set(CANDIDATES) <= carried
    # the TLP row points to the candidates instead of "outside any standard"
    assert "outside any standard" not in ROWS["tlp"]["cannot"]


def test_the_candidates_are_written_as_security_and_assurance_records_not_as_trade():
    for r in STANDARDS_MAP:
        if not is_candidate(r):
            continue
        text = " ".join(r[k] for k in ("standard", "says", "used", "cannot")).lower()
        for word in ("market", "buyer", "seller", "price", "requesters", "reward", "customer", "directory"):
            assert word not in text, f"{r['standard']}: '{word}'"


# ------------------------------------------------------------------ the guard: nothing shared outside the list
SCAN = [ROOT / "app" / "core" / "risk_triage", ROOT / "app" / "server" / "orrery"]
ITEM_GENERIC = {"id", "kind", "title", "summary", "date", "severity", "stats"}
RECORD_GENERIC = {"key", "title", "kind", "items"}


def _calls(name: str):
    for d in SCAN:
        for f in sorted(d.rglob("*.py")):
            for node in ast.walk(ast.parse(f.read_text(encoding="utf-8"))):
                if isinstance(node, ast.Call) and getattr(node.func, "id", None) == name:
                    yield f, node


def _const(node) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    # d.get("kind", "incident"): the default is what the builder itself puts in
    if isinstance(node, ast.Call) and getattr(node.func, "attr", None) == "get" and len(node.args) == 2:
        return _const(node.args[1])
    return None


def _dict_keys(node: ast.Dict, where: str) -> set[str]:
    keys = set()
    for k in node.keys:
        assert isinstance(k, ast.Constant), f"{where}: a stats key that is not written out; name it so the guard can see it"
        keys.add(k.value)
    return keys


def shared_content() -> set[str]:
    """Every kind of content Orrery puts into its shared records, read from the code that makes it."""
    found: set[str] = set()
    for f, call in _calls("Item"):
        kw = {k.arg: k.value for k in call.keywords}
        kind = kw.get("kind", call.args[1] if len(call.args) > 1 else None)
        if kind is None and None in kw:
            continue  # Item(**d): an item read back, made elsewhere
        k = _const(kind)
        assert k, f"{f.name}:{call.lineno}: an item kind that is not written out; name it so the guard can see it"
        found.add(f"item:{k}")
        if isinstance(kw.get("stats"), ast.Dict):
            found |= {f"stats:{s}" for s in _dict_keys(kw["stats"], f"{f.name}:{call.lineno}")}
    for f, call in _calls("Record"):
        if len(call.args) > 2 and _const(call.args[2]):
            found.add(f"item:{_const(call.args[2])}")
    for d in SCAN:
        for f in sorted(d.rglob("*.py")):
            for node in ast.walk(ast.parse(f.read_text(encoding="utf-8"))):
                # it.stats = {...}, it.stats["k"] = ...
                if isinstance(node, ast.Assign):
                    for t in node.targets:
                        if isinstance(t, ast.Attribute) and t.attr == "stats" and isinstance(node.value, ast.Dict):
                            found |= {f"stats:{s}" for s in _dict_keys(node.value, f"{f.name}:{node.lineno}")}
                        if (isinstance(t, ast.Subscript) and isinstance(t.value, ast.Attribute) and t.value.attr == "stats"
                                and _const(t.slice)):
                            found.add(f"stats:{_const(t.slice)}")
    # relations between items: (from, to, EDGE_CATEGORY, label)
    for node in ast.walk(ast.parse((SCAN[1] / "commons.py").read_text(encoding="utf-8"))):
        if (isinstance(node, ast.Tuple) and len(node.elts) == 4 and (_const(node.elts[2]) or "").isupper()
                and _const(node.elts[3])):
            found.add(f"edge:{_const(node.elts[2])}:{_const(node.elts[3])}")
    found |= {f"field:{x.name}" for x in dataclasses.fields(Item) if x.name not in ITEM_GENERIC}
    found |= {f"record:{x.name}" for x in dataclasses.fields(commons.Record) if x.name not in RECORD_GENERIC}
    # the head-to-head scenarios' shared items (verifiers' results and other items)
    for f in sorted((ROOT / "samples" / "scenarios").glob("*/shared.yaml")):
        sh = yaml.safe_load(f.read_text(encoding="utf-8")) or {}
        found |= {f"item:{x.get('kind', 'incident')}" for x in sh.get("items") or []}
        found |= {"item:finding" for _ in sh.get("findings") or []}
    return found


def test_everything_orrery_shares_is_accounted_for_by_a_row():
    found = shared_content()
    missing = sorted(found - set(SHARED_CONTENT))
    assert not missing, ("shared without a row in STANDARDS_MAP that accounts for it; add it to SHARED_CONTENT "
                         f"(an existing standard or a candidate): {missing}")
    stale = sorted(set(SHARED_CONTENT) - found)
    assert not stale, f"no longer shared; drop from SHARED_CONTENT: {stale}"
    assert all(v in ROWS for v in SHARED_CONTENT.values())
    # the content that comes from no standard is accounted for by the candidates
    for k in ("item:need", "item:verifier", "stats:disclosure", "stats:bound", "stats:audience_ids", "stats:request",
              "edge:VERIFIED_BY:answered_by"):
        assert is_candidate(ROWS[SHARED_CONTENT[k]]), k


def test_the_guard_sees_what_the_builders_really_put_in():
    """The code reading above agrees with the records the builders make."""
    community = {"needs": [{"id": "n1", "target": "across", "title": "t", "question": "q", "status": "answered",
                            "requesters": [{"from": "o", "role": "institution"}], "finding": "FND:1"}],
                 "verifiers": [{"id": "org-o", "name": "O", "modules": [{"target": "across", "name": "Across"}], "methods": ["m"]}]}
    f = {"id": "FND:1", "request_id": "n1", "target": "across", "verifier_id": "org-o", "verifier_name": "O", "result": "partial",
         "title": "r", "summary": "s", "at": "2026-10-08T00:00:00Z", "bound": {"value": "1"}, "disclosure": {"share": []},
         "verification": {"status": "verified", "since": "2026-10-01T00:00:00Z", "basis": "a test the operator ran"}}
    r = {"id": "REPORT:o:1", "kind": "incident", "title": "r", "summary": "s", "at": "2026-10-08T00:00:00Z", "org": "o",
         "audience_ids": ["o"], "report_kind": "advisory", "disclosure": {}}
    recs = commons.community_records(community) + commons.records_from_items(
        [commons.finding_item(f), commons.report_shared_item(r)])
    built = {f"item:{it.kind}" for rec in recs for it in rec.items}
    built |= {f"stats:{k}" for rec in recs for it in rec.items for k in it.stats}
    built |= {f"edge:{c}:{lb}" for rec in recs for _, _, c, lb in rec.edges()}
    assert built <= shared_content(), sorted(built - shared_content())


# ------------------------------------------------------------------ export for standards discussions
def test_the_map_exports_as_markdown_and_json_from_the_same_rows():
    doc = json.loads(map_document("json"))
    assert [r["id"] for r in doc["rows"]] == [r["id"] for r in STANDARDS_MAP]
    assert doc["shared_content"] == SHARED_CONTENT
    md = map_document("md")
    for r in STANDARDS_MAP:
        assert r["standard"].removeprefix("(candidate) ") in md
        assert r["fit"] in md
    assert "## Candidate standards" in md and "| Carried by |" in md
    try:
        map_document("xml")
    except ValueError:
        pass
    else:
        raise AssertionError("an unknown format is refused")


# ------------------------------------------------------------------ each row leads to your own records
def prov():
    return Provenance("test", "test", None, "2026-10-08T00:00:00Z", sha256_text("x"))


PKG = PackageRef("npm", "examplelib", "1.2.3", "1.2.3", True, "svc/package.json")
ADV = Item(id="GHSA-xxxx-yyyy-zzzz", kind="advisory", title="examplelib flaw", summary="", provenance=prov(),
           packages=[{"ecosystem": "npm", "name": "examplelib"}], stats={"aliases": ["CVE-2099-0001"], "cwe": ["CWE-79"]})
VEX = Item(id="VEX:CVE-2099-0001:1", kind="vex", title="Supplier: CVE-2099-0001", summary="",
           provenance=Provenance("upload", "Example Supplier", None, "2026-10-08T00:00:00Z", sha256_text("v")),
           stats={"vuln": "CVE-2099-0001", "format": "CSAF VEX",
                  "statements": [{"name": "examplelib", "product": "examplelib 1.2.3", "status": "not_affected"}]})
TECH = Item(id="ADT3020.001", kind="technique", title="Address Poisoning", summary="", provenance=prov())
REP = Item(id="STIX:bundle--1", kind="report", title="Drainer wave", summary="", provenance=prov())


def _ev(ref, origin):
    return {"kind": "file", "ref": ref, "excerpt": "", "origin": origin}


def _a(aid, item, state, evidence=()):
    return {"id": aid, "item_id": item, "component_id": "svc", "title": aid, "applicability": state, "because": [],
            "evidence": list(evidence), "unconfirmed": [], "general_importance": 0.5, "user_need": 0.5, "priority": "P2",
            "actions": []}


def test_each_row_leads_to_the_organizations_own_records():
    org = to_dict(OrgContext("o", "Org", "v", [Component(id="svc", name="Payout service", kind="service", paths=["svc"],
                                                         packages=[PKG])], []))
    triage = {"assessments": [_a("A1", ADV.id, "ruled_out", [_ev("svc/package.json:3", "mechanical")]),
                              _a("A2", TECH.id, "assumed"), _a("A3", REP.id, "confirmed")],
              "chokepoints": [{"id": "CP:across", "target": "across", "title": "Across — loss bound", "pressure": [REP.id]}]}
    community = {
        "needs": [{"id": "n1", "target": "across", "title": "Across loss bound", "status": "answered", "finding": "FND:1",
                   "requesters": [{"from": "o", "role": "institution"}, {"from": None, "role": "supervisor"}]},
                  {"id": "n2", "target": "elsewhere", "title": "Not ours", "requesters": [{"from": None, "role": "institution"}]}],
        "findings": [{"id": "FND:1", "verifier_id": "org-lab", "title": "Across bound", "tlp": "GREEN",
                      "disclosure": {"share": [{"what": "x"}], "commitments": [{"path": "a", "sha256": "b"}], "kept_private": 2}},
                     {"id": "FND:2", "verifier_id": "org-o", "title": "Our result", "tlp": "RED"}],
        "reports": [{"id": "REPORT:o:1", "org": "o", "title": "Our incident", "tlp": "AMBER+STRICT", "audience_count": 3,
                     "targets": ["across"], "report_kind": "incident-report"},
                    {"id": "REPORT:x:1", "org": "x", "title": "Theirs", "audience_count": 2}],
        "verifiers": [{"id": "org-o", "modules": [{"target": "across"}], "methods": ["replay"]}],
    }
    profile = {"operates": [{"target": "across", "name": "Across", "known": True}, {"target": "ext:x", "name": "X"}],
               "maintains": [], "can_verify": []}
    y = yours("o", org, triage, {i.id: i for i in (ADV, VEX, TECH, REP)}, community, profile)
    ids = lambda row: [(x["kind"], x["id"]) for x in y.get(row, [])]
    assert set(y) <= set(ROWS)
    assert ids("cve") == [("assessment", "A1"), ("file", "svc/package.json:3")]
    assert ("assessment", "A1") in ids("vex") and ("item", VEX.id) in ids("vex")
    assert "known_not_affected" in y["vex"][0]["title"]
    cwe = next(x for x in y["techniques"] if x["kind"] == "url")
    assert cwe["ref"] == "https://cwe.mitre.org/data/definitions/79.html"
    assert ("assessment", "A2") in ids("techniques")
    assert ids("applicability") == [("assessment", "A2"), ("assessment", "A3")]  # no CVE: the candidate
    assert ids("stix") == [("item", REP.id)]
    # the requirement it disclosed leads to its chokepoint; how many hold it, never who
    assert ids("requirements") == [("chokepoint", "CP:across")]
    assert "1 institution(s), 1 supervisor(s)" in y["requirements"][0]["title"]
    assert ids("answers") == [("item", "FND:1"), ("item", "FND:2"), ("item", "REPORT:o:1")]
    assert "1 fact(s) disclosed, 2 kept private, 1 commitment(s)" in y["answers"][0]["title"]
    # a report's reach is a count, the publisher not included
    rep = next(x for x in y["distribution"] if x["id"] == "REPORT:o:1")
    assert "reached 2 organization(s)" in rep["title"]
    assert ("item", "FND:2") in ids("distribution")
    assert ids("register") == [("tab", "profile"), ("mode", "share"), ("cluster", "across")]


def test_nothing_to_link_before_an_analysis():
    assert yours("o", None, None, {}, {}, None) == {}


@pytest.mark.parametrize("date_without_month", [
    pytest.param("2026-13-01", id="out-of-range-month"),
    pytest.param("٢٠٢٦-09", id="date-with-a-non-ascii-year-is-counted-as-undated"),
])
def test_records_without_a_month_are_counted_as_undated(date_without_month):
    """An uploaded report's date may be a year alone or ``unknown``: such a record is counted under ``undated``,
    never under a month made of part of its date (``2024``, ``unkno``); one with no date counts by when it was
    fetched."""
    from orrery.standards_input import markdown, use_per_row

    def record(iid, date, fetched="2026-10-02T08:00:00Z"):
        it = Item(id=iid, kind="incident", title=iid, summary="s", date=date,
                  provenance=Provenance("public", f"Feed {iid}", f"https://feed.example/{iid}", fetched, f"sha-{iid}"))
        return commons.records_from_items([it])[0]

    recs = [record("A", "2026-09-14"), record("B", "2024"), record("C", "unknown"), record("D", None),
            record("E", date_without_month)]
    entries = use_per_row(recs, 3)
    prov = next(r for r in entries if r["id"] == "prov")
    assert prov["months"] == {"2026-09": 1, "2026-10": 1} and prov["undated"] == 3
    assert "undated" not in next(r for r in entries if r["id"] == "cve")
    assert "2026-09: 1, 2026-10: 1, date unknown: 3" in markdown(
        {"generated": "", "about": "", "threshold": 3, "entries": entries, "examples": [], "notes": []})


def test_candidate_entries_say_what_they_would_state():
    from orrery.standards_input import use_per_row
    from orrery.standards_map import ROWS

    candidates = [r for r in use_per_row([], 3) if r["candidate"]]
    assert candidates
    for entry in candidates:
        original = ROWS[entry["id"]]
        assert entry["standard"] == original["standard"].removeprefix("(candidate) ")
        assert entry["says"] == original["says"] and entry["says"]
        assert entry["cannot"] == original["cannot"] and entry["cannot"]


def test_report_examples_use_one_facts_list_for_each_kind():
    from orrery.standards_input import examples

    provenance = Provenance("public", "Example publisher", "https://feed.example/visible", "", "sha-visible")
    item = Item(id="example-record", kind="finding", title="Example", summary="", provenance=provenance, stats={
        "standard": {"fit": "partial", "row": "vex", "format": "CSAF 2.0",
                     "facts": [{"what": "delay before manual release", "value": "4 hours"}]},
        "indicators": [{"type": "other", "value": "approval queue longer than 40", "note": None}],
        "disclosure": {"share": [{"what": "key rotation interval", "answers": "time to revoke a key"}]},
    })
    visible = commons.records_from_items([item])[0]
    restricted = dataclasses.replace(visible, tlp="AMBER")

    assert examples([restricted, visible]) == [
        {"kind": "unmapped-fact", "entry": "vex", "format": "CSAF 2.0",
         "facts": [{"what": "delay before manual release", "value": "4 hours"}]},
        {"kind": "untyped-indicator", "entry": "stix", "facts": [{"value": "approval queue longer than 40"}]},
        {"kind": "question-bound-fact", "entry": "answers",
         "facts": [{"what": "key rotation interval", "answers": "time to revoke a key"}]},
    ]


@pytest.mark.parametrize("source_format", [None, "", "none"])
def test_an_example_without_a_recognised_format_has_no_format_member(source_format):
    from orrery import formats
    from orrery.standards_input import examples

    facts = [{"what": "delay before manual release", "value": "4 hours"}]
    standard = formats.standard(None, "classified by the model", facts=facts)
    standard["format"] = source_format
    provenance = Provenance("public", "Example publisher", "https://feed.example/visible", "", "sha-visible")
    item = Item(id="example-record", kind="incident", title="Example", summary="", provenance=provenance,
                stats={"standard": standard})
    records = commons.records_from_items([item])
    assert examples(records) == [{"kind": "unmapped-fact", "entry": None, "facts": facts}]


def test_threshold_floor_is_at_least_two(monkeypatch):
    from orrery import aggregates

    monkeypatch.delenv("ORRERY_AGGREGATE_MIN", raising=False)
    assert aggregates.threshold() >= 2
    monkeypatch.setenv("ORRERY_AGGREGATE_MIN", "1")
    with pytest.raises(ValueError, match="ORRERY_AGGREGATE_MIN"):
        aggregates.threshold()
