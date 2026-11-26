"""Orrery's stored files and records through the records port."""
from __future__ import annotations

from pathlib import Path

# What the port says of a write, as the legacy client's ``result`` says it.
_RESULT = {"created": "created", "new_version": "revised", "labels_only": "metadata_updated",
           "unchanged": "unchanged"}


def _namespace(owner: str | None) -> str | None:
    """The namespace a record's owner (``organization:<alias>`` or ``user:<id>``) names, as the Gateway says it."""
    kind, _, ident = (owner or "").partition(":")
    if not ident:
        return None
    return f"org:{ident}" if kind == "organization" else ident


def _row(info) -> dict:
    """One record as the legacy listing and uploads give it: ``record_key`` first, the labels as ``metadata``."""
    return {"record_key": info.key, "name": info.name, "content_type": info.content_type,
            "metadata": info.labels, "etag": info.etag, "sha256": info.sha256, "size_bytes": info.size,
            "updated_at": info.updated, "owner": info.owner, "namespace": _namespace(info.owner)}


class BackendRecords:
    """Orrery's records for a backend with ``actor`` and ``port_call`` (see ``backend.Backend``)."""

    def _records(self, who, action: str, method: str, *args, **options):
        """One ``records`` port call as ``who``; a refusal the port gives is raised as the legacy client's error."""
        return self.port_call("records", action, who, method, *args, **options)

    def put_record(self, who, key: str, name: str, data: bytes, content_type: str, metadata: dict,
                   relative_path: str | None = None) -> dict:
        """Keep the record ``key`` in step with ``data``: created when the key is free, revised when the bytes or the
        content type differ, its labels changed when only ``metadata`` differs, and nothing written when the same is
        held (``result``: ``created``, ``revised``, ``metadata_updated``, ``unchanged``). What an organization's
        actor writes is the organization's. ``relative_path`` is the legacy client's alone: the port keeps ``name``."""
        actor = self.actor(who)
        # a member writes only for the organization it acts for
        if actor.org and metadata.get("org") not in (None, actor.org):
            from .identity import NoActor

            raise NoActor("A record's organization is not the one this request acts for.")
        answer = self._records(actor, f"store the record {key}", "put", key, data, name=relative_path or name,
                               content_type=content_type, labels=metadata)
        info = self.record_revision(actor, key)
        record = _row(info) if info is not None else {"record_key": key}
        return {"record_key": key, "namespace": record.get("namespace"), "record": record,
                "result": _RESULT.get(answer.result, answer.result)}

    def upload(self, who, path: str, data: bytes, content_type: str, metadata: dict) -> dict:
        """An organization's own file at ``path``, kept under its stable key (``file_key``)."""
        from .backend import file_key

        return self.put_record(who, file_key(path), Path(path).name, data, content_type, metadata,
                               relative_path=path)

    def record_content(self, who, key: str) -> bytes:
        """The bytes of one of the actor's own records; a missing one is a 404, as the Gateway answers it."""
        from .backend import BackendError

        record = self._records(who, f"read the record {key}", "get", key)
        if record is None:
            raise BackendError(404, "The record was not found.", f"read the record {key}")
        return record.content

    def list_records(self, who, page: int = 500) -> list[dict]:
        """Every record the actor owns (an organization's, acting for it). ``page`` is the legacy client's alone: the
        port answers the whole list."""
        return [_row(info) for info in self._records(who, "list the records", "list")]

    def delete_record(self, who, key: str, *, expect_success: bool = False) -> bool:
        """Delete one of the actor's own records and report whether it was removed.

        With ``expect_success``, a missing record raises a 404."""
        from .backend import BackendError

        deleted = self._records(who, f"delete the record {key}", "delete", key)
        if not deleted and expect_success:
            raise BackendError(404, "The record was not found.", f"delete the record {key}")
        return deleted

    def share_record(self, who, key, member, relation="viewer"):
        self._records(who, f"share the record {key}", "share", key, member, relation)

    def unshare_record(self, who, key, member, relation="viewer"):
        self._records(who, f"remove the share for {key}", "unshare", key, member, relation)

    def shared_records(self, who):
        return self._records(who, "list shared records", "shared_with_me")

    def shared_content(self, who, resource_id):
        return self.shared_record(who, resource_id).content

    def record_revision(self, who, key):
        return self._records(who, "read the record revision", "revision", key)

    def shared_record(self, who, resource_id):
        return self._records(who, "read the shared record", "shared_record", resource_id)

    def bind(self, who, resource_type, resource_id, member, relation="viewer"):
        self._records(who, "share the resource", "share_resource", resource_type, resource_id, member, relation)
