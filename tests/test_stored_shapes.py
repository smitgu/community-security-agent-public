"""The rules that keep the data Orrery stored before up to date, checked without running the demo (the shapes of the
stores as the demo writes them are checked in tests/test_platform_stored_shapes.py). A change to what Orrery stores
comes with a step that brings the data stored before up to date (app/server/orrery/steps,
docs/notes/adding-a-data-step.md):

- ``test_a_changed_shape_needs_a_new_step_before_it_is_recorded``: a shape that differs while the store's last step is
  the one recorded is a problem, and a changed shape is recorded only with a new last step
  (``ORRERY_RECORD_SHAPES=1`` records it). ``check`` is the rule that the platform suite applies to the demo's shapes.
- ``test_a_released_step_never_changes``: each step's checksum is recorded in tests/released_steps.json, and a step that
  changed or is gone once recorded fails (a released step never changes: the data records its checksum, and an Orrery
  whose step differs refuses that data). ``ORRERY_RECORD_SHAPES=1`` records new steps only.
- ``test_only_new_steps_are_recorded``: ``released`` flags a changed or removed step and a new step not yet recorded, and
  records new steps only."""
from __future__ import annotations

import json
import os
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent / "app" / "core"), str(HERE.parent / "app" / "server"),
               str(HERE.parent / "vendor" / "agent_backend_switch")]
from orrery import data_steps, steps  # noqa: E402

RELEASED = HERE / "released_steps.json"


def check(now: dict[str, list[str]], recorded: dict, last: dict[str, str], record: bool) -> tuple[list[str], dict]:
    """What is wrong with the shapes ``now`` against those ``recorded``, each store's last step being ``last``; and
    the record to keep (with ``record``, the shapes now where a store's last step is a new one)."""
    problems, kept = [], {}
    for name, at in last.items():
        was = recorded.get(name) or {}
        shape, before = now.get(name, []), was.get("shape", [])
        if shape == before and at == was.get("at"):
            kept[name] = was
        elif at == was.get("at"):
            change = [f"+ {x}" for x in sorted(set(shape) - set(before))] + [
                f"- {x}" for x in sorted(set(before) - set(shape))]
            problems.append(f"{name}: what Orrery stores changed while its last step is still {at}, as recorded, so "
                            "the data stored before stays in the old shape: add a step that brings it up to date "
                            f"(app/server/orrery/steps/{name}/, docs/notes/adding-a-data-step.md), then record the "
                            "shape (ORRERY_RECORD_SHAPES=1). Changed:\n    " + "\n    ".join(change[:40]))
        elif record:
            kept[name] = {"at": at, "shape": shape}
        else:
            problems.append(f"{name}: its last step is {at}, and its shape was recorded with "
                            f"{was.get('at') or 'none'}: record it (ORRERY_RECORD_SHAPES=1)")
    return problems, kept


def test_a_changed_shape_needs_a_new_step_before_it_is_recorded():
    recorded = {"community": {"at": "0001_baseline", "shape": ["community.json .needs[].requesters[]:string"]}}
    renamed = {"community": ["community.json .needs[].asked_by[]:string"]}
    problems, kept = check(renamed, recorded, {"community": "0001_baseline"}, record=True)
    assert "add a step" in problems[0] and "+ community.json .needs[].asked_by[]:string" in problems[0]
    assert kept == {}  # not recorded
    assert check(renamed, recorded, {"community": "0002_asked_by"}, record=False)[0][0].endswith(
        "recorded with 0001_baseline: record it (ORRERY_RECORD_SHAPES=1)")
    assert check(renamed, recorded, {"community": "0002_asked_by"}, record=True) == (
        [], {"community": {"at": "0002_asked_by", "shape": renamed["community"]}})
    assert check(renamed, kept | {"community": {"at": "0002_asked_by", "shape": renamed["community"]}},
                 {"community": "0002_asked_by"}, record=False)[0] == []


def released(now: dict[str, dict[str, str]], recorded: dict, record: bool) -> tuple[list[str], dict]:
    """What is wrong with each store's steps ``now`` (label: checksum) against those ``recorded``; and the record to
    keep (with ``record``, the new steps added)."""
    problems, kept = [], {}
    for name, labels in now.items():
        was = recorded.get(name) or {}
        for label, checksum in was.items():
            if labels.get(label) != checksum:
                problems.append(f"{name}: step {label} {'changed' if label in labels else 'is gone'} since it was "
                                "recorded: a released step never changes (the data records its checksum, and an Orrery "
                                f"whose step differs refuses that data). Put it back as it was and add a new step "
                                f"(app/server/orrery/steps/{name}/, docs/notes/adding-a-data-step.md)")
        new = [label for label in labels if label not in was]
        if new and not record:
            problems.append(f"{name}: steps {', '.join(new)} are not recorded: record them (ORRERY_RECORD_SHAPES=1)")
        kept[name] = {**was, **({label: labels[label] for label in new} if record else {})}
    return problems, kept


def test_a_released_step_never_changes():
    now = {s.name: {step.label: step.checksum for step in data_steps.load_steps(s.steps)}
           for s in (*steps.STORES, steps.PUBLICATION)}
    recorded = json.loads(RELEASED.read_text(encoding="utf-8")) if RELEASED.exists() else {}
    record = os.environ.get("ORRERY_RECORD_SHAPES") == "1"
    problems, kept = released(now, recorded, record)
    if record and not problems and kept != recorded:
        RELEASED.write_text(json.dumps(kept, indent=1) + "\n", encoding="utf-8", newline="\n")
    assert not problems, "\n".join(problems)


def test_only_new_steps_are_recorded():
    recorded = {"orgs": {"0001_baseline": "a" * 64}}
    changed = released({"orgs": {"0001_baseline": "b" * 64}}, recorded, record=True)
    assert "step 0001_baseline changed" in changed[0][0] and changed[1] == recorded
    assert "step 0001_baseline is gone" in released({"orgs": {}}, recorded, record=False)[0][0]
    later = {"orgs": {"0001_baseline": "a" * 64, "0002_made": "c" * 64}}
    assert released(later, recorded, record=False)[0] == [
        "orgs: steps 0002_made are not recorded: record them (ORRERY_RECORD_SHAPES=1)"]
    assert released(later, recorded, record=True) == ([], later)


def test_the_disclosure_request_step_keeps_known_models_and_records_unknown_ones(tmp_path):
    store = next(store for store in steps.STORES if store.name == "orgs")
    previous = tmp_path / "previous"
    previous.mkdir()
    for step in data_steps.load_steps(store.steps):
        if step.version < 10:
            shutil.copyfile(step.path, previous / step.path.name)
    root = tmp_path / "data"
    root.mkdir()
    data_steps.upgrade(root, [data_steps.Store(store.name, previous, store.paths)], app=steps.APP)

    def triage(org, document):
        path = root / "orgs" / org / "triage.json"
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps(document), encoding="utf-8")
        return path

    old = {"llm": "analysis-model", "answer": "The analysis stays.", "requests": [
        {"id": "R1", "question": "An earlier question?"},
        {"id": "R2", "llm": "mock"}, {"id": "R3", "llm": "other-model"}, {"id": "R4", "llm": ""},
        {"id": "R5", "llm": None},
    ]}
    saved = triage("saved", old)
    unchanged = triage("unchanged", {"requests": [{"id": "R1", "llm": "default:mock"}]})
    empty = triage("empty", {"answer": "No requests."})
    before = {path: path.read_bytes() for path in (unchanged, empty)}
    (root / "orgs" / "other").mkdir()

    assert data_steps.upgrade(root, [store], app=steps.APP) == ["orgs: 0010_disclosure_request_model applied"]
    expected = {**old, "requests": [{**row, "llm": row.get("llm") or ""} for row in old["requests"]]}
    assert json.loads(saved.read_bytes()) == expected
    assert {path: path.read_bytes() for path in before} == before
    assert not (root / "orgs" / "other" / "triage.json").exists()
    migrated = saved.read_bytes()
    assert data_steps.upgrade(root, [store], app=steps.APP) == []
    assert saved.read_bytes() == migrated
