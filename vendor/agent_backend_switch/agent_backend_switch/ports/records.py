"""Versioned records, sharing, recovery and application settings."""
from __future__ import annotations
from dataclasses import dataclass
from typing import Literal, Protocol, TypedDict, runtime_checkable

from . import Principal


@dataclass(frozen=True)
class PutAnswer:
    """The etag identifies the content revision, not its name or labels."""
    result: Literal["created", "new_version", "labels_only", "unchanged"]
    etag: str
    sha256: str


@dataclass(frozen=True)
class RecordInfo:
    """Revision and get supply the etag and checksum for files. Listing entries may omit both.
    File-less JSON records have neither an etag nor a checksum.

    An owner is ``organization:<alias>`` or ``user:<id>``.
    """
    key: str
    name: str
    content_type: str
    labels: dict
    etag: str | None
    sha256: str | None
    size: int
    updated: str
    owner: str


@dataclass(frozen=True)
class Record:
    """For a record without a file, content contains the UTF-8 JSON data."""
    info: RecordInfo
    content: bytes


@dataclass(frozen=True)
class SharedRecord:
    """An incoming share with the same typed owner string as its record."""
    id: str
    key: str
    owner: str
    name: str
    labels: dict
    created: str


class RecordLimits(TypedDict):
    max_file_bytes: int


@dataclass(frozen=True)
class SettingsDoc:
    settings: dict
    version: str


@runtime_checkable
class Records(Protocol):
    def limits(self, who: Principal) -> RecordLimits: ...
    def put(self, who: Principal, key: str, data: bytes, *, name: str, content_type: str, labels: dict,
            if_match: str | None = None, create_only: bool = False) -> PutAnswer:
        """Identical content and labels are unchanged regardless of name; names may contain slashes."""
        ...
    def relabel(self, who: Principal, key: str, labels: dict, *, if_match: str) -> PutAnswer: ...
    def revision(self, who: Principal, key: str) -> RecordInfo | None: ...
    def get(self, who: Principal, key: str) -> Record | None: ...
    def list(self, who: Principal) -> list[RecordInfo]: ...
    def delete(self, who: Principal, key: str) -> bool: ...
    def preview_organization_delete(self, who: Principal, key: str) -> dict: ...
    def delete_organization_record(self, who: Principal, key: str, confirm: str) -> dict: ...
    def restore_organization_record(self, who: Principal, tombstone: str, confirm: str) -> dict: ...
    def share(self, who: Principal, key: str, member: str, relation: str = "viewer") -> None: ...
    def unshare(self, who: Principal, key: str, member: str, relation: str = "viewer") -> None: ...
    def share_resource(self, who: Principal, resource_type: str, resource_id: str, member: str, relation: str) -> None: ...
    def shared_with_me(self, who: Principal) -> list[SharedRecord]: ...
    def shared_record(self, who: Principal, record_id: str) -> Record: ...
    def send(self, who: Principal, key: str, data: dict, *, labels: dict, to: str) -> None:
        """Create and share a JSON record; a taken key raises Conflict."""
        ...
    def keep_unshared(self, who: Principal, key: str, data: dict, *, labels: dict) -> None:
        """Create a private JSON record; a taken key raises Conflict."""
        ...
    def revise(self, who: Principal, key: str, data: dict, *, labels: dict) -> None:
        """Replace an existing file-less record's JSON data and labels, keeping its shares."""
        ...
    def app_settings(self, who: Principal, app: str, *, installation: bool = False) -> SettingsDoc: ...
    def save_app_settings(self, who: Principal, app: str, settings: dict, version: str, *,
                          reason: str | None = None, installation: bool = False) -> SettingsDoc: ...
