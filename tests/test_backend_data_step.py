"""TW11: identity/ keeps the agent backend choice (identity/backend.json, ``agent_backend_switch.backend``) and gets it
from a data step, the identity store's next after 0001_baseline (app/server/orrery/steps/identity).

- A folder an earlier Orrery wrote, with no choice, was a platform installation: the step adopts platform once, stored
  exactly as ``{"backend": "platform", "harness": null, "ports": {}}``. A choice already there is kept as it is.
- The released step 0001_baseline, and a record that already holds it, are never changed: the step comes after it.
- A new folder records the step without running it (``data_steps``: a store that holds nothing yet is ``created``), so
  it adopts nothing, and the trial can then choose none.

Every folder goes through the public route the server and setup scripts use (``orrery.steps.bring_up_to_date`` with
the real ``STORES`` registry); the choice is made and read through ``agent_backend_switch.backend``. Building no
server state (no ``A`` fixture).
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
for _p in (ROOT / "app" / "core", ROOT / "vendor" / "agent_backend_switch", ROOT / "app" / "server"):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))
from agent_backend_switch import backend  # noqa: E402
from orrery import data_steps, steps  # noqa: E402

PLATFORM = {"backend": "platform", "harness": None, "ports": {}}
BASELINE = "0001_baseline"
RELEASED = json.loads((ROOT / "tests" / "released_steps.json").read_text(encoding="utf-8"))


def identity_steps() -> tuple[data_steps.Step, ...]:
    """The identity store's steps, as the real registry names its folder."""
    (store,) = [s for s in steps.STORES if s.name == "identity"]
    assert store.paths == ("identity",)
    return data_steps.load_steps(store.steps)


def the_step() -> data_steps.Step:
    """The identity step that keeps the backend choice: the one after the baseline, which TW11 adds."""
    found = identity_steps()
    assert [s.label for s in found][:1] == [BASELINE]
    assert len(found) == 2, (f"identity/ has steps {[s.label for s in found]}: TW11 adds exactly one, "
                             "0002_<what>.py, after 0001_baseline")
    return found[1]


def record(data: Path) -> list[dict]:
    return json.loads((data / data_steps.FOLDER / "identity.json").read_text(encoding="utf-8"))["steps"]


def labels(data: Path) -> list[tuple[str, str]]:
    return [(f"{r['version']:04d}_{r['name']}", r["method"]) for r in record(data)]


def up_to_date(data: Path) -> list[str]:
    lines: list[str] = []
    steps.bring_up_to_date(data, lines.append)
    return lines


def earlier_identity(tmp_path: Path) -> Path:
    """A data directory an earlier Orrery wrote: Orrery's sign-in in identity/, no backend choice, no record of
    steps (as tests/test_updating_keeps_data.py's ``earlier``)."""
    data = tmp_path / "data"
    (data / "identity").mkdir(parents=True)
    (data / "identity" / "config.json").write_text(json.dumps(
        {"issuer": "http://idp.test/realms/r", "client_id": "orrery", "client_secret": "x", "services": {}}),
        encoding="utf-8")
    return data


def stored_choice(data: Path) -> dict:
    return json.loads((data / "identity" / "backend.json").read_text(encoding="utf-8"))


def test_the_released_baseline_is_kept_and_is_the_highest_released_identity_step():
    """0001_baseline, the highest identity step released before TW11, is unchanged; the new step comes after it.
    (Recording the shapes adds the new step to released_steps.json: then it, too, must match what ships.)"""
    assert list(RELEASED["identity"])[:1] == [BASELINE]
    shipped = {s.label: s.checksum for s in identity_steps()}
    assert shipped[BASELINE] == RELEASED["identity"][BASELINE]
    assert all(shipped.get(label) == checksum for label, checksum in RELEASED["identity"].items())
    assert the_step().version == 2


def test_an_existing_folder_without_a_choice_adopts_platform_once(tmp_path):
    data = earlier_identity(tmp_path)
    config = (data / "identity" / "config.json").read_bytes()
    step = the_step()

    lines = up_to_date(data)
    assert f"identity: {BASELINE} applied" in lines and f"identity: {step.label} applied" in lines
    assert labels(data) == [(BASELINE, "applied"), (step.label, "applied")]
    assert stored_choice(data) == PLATFORM
    assert backend.read(data / "identity") == backend.BackendChoice("platform")
    assert (data / "identity" / "config.json").read_bytes() == config  # the sign-in is left as it was

    again = up_to_date(data)  # each step once
    assert not [line for line in again if line.startswith("identity:")]
    assert stored_choice(data) == PLATFORM
    # adopted platform: a trial never opens this folder
    with pytest.raises(backend.Crossing):
        backend.change(data / "identity", backend.BackendChoice("none"))
    assert stored_choice(data) == PLATFORM


def test_a_folder_with_0001_recorded_gets_only_the_new_step_and_keeps_its_record(tmp_path):
    data = earlier_identity(tmp_path)
    folder = data / data_steps.FOLDER
    folder.mkdir()
    baseline = identity_steps()[0]
    entry = {"version": 1, "name": "baseline", "checksum": RELEASED["identity"][BASELINE], "method": "applied",
             "applied_at": "2026-10-21T00:00:00Z"}
    (folder / "identity.json").write_text(json.dumps({"store": "identity", "paths": ["identity"],
                                                      "steps": [entry]}), encoding="utf-8")
    assert baseline.checksum == entry["checksum"]
    step = the_step()

    lines = up_to_date(data)
    assert f"identity: {step.label} applied" in lines
    assert f"identity: {BASELINE} applied" not in lines
    assert record(data)[0] == entry  # the recorded step 0001 as it was
    assert labels(data) == [(BASELINE, "applied"), (step.label, "applied")]
    assert stored_choice(data) == PLATFORM


@pytest.mark.parametrize("choice", [
    {"backend": "none", "harness": None, "ports": {}},
    {"backend": "platform", "harness": None, "ports": {}},
], ids=["none", "platform"])
def test_an_existing_choice_is_kept_as_it_is(tmp_path, choice):
    data = earlier_identity(tmp_path)
    saved = data / "identity" / "backend.json"
    saved.write_text(json.dumps(choice, sort_keys=True), encoding="utf-8")
    before = saved.read_bytes()
    step = the_step()

    up_to_date(data)
    assert labels(data) == [(BASELINE, "applied"), (step.label, "applied")]
    assert saved.read_bytes() == before
    assert backend.read(data / "identity") == backend.BackendChoice(choice["backend"])


def test_a_new_folder_records_the_step_without_adopting_platform_then_chooses_none(tmp_path):
    data = tmp_path / "data"
    data.mkdir()
    step = the_step()

    lines = up_to_date(data)
    assert f"identity: new, at {step.label}" in lines
    assert labels(data) == [(BASELINE, "created"), (step.label, "created")]
    assert not (data / "identity" / "backend.json").exists()
    assert backend.read(data / "identity") is None

    # the trial setup chooses none for a new example folder
    chosen, said = backend.change(data / "identity", backend.BackendChoice("none"))
    assert chosen == backend.BackendChoice("none") and said == "The saved backend is used."
    assert stored_choice(data) == {"backend": "none", "harness": None, "ports": {}}

    # a later start applies nothing more, and the trial's choice stays
    again = up_to_date(data)
    assert not [line for line in again if line.startswith("identity:")]
    assert labels(data) == [(BASELINE, "created"), (step.label, "created")]
    assert backend.read(data / "identity") == backend.BackendChoice("none")
