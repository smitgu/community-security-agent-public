"""A saved workspace is checked against records the app already has."""

import json

import pytest

from conftest import eventually
from test_trial_acp_switch import switching_trial  # noqa: F401
from test_trial_files import ALPHA, BETA, SESSION, local  # noqa: F401

WORKSPACE = f"/api/orgs/{ALPHA}"
REQUIREMENTS = b"example-package==1.2.3\n"


def _advisory(iid, *, ecosystem="PyPI", package="example-package", fixed="2.0.0", tlp="CLEAR", severity="medium"):
    from risk_triage.model import Item, Provenance

    return Item(iid, "advisory", "Example advisory", "An advisory for this test.",
                Provenance("feed", "Example source", None, "2026-11-25T00:00:00Z", iid, tlp=tlp),
                severity=severity, packages=[{"ecosystem": ecosystem, "name": package,
                                             "ranges": [{"type": "ECOSYSTEM", "events": [
                                                 {"introduced": "0"}, {"fixed": fixed}]}]}])


def _upload(browser, path="requirements.txt", data=REQUIREMENTS):
    response = browser.post(WORKSPACE + "/files", data={"paths": json.dumps([path])},
                            files=[("files", ("example.txt", data))])
    return response.raise_for_status().json()


@pytest.fixture
def saved_matches(A, local, monkeypatch):
    from orrery import fast_path, freshness

    state, browser = local
    for name in ("actor", "community", "intel", "timings", "work_stopped"):
        monkeypatch.setattr(A.S, name, getattr(state, name))
    monkeypatch.setattr(A.S, "alerts", [])
    monkeypatch.setattr(fast_path, "_INV", {})
    monkeypatch.setattr(fast_path, "_UNREAD", {})
    monkeypatch.setattr(fast_path, "_ALERTED", set())
    monkeypatch.setattr(fast_path, "_TRIAGE_REQUESTED", set())
    monkeypatch.setattr(freshness, "soon", lambda *_: pytest.fail("saving files asked for another source check"))
    return state, browser


def test_storing_files_matches_the_records_already_read(A, saved_matches, monkeypatch):
    from orrery import fast_path
    from orrery.identity import CURRENT

    state, browser = saved_matches
    matching = _advisory("example-match")
    for item in (matching, _advisory("example-outside-range", fixed="1.2.0"),
                 _advisory("example-restricted", tlp="RED")):
        state.intel.add(item)
    different_member = state.sys.person({**SESSION, "org": BETA})
    token = CURRENT.set(different_member)
    try:
        assert state.orgs.add_files(BETA, [("requirements.txt", REQUIREMENTS)]) == ["requirements.txt"]
    finally:
        CURRENT.reset(token)
    read = state.orgs.read_files
    reads = []

    def temporarily_unread(oid):
        reads.append(oid)
        if len(reads) == 1:
            raise OSError("temporary file read failure")
        return read(oid)

    monkeypatch.setattr(state.orgs, "read_files", temporarily_unread)
    assert _upload(browser, "../outside.txt")["added"] == []
    assert not reads and not A.S.alerts
    assert _upload(browser)["added"] == ["requirements.txt"]
    assert reads == [ALPHA] and not A.S.alerts
    assert fast_path.unread_of(ALPHA)["waiting"] == 2
    assert fast_path.retry_unread(now=float("inf")) == [ALPHA]
    assert reads == [ALPHA, ALPHA] and fast_path.unread_of(ALPHA) is None
    alert, = browser.get("/api/chain").raise_for_status().json()["alerts"]
    assert alert["record"] == matching.id and alert["org"] == ALPHA
    assert alert["matches"][0]["strength"] == "installed"
    assert A.S.alerts == [alert]
    assert not state.timings.items


def test_storing_the_same_files_twice_adds_no_alert(A, saved_matches):
    from orrery import fast_path

    state, browser = saved_matches
    item = _advisory("example-sample-advisory", ecosystem="npm", package="dotenv", fixed="16.5.0")
    state.intel.add(item)
    for _ in range(2):
        saved = browser.post(WORKSPACE + "/sample/kairos-pay").raise_for_status().json()
        assert "gateway/package-lock.json" in saved["added"]
    first, = A.S.alerts
    assert first["record"] == item.id and first["org"] == ALPHA
    assert first["matches"][0]["strength"] == "installed"
    assert fast_path.on_items([item], "example-source", only=ALPHA) == []
    assert A.S.alerts == [first]


def test_a_new_record_still_requests_triage_if_file_storage_already_alerted(A, saved_matches, monkeypatch):
    from orrery import fast_path

    state, browser = saved_matches
    item = _advisory("example-just-received")
    requests = []
    monkeypatch.setattr(A.S, "triage_item", lambda oid, iid, *_: requests.append((oid, iid)))
    state.intel.add(item)  # the source has stored its record and has not yet delivered its change
    assert _upload(browser)["added"] == ["requirements.txt"]
    first, = A.S.alerts
    assert not requests
    for _ in range(2):
        assert fast_path.on_items([item], "example-source", only=ALPHA) == []
    assert A.S.alerts == [first]
    assert requests == [(ALPHA, item.id)]


@pytest.mark.parametrize("partial", [False, True], ids=["all-refused", "partly-saved"])
def test_a_failed_upload_only_matches_the_files_it_saved(A, saved_matches, monkeypatch, partial):
    from orrery.backend import BackendError

    state, browser = saved_matches
    item = _advisory("example-partial-match")
    state.intel.add(item)
    upload = state.sys.upload

    def refuse(actor, path, *args):
        if path == "refused.txt":
            raise BackendError(503, "Temporary storage refusal.")
        return upload(actor, path, *args)

    read = state.orgs.read_files
    reads = []

    def observe(oid):
        reads.append(oid)
        return read(oid)

    monkeypatch.setattr(state.sys, "upload", refuse)
    monkeypatch.setattr(state.orgs, "read_files", observe)
    files = [("requirements.txt", REQUIREMENTS)] if partial else []
    files.append(("refused.txt", b"A separate file."))
    response = browser.post(WORKSPACE + "/files", data={"paths": json.dumps([name for name, _ in files])},
                            files=[("files", part) for part in files])
    assert response.status_code == 502
    assert response.json()["detail"] == "the files could not be stored: Temporary storage refusal."
    assert state.orgs.meta(ALPHA).read()["files"] == (["requirements.txt"] if partial else [])
    assert reads == ([ALPHA] if partial else [])
    assert [alert["record"] for alert in A.S.alerts] == ([item.id] if partial else [])


@pytest.mark.parametrize("partial", [False, True], ids=["success", "partial-error"])
def test_a_matching_failure_keeps_the_storage_response(saved_matches, monkeypatch, partial):
    from orrery import fast_path
    from orrery.backend import BackendError

    state, browser = saved_matches
    upload = state.sys.upload

    def refuse(actor, path, *args):
        if path == "refused.txt":
            raise BackendError(503, "Temporary storage refusal.")
        return upload(actor, path, *args)

    def failed(*_args, **_kwargs):
        raise RuntimeError("matching did not finish")

    monkeypatch.setattr(state.sys, "upload", refuse)
    monkeypatch.setattr(fast_path, "on_items", failed)
    files = [("requirements.txt", REQUIREMENTS)]
    if partial:
        files.append(("refused.txt", b"A separate file."))
    response = browser.post(WORKSPACE + "/files", data={"paths": json.dumps([name for name, _ in files])},
                            files=[("files", part) for part in files])
    assert state.orgs.meta(ALPHA).read()["files"] == ["requirements.txt"]
    if partial:
        assert response.status_code == 502
        assert response.json()["detail"] == "the files could not be stored: Temporary storage refusal."
    else:
        assert response.status_code == 200 and response.json()["added"] == ["requirements.txt"]


def test_storing_files_on_acp_starts_no_agent_turn(A, saved_matches, switching_trial, monkeypatch):
    from orrery.first_line import _incidents

    state, browser = saved_matches
    _, _, connect = switching_trial
    state.intel.add(_advisory("example-incident-worthy", severity="high"))
    state.orgs.doc(ALPHA, "org").write({"name": "Example workspace", "components": []})
    launches = []

    def unexpected(*args, **_kwargs):
        launches.append(args)
        pytest.fail("file storage started an agent turn")

    with connect() as backend:
        monkeypatch.setattr(backend.ports.agent, "run", unexpected)
        monkeypatch.setattr(A.S, "triage_item", unexpected)
        assert _upload(browser)["added"] == ["requirements.txt"]
        alert, = A.S.alerts
        assert alert["record"] == "example-incident-worthy"
        assert eventually(lambda: _incidents(ALPHA).read()["items"])
        incident, = _incidents(ALPHA).read()["items"]
        assert incident["event"]["record"] == alert["record"]
        assert incident["status"] == "waiting" and incident["plan"] is None
        assert incident["waiting"] == state.work_stopped(ALPHA)
        assert launches == []
