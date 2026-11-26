"""Publish Orrery's records from the canonical data in ``commons.py``.

The local trial stores structured records and shares them with the organizations allowed to read them.
The connected backend publishes under Orrery's application service identity, ``orrery-commons``. The publisher
owns its records and grants access through record shares and resource bindings. A member is an organization
(``organization:<alias>``) or an Orrery service for a head-to-head scenario. Each organization's service
identity (``service:<alias>/<name>``) receives its own grant for the organization's unattended work.

* Records have a structured JSON part (``<key>--data``) and a readable text part (``<key>--text``). Each part
  is shared with its audience.
* Search indexes records for all members in ``orrery-commons`` and restricted records in each recipient's
  collection (``orrery-member-<alias>``). A collection keeps the embedding model it was first indexed with.
  The report identifies indexing failures and whether a later pass should retry them.
* The provenance graph ``orrery-commons`` records the public records, their items and relations in batches.
* The manifest records what was published and who received it. The publisher stores it under
  ``orrery-manifest`` and the integration can keep a local copy. If the manifest or a published resource is
  missing, the next publication rebuilds it from Orrery's data.

A connected publication keeps unchanged records, shares, documents, nodes and edges as they are. The publisher's
listing supplies the records already held. ``put_record`` creates a record, revises changed bytes, or updates its labels.
"""
from __future__ import annotations

import hashlib
import json
import logging
import re
import threading
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import quote

from agent_backend_switch.ports import Principal
from risk_triage.model import to_dict
from risk_triage.sources import now_iso

from . import data_steps, steps
from .commons import COLLECTION, GRAPH, Record
from .backend import Backend, BackendError, TrialServiceActor, split_principal, trial_backend

log = logging.getLogger("orrery.provision")
# a sync that would withdraw more than half of what is published (and more than this many) is refused
MASS_WITHDRAW_MIN = 10
# records withdrawn on purpose, which that check does not count: OSV advisories fetched for one organization's
# packages are no longer published (which ones appear tells the others what it runs; ``IntelStore.shared``)
RETIRED_PREFIXES = ("commons-advisory-osv-dev",)
MANIFEST_KEY = "orrery-manifest"
BASELINE_FORMAT = "orrery-manifest/3"  # what a manifest from before the steps began names, in the baseline's format
BATCH_NODES = 1000  # limits for one provenance batch
BATCH_LINKS = 2000


def member_collection(member: str) -> str:
    """The search collection of a member's restricted records: ``orrery-member-<alias>`` for an organization,
    ``orrery-member-<subject>`` for one of Orrery's services."""
    _, ident = split_principal(member)
    return "orrery-member-" + re.sub(r"[^a-z0-9-]+", "-", ident.lower())[:60]


def record_path(key: str) -> str:
    return f"artifact://orrery/records/{key}"


def item_path(item_id: str) -> str:
    return f"artifact://orrery/items/{quote(item_id, safe='')}"


def _h(obj) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, default=str).encode()).hexdigest()


# Indexing resumes when the collection has been reindexed with its new embedding model.
SEARCH_AGAIN = ("collection_reindexing",)


@dataclass
class Report:
    started: str = field(default_factory=now_iso)
    finished: str | None = None
    fresh: bool = False
    reasons: list[str] = field(default_factory=list)
    counts: dict = field(default_factory=dict)
    errors: list[str] = field(default_factory=list)
    # Reports indexing failures. Records can still be published, and ``again`` asks for a retry after reindexing.
    search: dict = field(default_factory=lambda: {"ok": True})

    def add(self, what: str, n: int = 1) -> None:
        self.counts[what] = self.counts.get(what, 0) + n

    def to_json(self) -> dict:
        return self.__dict__


def _before_baseline(m) -> bool:
    """Whether the manifest ``m`` is in a format from before the baseline's (``orrery-manifest/2`` and earlier, whose
    member grants were a list): written before the steps began (no record of them), it names its format."""
    return not isinstance(m, dict) or (data_steps.KEY not in m and m.get("format") != BASELINE_FORMAT)


class Provisioner:
    def __init__(self, sys: Backend, local_manifest: Path | None, commons: str = "orrery-commons"):
        self.sys = sys
        self.commons = commons
        self.local = local_manifest
        self.lock = threading.Lock()
        self.last: Report | None = None
        self.stored: dict[str, dict] = {}  # the publisher's record listing, keyed by record key
        self.readers: dict[str, list[str]] = {}  # member -> the principals bound for it (``sync``)
        self._published: tuple[str | None, frozenset[str]] = (None, frozenset())

    @property
    def platform_label(self) -> str:
        return getattr(self.sys, "platform_name", None) or "the platform"

    # ------------------------------------------------------------ manifest
    def _empty(self) -> dict:
        return data_steps.stamp(steps.PUBLICATION, {
            "deployment": uuid.uuid4().hex, "gateway": self.sys.url, "commons": self.commons, "namespace": None,
            "owner": None,
            "records": {}, "rag": {"members": [], "docs": {}, "embedding": {}, "member_grants": {}},
            "graph": {"id": GRAPH, "nodes": {}, "edges": [], "members": []},
            "updated": None})

    def _read_remote(self, rep: Report) -> dict | None:
        """Read and upgrade the publisher's manifest. A missing, invalid JSON or pre-baseline manifest leads to
        rebuilding and is recorded in ``rep``. A newer manifest raises ``data_steps.StepError`` and stops publication."""
        manifest = f"Orrery's manifest in {self.platform_label}"
        why = f"{manifest} is missing"
        if MANIFEST_KEY in self.stored:
            try:
                m = json.loads(self.sys.record_content(self.commons, MANIFEST_KEY))
                why = ""
                if _before_baseline(m):
                    named = m.get("format") if isinstance(m, dict) else "not a JSON object"
                    why = f"{manifest} is in a format from before this release's ({named})"
            except ValueError:
                why = f"{manifest} is not JSON"
        if why:
            rep.reasons.append(f"{why}: setting everything up from Orrery's data")
            return None
        m, applied = steps.upgrade_document(m, f"{manifest} ({self.commons})")
        if applied:
            rep.reasons.append(f"Orrery's manifest brought up to date: {', '.join(applied)}")
        return m

    def _write(self, st: dict, before: str | None = None) -> None:
        if before is not None and json.dumps(st, sort_keys=True) == before:
            return  # the published manifest is still current
        st["updated"] = now_iso()
        data = json.dumps(st, sort_keys=True).encode()
        res = self.sys.put_record(self.commons, MANIFEST_KEY, "orrery-manifest.json", data, "application/json",
                                  {"orrery": "manifest"})
        self.stored[MANIFEST_KEY] = res.get("record") or {"record_key": MANIFEST_KEY}
        if self.local is not None:
            self.local.parent.mkdir(parents=True, exist_ok=True)
            self.local.write_bytes(data)

    def state(self, rep: Report) -> dict:
        """Check Orrery's publication manifest against the backend's records, graph and search collections."""
        self.stored = {r.get("record_key"): r for r in self.sys.list_records(self.commons)}
        stored = set(self.stored)
        st = self._read_remote(rep)
        if st is None:
            rep.fresh = True
            return self._empty()
        # Earlier manifests recorded the namespace. Read the typed owner from an existing published record.
        if not st.get("owner"):
            st["owner"] = next((self.stored[f"{key}--data"]["owner"] for key in st["records"]
                                if self.stored.get(f"{key}--data", {}).get("owner")), None)
        for key in list(st["records"]):
            if f"{key}--data" not in stored or f"{key}--text" not in stored:
                rep.reasons.append(f"{key} is missing in {self.platform_label}")
                st["records"].pop(key)
                for docs in st["rag"]["docs"].values():
                    docs.pop(key, None)
        if st["graph"]["nodes"] and not self.sys.prov_graph(self.commons, GRAPH)["exists"]:
            rep.reasons.append(f"the provenance graph is missing in {self.platform_label}")
            st["graph"] = {"id": GRAPH, "nodes": {}, "edges": [], "members": []}
        cols = {(c.get("name") or c.get("collection")) if isinstance(c, dict) else c for c in self.sys.rag_collections(self.commons)}
        for col in list(st["rag"]["docs"]):
            if col not in cols:
                rep.reasons.append(f"RAG collection {col} is missing in {self.platform_label}")
                st["rag"]["docs"].pop(col)
                st["rag"]["embedding"].pop(col, None)
                st["rag"]["member_grants"].pop(col, None)
        if COLLECTION not in st["rag"]["docs"]:
            st["rag"]["members"] = []
        return st

    def published_share(self, row) -> bool:
        owner, keys = self._published
        return row.owner == owner and row.key in keys

    @property
    def trial_owner(self) -> Principal:
        # The same Commons subject, in its own record namespace rather than a member's workspace.
        return Principal("service", self.commons, None, "Orrery Commons")

    def _sync_local_records(self, records: list[Record], members: list[str], rep: Report) -> None:
        """Keep the local trial's structured records and organization shares in step."""
        if self.sys.ports is None:
            raise RuntimeError("The local trial backend is not open.")
        owner = TrialServiceActor(self.trial_owner)
        everyone = {member for member in members if member.startswith("organization:")}
        wanted = {f"{record.key}--data" for record in records}
        for stored in self.sys.list_records(owner):
            key = stored["record_key"]
            if stored["metadata"].get("orrery") == "shared-record" and key not in wanted:
                if self.sys.delete_record(owner, key):
                    rep.add("records withdrawn")
        for record in records:
            key = f"{record.key}--data"
            audience = everyone if record.audience is None else everyone.intersection(record.audience)
            for recipient in sorted(everyone - audience):
                self.sys.unshare_record(owner, key, recipient)
            result = self.sys.put_record(owner, key, f"{record.key}.json", record.data(),
                                         "application/json",
                                         {"orrery": "shared-record", "record": record.key, "part": "data"})
            if result["result"] != "unchanged":
                rep.add("records published")
            for recipient in sorted(audience):
                self.sys.share_record(owner, key, recipient)
                rep.add("shares granted")

    # ----------------------------------------------------------------- sync
    def sync(self, records: list[Record], members: list[str], *, progress=None,
             retiring=(), readers: dict[str, list[str]] | None = None) -> Report:
        """Publish ``records`` to the selected backend, with its organization shares.

        For the connected backend, ``retiring`` names intentional withdrawals and ``readers`` maps each member to
        its bound principals. The local trial stores the structured records and shares them with organizations."""
        local = trial_backend(self.sys)
        rep = Report(search={"ok": False}) if local else Report()
        say = progress or (lambda msg: log.info(msg))
        with self.lock:
            if not local:
                self.readers = {m: sorted(set(p)) for m, p in (readers or {}).items()}
            try:
                if local:
                    self._sync_local_records(records, members, rep)
                else:
                    self._sync_connected(records, members, rep, say, retiring)
            except Exception as e:
                rep.errors.append(f"{type(e).__name__}: {e}")
                log.exception("local record publication failed" if local else "sync failed")
            rep.finished = now_iso()
            self.last = rep
            return rep

    def _sync_connected(self, records, members, rep, say, retiring) -> None:
        cols = [member_collection(m) for m in set(members)]
        if len(set(cols)) < len(cols) or COLLECTION in cols:  # one would search another's restricted records
            raise RuntimeError("two members would share one search collection; nothing is published")
        st = self.state(rep)
        before = None if rep.fresh or rep.reasons else json.dumps(st, sort_keys=True)
        for r in rep.reasons:
            say(r)
        self._records(st, records, members, rep, say, set(retiring))
        self._search(st, records, members, rep, say)
        self._graph(st, records, members, rep, say)
        self._write(st, before)
        self._published = (st.get("owner"), frozenset(f"{key}--data" for key in st["records"]))

    def _principals(self, members) -> set[str]:
        """Whom the publisher binds for ``members``: each member's readers (``sync``), else the member."""
        return {p for m in members for p in self.readers.get(m, [m])}

    def _bind_all(self, rtype: str, rid: str, members: list[str], have: list[str], relation: str = "viewer") -> None:
        """Bind each member's principals not bound yet (``have``, in place) to one of the publisher's resources."""
        for m in sorted(self._principals(members) - set(have)):
            self.sys.bind(self.commons, rtype, rid, m, relation)
            have.append(m)


    # -------------------------------------------------------------- records
    def _records(self, st: dict, records: list[Record], members: list[str], rep: Report, say,
                 retiring: set[str] = frozenset()) -> None:
        everyone = set(members)
        wanted = {r.key for r in records}
        gone = {k for k in set(st["records"]) - wanted if not k.startswith(RETIRED_PREFIXES) and k not in retiring}
        if len(gone) > max(MASS_WITHDRAW_MIN, len(st["records"]) // 2):
            # far more withdrawals than a change in the data explains: the caller has not loaded
            # Orrery's data (or a feed failed to load). Change nothing; say so.
            raise RuntimeError(f"refusing to withdraw {len(gone)} of {len(st['records'])} published records in one sync; "
                               "Orrery's data looks unloaded")
        for r in records:
            have = st["records"].get(r.key) or {}
            if have.get("digest") != r.digest():
                # Keep the record's kind and source in Orrery's labels.
                meta = {"orrery": "shared-record", "record": r.key, "record_kind": r.kind, "publisher": r.publisher,
                        "tlp": r.tlp, "items": len(r.items), "source_url": r.source.get("url"),
                        "source_sha256": r.source.get("sha256")}
                # A new revision of the same record: its shares stay.
                res = self.sys.put_record(self.commons, f"{r.key}--data", f"{r.key}.json", r.data(), "application/json",
                                          {**meta, "part": "data"})
                self.sys.put_record(self.commons, f"{r.key}--text", f"{r.key}.md", r.text().encode("utf-8"),
                                    "text/markdown", {**meta, "part": "text"})
                st["namespace"] = st.get("namespace") or res.get("namespace")
                st["owner"] = st.get("owner") or (res.get("record") or {}).get("owner")
                have = {**have, "digest": r.digest(), "title": r.title, "items": len(r.items)}
                rep.add("records published")
            audience = self._principals(everyone if r.audience is None else set(r.audience) & everyone)
            shared = set(have.get("shared", []))
            for m in sorted(audience - shared):
                for part in ("data", "text"):
                    self.sys.share_record(self.commons, f"{r.key}--{part}", m)
                rep.add("shares granted")
            for m in sorted(shared - audience):
                for part in ("data", "text"):
                    self._unshare(f"{r.key}--{part}", m)
                rep.add("shares revoked")
            have["shared"] = sorted(audience)
            have["public"] = r.audience is None
            st["records"][r.key] = have
        for key in sorted(set(st["records"]) - wanted):
            for m in st["records"][key].get("shared", []):
                for part in ("data", "text"):
                    self._unshare(f"{key}--{part}", m)
            for part in ("data", "text"):
                self.sys.delete_record(self.commons, f"{key}--{part}")
                self.stored.pop(f"{key}--{part}", None)
            st["records"].pop(key)
            rep.add("records withdrawn")
        say(f"shared records: {len(records)} ({rep.counts.get('records published', 0)} published, "
            f"{rep.counts.get('shares granted', 0)} shares granted)")

    def _unshare(self, key: str, member: str) -> None:
        """Take a share back. The backend removes an identity's bindings when it deletes the identity."""
        try:
            self.sys.unshare_record(self.commons, key, member)
        except BackendError as e:
            if not (member.startswith("service:") and e.status in (400, 404)):
                raise
            log.info("share of %s with %s: gone with that service identity (%s)", key, member, e.message)

    # --------------------------------------------------------------- search
    @staticmethod
    def _docs(r: Record) -> list[dict]:
        src = f"orrery://{r.key}"
        return [{"content": f"[{it.id}] {it.title}\n({it.kind}{', ' + it.severity if it.severity else ''}"
                            f"{', ' + it.date if it.date else ''}; {r.publisher}, TLP:{r.tlp})\n{it.summary[:3000]}"
                            + (f"\nTargets: {', '.join(it.targets[:10])}" if it.targets else "")
                            + (f"\nConditions: {'; '.join(c for c in it.conditions if c)[:600]}" if any(it.conditions) else "")
                            + (f"\nImpact: {it.impact[:600]}" if it.impact else ""),
                 "source": src, "record": r.key, "item": it.id, "kind": it.kind, "title": it.title[:300],
                 "publisher": r.publisher, "tlp": r.tlp} for it in r.items]

    def _search(self, st: dict, records: list[Record], members: list[str], rep: Report, say) -> None:
        rag = st["rag"]
        everyone = set(members)
        col_of = {m: member_collection(m) for m in everyone}
        want: dict[str, dict[str, str]] = {COLLECTION: {}}
        for r in records:
            d = _h(self._docs(r))
            cols = [COLLECTION] if r.audience is None else [col_of[m] for m in set(r.audience) & everyone]
            for c in cols:
                want.setdefault(c, {})[r.key] = d
        by_key = {r.key: r for r in records}
        try:
            for col, docs in want.items():
                have = rag["docs"].setdefault(col, {})
                for key, d in docs.items():
                    if have.get(key) == d:
                        continue
                    res = self.sys.rag_index(self.commons, col, self._docs(by_key[key]))
                    if isinstance(res.get("embedding"), dict) and col not in rag["embedding"]:
                        rag["embedding"][col] = res["embedding"]  # the model this collection keeps from now on
                    have[key] = d
                    rep.add("search documents indexed", len(by_key[key].items))
                for key in sorted(set(have) - set(docs)):
                    self.sys.rag_remove(self.commons, col, f"orrery://{key}")
                    have.pop(key)
                    rep.add("search records removed")
                if not have:
                    rag["docs"].pop(col, None)
        except BackendError as e:
            # nothing else is used in its place: search stays unavailable, and every reader is told why
            again = e.code in SEARCH_AGAIN
            rep.search = {"ok": False, "collection": col, "error": e.message, "code": e.code, "again": again}
            say(f"search unavailable: {self.platform_label} did not index {col}: {e.message}"
                + ("; Orrery indexes it again once the reindex ends" if again else ""))
            return
        # who may search what
        if COLLECTION in rag["docs"]:
            self._bind_all("rag_collection", f"rag:{COLLECTION}", sorted(everyone), rag["members"])
        for col in want:
            if col != COLLECTION and col in rag["docs"]:
                m = next((x for x, c in col_of.items() if c == col), None)
                if m:
                    self._bind_all("rag_collection", f"rag:{col}", [m], rag["member_grants"].setdefault(col, []))
        say(f"search: {sum(len(r.items) for r in records if r.audience is None)} documents in {COLLECTION}, "
            f"{len(want) - 1} member collections")

    # ---------------------------------------------------------------- graph
    @staticmethod
    def _node_body(name: str, path: str, content: bytes | str, labels: list[str], metadata: dict,
                   category: str = "ENTITY") -> dict:
        raw = content if isinstance(content, bytes) else content.encode("utf-8")
        return {"name": name[:200], "category": category, "content_path": path,
                "content_hash": "sha256:" + hashlib.sha256(raw).hexdigest(), "labels": labels, "metadata": metadata}

    def _graph(self, st: dict, records: list[Record], members: list[str], rep: Report, say) -> None:
        g = st["graph"]
        public = [r for r in records if r.audience is None]
        if not public:
            return
        nodes: dict[str, dict] = g["nodes"]
        new_nodes: list[dict] = []  # batch items, by ref (the content path)
        new_links: list[dict] = []
        edges = set(g["edges"])

        def replaced(old: str, new: str) -> None:
            # Keep current relations on the newest version and older edges as history.
            g["edges"] = [e for e in g["edges"] if old not in e.split("|")[:2]]
            edges.difference_update({e for e in edges if old in e.split("|")[:2]})

        def ensure(body: dict) -> str:
            """The node's id, or its ref in the next batch."""
            path = body["content_path"]
            have = nodes.get(path)
            if have and have.get("hash") == body["content_hash"]:
                return have["id"]
            if have:
                # The update returns the new node and keeps the old content as a version.
                res = self.sys.prov_update_node(self.commons, GRAPH, have["id"],
                                                {k: body[k] for k in ("name", "content_path", "content_hash", "labels", "metadata")})
                new = res.get("node_id") or have["id"]
                if new != have["id"]:
                    replaced(have["id"], new)
                have.update(id=new, hash=body["content_hash"])
                rep.add("graph nodes updated")
                return new
            ref = "n" + hashlib.sha256(path.encode()).hexdigest()[:24]  # a batch ref is at most 128 characters
            if not any(n["ref"] == ref for n in new_nodes):
                new_nodes.append({"ref": ref, **body})
            return "ref:" + ref

        def link(parent: str, child: str, cat: str, label: str) -> None:
            key = f"{parent}|{child}|{cat}|{label}"
            if key in edges:
                return
            edges.add(key)
            ends = {}
            for end, ident in (("source", parent), ("target", child)):
                if ident.startswith("ref:"):
                    ends[end] = ident[4:]
                else:
                    ends[f"{end}_id"] = ident
            new_links.append({**ends, "category": cat, "labels": [label], "_key": key})

        item_node: dict[str, str] = {}
        for r in public:
            rid = ensure(self._node_body(r.title, record_path(r.key), r.data(), ["shared_record", r.kind, f"TLP:{r.tlp}"],
                                         {"record": r.key, "publisher": r.publisher, "source_url": r.source.get("url"),
                                          "fetched_at": r.source.get("fetched_at"), "source_sha256": r.source.get("sha256"),
                                          "items": len(r.items)}))
            for it in r.items:
                body = self._node_body(it.title, item_path(it.id), json.dumps(to_dict(it), sort_keys=True),
                                       ["item", it.kind], {"item": it.id, "record": r.key, "severity": it.severity,
                                                           "date": it.date, "targets": it.targets[:12]},
                                       category="AGENT" if it.kind == "actor" else "ENTITY")
                item_node[it.id] = ensure(body)
                link(rid, item_node[it.id], "DERIVED", "drawn_from")
        for r in public:
            for a, b, cat, label in r.edges():
                if a in item_node and b in item_node:
                    link(item_node[a], item_node[b], cat, label)
        self._flush(g, nodes, new_nodes, new_links, rep, say)
        self._bind_all("provenance_graph", f"provenance:{GRAPH}", members, g.setdefault("members", []))
        say(f"provenance graph: {len(nodes)} nodes, {len(g['edges'])} edges")

    def _flush(self, g: dict, nodes: dict, new_nodes: list[dict], new_links: list[dict], rep: Report, say) -> None:
        """Send the new nodes and links in batches within the backend's limits, each all or nothing; a later batch
        links to the nodes of an earlier one by id. The manifest follows each batch that landed."""
        created = not nodes and bool(new_nodes)
        ids: dict[str, str] = {}

        def resolved(link: dict) -> dict:
            out = {k: v for k, v in link.items() if k != "_key"}
            for end in ("source", "target"):
                if end in out and out[end] in ids:
                    out[f"{end}_id"] = ids[out.pop(end)]
            return out

        pending_links = list(new_links)
        for i in range(0, max(len(new_nodes), 1), BATCH_NODES):
            chunk = new_nodes[i:i + BATCH_NODES]
            refs = {n["ref"] for n in chunk}
            # the links whose ends are all in this batch or already in the graph
            ready = [lk for lk in pending_links if all(lk.get(e) is None or lk[e] in refs or lk[e] in ids
                                                       for e in ("source", "target"))][:BATCH_LINKS]
            if not chunk and not ready:
                break
            res = self.sys.prov_batch(self.commons, GRAPH, chunk, [resolved(lk) for lk in ready])
            for n in chunk:
                ids[n["ref"]] = res["node_ids"][n["ref"]]
                nodes[n["content_path"]] = {"id": ids[n["ref"]], "hash": n["content_hash"]}
            for lk in ready:
                pending_links.remove(lk)
                parent, child, cat, label = lk["_key"].split("|")
                g["edges"].append("|".join([ids.get(parent[4:], parent) if parent.startswith("ref:") else parent,
                                            ids.get(child[4:], child) if child.startswith("ref:") else child, cat, label]))
            rep.add("graph nodes created", len(chunk))
            rep.add("graph edges created", len(ready))
        while pending_links:  # links between nodes that are all in the graph now
            ready = pending_links[:BATCH_LINKS]
            self.sys.prov_batch(self.commons, GRAPH, [], [resolved(lk) for lk in ready])
            for lk in ready:
                pending_links.remove(lk)
                parent, child, cat, label = lk["_key"].split("|")
                g["edges"].append("|".join([ids.get(parent[4:], parent) if parent.startswith("ref:") else parent,
                                            ids.get(child[4:], child) if child.startswith("ref:") else child, cat, label]))
            rep.add("graph edges created", len(ready))
        if created:
            rep.add("graph created")
            say(f"provenance graph {GRAPH} created")

    # -------------------------------------------------------------- status
    def status(self) -> dict:
        path = self.local
        local = json.loads(path.read_text(encoding="utf-8")) if path is not None and path.exists() else None
        try:  # the copy of the manifest last written, read as the manifest is
            local = (steps.upgrade_document(local, str(path))[0]
                     if local is not None and not _before_baseline(local) else None)
        except data_steps.StepError:
            local = None  # a newer Orrery wrote it: the publication says so (``last``), and publishes nothing
        return {"commons": self.commons, "collection": COLLECTION, "graph": GRAPH,
                "manifest": {"deployment": local.get("deployment"), "updated": local.get("updated"),
                             "records": len(local.get("records", {})), "nodes": len(local["graph"]["nodes"]),
                             "edges": len(local["graph"]["edges"]),
                             "embedding": (local.get("rag") or {}).get("embedding") or {}} if local else None,
                "last": self.last.to_json() if self.last else None}
