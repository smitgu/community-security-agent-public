"""Approved saved-data transitions through the shipped step discovery and ordinary runners.

Fixtures are persisted JSON, not runtime Task or cancellation evidence. The same tests run before either new
step exists: their first failures concern unchanged old data, never importing an absent numbered module.
"""
from __future__ import annotations

from copy import deepcopy
import json
from pathlib import Path
import shutil
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app" / "server"))
from orrery import data_steps as D, steps  # noqa: E402

ORGS = next(store for store in steps.STORES if store.name == "orgs")
PUBLICATION = steps.PUBLICATION


def _copy_steps(folder, store, through=None):
    folder.mkdir(parents=True)
    for step in D.load_steps(store.steps):
        if through is None or step.version <= through:
            shutil.copyfile(step.path, folder / step.path.name)
    return D.Store(store.name, folder, store.paths)


def _old_orgs(root, folder):
    root.mkdir()
    old = _copy_steps(folder, ORGS, through=7)
    D.upgrade(root, [old], app=steps.APP)
    return old


def _old_publication(folder, value):
    old = _copy_steps(folder, PUBLICATION, through=1)
    return old, D.upgrade_document(old, deepcopy(value), app=steps.APP, where="stored publication")[0]


def _write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2) + "\n", encoding="utf-8")


def _read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def test_the_step_for_waiting_drafts_leaves_the_drafts_stored_before_as_they_are(tmp_path):
    step = next(step for step in D.load_steps(ORGS.steps) if step.label == "0002_waiting_drafts")
    shares = tmp_path / "orgs" / "fenmark-labs" / "shares.json"
    before = {"items": [{"id": "s1", "status": "ready", "trigger": {"kind": "need", "need": "n-1"},
                         "draft": {"title": "t"}}]}
    _write(shares, before)
    step.run(tmp_path)
    assert _read(shares) == before


def _snapshot(root):
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*") if p.is_file()
            and p.relative_to(root).as_posix() not in (f"{D.FOLDER}/lock", f"{D.FOLDER}/serving")}


def _history(normalized=False):
    historical = [
        {"id": "absent-session", "question": "An earlier question", "answer": "An earlier answer", "status": "done"},
        {"id": "null-session", "session": None, "approvals": [{"id": "decision", "status": "approved"}]},
        {"id": "opaque-session", "session": "opaque legacy session", "steps": [{"kind": "wait", "over": True}]},
    ]
    if normalized:
        for turn in historical:
            turn.update(context_id=None, task_id=None, stop_pending=None)
    current = [
        {"id": "pending", "context_id": "stored context", "task_id": "stored task", "stop_pending": True,
         "session": "stored session", "status": "not-completed", "code": "interrupted", "error": "Stop is uncertain"},
        {"id": "not-pending", "context_id": None, "task_id": None, "stop_pending": False, "session": None},
        {"id": "unknown", "context_id": "", "task_id": "", "stop_pending": None},
        {"id": "future-values", "context_id": {"preserve": 1}, "task_id": 0, "stop_pending": "unknown",
         "session": ["opaque future value"]},
    ]
    people = {}
    for owner in ("person:first", "person:second"):
        people[owner] = {}
        for kind in ("org", "verifier"):
            people[owner][kind] = [
                {"id": "active", "title": kind, "updated": 11, "turns": deepcopy(historical + current),
                 "undo_receipt": {"undo_token": "kept receipt", "undo_until": 0}},
                {"id": "deleted", "deleted": {"at": 1, "undo_until": 0, "undo_token": "kept deletion"},
                 "turns": deepcopy(historical + current)},
            ]
        people[owner]["unrelated-role"] = {"turns": [{"keep": "verbatim"}]}
    return {"people": people, "unrelated": {"session": None, "stop_pending": "preserve"}}


def test_old_private_histories_gain_only_unknown_metadata_for_every_owner_and_retained_row(tmp_path):
    root = tmp_path / "data"
    _old_orgs(root, tmp_path / "previous")
    ledger = _read(root / D.FOLDER / "orgs.json")
    legacy = b'{"turns":[{"question":"Earlier team history","session":null}],"read_only":true}\n'
    for oid in ("a", "b"):
        _write(root / "orgs" / oid / "conversations.json", _history())
        for name in ("chat.json", "provider-chat.json"):
            (root / "orgs" / oid / name).write_bytes(legacy)
        (root / "orgs" / oid / "meta.json").write_bytes(b'{ "unrelated": true }\n')
    D.upgrade(root, [ORGS], app=steps.APP)
    assert [_read(root / "orgs" / oid / "conversations.json") for oid in ("a", "b")] == [_history(True), _history(True)]
    assert all((root / "orgs" / oid / name).read_bytes() == legacy
               for oid in ("a", "b") for name in ("chat.json", "provider-chat.json"))
    assert all((root / "orgs" / oid / "meta.json").read_bytes() == b'{ "unrelated": true }\n' for oid in ("a", "b"))
    now = _read(root / D.FOLDER / "orgs.json")
    assert now["steps"][:7] == ledger["steps"] and now["paths"] == ledger["paths"]
    assert (now["steps"][7]["version"], now["steps"][7]["name"], now["steps"][7]["method"]) == (
        8, "named_task_history", "applied")
    before = _snapshot(root)
    assert D.upgrade(root, [ORGS], app=steps.APP) == []
    assert _snapshot(root) == before


@pytest.mark.parametrize("missing", ["context_id", "task_id", "stop_pending"])
def test_only_a_missing_metadata_key_is_added_and_existing_values_are_preserved(tmp_path, missing):
    root = tmp_path / "data"
    _old_orgs(root, tmp_path / "previous")
    turn = {"context_id": "opaque context", "task_id": "opaque task", "stop_pending": False, "session": None}
    turn.pop(missing)
    old = {"people": {"owner": {"org": [{"turns": [turn]}]}}}
    _write(root / "orgs" / "a" / "conversations.json", old)
    D.upgrade(root, [ORGS], app=steps.APP)
    expected = deepcopy(old)
    expected["people"]["owner"]["org"][0]["turns"][0][missing] = None
    assert _read(root / "orgs" / "a" / "conversations.json") == expected


def test_current_metadata_and_legacy_read_only_files_are_not_rewritten(tmp_path):
    root = tmp_path / "data"
    _old_orgs(root, tmp_path / "previous")
    path = root / "orgs" / "a" / "conversations.json"
    _write(path, _history(True))
    before = path.read_bytes()
    legacy = path.with_name("chat.json")
    legacy.write_bytes(b'{ "turns": [ { "session": "opaque" } ], "read_only": true }\n')
    old = legacy.read_bytes()
    D.upgrade(root, [ORGS], app=steps.APP)
    assert path.read_bytes() == before
    assert legacy.read_bytes() == old


@pytest.mark.parametrize("value", [
    {}, {"unrelated": [1]}, {"people": {}}, {"people": {"owner": {}}},
    {"people": {"owner": {"org": [], "verifier": []}}},
    {"people": {"owner": {"org": [{"id": "without-turns"}, {"turns": []}]}}},
])
def test_missing_and_empty_supported_history_structures_are_left_alone(tmp_path, value):
    root = tmp_path / "data"
    _old_orgs(root, tmp_path / "previous")
    path = root / "orgs" / "a" / "conversations.json"
    _write(path, value)
    before = path.read_bytes()
    D.upgrade(root, [ORGS], app=steps.APP)
    assert path.read_bytes() == before
    assert D.upgrade(root, [ORGS], app=steps.APP) == []


def test_a_missing_conversation_file_is_not_created(tmp_path):
    root = tmp_path / "data"
    _old_orgs(root, tmp_path / "previous")
    (root / "orgs" / "a").mkdir(parents=True)
    (root / "orgs" / "a" / "meta.json").write_bytes(b'{"keep":1}\n')
    D.upgrade(root, [ORGS], app=steps.APP)
    assert not (root / "orgs" / "a" / "conversations.json").exists()
    assert (root / "orgs" / "a" / "meta.json").read_bytes() == b'{"keep":1}\n'


@pytest.mark.parametrize("malformed", [
    "truncated-json", [], {"people": None}, {"people": []}, {"people": {"owner": []}},
    {"people": {"owner": {"org": {}}}}, {"people": {"owner": {"verifier": [None]}}},
    {"people": {"owner": {"org": [{"turns": None}]}}},
    {"people": {"owner": {"org": [{"turns": [None]}]}}},
])
def test_a_later_malformed_history_rolls_back_written_data_and_the_old_ledger(tmp_path, monkeypatch, malformed):
    root = tmp_path / "data"
    _old_orgs(root, tmp_path / "previous")
    first = root / "orgs" / "a" / "conversations.json"
    _write(first, _history())
    _write(root / "orgs" / "z" / "conversations.json", malformed)
    if malformed == "truncated-json":
        (root / "orgs" / "z" / "conversations.json").write_bytes(b'{"people":')
    before = _snapshot(root)
    written = []
    write = Path.write_text

    def observed(path, *args, **kwargs):
        result = write(path, *args, **kwargs)
        if path == first:
            written.append(1)
        return result

    monkeypatch.setattr(Path, "write_text", observed)
    with pytest.raises(D.StepError, match="named_task_history failed"):
        D.upgrade(root, [ORGS], app=steps.APP)
    assert written == [1]
    assert _snapshot(root) == before
    assert not (root / D.FOLDER / "before").exists()


def test_an_older_release_refuses_the_real_new_history_ledger_without_changing_data(tmp_path):
    root = tmp_path / "data"
    old = _old_orgs(root, tmp_path / "previous")
    _write(root / "orgs" / "a" / "conversations.json", _history())
    D.upgrade(root, [ORGS], app=steps.APP)
    assert _read(root / "orgs" / "a" / "conversations.json") == _history(True)
    before = _snapshot(root)
    with pytest.raises(D.StepError, match="brought up to date by a newer Orrery"):
        D.upgrade(root, [old], app=steps.APP)
    assert _snapshot(root) == before


@pytest.mark.parametrize("branches", [
    {"skills": {"legacy": {"digest": "old", "members": ["member"]}}, "tools": {"digest": "old", "members": []}},
    {"skills": {}}, {"tools": None}, {"skills": [], "tools": {}},
])
def test_publication_drops_only_top_level_retired_bookkeeping_on_a_copy(tmp_path, branches):
    keep = {"deployment": "kept", "gateway": "kept", "commons": "kept", "namespace": None,
            "records": {"one": {"keep": 1}}, "rag": {"members": ["member"]},
            "graph": {"nodes": {"kept": "opaque node"}}, "updated": "kept",
            "unknown": {"skills": {"keep": 1}, "tools": ["keep"]}}
    _, old = _old_publication(tmp_path / "previous", {**deepcopy(keep), **branches})
    before = deepcopy(old)
    out, applied = steps.upgrade_document(old, "stored publication")
    assert {key: value for key, value in out.items() if key != D.KEY} == {**keep, "owner": None}
    assert old == before
    assert out is not old and out[D.KEY]["steps"][:-len(applied)] == old[D.KEY]["steps"]
    assert applied == ["0002_import_owned_agent_metadata", "0003_record_owner"]
    assert out[D.KEY]["steps"][-1]["method"] == "applied"
    assert steps.upgrade_document(out, "stored publication") == (out, [])


def test_publication_without_retired_fields_preserves_every_other_value(tmp_path):
    value = {"unknown": {"skills": None}, "records": {}, "updated": None, "owner": "organization:publisher"}
    _, old = _old_publication(tmp_path / "previous", value)
    out, _ = steps.upgrade_document(old, "stored publication")
    assert {key: item for key, item in out.items() if key != D.KEY} == value
    assert {key: item for key, item in old.items() if key != D.KEY} == value
    again, applied = steps.upgrade_document(out, "stored publication")
    assert again is out and applied == []


def test_an_older_release_refuses_the_real_new_publication_ledger(tmp_path):
    old_store, old = _old_publication(tmp_path / "previous", {"skills": {}, "tools": {}, "unknown": 1})
    out, _ = steps.upgrade_document(old, "stored publication")
    assert "skills" not in out and "tools" not in out and out["unknown"] == 1
    before = deepcopy(out)
    with pytest.raises(D.StepError, match="brought up to date by a newer Orrery"):
        D.upgrade_document(old_store, out, app=steps.APP, where="stored publication")
    assert out == before


def test_a_changed_released_publication_checksum_is_refused_before_any_update(tmp_path):
    copied = _copy_steps(tmp_path / "changed", PUBLICATION)
    doc = D.stamp(PUBLICATION, {"records": {}, "unknown": {"keep": True}})
    before = deepcopy(doc)
    baseline = next(step.path for step in D.load_steps(copied.steps) if step.version == 1)
    baseline.write_bytes(baseline.read_bytes() + b"# changed only in this test's private copy\n")
    with pytest.raises(D.StepError, match="a released step never changes"):
        D.upgrade_document(copied, doc, app=steps.APP, where="stored publication")
    assert doc == before


@pytest.mark.parametrize("value", [None, [], 1])
def test_a_non_object_publication_is_refused_without_mutation(value):
    before = deepcopy(value)
    with pytest.raises(D.StepError, match="not a JSON object"):
        steps.upgrade_document(value, "stored publication")
    assert value == before
