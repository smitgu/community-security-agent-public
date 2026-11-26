"""Local record files, sharing and versioned application settings for a trial."""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import unquote
from uuid import uuid4
from functools import wraps

from ..ports import Conflict, Refused, TooLarge, VersionConflict
from ..ports.records import PutAnswer, Record, RecordInfo, SettingsDoc, SharedRecord

_MAX_FILE_BYTES = 33_554_432
_MAX_SETTINGS_BYTES = 65_536
_LOCKS = {}
_LOCKS_GUARD = threading.Lock()


def _locked(method):
    @wraps(method)
    def call(self, *args, **kwargs):
        with self._lock:
            return method(self, *args, **kwargs)
    return call


def _json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()


def _part(value):
    if not isinstance(value, str) or not value:
        raise ValueError("A record path component is a nonempty string.")
    safe = "abcdefghijklmnopqrstuvwxyz0123456789-_"
    encoded = "".join(character if character in safe else "".join(f"%{byte:02X}" for byte in character.encode())
                      for character in value)
    devices = {"con", "prn", "aux", "nul"} | {f"{prefix}{number}" for prefix in ("com", "lpt") for number in range(1, 10)}
    if value.casefold() in devices and value[0] in safe:
        encoded = f"%{ord(value[0]):02X}" + encoded[1:]
    return encoded


def _now():
    return datetime.now(timezone.utc)


class MockRecords:
    """``folder`` is the records directory; its parent holds shares and settings."""
    def __init__(self, folder, *, organizations, own_space):
        self.folder = Path(folder).resolve()
        self.trial = self.folder.parent
        self.organizations, self.own_space = organizations, own_space
        with _LOCKS_GUARD:
            self._lock = _LOCKS.setdefault(self.folder, threading.RLock())

    def _within(self, path, *, root=None):
        root = self.folder if root is None else root
        resolved = path.resolve()
        if not resolved.is_relative_to(root):
            raise Refused(400, "invalid_path", "The record path leaves its storage folder.")
        return resolved

    def _owner(self, who):
        return who.organization or f"personal-{who.subject}"

    @staticmethod
    def _member(who):
        return f"organization:{who.organization}" if who.organization else f"user:{who.subject}"
    def _path(self, owner, key):
        return self._within(self.folder / _part(owner) / _part(key))

    @staticmethod
    def _metadata(path):
        meta = path / "meta.json"
        return json.loads(meta.read_bytes()) if meta.is_file() else None

    def _info(self, owner, key, meta, size, *, revision=False):
        revision = revision and "data" not in meta
        return RecordInfo(key, meta["name"], meta["content_type"], meta["labels"],
                          meta["etag"] if revision else None, meta["sha256"] if revision else None,
                          size, meta["updated"], self._owner_ref(owner, meta))

    def _load(self, owner, key):
        path = self._path(owner, key)
        meta = self._metadata(path)
        if meta is None:
            return None
        content = _json(meta["data"]) if "data" in meta else (path / "content").read_bytes()
        return Record(self._info(owner, key, meta, len(content), revision=True), content)

    def _require(self, owner, key):
        record = self._load(owner, key)
        if record is None:
            raise Refused(404, "record_not_found", "The record was not found.")
        return record

    def _all(self, owner):
        folder = self._within(self.folder / _part(owner))
        if not folder.is_dir():
            return []
        records = []
        for path in sorted(folder.iterdir()):
            if path.name == ".tombstones":
                continue
            key = unquote(path.name)
            path = self._path(owner, key)
            meta = self._metadata(path)
            if meta is None:
                continue
            size = meta.get("size")
            if size is None:
                size = len(_json(meta["data"])) if "data" in meta else (path / "content").stat().st_size
            records.append(self._info(owner, key, meta, size))
        return records

    def _write(self, path, content):
        path = self._within(path, root=self.trial)
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_name(f".{path.name}.{uuid4().hex}.tmp")
        try:
            temporary.write_bytes(content)
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)

    def _commit_record(self, path, content, metadata):
        path = self._within(path)
        created_folder = not path.exists()
        path.mkdir(parents=True, exist_ok=True)
        content_path, metadata_path = path / "content", path / "meta.json"
        prefix = f".put-{uuid4().hex}-"
        staged_content, staged_metadata, rollback = (path / (prefix + name) for name in ("content", "meta", "rollback"))
        previous = metadata_path.read_bytes() if metadata_path.is_file() else None
        metadata_replaced = False
        try:
            if content is not None:
                staged_content.write_bytes(content)
            staged_metadata.write_bytes(_json(metadata))
            if previous is not None:
                rollback.write_bytes(previous)
            os.replace(staged_metadata, metadata_path)
            metadata_replaced = True
            if content is None:
                content_path.unlink(missing_ok=True)
            else:
                os.replace(staged_content, content_path)
        except BaseException:
            if metadata_replaced:
                if previous is None:
                    metadata_path.unlink(missing_ok=True)
                else:
                    os.replace(rollback, metadata_path)
            raise
        finally:
            for temporary in (staged_content, staged_metadata, rollback):
                temporary.unlink(missing_ok=True)
            if created_folder and not content_path.exists() and not metadata_path.exists():
                path.rmdir()

    def _restore_file(self, path, content):
        path = self._within(path, root=self.trial)
        if content is None:
            path.unlink(missing_ok=True)
        elif not path.is_file() or path.read_bytes() != content:
            self._write(path, content)

    def _restore_record_files(self, path, snapshot):
        path = self._within(path)
        path.mkdir(parents=True, exist_ok=True)
        for name, content in snapshot.items():
            self._restore_file(path / name, content)

    def _bindings(self):
        path = self._within(self.trial / "shares.json", root=self.trial)
        return json.loads(path.read_bytes()) if path.is_file() else []

    def _save_bindings(self, bindings):
        self._write(self.trial / "shares.json", _json(bindings))

    def _recipient(self, member):
        allowed = {f"organization:{alias}" for alias in self.organizations()}
        if self.own_space is not None:
            allowed.add("user:local-trial-user")
        if member not in allowed:
            raise Refused(403, "recipient_not_available", "That recipient is not an organization or personal space of this trial.")

    @staticmethod
    def _id(owner, key):
        return "mock-record-" + hashlib.sha256(_json([owner, key])).hexdigest()

    def _remove_shares(self, owner, key):
        bindings = self._bindings()
        removed = [item for item in bindings if item["owner"] == owner and item.get("key") == key]
        if removed:
            self._save_bindings([item for item in bindings if item not in removed])
        return removed

    def limits(self, who):
        return {"max_file_bytes": _MAX_FILE_BYTES}

    @_locked
    def put(self, who, key, data, *, name, content_type, labels, if_match=None, create_only=False):
        return self._put(who, key, bytes(data), name=name, content_type=content_type, labels=labels,
                         if_match=if_match, create_only=create_only)

    def _put(self, who, key, data, *, name, content_type, labels, if_match=None, create_only=False,
             json_record=False):
        owner = self._owner(who)
        path = self._path(owner, key)
        previous = self._metadata(path)
        etag = previous["etag"] if previous is not None else None
        if (create_only and previous is not None) or (if_match is not None and if_match != etag):
            raise Conflict(etag if previous is not None and "data" not in previous else None)
        content = _json(data) if json_record else data
        if not json_record and len(content) > _MAX_FILE_BYTES:
            raise Refused(413, "file_too_large", f"The file exceeds {_MAX_FILE_BYTES} bytes.")
        checksum = hashlib.sha256(content).hexdigest()
        result = ("created" if previous is None else
                  "new_version" if previous["sha256"] != checksum or previous["content_type"] != content_type else
                  "labels_only" if previous["labels"] != labels else "unchanged")
        content_changed = result in {"created", "new_version"}
        storage_changed = previous is not None and (("data" in previous) != json_record)
        if result == "unchanged" and not storage_changed:
            return PutAnswer(result, etag, checksum)
        if content_changed:
            etag = '"' + hashlib.sha256(uuid4().bytes).hexdigest() + '"'
        now = _now().isoformat()
        meta = dict(previous or {})
        meta.setdefault("created", meta.get("updated", now))
        meta.setdefault("owner", self._member(who))
        meta.setdefault("name", name)
        meta.update(content_type=content_type, labels=labels, etag=etag, sha256=checksum,
                    size=len(content), updated=now)
        if json_record:
            meta["data"] = data
        else:
            meta.pop("data", None)
        if content_changed or storage_changed:
            self._commit_record(path, None if json_record else content, meta)
        else:
            self._write(path / "meta.json", _json(meta))
        return PutAnswer(result, etag, checksum)

    @_locked
    def relabel(self, who, key, labels, *, if_match):
        path = self._path(self._owner(who), key)
        meta = self._metadata(path)
        if meta is None or meta["etag"] != if_match:
            raise Conflict(meta["etag"] if meta is not None else None)
        result = "unchanged"
        if meta["labels"] != labels:
            meta.setdefault("created", meta["updated"])
            meta.update(labels=labels, updated=_now().isoformat())
            self._write(path / "meta.json", _json(meta))
            result = "labels_only"
        return PutAnswer(result, meta["etag"], meta["sha256"])

    @_locked
    def revision(self, who, key):
        record = self._load(self._owner(who), key)
        return record.info if record is not None else None

    @_locked
    def get(self, who, key):
        return self._load(self._owner(who), key)

    @_locked
    def list(self, who):
        return self._all(self._owner(who))

    @_locked
    def delete(self, who, key):
        owner = self._owner(who)
        path = self._path(owner, key)
        metadata = path / "meta.json"
        if not metadata.is_file():
            return False
        content = path / "content"
        snapshot = {"content": content.read_bytes() if content.is_file() else None,
                    "meta.json": metadata.read_bytes()}
        try:
            shutil.rmtree(path)
            self._remove_shares(owner, key)
        except BaseException:
            self._restore_record_files(path, snapshot)
            raise
        return True

    @_locked
    def share(self, who, key, member, relation="viewer"):
        self._recipient(member)
        owner = self._owner(who)
        self._require(owner, key)
        self._share(who, "storage_record", self._id(owner, key), member, relation, key=key)

    @_locked
    def unshare(self, who, key, member, relation="viewer"):
        owner = self._owner(who)
        binding = self._binding(owner, key, "storage_record", self._id(owner, key), member, relation)
        bindings = self._bindings()
        kept = [item for item in bindings if item != binding]
        if kept != bindings:
            self._save_bindings(kept)

    @staticmethod
    def _binding(owner, key, resource_type, resource_id, member, relation):
        return {"owner": owner, "key": key, "resource_type": resource_type, "resource_id": resource_id,
                "member": member, "relation": relation}

    def _share(self, who, resource_type, resource_id, member, relation, *, key):
        binding = self._binding(self._owner(who), key, resource_type, resource_id, member, relation)
        bindings = self._bindings()
        if binding not in bindings:
            self._save_bindings([*bindings, binding])

    @_locked
    def share_resource(self, who, resource_type, resource_id, member, relation):
        self._recipient(member)
        owner = self._owner(who)
        key = next((record.key for record in self._all(owner) if self._id(owner, record.key) == resource_id), None)
        self._share(who, resource_type, resource_id, member, relation, key=key)

    def _received(self, who):
        member = self._member(who)
        found = {}
        for binding in self._bindings():
            key, owner = binding.get("key"), binding["owner"]
            if binding["member"] == member and binding["resource_type"] == "storage_record" and key is not None:
                meta = self._metadata(self._path(owner, key))
                if meta is not None:
                    found[binding["resource_id"]] = (owner, key, meta)
        return found

    def _owner_ref(self, owner, meta):
        stored = meta.get("owner")
        if isinstance(stored, str):
            return stored
        if isinstance(stored, dict):  # Earlier trial records stored the two fields separately.
            return f"{stored['kind']}:{stored['id']}"
        if owner.startswith("personal-") and owner not in self.organizations():
            return f"user:{owner.removeprefix('personal-')}"
        return f"organization:{owner}"

    @_locked
    def shared_with_me(self, who):
        return [SharedRecord(ident, key, self._owner_ref(owner, meta), meta["name"], meta["labels"],
                             meta.get("created", meta["updated"]))
                for ident, (owner, key, meta) in sorted(self._received(who).items())]

    @_locked
    def shared_record(self, who, record_id):
        received = self._received(who).get(record_id)
        if received is None:
            raise Refused(404, "record_not_found", "The shared record was not found.")
        owner, key, _ = received
        return self._require(owner, key)

    def _put_data(self, who, key, data, *, name, labels, create_only=False, if_match=None):
        self._put(who, key, data, name=name, content_type="application/json", labels=labels,
                  json_record=True, create_only=create_only, if_match=if_match)

    @_locked
    def send(self, who, key, data, *, labels, to):
        owner = self._owner(who)
        meta = self._metadata(self._path(owner, key))
        if meta is not None:
            raise Conflict(meta["etag"] if "data" not in meta else None)
        self._recipient(to)
        binding = self._binding(owner, key, "storage_record", self._id(owner, key), to, "viewer")
        bindings = self._bindings()
        if binding in bindings:
            self._put_data(who, key, data, name=key, labels=labels, create_only=True)
            return
        shares = self._within(self.trial / "shares.json", root=self.trial)
        previous_shares = shares.read_bytes() if shares.is_file() else None
        self._save_bindings([*bindings, binding])
        try:
            self._put_data(who, key, data, name=key, labels=labels, create_only=True)
        except BaseException:
            self._restore_file(shares, previous_shares)
            raise

    @_locked
    def keep_unshared(self, who, key, data, *, labels):
        self._put_data(who, key, data, name=key, labels=labels, create_only=True)

    @_locked
    def revise(self, who, key, data, *, labels):
        meta = self._metadata(self._path(self._owner(who), key))
        if meta is None:
            raise Refused(404, "record_not_found", "The record was not found.")
        if "data" not in meta:
            raise Refused(409, "not_json_record", "The record does not contain file-less JSON data.")
        self._put_data(who, key, data, name=meta["name"], labels=labels, if_match=meta["etag"])

    def _settings_path(self, who, app, installation):
        app = _part(app).replace("-", "%2D")
        if installation:
            scope = "installation"
        else:
            kind = "organization" if who.organization else "personal"
            identifier = _part(who.organization or who.subject).replace("-", "%2D")
            scope = f"{kind}-{identifier}"
        return self._within(self.trial / "settings" / f"{app}-{scope}.json", root=self.trial)

    @_locked
    def app_settings(self, who, app, *, installation=False):
        path = self._settings_path(who, app, installation)
        if not path.is_file():
            return SettingsDoc({}, "0")
        data = json.loads(path.read_bytes())
        return SettingsDoc(data["settings"], data["version"])

    @_locked
    def save_app_settings(self, who, app, settings, version, *, reason=None, installation=False):
        current = self.app_settings(who, app, installation=installation)
        if version != current.version:
            raise VersionConflict(current)
        if len(_json(settings)) > _MAX_SETTINGS_BYTES:
            raise TooLarge(_MAX_SETTINGS_BYTES)
        result = SettingsDoc(settings, str(int(current.version) + 1))
        self._write(self._settings_path(who, app, installation), _json({"settings": settings, "version": result.version}))
        return result

    def _organization(self, who):
        if not who.organization:
            raise Refused(403, "organization_required", "This operation needs an organization's record.")
        return self._owner(who)

    def _snapshot(self, owner, key):
        record = self._require(owner, key)
        metadata = json.loads((self._path(owner, key) / "meta.json").read_bytes())
        bindings = [item for item in self._bindings() if item["owner"] == owner and item.get("key") == key]
        checksum = "sha256:" + hashlib.sha256(_json([metadata, bindings])).hexdigest()
        return record, bindings, checksum

    @_locked
    def preview_organization_delete(self, who, key):
        record, _, checksum = self._snapshot(self._organization(who), key)
        return {"record_key": key, "checksum": checksum, "restorable_days": 30, "name": record.info.name,
                "size_bytes": record.info.size, "file_checksum": "sha256:" + hashlib.sha256(record.content).hexdigest()}

    @_locked
    def delete_organization_record(self, who, key, confirm):
        owner = self._organization(who)
        _, bindings, checksum = self._snapshot(owner, key)
        if confirm != checksum:
            raise Refused(409, "confirmation_changed", "The record changed; preview its removal again.")
        ident = uuid4().hex
        expires = (_now() + timedelta(days=30)).isoformat()
        tombstone = self._within(self.folder / _part(owner) / ".tombstones" / ident)
        tombstone.parent.mkdir(parents=True, exist_ok=True)
        live = self._path(owner, key)
        receipt = tombstone.with_suffix(".json")
        previous_receipt = receipt.read_bytes() if receipt.is_file() else None
        receipt_replaced = False
        live.rename(tombstone)
        try:
            self._write(receipt, _json({"key": key, "checksum": checksum,
                        "restorable_until": expires, "bindings": bindings, "restored": False}))
            receipt_replaced = True
            self._remove_shares(owner, key)
        except BaseException:
            tombstone.rename(live)
            if receipt_replaced:
                self._restore_file(receipt, previous_receipt)
            raise
        return {"deleted": True, "record_key": key, "tombstone_id": ident, "checksum": checksum,
                "restorable_until": expires, "restore_url": f"/v1/organization/storage/deletions/{ident}/restore"}

    @_locked
    def restore_organization_record(self, who, tombstone, confirm):
        owner = self._organization(who)
        source = self._within(self.folder / _part(owner) / ".tombstones" / _part(tombstone))
        receipt = source.with_suffix(".json")
        if not receipt.is_file():
            raise Refused(404, "deletion_not_found", "The removal receipt was not found.")
        saved = json.loads(receipt.read_bytes())
        if saved["checksum"] != confirm:
            raise Refused(409, "confirmation_changed", "The confirmation differs from the removal receipt.")
        result = {"restored": True, "record_key": saved["key"], "tombstone_id": tombstone}
        if saved["restored"]:
            return result
        if datetime.fromisoformat(saved["restorable_until"]) <= _now():
            raise Refused(410, "expired", "The removal's restore period has ended.")
        target = self._path(owner, saved["key"])
        if target.exists():
            raise Conflict(self._require(owner, saved["key"]).info.etag)
        shares = self._within(self.trial / "shares.json", root=self.trial)
        previous_shares = shares.read_bytes() if shares.is_file() else None
        bindings_replaced = False
        source.rename(target)
        try:
            self._save_bindings([*self._bindings(), *saved["bindings"]])
            bindings_replaced = True
            self._write(receipt, _json({**saved, "restored": True}))
        except BaseException:
            target.rename(source)
            if bindings_replaced:
                self._restore_file(shares, previous_shares)
            raise
        return result
