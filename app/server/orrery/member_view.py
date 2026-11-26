"""Fetch the records shared with a member through the shared records port. Search the community and member
collections, and fetch provenance, under the identity of the person acting for the organization."""
from __future__ import annotations

import hashlib
import json
import logging
import threading
import time

from agent_backend_switch.ports import NotAvailable, Refused
from risk_triage.model import Item, item_from_dict

from .backend import Backend, BackendError
from .commons import COLLECTION, FORMAT, GRAPH
from .provision import item_path, member_collection

log = logging.getLogger("orrery.member_view")


class MemberView:
    """The member's current shared records, read as the actor for this view."""

    def __init__(self, sys: Backend, actor, member: str, *,
                 publisher="orrery-commons", terms=None, published_share=None, visible_item=None):
        self.sys = sys
        self.actor = actor  # whom the reads act as: the person acting for the organization, or its service identity
        self.member = member  # the principal (``organization:<alias>``), which names its collection
        self.terms = terms  # the confidential terms a search request carries (``pseudonymization_terms``)
        self.publisher = publisher
        self.published_share = published_share
        self.visible_item = visible_item
        self.records: dict[str, dict] = {}  # record key -> {"title", "publisher", "tlp", "kind", "items": [Item]}
        self.items: dict[str, Item] = {}
        self.item_record: dict[str, str] = {}
        self.loaded_at = 0.0
        self._lock = threading.Lock()

    # ------------------------------------------------------------- records
    def load(self) -> "MemberView":
        """Every shared record this member may read (structured part)."""
        with self._lock:
            records, items, where = {}, {}, {}
            for body in self._received_bodies():
                if not isinstance(body, dict) or body.get("format") != FORMAT:
                    continue
                its = [item_from_dict(d) for d in body.get("items", [])]
                if self.visible_item is not None:
                    its = [it for it in its if self.visible_item(it)]
                    if not its:
                        continue
                records[body["key"]] = {k: body.get(k) for k in ("title", "publisher", "tlp", "kind", "source")} | {"items": its}
                for it in its:
                    items[it.id] = it
                    where[it.id] = body["key"]
            self.records, self.items, self.item_record = records, items, where
            self.loaded_at = time.time()
            return self

    def _received_bodies(self):
        for row in self.sys.shared_records(self.actor):
            if not row.key.endswith("--data") or (self.published_share is not None and not self.published_share(row)):
                continue
            try:
                # The publisher identifies the current revision. The viewer reads its body.
                revision = self.sys.record_revision(self.publisher, row.key)
                if revision is None or revision.owner != row.owner or revision.key != row.key:
                    continue
                record = self.sys.shared_record(self.actor, row.id)
                info = record.info
                if (info.owner, info.key) != (revision.owner, revision.key):
                    continue
                if info.etag is not None and revision.etag is not None:
                    if info.etag != revision.etag:
                        continue
                # Some ports omit the ETag on received shares. Match their bytes against the publisher's revision.
                elif not revision.sha256 or hashlib.sha256(record.content).hexdigest() != revision.sha256:
                    continue
                yield json.loads(record.content)
            except (BackendError, Refused, NotAvailable, OSError, ValueError) as e:
                log.warning("shared record %s unreadable: %s", row.key, e)

    # -------------------------------------------------------------- search
    def search(self, query: str, k: int = 8) -> list[dict]:
        """Return semantic search hits under this member's identity. Skip empty collections and collections the
        provider declines for this member. Report the provider's error when its embedding model or settings are
        unavailable."""
        hits = []
        terms = self.terms() if self.terms else None
        for col in (COLLECTION, member_collection(self.member)):
            try:
                res = self.sys.rag_search(self.actor, col, query, k, terms=terms)
            except BackendError as e:
                if (e.code and e.code.startswith("embedding_")) or "settings_unavailable" in e.message:
                    raise
                if e.status in (403, 404) or "not found" in e.message.lower() or "denied" in e.message.lower():
                    continue
                raise
            for rank, r in enumerate(res):
                meta = r.get("metadata") or {}
                score = r.get("score") if r.get("score") is not None else r.get("relevance_score")
                hits.append({"item": meta.get("item"), "record": meta.get("record"), "kind": meta.get("kind"),
                             "title": meta.get("title"), "publisher": meta.get("publisher"), "tlp": meta.get("tlp"),
                             "score": score, "rank": rank, "text": r.get("content") or r.get("quote") or "",
                             "collection": col})
        # each collection's hits arrive best first (ranking is the provider's); merge the collections by score, then by rank
        hits.sort(key=lambda h: (-(h["score"]) if isinstance(h["score"], (int, float)) else 0, h["rank"]))
        return hits[:k]

    # ----------------------------------------------------------- relations
    def related(self, item_id: str) -> dict:
        """Relations of one item in the provenance graph of the shared records."""
        node = self.sys.prov_node_by_path(self.actor, GRAPH, item_path(item_id))
        if not node:
            return {"item": item_id, "in_graph": False, "relations": []}
        nid = self.sys.prov_latest(self.actor, GRAPH, node.get("id") or node.get("node_id"))
        if nid != (node.get("id") or node.get("node_id")):
            node = self._node(nid) or node
        out = []
        for e in self.sys.prov_edges(self.actor, GRAPH, nid):
            src, dst = e.get("source_id"), e.get("target_id")
            other = dst if src == nid else src
            if e.get("category") == "REVISED_BY":
                out.append({"direction": "out" if src == nid else "in", "category": "REVISED_BY",
                            "labels": ["revised_by"], "node": other, "name": "earlier version" if dst == nid else "later version",
                            "item": None, "record": None, "kind": "version"})
                continue
            on = self._node(other)
            meta = (on or {}).get("metadata") or {}
            out.append({"direction": "out" if src == nid else "in", "category": e.get("category"),
                        "labels": e.get("labels") or [], "node": other, "name": (on or {}).get("name"),
                        "item": meta.get("item"), "record": meta.get("record"), "publisher": meta.get("publisher"),
                        "kind": "record" if meta.get("record") and not meta.get("item") else meta.get("kind") or
                        next((x for x in (on or {}).get("labels", []) if x not in ("item", "shared_record")), None)})
        return {"item": item_id, "in_graph": True, "node": nid, "name": node.get("name"),
                "content_hash": node.get("content_hash") or (node.get("node_integrity") or {}).get("content_hash"),
                "relations": out}

    def _node(self, node_id: str) -> dict | None:
        try:
            return self.sys.prov_node(self.actor, GRAPH, node_id)
        except BackendError:
            return None
