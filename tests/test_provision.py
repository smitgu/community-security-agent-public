"""Publishing Orrery's shared records to the backend: idempotent, record-by-record sharing with organizations,
restricted records reach only their audience, and a cleared backend is set up again.

A small in-memory stand-in plays the backend's Gateway, with the access rules the demo relies on: the owner shares
each record with principals (an organization: every member acting for it), RAG collections, the provenance graph
and capability assets are readable only with a binding, and the graph is written in batches. A member reads as
its principal in these tests."""
import json
import sys
from pathlib import Path

from agent_backend_switch.ports.records import Record as ReadRecord, RecordInfo, SharedRecord
from risk_triage.model import Item, Provenance

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app" / "server"))

from orrery.commons import COLLECTION, Record, audience_policy, community_records, records_from_items  # noqa: E402
from orrery.relationships import shipped  # noqa: E402
from orrery.member_view import MemberView  # noqa: E402
from orrery.provision import MANIFEST_KEY, Provisioner, member_collection  # noqa: E402
from orrery.backend import BackendError  # noqa: E402

OWNER = "orrery-commons"


def _checksum(data: bytes) -> str:
    import hashlib

    return "sha256:" + hashlib.sha256(data).hexdigest()

EMBEDDING = {"provider": "ollama", "model": "nomic-embed-text", "location": "this_machine", "external_choice": None}


class FakeBackend:
    url = "http://fake"
    platform_name = "Test Records"

    def __init__(self):
        self.wipe()
        self.calls = []

    def wipe(self):
        self.records = {}  # key -> {"data", "metadata", "viewers"}
        self.cols = {}  # name -> {"docs": {source: [docs]}, "viewers": set()}
        self.graph = None  # {"nodes": {id: node}, "edges": [], "viewers": set()}
        self.latest = {}
        self.assets = {}

    def _log(self, name):
        self.calls.append(name)

    # storage
    def put_record(self, who, key, name, data, content_type, metadata, relative_path=None):
        assert who == OWNER
        # like the backend's create_or_revise upload: the labels are Orrery's own names, never the backend's
        assert not {"kind", "source", "name", "checksum", "content_type"} & set(metadata), metadata
        old = self.records.get(key)
        if old is not None and old["data"] == data and old["metadata"] == metadata:
            return {"record_key": key, "namespace": OWNER, "record": self._listed(key), "result": "unchanged"}
        self._log("put_record")
        self.records[key] = {"data": data, "metadata": metadata, "viewers": old["viewers"] if old else set()}
        return {"record_key": key, "namespace": OWNER, "record": self._listed(key),
                "result": "revised" if old else "created"}

    def record_content(self, who, key):
        r = self.records.get(key)
        if not r:
            raise BackendError(404, "not found")
        return r["data"]

    def _listed(self, key):
        return {"record_key": key, "namespace": OWNER, "data": {"file_id": f"file:{key}",
                                                                 "checksum": _checksum(self.records[key]["data"])}}

    def list_records(self, who):
        return [self._listed(k) for k in self.records]

    def delete_record(self, who, key):
        self._log("delete_record")
        self.records.pop(key, None)

    def share_record(self, who, key, member, relation="viewer"):
        assert member.startswith(("organization:", "user:")), member
        self._log("share_record")
        self.records[key]["viewers"].add(member)

    def unshare_record(self, who, key, member, relation="viewer"):
        self._log("unshare_record")
        self.records[key]["viewers"].discard(member)

    def shared_records(self, who):
        return [SharedRecord(k, k, f"user:{OWNER}", k, {}, "")
                for k, r in self.records.items() if who in r["viewers"]]

    def _revision(self, key):
        data = self.records[key]["data"]
        sha256 = _checksum(data).removeprefix("sha256:")
        return RecordInfo(key=key, name=key, content_type="application/json", labels={}, etag=sha256,
                          sha256=sha256, size=len(data), updated="", owner=f"user:{OWNER}")

    def record_revision(self, who, key):
        assert who == OWNER
        return self._revision(key) if key in self.records else None

    def shared_record(self, who, rid):
        r = self.records[rid]
        if who not in r["viewers"]:
            raise BackendError(403, "denied")
        return ReadRecord(info=self._revision(rid), content=r["data"])

    def call(self, method, path, who, **kw):
        raise AssertionError(f"a raw Gateway path outside the client: {method} {path}")

    # bindings: the owner's route only (no /v1/resource-relations here)
    def bind(self, who, rtype, rid, member, relation="viewer"):
        assert who == OWNER and member.startswith(("organization:", "user:")), (who, member)
        self._log("bind")
        if rtype == "rag_collection":
            col = self.cols.get(rid.split(":", 1)[1])
            if col is None:  # the backend rule: no share authority on what does not exist yet
                raise BackendError(403, "changing bindings on this resource requires share authority on it")
            col["viewers"].add(member)
        elif rtype == "provenance_graph":
            self.graph["viewers"].add(member)
        elif rtype == "capability_asset":
            self.assets[rid]["viewers"].add(member)
            self.assets[rid].setdefault("relations", {})[member] = relation

    # rag
    def rag_index(self, who, collection, docs, timeout=900):
        self._log("rag_index")
        col = self.cols.setdefault(collection, {"docs": {}, "viewers": set()})
        col["docs"][docs[0]["source"]] = docs
        return {"success": True, "embedding": EMBEDDING}

    def rag_remove(self, who, collection, source_uri):
        self._log("rag_delete")
        self.cols[collection]["docs"].pop(source_uri, None)

    def rag_collections(self, who):
        return list(self.cols)

    def rag_search(self, who, col, query, k=8, terms=None):
        c = self.cols.get(col)
        if c is None:
            raise BackendError(404, "not found")
        if who != OWNER and who not in c["viewers"]:
            raise BackendError(403, "RAG collection relation denied")
        words = query.lower().split()
        hits = [(sum(d["content"].lower().count(w) for w in words), d) for docs in c["docs"].values() for d in docs]
        hits = sorted([h for h in hits if h[0]], key=lambda h: -h[0])[:k]
        return [{"content": d["content"], "source": d["source"], "score": float(n),
                 "metadata": {x: v for x, v in d.items() if x != "content"}} for n, d in hits]

    # provenance
    def prov_graph(self, who, graph):
        return {"exists": self.graph is not None, "may_read": True, "may_write": True}

    def _new_node(self, body):
        nid = f"n{len(self.graph['nodes']) + 1}"
        self.graph["nodes"][nid] = {"id": nid, **{k: body.get(k) for k in ("name", "content_path", "content_hash", "labels",
                                                                            "metadata")}}
        return nid

    def prov_batch(self, who, graph, nodes, links, organization=False):
        self._log("batch")
        assert len(nodes) <= 1000 and len(links) <= 2000 and all(1 <= len(n["ref"]) <= 128 for n in nodes)
        if self.graph is None:
            self.graph = {"nodes": {}, "edges": [], "viewers": set()}
        ids = {n["ref"]: self._new_node(n) for n in nodes}
        for lk in links:
            src = ids[lk["source"]] if "source" in lk else lk["source_id"]
            dst = ids[lk["target"]] if "target" in lk else lk["target_id"]
            assert src in self.graph["nodes"] and dst in self.graph["nodes"], lk
            self.graph["edges"].append({"source_id": src, "target_id": dst, "category": lk["category"],
                                        "labels": lk["labels"]})
        return {"success": True, "node_ids": ids, "edge_ids": [f"e{i}" for i in range(len(links))]}

    def prov_update_node(self, who, graph, nid, body):
        # the backend rule: an update creates a new version linked by REVISED_BY
        self._log("node_update")
        new = self._new_node({**self.graph["nodes"][nid], **body})
        self.graph["edges"].append({"source_id": nid, "target_id": new, "category": "REVISED_BY", "labels": []})
        self.latest[nid] = new
        return {"node_id": new, "previous_node_id": nid}

    def prov_latest(self, who, graph, nid):
        while nid in self.latest:
            nid = self.latest[nid]
        return nid

    def prov_node(self, who, graph, nid):
        if who != OWNER and who not in self.graph["viewers"]:
            raise BackendError(403, "denied")
        return self.graph["nodes"].get(nid)

    def prov_node_by_path(self, who, graph, path):
        if self.graph is None:
            return None
        return next((n for n in self.graph["nodes"].values() if n["content_path"] == path), None)

    def prov_edges(self, who, graph, nid):
        if who != OWNER and who not in self.graph["viewers"]:
            raise BackendError(403, "denied")
        return [e for e in self.graph["edges"] if nid in (e["source_id"], e["target_id"])]

    # Record synchronization must never publish components.
    def upsert_asset(self, who, payload):
        raise AssertionError("Components are imported at startup, not published by record sync")

    def register_mcp(self, who, registration):
        raise AssertionError("Components are imported at startup, not published by record sync")


def _item(iid, kind="incident", tlp="GREEN", publisher="Feed A", url="https://feed.example/a", **kw):
    return Item(id=iid, kind=kind, title=f"title {iid}", summary=f"summary of {iid} about bridge relayers",
                provenance=Provenance("feed", publisher, url, "2026-10-01T00:00:00Z", "abc", tlp=tlp), **kw)


MEMBERS = ["organization:org-a", "organization:org-b", "organization:org-c"]  # org-c is the lab's own organization


def _records(extra=None):
    items = [_item("HACK:1", related=["CLS:1"], actors=["ACTOR:x"]), _item("CLS:1", kind="incident-class"),
             _item("ACTOR:x", kind="actor", publisher="Curated", url="https://src.example/x")]
    community = {"needs": [{"id": "n1", "target": "across", "title": "bound", "question": "how much", "status": "open",
                            "requesters": [{"from": "org-a", "role": "institution"}]}],
                 "verifiers": [{"id": "v1", "name": "Lab", "org": "org-c", "modules": [{"target": "across", "name": "Across"}]}]}
    if extra:
        items += extra
    pol = audience_policy(community, MEMBERS, {"org-a": "organization:org-a", "org-b": "organization:org-b",
                                               "org-c": "organization:org-c", "v1": "organization:org-c"},
                          relationships=shipped())
    return records_from_items(items, pol) + community_records(community)


def test_record_sync_does_not_self_publish_components(tmp_path):
    fake = FakeBackend()
    prov = Provisioner(fake, tmp_path / "manifest.json")
    records = _records()
    report = prov.sync(records, MEMBERS)
    assert fake.assets == {}, "Record publication must not publish skills or register app tools"
    assert not report.errors, report.errors
    for record in records:
        assert fake.records[f"{record.key}--data"]["viewers"] == set(MEMBERS)
        assert fake.records[f"{record.key}--text"]["viewers"] == set(MEMBERS)
    assert fake.cols[COLLECTION]["viewers"] == set(MEMBERS)
    assert fake.graph["viewers"] == set(MEMBERS)
    fake.calls.clear()
    again = prov.sync(records, MEMBERS)
    assert not again.errors and not again.fresh and fake.calls == []


def test_first_sync_publishes_everything_and_second_changes_nothing(tmp_path):
    fake = FakeBackend()
    prov = Provisioner(fake, tmp_path / "manifest.json")
    recs = _records()
    rep = prov.sync(recs, MEMBERS)
    assert not rep.errors, rep.errors
    assert rep.fresh
    assert rep.reasons[0] == "Orrery's manifest in Test Records is missing: setting everything up from Orrery's data"
    for r in recs:
        assert fake.records[f"{r.key}--data"]["viewers"] == set(MEMBERS)
        assert fake.records[f"{r.key}--text"]["viewers"] == set(MEMBERS)
    assert fake.cols[COLLECTION]["viewers"] == set(MEMBERS)
    assert sum(len(d) for d in fake.cols[COLLECTION]["docs"].values()) == sum(len(r.items) for r in recs)
    assert fake.calls.count("batch") == 1  # the graph, its nodes and links: one batch
    paths = {n["content_path"] for n in fake.graph["nodes"].values()}
    assert "artifact://orrery/items/HACK%3A1" in paths
    labels = sorted(tuple(e["labels"]) for e in fake.graph["edges"])
    assert ("attributed_to",) in labels and ("related",) in labels
    assert fake.assets == {}
    assert MANIFEST_KEY in fake.records and not fake.records[MANIFEST_KEY]["viewers"]  # the manifest is not shared
    assert prov.local.read_bytes() == fake.records[MANIFEST_KEY]["data"]

    fake.calls.clear()
    rep2 = prov.sync(recs, MEMBERS)
    assert not rep2.errors and not rep2.fresh
    assert rep2.counts == {}
    assert fake.calls == []  # nothing changed, nothing is sent (not even the manifest)


def test_restricted_result_reaches_only_its_audience(tmp_path):
    fake = FakeBackend()
    prov = Provisioner(fake, tmp_path / "manifest.json")
    secret = _item("FND:n1:1", kind="finding", tlp="RED", publisher="Lab", url=None, targets=["across"],
                   stats={"verifier": "v1", "request": "n1", "result": "partial"})
    recs = _records([secret])
    assert not prov.sync(recs, MEMBERS).errors
    rec = next(r for r in recs if any(i.id == "FND:n1:1" for i in r.items))
    # the lab's organization and who asked
    assert fake.records[f"{rec.key}--data"]["viewers"] == {"organization:org-c", "organization:org-a"}
    assert all(d[0]["item"] != "FND:n1:1" for d in fake.cols[COLLECTION]["docs"].values())
    assert member_collection("organization:org-a") == "orrery-member-org-a"
    assert member_collection("organization:org-a") in fake.cols and member_collection("organization:org-b") not in fake.cols
    assert fake.cols["orrery-member-org-a"]["viewers"] == {"organization:org-a"}
    assert not any(n["metadata"].get("item") == "FND:n1:1" for n in fake.graph["nodes"].values())

    a = MemberView(fake, "organization:org-a", "organization:org-a").load()
    b = MemberView(fake, "organization:org-b", "organization:org-b").load()
    assert "FND:n1:1" in a.items and "FND:n1:1" not in b.items
    assert any(h["item"] == "FND:n1:1" for h in a.search("bridge relayers", 20))
    assert not any(h["item"] == "FND:n1:1" for h in b.search("bridge relayers", 20))


def test_member_reads_relations_from_the_graph(tmp_path):
    fake = FakeBackend()
    assert not Provisioner(fake, tmp_path / "manifest.json").sync(_records(), MEMBERS).errors
    rel = MemberView(fake, "organization:org-b", "organization:org-b").related("HACK:1")
    assert rel["in_graph"]
    hows = {(r["direction"], tuple(r["labels"]), r["item"] or r["record"]) for r in rel["relations"]}
    assert ("out", ("attributed_to",), "ACTOR:x") in hows
    assert ("out", ("related",), "CLS:1") in hows
    assert any(h[0] == "in" and h[1] == ("drawn_from",) for h in hows)


def test_change_and_withdrawal_touch_only_what_changed(tmp_path):
    fake = FakeBackend()
    prov = Provisioner(fake, tmp_path / "manifest.json")
    recs = _records()
    prov.sync(recs, MEMBERS)
    fake.calls.clear()
    changed = _records()
    target = next(r for r in changed if any(i.id == "ACTOR:x" for i in r.items))
    target.items[0].summary = "updated attribution"
    rep = prov.sync(changed, MEMBERS[:2])  # the lab's organization left
    assert not rep.errors
    assert rep.counts["records published"] == 1
    assert rep.counts["shares revoked"] == len(changed)
    assert fake.calls.count("node_update") == 2  # the record node and the item node
    rel = MemberView(fake, "organization:org-a", "organization:org-a").related("ACTOR:x")  # the newest version
    hows = {(tuple(r["labels"]), r["item"] or r["record"] or r["name"]) for r in rel["relations"]}
    assert any(h[0] == ("revised_by",) for h in hows) and (("drawn_from",), target.key) in hows
    assert (("attributed_to",), "HACK:1") in hows  # relations follow the item to its new version
    assert all("organization:org-c" not in fake.records[f"{r.key}--data"]["viewers"] for r in changed)
    rep = prov.sync([r for r in changed if r.key != target.key], MEMBERS[:2])
    assert rep.counts["records withdrawn"] == 1
    assert f"{target.key}--data" not in fake.records


def test_wiped_or_partly_missing_backend_is_set_up_again(tmp_path):
    fake = FakeBackend()
    prov = Provisioner(fake, tmp_path / "manifest.json")
    recs = _records()
    prov.sync(recs, MEMBERS)
    first = json.loads(fake.records[MANIFEST_KEY]["data"])["deployment"]

    gone = recs[0].key
    del fake.records[f"{gone}--text"]
    rep = prov.sync(recs, MEMBERS)
    assert not rep.fresh and any(gone in r for r in rep.reasons)
    assert rep.counts["records published"] == 1 and f"{gone}--text" in fake.records

    fake.graph = None  # the graph deleted in the backend
    rep = prov.sync(recs, MEMBERS)
    assert any("graph is missing" in r for r in rep.reasons) and rep.counts["graph nodes created"] > 1

    fake.wipe()
    rep = prov.sync(recs, MEMBERS)
    assert rep.fresh and not rep.errors
    assert json.loads(fake.records[MANIFEST_KEY]["data"])["deployment"] != first
    assert all(fake.records[f"{r.key}--data"]["viewers"] == set(MEMBERS) for r in recs)
    assert fake.graph is not None and fake.cols[COLLECTION]["docs"]


def test_orrery_reads_no_list_from_which_the_backend_leaves_out_a_row_it_refuses():
    """The backend leaves a stored row its reader refuses out of a list of sessions and their messages,
    policies, settings, capability assets or a resource's bindings, saying so in its log only. Orrery reads none of
    those lists, so that an absence there is never taken for none."""
    import re

    lists = re.compile(r'"GET",\s*f?"/v1/(sessions|sessions/[^"]*/messages|sessions/search|policies|'
                       r'capability-assets|capability-assets/[^"]*/relations|resource-bindings)"')
    files = [p for d in ("app/server", "app/launcher/scripts", "app/core", "vendor/agent_backend_switch") for p in (ROOT / d).rglob("*.py")]
    assert files and not [p.name for p in files if lists.search(p.read_text(encoding="utf-8"))]
    for listed in ('"GET", "/v1/capability-assets"', '"GET", f"/v1/sessions/{sid}/messages"'):  # what it looks for
        assert lists.search(listed)
    assert not lists.search('"GET", f"/v1/sessions/{sid}/runs/{rid}/events"')  # one run's events: no such list


def test_a_sync_that_would_withdraw_most_records_changes_nothing(tmp_path):
    # a process that has not loaded the feeds sees almost no records: it must not delete the rest
    fake = FakeBackend()
    prov = Provisioner(fake, tmp_path / "manifest.json")
    many = _records([_item(f"HACK:{i}", publisher=f"Feed {i}", url=f"https://feed{i}.example/") for i in range(2, 26)])
    assert not prov.sync(many, MEMBERS).errors
    stored = set(fake.records)
    fake.calls.clear()
    rep = prov.sync([r for r in many if r.kind in ("need", "verifier")], MEMBERS)
    assert rep.errors and "refusing to withdraw" in rep.errors[0]
    assert set(fake.records) == stored
    assert not any(c in ("unshare_record", "delete_record") for c in fake.calls)


def test_the_manifest_is_carried_forward_by_its_steps_and_a_newer_orrerys_is_refused(tmp_path):
    from orrery import data_steps, steps

    baseline = "671cd2200ba8bc40a6153238ce97e568b3e21c5b8e588bf42983e2737a7b1cfc"
    previous_baseline = "adc8de15295900851cb9a397d4037fd3454ae1f8dd0c64ba76ab61837ccb44b4"
    record_owner = "af2058e3cf5d5eae8e927cf32f8621b99591fb8e6d19852d5ecb72e7d3f8c673"
    fake, recs = FakeBackend(), _records()
    prov = Provisioner(fake, tmp_path / "manifest.json")
    assert not prov.sync(recs, MEMBERS).errors
    made = json.loads(fake.records[MANIFEST_KEY]["data"])
    assert made[data_steps.KEY]["store"] == "publication"
    assert [(s["version"], s["name"], s["checksum"], s["method"]) for s in made[data_steps.KEY]["steps"]] == [
        (1, "baseline", baseline, "created"),
        (2, "import_owned_agent_metadata", "ec470fa4c8a838ac3a0e93871dfbc7df6d20fc6a15ab2b216ed43521df780e0d", "created"),
        (3, "record_owner", record_owner, "created"),
    ]
    legacy = json.loads(json.dumps(made))
    legacy[data_steps.KEY]["steps"][0]["checksum"] = previous_baseline
    upgraded, applied = steps.upgrade_document(legacy, "Orrery's older manifest")
    assert not applied and upgraded == made
    # one written before the steps began, which names the baseline's format: brought up to date from the baseline,
    # then written with its record
    earlier = {k: v for k, v in made.items() if k != data_steps.KEY} | {"format": "orrery-manifest/3"}
    fake.records[MANIFEST_KEY]["data"] = json.dumps(earlier).encode()
    rep = prov.sync(recs, MEMBERS)
    assert not rep.errors
    assert ("Orrery's manifest brought up to date: 0001_baseline, 0002_import_owned_agent_metadata, 0003_record_owner"
            in rep.reasons)
    later = json.loads(fake.records[MANIFEST_KEY]["data"])
    assert later[data_steps.KEY]["store"] == "publication"
    assert [(s["version"], s["name"], s["checksum"], s["method"]) for s in later[data_steps.KEY]["steps"]] == [
        (1, "baseline", baseline, "applied"),
        (2, "import_owned_agent_metadata", "ec470fa4c8a838ac3a0e93871dfbc7df6d20fc6a15ab2b216ed43521df780e0d", "applied"),
        (3, "record_owner", record_owner, "applied"),
    ]
    # a newer Orrery's: left as it is, nothing is published, and the publication says why and what to do
    later[data_steps.KEY]["steps"].append({"version": 4, "name": "later", "checksum": "0" * 64, "method": "applied",
                                           "applied_at": "2027-01-01T00:00:00Z"})
    fake.records[MANIFEST_KEY]["data"] = stored = json.dumps(later).encode()
    calls = len(fake.calls)
    rep = prov.sync(recs, MEMBERS)
    assert "brought up to date by a newer Orrery" in rep.errors[0]
    assert "install that newer Orrery again" in rep.errors[0]
    assert fake.records[MANIFEST_KEY]["data"] == stored and fake.calls[calls:] == []
    assert prov.status()["manifest"]["records"] == len(recs)  # the copy this Orrery wrote last
    prov.local.write_bytes(stored)
    assert prov.status()["manifest"] is None


def test_a_manifest_in_a_format_from_before_the_baseline_is_set_up_afresh(tmp_path):
    """A manifest written before the steps began names its format; one older than the baseline's (orrery-manifest/3),
    whose member grants were a list, is set up afresh from Orrery's data, as it always was, and written with its record
    of steps."""
    from orrery import data_steps

    fake, recs = FakeBackend(), _records()
    prov = Provisioner(fake, tmp_path / "manifest.json")
    assert not prov.sync(recs, MEMBERS).errors
    old = json.loads(fake.records[MANIFEST_KEY]["data"])
    old.pop(data_steps.KEY)
    old.update(format="orrery-manifest/2", rag={**old["rag"], "member_grants": []})
    fake.records[MANIFEST_KEY]["data"] = json.dumps(old).encode()
    fake.cols.clear()  # a collection missing too: what the old shape could not take
    prov.local.write_text(json.dumps(old), encoding="utf-8")
    assert prov.status()["manifest"] is None
    rep = prov.sync(recs, MEMBERS)
    assert not rep.errors and rep.fresh, rep.errors
    assert any("orrery-manifest/2" in r and "setting everything up" in r for r in rep.reasons), rep.reasons
    written = json.loads(fake.records[MANIFEST_KEY]["data"])
    assert data_steps.KEY in written and isinstance(written["rag"]["member_grants"], dict)
    assert prov.status()["manifest"]["records"] == len(recs)
