"""TW12 deletion and recovery through a saved-none bundle and the real app routes."""
from contextlib import ExitStack
from datetime import datetime, timedelta, timezone
import hashlib
import json

import pytest
from fastapi.testclient import TestClient

from test_backend_start import grant_free_browser

ALPHA, BETA = "tw12-delete-alpha", "tw12-delete-beta"
SESSION = {"sub": "local-trial-user", "grant": None, "operator": False}
ORG, OTHER_ORG = f"/api/orgs/{ALPHA}", f"/api/orgs/{BETA}"
DELETIONS = f"{ORG}/file-deletions"
PATH = "docs/note.txt"


@pytest.fixture
def local(A, tmp_path, monkeypatch):
    from agent_backend_switch.backend import BackendChoice, write
    from agent_backend_switch.mock.records import MockRecords
    from orrery import state
    from orrery.backend import TrialServices, open_ports, require_choice

    monkeypatch.setattr(state, "STATE_DIR", tmp_path)
    write(tmp_path / "identity", BackendChoice("none"))
    choice = require_choice(tmp_path)
    s = state.State(choice)
    s.orgs.ensure(ALPHA)
    s.orgs.ensure(BETA)
    with ExitStack() as cleanup:
        s.sys = s.orgs.sys = s.provisioner.sys = TrialServices(open_ports(
            s, choice, root=state.REPO, data_dir=tmp_path, mcp_url="http://127.0.0.1:8787/mcp/"))
        cleanup.callback(s.sys.close)
        assert isinstance(s.sys.ports.records, MockRecords)
        # Keep the app's real middleware and routes, without starting lifespan workers.
        monkeypatch.setattr(A.S, "sys", s.sys)
        monkeypatch.setattr(A.S, "orgs", s.orgs)
        browsers, principals = [], []
        for oid in (ALPHA, BETA):
            who = {**SESSION, "org": oid}
            browser = TestClient(A.app, base_url="http://127.0.0.1", client=("127.0.0.1", 50000))
            cleanup.callback(browser.close)  # Don't enter TestClient's lifespan context.
            cleanup.enter_context(grant_free_browser(A, browser, oid, monkeypatch, who))
            browsers.append(browser)
            principals.append(s.sys.person(who).principal)
        yield s, *browsers, *principals


def ok(response):
    assert response.status_code == 200, response.text
    return response.json()


def upload(browser, data, *, path=PATH, org=ORG):
    return ok(browser.post(f"{org}/files", data={"paths": json.dumps([path])},
                           files=[("files", ("upload", data))]))


def test_confirmed_deletion_and_restore_are_scoped_and_respect_workspace_limits(local, monkeypatch):
    from agent_backend_switch.ports import Refused
    from orrery import store
    from orrery.routes import file_deletions, orgs

    s, alpha, beta, owner, other = local
    records = s.sys.ports.records
    for module in (store, orgs, file_deletions):
        monkeypatch.setattr(module, "MAX_FILES", 1)
    data = b"original\n"
    before = upload(alpha, data)["meta"]
    key = before["storage"][PATH]["record_key"]
    original = records.get(owner, key)
    assert original.content == data
    assert upload(beta, b"beta's own file", org=OTHER_ORG)["added"] == [PATH]
    other_record = records.get(other, key)
    assert other_record.content == b"beta's own file"

    request = {"path": PATH, "owner": BETA}  # Caller-supplied owner must be ignored.
    assert alpha.post(f"{DELETIONS}/preview", json=request, headers={"x-orrery-csrf": "bad"}).status_code == 403
    assert beta.post(f"{DELETIONS}/preview", json=request).status_code == 403
    assert beta.delete(f"{ORG}/files/{PATH}").status_code == 403
    reviewed = ok(alpha.post(f"{DELETIONS}/preview", json=request))
    assert reviewed == records.preview_organization_delete(owner, key)
    checksum = reviewed["checksum"]
    assert reviewed == {"record_key": key, "checksum": checksum, "restorable_days": 30, "name": "note.txt",
                        "size_bytes": len(data), "file_checksum": "sha256:" + hashlib.sha256(data).hexdigest()}
    assert records.get(owner, key) == original and s.orgs.meta(ALPHA).read() == before
    assert alpha.post(DELETIONS, json=request).status_code == 400
    confirm = {**request, "confirm": checksum}
    assert alpha.post(DELETIONS, json=confirm, headers={"x-orrery-csrf": "bad"}).status_code == 403
    assert beta.post(DELETIONS, json=confirm).status_code == 403
    assert records.get(owner, key) == original

    removed = ok(alpha.post(DELETIONS, json=confirm))
    assert (removed["removed"], removed["record"], removed["by"]["sub"]) == (PATH, "deleted", SESSION["sub"])
    receipt = removed["receipt"]
    tid, until = receipt["tombstone_id"], receipt["restorable_until"]
    assert receipt == {"deleted": True, "record_key": key, "tombstone_id": tid, "checksum": checksum,
                       "restorable_until": until, "restore_url": f"/v1/organization/storage/deletions/{tid}/restore"}
    now = datetime.now(timezone.utc)
    assert now + timedelta(days=29) < datetime.fromisoformat(until) <= now + timedelta(days=30)
    assert records.get(owner, key) is None and records.get(other, key) == other_record
    assert removed["meta"]["files"] == [] and PATH not in removed["meta"]["storage"]
    assert removed["meta"]["removed_storage"][tid] == {"path": PATH, "storage": before["storage"][PATH],
                                                      "source": before["sources"][PATH], "receipt": receipt}
    assert ok(alpha.get(ORG))["filesRestorable"] == [
        {"path": PATH, "tombstone_id": tid, "checksum": checksum, "restorable_until": until}]
    assert beta.get(ORG).status_code == 403
    beta_bundle = ok(beta.get(OTHER_ORG))
    assert beta_bundle["filesRestorable"] == [] and not beta_bundle["meta"].get("removed_storage")

    restore = f"{DELETIONS}/{tid}/restore"
    restore_confirm = {"confirm": receipt["checksum"]}
    assert beta.post(restore, json=restore_confirm).status_code == 403
    assert beta.post(f"{OTHER_ORG}/file-deletions/{tid}/restore", json=restore_confirm).status_code == 404
    # Even with the receipt ID and checksum, the port cannot find it in Beta's scope.
    with pytest.raises(Refused) as missing:
        records.restore_organization_record(other, tid, receipt["checksum"])
    assert (missing.value.status, missing.value.code) == (404, "deletion_not_found")
    assert alpha.post(restore, json=restore_confirm, headers={"x-orrery-csrf": "bad"}).status_code == 403
    assert alpha.post(restore, json={"confirm": "wrong"}).status_code == 409
    assert records.get(owner, key) is None

    assert upload(alpha, b"replacement")["added"] == [PATH]
    blocked = alpha.post(restore, json=restore_confirm)
    assert blocked.status_code == 409 and "same path" in blocked.json()["detail"]
    assert records.get(owner, key).content == b"replacement"
    assert "receipt" not in ok(alpha.delete(f"{ORG}/files/{PATH}"))
    assert upload(alpha, b"fills the workspace", path="other.txt")["added"] == ["other.txt"]
    blocked = alpha.post(restore, json=restore_confirm)
    assert blocked.status_code == 409 and "file limit" in blocked.json()["detail"]
    assert records.get(owner, key) is None
    assert ok(alpha.delete(f"{ORG}/files/other.txt"))["record"] == "deleted"

    restored = ok(alpha.post(restore, json=restore_confirm))
    assert restored["restored"] == PATH
    assert restored["meta"]["files"] == [PATH] and restored["meta"]["removed_storage"] == {}
    for field in ("storage", "sources"):
        assert restored["meta"][field] == before[field]
    assert records.get(owner, key) == original and records.get(other, key) == other_record
    assert ok(alpha.get(f"{ORG}/file", params={"path": PATH}))["text"] == data.decode()
    bundle = ok(alpha.get(ORG))
    assert bundle["filesRestorable"] == []
    assert [row["path"] for row in bundle["filesRemoved"]] == ["other.txt"]
    assert alpha.post(restore, json=restore_confirm).status_code == 404


def test_edit_after_preview_preserves_live_record_and_workspace_locator(local):
    s, alpha, _, owner, _ = local
    records = s.sys.ports.records
    upload(alpha, b"first\n")
    reviewed = ok(alpha.post(f"{DELETIONS}/preview", json={"path": PATH}))
    key = reviewed["record_key"]
    before_edit = records.get(owner, key)
    edited = upload(alpha, b"edited\n")["meta"]
    live = records.get(owner, key)
    assert live.content == b"edited\n" and live.info.etag != before_edit.info.etag

    refused = alpha.post(DELETIONS, json={"path": PATH, "confirm": reviewed["checksum"]})
    assert refused.status_code == 409 and refused.json()["code"] == "confirmation_changed"
    assert records.get(owner, key) == live
    assert s.orgs.meta(ALPHA).read() == edited  # Locator, source, file list and receipts are untouched.
    bundle = ok(alpha.get(ORG))
    assert bundle["filesRestorable"] == bundle["filesRemoved"] == []
    fresh = ok(alpha.post(f"{DELETIONS}/preview", json={"path": PATH}))
    assert fresh["checksum"] != reviewed["checksum"]
    assert ok(alpha.post(DELETIONS, json={"path": PATH, "confirm": fresh["checksum"]}))["record"] == "deleted"


def test_only_plain_remove_cleans_up_a_missing_local_record(local):
    s, alpha, _, owner, _ = local
    records = s.sys.ports.records
    before = upload(alpha, b"first\n")["meta"]
    reviewed = ok(alpha.post(f"{DELETIONS}/preview", json={"path": PATH}))
    assert records.delete(owner, reviewed["record_key"])
    response = alpha.post(DELETIONS, json={"path": PATH, "confirm": reviewed["checksum"]})
    assert response.status_code == 404 and response.json()["code"] == "record_not_found"
    assert s.orgs.meta(ALPHA).read() == before

    plain = ok(alpha.delete(f"{ORG}/files/{PATH}"))
    assert plain["record"] == "not found" and "receipt" not in plain
    assert plain["meta"]["files"] == [] and (plain["meta"].get("removed_storage") or {}) == {}
    assert alpha.delete(f"{ORG}/files/{PATH}").status_code == 404


def test_expired_local_receipt_cannot_restore_the_file(local, monkeypatch):
    from agent_backend_switch.mock import records as mock_records

    s, alpha, _, owner, _ = local
    upload(alpha, b"first\n")
    reviewed = ok(alpha.post(f"{DELETIONS}/preview", json={"path": PATH}))
    removed = ok(alpha.post(DELETIONS, json={"path": PATH, "confirm": reviewed["checksum"]}))
    receipt = removed["receipt"]
    expires = datetime.fromisoformat(receipt["restorable_until"])
    monkeypatch.setattr(mock_records, "_now", lambda: expires)

    response = alpha.post(f"{DELETIONS}/{receipt['tombstone_id']}/restore", json={"confirm": receipt["checksum"]})
    assert response.status_code == 410 and response.json()["code"] == "expired"
    assert s.sys.ports.records.get(owner, receipt["record_key"]) is None
    assert s.orgs.meta(ALPHA).read() == removed["meta"]
