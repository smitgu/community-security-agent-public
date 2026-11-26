"""A reissued data step accepts its precise predecessor without running it again."""
import hashlib
import json

import pytest

from orrery import data_steps


def test_a_reissued_step_is_retained_once_and_rewritten_with_the_next_file_step(tmp_path):
    folder = tmp_path / "steps"
    folder.mkdir()
    current = folder / "0001_baseline.py"
    old = b'def upgrade(place):\n    pass\n'
    current.write_bytes(old)
    store = data_steps.Store("example", folder, ("item.json",))
    root = tmp_path / "data"
    root.mkdir()
    item = root / "item.json"
    item.write_text('{"state": "saved"}', encoding="utf-8")
    data_steps.upgrade(root, [store], app="Orrery")
    ledger = root / data_steps.FOLDER / "example.json"
    before = json.loads(ledger.read_text(encoding="utf-8"))

    digest = hashlib.sha256(old).hexdigest()
    current.write_text(f'REPLACES = {{"name": "baseline", "checksum": "{digest}"}}\n'
                       'def upgrade(place):\n    raise AssertionError("already applied")\n', encoding="utf-8")
    assert data_steps.pending(root, [store], app="Orrery") == []
    assert json.loads(ledger.read_text(encoding="utf-8")) == before

    (folder / "0002_followup.py").write_text('def upgrade(place):\n    pass\n', encoding="utf-8")
    assert data_steps.upgrade(root, [store], app="Orrery") == ["example: 0002_followup applied"]
    record = json.loads(ledger.read_text(encoding="utf-8"))["steps"]
    assert record[0] == {**before["steps"][0], "checksum": data_steps.load_steps(folder)[0].checksum}
    assert record[1]["name"] == "followup"
    assert json.loads(item.read_text(encoding="utf-8")) == {"state": "saved"}


def test_a_reissued_document_step_preserves_its_data_and_still_refuses_a_different_checksum():
    from orrery.steps import PUBLICATION

    timestamp = "2026-10-21T00:00:00Z"
    step = data_steps.load_steps(PUBLICATION.steps)[0]
    name, checksum = step.replaces
    old = {"version": step.version, "name": name, "checksum": checksum,
           "method": "created", "applied_at": timestamp}
    doc = data_steps.stamp(PUBLICATION, {"records": {"example": "retained"}})
    later = doc[data_steps.KEY]["steps"][1:]
    doc[data_steps.KEY]["steps"][0] = old
    normalized, applied = data_steps.upgrade_document(PUBLICATION, doc, app="Orrery", where="publication")
    assert applied == []
    assert normalized["records"] == doc["records"]
    assert normalized[data_steps.KEY]["steps"] == [{**old, "name": step.name, "checksum": step.checksum}, *later]
    assert doc[data_steps.KEY]["steps"] == [old, *later]

    old["checksum"] = "0" * 64
    with pytest.raises(data_steps.StepError):
        data_steps.upgrade_document(PUBLICATION, doc, app="Orrery", where="publication")
