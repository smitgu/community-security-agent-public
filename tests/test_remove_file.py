"""File removal through the local trial's browser and Records port."""
from contextlib import ExitStack
import hashlib
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from conftest import make_org
from test_need_visibility import _trial_browsers

SUBJECT = "local-trial-user"
NAME = "Local trial user"


@pytest.fixture
def workspace(A, monkeypatch, request, tmp_path):
    suffix = hashlib.sha256(request.node.nodeid.encode()).hexdigest()[:8]
    oid = make_org(A, f"Remover {suffix}")
    other_oid = make_org(A, f"Other workspace {suffix}")
    with ExitStack() as cleanup:
        browser, other = _trial_browsers(A, oid, other_oid, tmp_path, monkeypatch, cleanup)
        guest = TestClient(A.app, base_url="http://127.0.0.1", client=("127.0.0.1", 50000))
        cleanup.callback(guest.close)
        backend = A.S.sys
        who = {"sub": SUBJECT, "name": NAME, "org": oid}
        yield SimpleNamespace(oid=oid, browser=browser, other=other, guest=guest,
                              records=backend.ports.records, person=backend.person(who).principal)


def _key(A, oid, path):
    return A.S.orgs.meta(oid).read()["storage"][path]["record_key"]


def _upload(workspace, *entries):
    response = workspace.browser.post(f"/api/orgs/{workspace.oid}/files",
                                      files=[("files", (name, content)) for name, content in entries])
    assert response.status_code == 200, response.text
    return response.json()


def test_removing_a_file_deletes_its_record_and_frees_its_place_under_the_limit(A, workspace, monkeypatch):
    from orrery import history
    from orrery.store import MAX_FILES

    oid, browser, records = workspace.oid, workspace.browser, workspace.records
    files = [f"docs/f{i}.txt" for i in range(MAX_FILES)]
    assert _upload(workspace, *((name, b"x") for name in files))["added"] == files
    full = _upload(workspace, ("extra.txt", b"y"))
    assert full["added"] == [] and "400 files at most" in full["skipped"][0]["why"]

    key = _key(A, oid, "docs/f0.txt")
    assert records.get(workspace.person, key).content == b"x"
    observed = []
    delete = records.delete

    def observe(who, record_key):
        observed.append((who, record_key))
        return delete(who, record_key)

    monkeypatch.setattr(records, "delete", observe)
    response = browser.delete(f"/api/orgs/{oid}/files/docs/f0.txt")
    assert response.status_code == 200, response.text
    out = response.json()
    assert (out["removed"], out["record"], out["by"]["sub"]) == ("docs/f0.txt", "deleted", SUBJECT)
    assert observed == [(workspace.person, key)] and records.get(workspace.person, key) is None
    meta = A.S.orgs.meta(oid).read()
    assert "docs/f0.txt" not in meta["files"] and "docs/f0.txt" not in meta["storage"]
    assert len(meta["files"]) == MAX_FILES - 1
    [entry] = history.entries(oid, "file", "docs/f0.txt")
    assert (entry["event"], entry["by"]["sub"], entry["record"]) == ("removed", SUBJECT, "deleted")

    assert _upload(workspace, ("extra.txt", b"y"))["added"] == ["extra.txt"]
    assert browser.delete(f"/api/orgs/{oid}/files/docs/f0.txt").status_code == 404


def test_what_the_analysis_drew_from_a_removed_file_says_source_removed(A, workspace):
    oid, browser = workspace.oid, workspace.browser
    _upload(workspace, ("ops/runbook.md", b"rotate the key\n"), ("src/app.py", b"print(1)\n"))
    A.S.orgs.doc(oid, "triage").write({"assessments": [
        {"id": "A1", "item_id": "GHSA-aaaa-bbbb-cccc", "component_id": "c1", "title": "Key rotation", "priority": "P2",
         "applicability": "confirmed", "because": [], "unconfirmed": [], "actions": [],
         "evidence": [{"kind": "file", "ref": "ops/runbook.md:1", "excerpt": "rotate the key", "origin": "quoted"},
                      {"kind": "file", "ref": "src/app.py:1", "excerpt": "print(1)", "origin": "quoted"}]},
        {"id": "A2", "item_id": "GHSA-dddd-eeee-ffff", "component_id": "c1", "title": "Other", "priority": "P3",
         "applicability": "assumed", "because": [], "unconfirmed": [], "actions": [],
         "evidence": [{"kind": "file", "ref": "src/app.py:1", "excerpt": "print(1)", "origin": "quoted"}]}],
        "chokepoints": []})
    assert browser.delete(f"/api/orgs/{oid}/files/ops/runbook.md").status_code == 200

    bundle = browser.get(f"/api/orgs/{oid}").json()
    [gone] = bundle["filesRemoved"]
    assert gone["path"] == "ops/runbook.md" and gone["by"]["sub"] == SUBJECT
    a1, a2 = (next(a for a in bundle["triage"]["assessments"] if a["id"] == i) for i in ("A1", "A2"))
    assert a1["sources_removed"] == ["ops/runbook.md"] and a1["priority"] == "P2" and len(a1["evidence"]) == 2
    assert "sources_removed" not in a2
    response = browser.get(f"/api/orgs/{oid}/file", params={"path": "ops/runbook.md"})
    assert response.status_code == 410
    assert response.json()["detail"].startswith(f"source removed: ops/runbook.md was removed by {NAME}")

    assert _upload(workspace, ("ops/runbook.md", b"rotate the key\n"))["added"] == ["ops/runbook.md"]
    bundle = browser.get(f"/api/orgs/{oid}").json()
    assert bundle["filesRemoved"] == [] and "sources_removed" not in bundle["triage"]["assessments"][0]
    assert browser.get(f"/api/orgs/{oid}/file", params={"path": "ops/runbook.md"}).json()["text"] == "rotate the key\n"


def test_only_a_member_acting_for_the_organization_removes_its_files(A, workspace, monkeypatch):
    oid, browser, records = workspace.oid, workspace.browser, workspace.records
    _upload(workspace, ("a.txt", b"a"))
    key = _key(A, oid, "a.txt")
    before = records.get(workspace.person, key)

    def unexpected(*args):
        pytest.fail("The Records port must not receive a refused deletion.")

    monkeypatch.setattr(records, "delete", unexpected)
    path = f"/api/orgs/{oid}/files/a.txt"
    assert workspace.other.delete(path).status_code == 403
    assert workspace.guest.delete(path).status_code == 401
    browser.headers.pop("x-orrery-csrf")
    assert browser.delete(path).status_code == 403
    assert records.get(workspace.person, key) == before
    assert A.S.orgs.meta(oid).read()["files"] == ["a.txt"]


def test_a_failed_record_deletion_keeps_the_file_and_its_history(A, workspace, monkeypatch):
    from agent_backend_switch.ports import Refused
    from orrery import history

    oid, browser, records = workspace.oid, workspace.browser, workspace.records
    _upload(workspace, ("a.txt", b"a"))
    key = _key(A, oid, "a.txt")
    before = A.S.orgs.meta(oid).read()
    original = records.get(workspace.person, key)

    def refuse(who, record_key):
        assert (who, record_key) == (workspace.person, key)
        raise Refused(503, "storage_unavailable", "The storage backend did not complete the deletion.")

    monkeypatch.setattr(records, "delete", refuse)
    response = browser.delete(f"/api/orgs/{oid}/files/a.txt")
    assert response.status_code == 502 and "nothing was removed" in response.json()["detail"]
    assert A.S.orgs.meta(oid).read() == before
    assert records.get(workspace.person, key) == original
    assert history.entries(oid, "file") == []
