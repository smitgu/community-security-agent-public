"""Record writes, conditional revisions, sharing, settings and confirmed recovery."""
import hashlib
import json
from datetime import datetime

from ...ports import Conflict, Refused, TooLarge, VersionConflict
from . import ALPHA, BETA, PERSON, unavailable_case


def _put(port, content=b"First.", labels=None, **kwargs):
    return port.put(ALPHA, "record", content, name="Example", content_type="text/plain",
                    labels={"tlp": "GREEN"} if labels is None else labels, **kwargs)


def four_put_answers(port):
    assert _put(port).result == "created"
    assert _put(port).result == "unchanged"
    revised = _put(port, b"Second.")
    assert revised.result == "new_version"
    labels = _put(port, b"Second.", {"tlp": "AMBER"})
    assert labels.result == "labels_only" and labels.sha256 == revised.sha256 and labels.etag == revised.etag


def observable_metadata_updates(port):
    created = _put(port)
    renamed = port.put(ALPHA, "record", b"First.", name="folder/Renamed.txt", content_type="text/plain",
                       labels={"tlp": "GREEN"}, if_match=created.etag)
    assert renamed.result == "unchanged" and renamed.etag == created.etag and renamed.sha256 == created.sha256
    assert port.get(ALPHA, "record").info.name == "Example"
    typed = port.put(ALPHA, "record", b"First.", name="folder/Renamed.txt", content_type="application/octet-stream",
                     labels={"tlp": "GREEN"}, if_match=created.etag)
    assert typed.result == "new_version" and typed.etag != created.etag and typed.sha256 == created.sha256
    assert port.get(ALPHA, "record").info.name == "Example"


def conditional_writes_and_relabel(port):
    for write in (lambda: _put(port, if_match='"stale"'),
                  lambda: port.relabel(ALPHA, "record", {}, if_match='"stale"')):
        try:
            write()
        except Conflict as exc:
            assert exc.current_etag is None
        else:
            raise AssertionError("A conditional write on an absent key did not conflict")
    assert port.revision(ALPHA, "record") is None
    created = _put(port)
    for kwargs in ({"if_match": "stale"}, {"create_only": True}):
        try:
            _put(port, b"Must not replace.", **kwargs)
        except Conflict as exc:
            assert exc.current_etag in (None, created.etag)
        else:
            raise AssertionError("A conditional write replaced the current record")
    changed = port.relabel(ALPHA, "record", {"tlp": "AMBER"}, if_match=created.etag)
    assert changed.result == "labels_only" and changed.sha256 == created.sha256 and changed.etag == created.etag
    revised = _put(port, b"Second.", {"tlp": "AMBER"}, if_match=created.etag)
    assert revised.result == "new_version" and revised.etag != created.etag


def get_list_and_delete(port):
    assert port.limits(ALPHA)["max_file_bytes"] > 0
    created = _put(port)
    listed = next(item for item in port.list(ALPHA) if item.key == "record")
    assert listed.etag in (None, created.etag) and listed.sha256 in (None, created.sha256)
    record = port.get(ALPHA, "record")
    assert record.content == b"First." and record.info.etag == created.etag
    assert record.info.sha256 == created.sha256 == hashlib.sha256(record.content).hexdigest()
    assert listed.owner == record.info.owner == f"organization:{ALPHA.organization}"
    assert port.revision(ALPHA, "record") == record.info
    port.put(PERSON, "personal-record", b"Personal.", name="Personal", content_type="text/plain", labels={})
    assert port.delete(PERSON, "personal-record") and not port.delete(PERSON, "personal-record")
    assert port.get(PERSON, "personal-record") is None


def record_and_resource_shares(port):
    port.put(PERSON, "record", b"First.", name="Example", content_type="text/plain", labels={"tlp": "GREEN"})
    port.share(PERSON, "record", "organization:beta")
    shared = next(item for item in port.shared_with_me(BETA) if item.key == "record")
    assert shared.owner == f"user:{PERSON.subject}"
    assert isinstance(shared.created, str) and datetime.fromisoformat(shared.created).utcoffset() is not None
    received = port.shared_record(BETA, shared.id)
    assert received.content == b"First." and received.info.owner == shared.owner
    port.unshare(PERSON, "record", "organization:beta")
    assert not any(item.key == "record" for item in port.shared_with_me(BETA))
    port.share_resource(PERSON, "storage_record", shared.id, "organization:beta", "viewer")
    again = next(item for item in port.shared_with_me(BETA) if item.key == "record")
    assert port.shared_record(BETA, again.id).content == b"First."


def create_only_json_writes_and_revise(port):
    recipient = f"organization:{BETA.organization}"
    assert port.keep_unshared(PERSON, "private", {"value": 0}, labels={}) is None
    assert not any(item.key == "private" for item in port.shared_with_me(BETA))
    private = port.get(PERSON, "private")
    assert private.info.owner == f"user:{PERSON.subject}"
    assert port.send(ALPHA, "message", {"value": 1}, labels={}, to=recipient) is None
    initial = port.get(ALPHA, "message")
    assert initial.info.etag is None and initial.info.sha256 is None
    shared = next(item for item in port.shared_with_me(BETA) if item.key == "message")
    assert json.loads(port.shared_record(BETA, shared.id).content) == {"value": 1}

    for who, key, data, before in ((PERSON, "private", {"value": 0}, private),
                                    (ALPHA, "message", {"value": 1}, initial)):
        for create in (lambda: port.keep_unshared(who, key, data, labels={}),
                       lambda: port.send(who, key, data, labels={}, to=recipient)):
            try:
                create()
            except Conflict as exc:
                assert exc.current_etag == before.info.etag
            else:
                raise AssertionError("A create-only JSON write accepted a taken key")
        assert port.get(who, key) == before
    assert not any(item.key == "private" for item in port.shared_with_me(BETA))

    assert port.revise(PERSON, "private", {"value": 1}, labels={"tlp": "GREEN"}) is None
    assert json.loads(port.get(PERSON, "private").content) == {"value": 1}
    assert not any(item.key == "private" for item in port.shared_with_me(BETA))
    assert port.revise(ALPHA, "message", {"value": 2}, labels={"tlp": "AMBER"}) is None
    own = port.get(ALPHA, "message")
    assert json.loads(own.content) == {"value": 2}
    assert own.info.etag is None and own.info.sha256 is None
    assert port.revise(ALPHA, "message", {"value": 2}, labels={"tlp": "GREEN"}) is None
    updated = next(item for item in port.shared_with_me(BETA) if item.id == shared.id)
    assert updated.labels == {"tlp": "GREEN"} and updated.created == shared.created
    received = port.shared_record(BETA, shared.id)
    assert received.content == own.content and received.info.etag == own.info.etag

    try:
        port.revise(ALPHA, "missing", {"value": 3}, labels={})
    except (Conflict, Refused):
        pass
    else:
        raise AssertionError("A revision accepted an absent key")
    assert port.get(ALPHA, "missing") is None


def versioned_and_bounded_settings(port):
    current = port.app_settings(ALPHA, "sample")
    saved = port.save_app_settings(ALPHA, "sample", {"value": 1}, current.version)
    assert saved.settings == {"value": 1} and saved.version != current.version
    try:
        port.save_app_settings(ALPHA, "sample", {"value": 2}, current.version)
    except VersionConflict as exc:
        assert exc.current == saved
    else:
        raise AssertionError("A stale settings version was saved")
    try:
        port.save_app_settings(ALPHA, "sample", {"value": "x" * 65_536}, saved.version)
    except TooLarge as exc:
        assert exc.limit == 65_536
    else:
        raise AssertionError("An oversized settings document was saved")
    assert port.app_settings(ALPHA, "sample") == saved


def confirmed_delete_and_restore(port):
    created = _put(port)
    preview = port.preview_organization_delete(ALPHA, "record")
    receipt = port.delete_organization_record(ALPHA, "record", preview["checksum"])
    assert receipt["deleted"] and receipt["tombstone_id"] and receipt["restorable_until"]
    assert port.get(ALPHA, "record") is None
    restored = port.restore_organization_record(ALPHA, receipt["tombstone_id"], receipt["checksum"])
    assert restored["restored"] and port.get(ALPHA, "record").info.etag == created.etag


def cases(make):
    return [four_put_answers, observable_metadata_updates, conditional_writes_and_relabel, get_list_and_delete, record_and_resource_shares,
             create_only_json_writes_and_revise, versioned_and_bounded_settings, confirmed_delete_and_restore,
            unavailable_case("records", "get")]
