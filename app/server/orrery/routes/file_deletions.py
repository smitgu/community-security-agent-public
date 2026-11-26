"""The explicit administrator path for this app's organization records, with a bound preview and restoration.

On the platform, the verified token determines the organization and the platform checks administrator membership,
recent authentication and the creating app. In the trial, the verified local actor scopes the Records operation.
Neither backend takes an owner, organization alias or app identity from the request body.
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import JSONResponse

from .. import access, fast_path, history
from ..state import S
from ..store import MAX_FILES, safe_path
from ..backend import BackendError

router = APIRouter()


def _error(e: BackendError):
    status = e.status if 400 <= e.status < 500 or e.status == 503 else 502
    return JSONResponse({"detail": e.message, "reason": e.reason, "code": e.code}, status_code=status)


def _location(oid: str, path: str):
    sp = safe_path(path)
    meta = S.orgs.meta(oid).read()
    loc = (meta.get("storage") or {}).get(sp) or {}
    if not sp or sp not in (meta.get("files") or []) or not loc.get("record_key"):
        raise HTTPException(404, "no stored file at that path")
    return sp, loc


def restorable(meta: dict) -> list[dict]:
    out = []
    for tid, row in (meta.get("removed_storage") or {}).items():
        receipt = row["receipt"]
        try:
            if datetime.fromisoformat(receipt["restorable_until"].replace("Z", "+00:00")) <= datetime.now(timezone.utc):
                continue
        except (ValueError, KeyError, TypeError):
            continue
        out.append({"tombstone_id": tid, "path": row["path"], "checksum": receipt["checksum"],
                    "restorable_until": receipt["restorable_until"]})
    return out


@router.post("/api/orgs/{oid}/file-deletions/preview")
async def preview(oid: str, payload: dict):
    def review():
        _, loc = _location(oid, str(payload.get("path") or ""))
        return S.sys.preview_record_deletion(S.orgs.actor(oid), loc["record_key"])

    try:
        return await asyncio.to_thread(review)
    except BackendError as e:
        return _error(e)


@router.post("/api/orgs/{oid}/file-deletions")
async def remove(oid: str, payload: dict, by: dict = Depends(access.signer)):
    path = str(payload.get("path") or "")
    confirm = payload.get("confirm")
    if not isinstance(confirm, str) or not confirm:
        raise HTTPException(400, "review the file's current removal preview first")
    try:
        out = await asyncio.to_thread(S.orgs.remove_file, oid, path, admin_confirm=confirm)
    except KeyError:
        raise HTTPException(404, "no stored file at that path") from None
    except BackendError as e:
        return _error(e)
    fast_path.forget(oid)
    entry = history.append(oid, "file", out["path"], "removed", by, record=out["record"],
                           tombstone=out["receipt"]["tombstone_id"])
    S.emit({"type": "storage", "org": oid})
    return {**out, "removed": out["path"], "at": entry["at"], "by": entry["by"], "meta": S.orgs.meta(oid).read()}


@router.post("/api/orgs/{oid}/file-deletions/{tid}/restore")
async def restore(oid: str, tid: str, payload: dict, by: dict = Depends(access.signer)):
    def apply():
        with S.orgs._storing(oid):
            meta = S.orgs.meta(oid).read()
            row = (meta.get("removed_storage") or {}).get(tid)
            if row is None:
                raise HTTPException(404, "no restorable file with this receipt")
            if row["path"] in (meta.get("files") or []):
                raise HTTPException(409, "a file is already stored at the same path; keep it or remove it before restoring")
            if len(meta.get("files") or []) >= MAX_FILES:
                raise HTTPException(409, "the workspace file limit is full; free a place before restoring")
            if payload.get("confirm") != row["receipt"]["checksum"]:
                raise HTTPException(409, "the restoration receipt changed; reload the stored-file list")
            S.sys.restore_organization_record(S.orgs.actor(oid), tid, payload["confirm"])
            def put(m):
                m.setdefault("files", []).append(row["path"])
                m.setdefault("storage", {})[row["path"]] = row["storage"]
                if row.get("source"):
                    m.setdefault("sources", {})[row["path"]] = row["source"]
                m["removed_storage"].pop(tid, None)
            S.orgs.meta(oid).update(put)
            return row["path"]
    try:
        path = await asyncio.to_thread(apply)
    except BackendError as e:
        return _error(e)
    fast_path.forget(oid)
    history.append(oid, "file", path, "restored", by, tombstone=tid)
    S.emit({"type": "storage", "org": oid})
    return {"restored": path, "meta": S.orgs.meta(oid).read()}
