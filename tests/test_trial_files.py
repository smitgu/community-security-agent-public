"""TW12 local workspace files through the saved-none bundle and real app routes."""
import hashlib
import json
from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi.testclient import TestClient

ALPHA, BETA = "tw12-alpha", "tw12-beta"
SESSION = {"sub": "local-trial-user", "org": ALPHA, "grant": None, "operator": False}
PATH = "docs/note.txt"


@pytest.fixture
def local(A, tmp_path, monkeypatch):
    from agent_backend_switch.backend import BackendChoice, write
    from orrery import access, state
    from orrery.backend import TrialServices, open_ports, require_choice

    monkeypatch.setattr(state, "STATE_DIR", tmp_path)
    write(tmp_path / "identity", BackendChoice("none"))
    choice = require_choice(tmp_path)
    s = state.State(choice)
    s.orgs.ensure(ALPHA)
    s.orgs.ensure(BETA)
    s.sys = s.orgs.sys = s.provisioner.sys = TrialServices(open_ports(
        s, choice, root=state.REPO, data_dir=tmp_path, mcp_url="http://127.0.0.1:8787/mcp/"))
    # The middleware closes over A.S. Wire in the real trial services and store
    # without running unrelated lifespan workers or using A's stand-in actor.
    monkeypatch.setattr(A.S, "sys", s.sys)
    monkeypatch.setattr(A.S, "orgs", s.orgs)
    sessions = A.S.sessions
    uses_trial_binding = isinstance(sessions, access.TrialSessions)
    if uses_trial_binding:
        for alias in (ALPHA, BETA):
            monkeypatch.setitem(sessions.organizations, alias, {"alias": alias, "name": alias})
        link = sessions.binding.issue_link("http://127.0.0.1")
        sid = sessions.binding.consume(parse_qs(urlsplit(link).query)["key"][0])
        assert sid
        sessions.select(sid, ALPHA)
        csrf = sessions.binding.csrf(sid)
    else:
        sid, session = sessions.create(SESSION)
        csrf = session["csrf"]
    browser = TestClient(A.app, base_url="http://127.0.0.1", client=("127.0.0.1", 50000))
    browser.cookies.set(A.S.cookies.name(access.COOKIE), sid)
    browser.headers["x-orrery-csrf"] = csrf
    try:
        yield s, browser
    finally:
        browser.close()
        if not uses_trial_binding:
            sessions.drop(sid)
        s.sys.close()


def test_local_org_files_put_and_read_through_records(local, tmp_path, monkeypatch):
    from agent_backend_switch.mock.records import MockRecords
    from orrery import store
    from orrery.routes import orgs
    from orrery.backend import file_key, org_principal

    s, browser = local
    records = s.sys.ports.records
    assert isinstance(records, MockRecords)
    owner = s.sys.person(SESSION).principal
    other = s.sys.person({**SESSION, "org": BETA}).principal
    key = file_key(PATH)
    for module in (store, orgs):
        monkeypatch.setattr(module, "MAX_FILES", 2)
        monkeypatch.setattr(module, "MAX_FILE", 16)

    def upload(*entries, oid=ALPHA):
        return browser.post(f"/api/orgs/{oid}/files", data={"paths": json.dumps([p for p, _ in entries])},
                            files=[("files", ("upload", data)) for _, data in entries])

    original, revised = b"first\n", b"revised\n"
    response = upload((r"docs\note.txt", original), ("../outside.txt", b"x"),
                      ("dist/ignored.txt", b"x"), ("large.txt", b"x" * 17), ("blob.bin", b"\x00\xff"))
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["added"] == [PATH, "blob.bin"]
    assert {item["path"] for item in result["skipped"]} == {"../outside.txt", "dist/ignored.txt", "large.txt"}
    assert result["meta"]["storage"][PATH] == {"record_key": key, "sha256": hashlib.sha256(original).hexdigest()}
    first = records.get(owner, key)
    assert first.content == original and first.info.owner == org_principal(ALPHA)
    assert (first.info.name, first.info.content_type) == ("note.txt", "text/plain")
    assert first.info.labels["path"] == PATH and first.info.labels["org"] == ALPHA
    assert records.get(owner, file_key("blob.bin")).info.content_type == "application/octet-stream"
    assert not (tmp_path / "orgs" / ALPHA / "files").exists()

    assert upload(("new.txt", b"x")).json()["added"] == []  # full workspace
    assert upload((PATH, original)).json()["added"] == [PATH]  # duplicate stays listed at the limit
    assert records.get(owner, key).info == first.info
    assert upload((PATH, revised)).json()["added"] == [PATH]
    latest = records.get(owner, key)
    assert latest.content == revised and latest.info.etag != first.info.etag
    assert len(records.list(owner)) == 2

    # A new OrgStore has no in-memory bytes: the route must follow the locator.
    cold = store.OrgStore(tmp_path, s.sys, s.actor)
    monkeypatch.setattr(orgs.S, "orgs", cold)
    file_url = f"/api/orgs/{ALPHA}/file"
    response = browser.get(file_url, params={"path": PATH})
    assert response.status_code == 200, response.text
    assert response.json()["text"] == revised.decode()
    assert browser.get(file_url, params={"path": "../outside.txt"}).status_code == 404
    assert browser.get(file_url, params={"path": "missing.txt"}).status_code == 404
    cold.meta(ALPHA).update(lambda m: m["storage"].update({"missing.txt": {"record_key": file_key("missing.txt")}}))
    assert browser.get(file_url, params={"path": "missing.txt"}).status_code == 404
    assert upload((PATH, b"not beta's"), oid=BETA).status_code == 403
    assert browser.get(f"/api/orgs/{BETA}/file", params={"path": PATH}).status_code == 403
    assert records.get(other, key) is None and records.shared_with_me(other) == []
    assert not (tmp_path / "trial" / "shares.json").exists()
    assert s.publication_waits() == "Shared records are not published in the local trial."


def test_trial_matching_reads_an_organizations_saved_files_as_its_service(local):
    from orrery.backend import BackendError, file_key
    from orrery.identity import CURRENT, NoActor
    from risk_triage.llm import LLMUnavailable

    state, browser = local
    data = b"example-package==1.2.3\n"
    response = browser.post(f"/api/orgs/{ALPHA}/files", data={"paths": json.dumps(["requirements.txt"])},
                            files=[("files", ("requirements.txt", data))])
    response.raise_for_status()
    key = file_key("requirements.txt")

    token = CURRENT.set(None)
    try:
        own = state.actor(ALPHA)
        other = state.actor(BETA)
        assert state.orgs.read_files(ALPHA) == {"requirements.txt": data.decode()}
        with pytest.raises(BackendError) as missing:
            state.sys.record_content(other, key)
        assert missing.value.status == 404
        with pytest.raises(NoActor):
            state.sys.upload(own, "requirements.txt", b"", "text/plain", {"org": ALPHA})
        with pytest.raises(NoActor):
            state.sys.delete_record(own, key)
        with pytest.raises(LLMUnavailable):
            state.llm_for(own, oid=ALPHA)
    finally:
        CURRENT.reset(token)
