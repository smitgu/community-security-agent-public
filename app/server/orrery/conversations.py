"""Durable conversations, private to a person in an organization and to its Use/Share side.

New is non-destructive. Deletion keeps a bounded minute for Undo delivery/retry; expired content is purged on access.
All changes share the document's lock, including background answers, so renaming or starting another conversation
while an answer is written cannot replace either the name or the new conversation.
"""
from __future__ import annotations

import hashlib
import time
import uuid

from fastapi import HTTPException

from .store import JsonFile

UNDO_SECONDS = 60
LEGACY_TITLE = "Organization conversation (before 0.3.1)"


def brief(c: dict) -> dict:
    return {k: v for k, v in c.items() if k not in ("turns", "deleted", "undo_receipt")}


class Conversations:
    def __init__(self, document: JsonFile, subject: str, kind: str):
        if not subject or kind not in ("org", "verifier"):
            raise HTTPException(403, "a signed-in person and an organization are required")
        self.document = document
        # Subject is an identity-provider id, never a pathname or a display name.
        self.owner = "person:" + hashlib.sha256(subject.encode()).hexdigest()
        self.kind = kind

    def _items(self, d: dict) -> list[dict]:
        items = d.setdefault("people", {}).setdefault(self.owner, {}).setdefault(self.kind, [])
        items[:] = [c for c in items if not c.get("deleted") or c["deleted"]["undo_until"] > time.time()]
        for c in items:
            if c.get("undo_receipt", {}).get("undo_until", float("inf")) <= time.time():
                c.pop("undo_receipt", None)
        return items

    def _find(self, items: list[dict], cid: str, *, deleted=False) -> dict:
        c = next((c for c in items if c.get("id") == cid and (deleted or not c.get("deleted"))), None)
        if c is None:
            raise HTTPException(404, "this conversation is not available to you")
        return c

    def list(self) -> list[dict]:
        return self.document.update(lambda d: sorted([brief(c) for c in self._items(d) if not c.get("deleted")],
                                                     key=lambda c: c["created"], reverse=True))

    def deleted(self) -> list[dict]:
        """Only this person's unexpired receipts, so a reload or lost response can recover Undo, never the text."""
        return self.document.update(lambda d: [
            {"id": c["id"], "title": c["title"], **c["deleted"]}
            for c in self._items(d) if c.get("deleted")])

    def get(self, cid: str, *, deleted=False) -> dict:
        # Purge expired content in a separate successful update: a subsequent 404 must not roll it back.
        self.list()
        return self.document.update(lambda d: brief(self._find(self._items(d), cid, deleted=deleted)))

    def current(self) -> dict:
        rows = self.list()
        return rows[0] if rows else self.create()

    def create(self, title: str = "") -> dict:
        now = time.time()
        c = {"id": uuid.uuid4().hex, "title": str(title).strip()[:120] or "New conversation",
             "named": bool(str(title).strip()), "created": now, "updated": now, "turns": []}
        self.document.update(lambda d: self._items(d).append(c))
        return brief(c)

    def rename(self, cid: str, title: str) -> dict:
        title = str(title).strip()[:120]
        if not title:
            raise HTTPException(400, "give the conversation a name")

        def change(d):
            c = self._find(self._items(d), cid)
            c.update(title=title, named=True, updated=time.time())
            return brief(c)

        return self.document.update(change)

    def delete(self, cid: str) -> dict:
        def change(d):
            c = self._find(self._items(d), cid, deleted=True)
            now = time.time()
            if not c.get("deleted"):
                c.pop("undo_receipt", None)
                c["deleted"] = {"at": now, "undo_until": now + UNDO_SECONDS, "undo_token": uuid.uuid4().hex}
            return {"id": cid, **c["deleted"], "server_now": now}

        return self.document.update(change)

    def restore(self, cid: str, undo_token: str) -> dict:
        self.list()

        def change(d):
            c = self._find(self._items(d), cid, deleted=True)
            receipt = c.get("deleted") or c.get("undo_receipt") or {}
            if not undo_token or receipt.get("undo_token") != undo_token:
                raise HTTPException(409, "this Undo belongs to a different deletion; refresh the conversation list")
            # A lost HTTP response must not turn a successful restore into an unretryable error.
            if c.get("deleted"):
                c["undo_receipt"] = c.pop("deleted")
            return brief(c)

        return self.document.update(change)

    def file(self, cid: str):
        self.get(cid)
        return ConversationFile(self, cid)


class ConversationFile:
    """The Chat persistence interface for exactly one owned conversation; metadata is kept independently."""

    def __init__(self, conversations: Conversations, cid: str):
        self.conversations, self.cid = conversations, cid
        self.lock = conversations.document.lock

    def read(self) -> dict:
        c = self.conversations
        return c.document.update(lambda d: {"turns": c._find(c._items(d), self.cid).get("turns", [])})

    def write(self, value: dict) -> None:
        c = self.conversations

        def change(d):
            row = c._find(c._items(d), self.cid)
            # A later answer may have started from a snapshot preceding an approval on an earlier turn.
            # Preserve completed decisions instead of reviving those proposals as pending.
            previous = {t.get("id"): t for t in row.get("turns", [])}
            turns = value.get("turns", [])
            merged = []
            for t in turns:
                old = previous.get(t.get("id"), {})
                if t.get("status") == "running" and old.get("status") not in (None, "running"):
                    t = {**old, **({"approvals": t["approvals"]} if t.get("approvals") else {})}
                decided = {a["id"]: a for a in previous.get(t.get("id"), {}).get("approvals", [])
                           if a.get("status") != "pending"}
                if t.get("approvals"):
                    t["approvals"] = [decided.get(a.get("id"), a) for a in t["approvals"]]
                merged.append(t)
            incoming_ids = {t.get("id") for t in merged}
            merged.extend(t for t in row.get("turns", []) if t.get("id") not in incoming_ids)
            row.update(turns=merged, updated=time.time())
            if not row.get("named") and turns:
                row["title"] = str(turns[0].get("question") or "New conversation")[:120]

        c.document.update(change)
