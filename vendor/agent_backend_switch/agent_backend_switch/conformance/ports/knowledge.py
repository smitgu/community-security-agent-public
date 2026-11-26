"""Exercise knowledge operations against data owned by the case principal."""
from hashlib import sha256
from uuid import uuid4

from ...ports import NotAvailable
from . import PERSON, unavailable_case


def _knowledge_unavailable(exc):
    assert exc.port == "knowledge" and exc.reason


def search_after_index(port):
    collection = f"conformance-knowledge-{uuid4().hex}"
    source = f"urn:conformance:{collection}:document"
    content = "Migratory birds travel long distances between seasons."
    indexed = port.index(PERSON, collection, [{"content": content, "source": source}])
    try:
        assert isinstance(indexed, dict)
        try:
            results = port.search(PERSON, collection, content, minimum="standard")
        except NotAvailable as exc:
            _knowledge_unavailable(exc)
        else:
            assert isinstance(results, list)
            assert all(isinstance(item, dict) for item in results)

        try:
            collections = port.collections(PERSON)
        except NotAvailable as exc:
            _knowledge_unavailable(exc)
        else:
            assert isinstance(collections, list)
    finally:
        port.remove(PERSON, collection, source)


def _graph_reads_unavailable(port, graph, node_id, path, missing):
    calls = (
        ("nodes", ()), ("node", (node_id,)), ("node_by_path", (path,)),
        ("node_by_path", (missing,)), ("latest", (node_id,)), ("edges", (node_id,)),
    )
    for method, args in calls:
        try:
            getattr(port, method)(PERSON, graph, *args)
        except NotAvailable as exc:
            _knowledge_unavailable(exc)
        else:
            raise AssertionError(f"{method} answered although graph reads are unavailable")


def graph_round_trip(port):
    graph = f"conformance-knowledge-{uuid4().hex}"
    root = f"artifact://provenance/{graph}"
    docs = [
        {"ref": ref, "name": name, "category": "entity", "content_path": f"{root}/{ref}.txt",
         "content_hash": f"sha256:{sha256(name.encode()).hexdigest()}"}
        for ref, name in (("a", "Conformance input"), ("b", "Conformance result"))
    ]
    links = [{"source": "a", "target": "b", "category": "DERIVED"}]
    batch = port.batch(PERSON, graph, docs, links, organization=False, new=True)
    try:
        ids, edge_ids = batch["node_ids"], batch["edge_ids"]
        assert isinstance(ids, dict) and set(ids) == {"a", "b"}
        assert all(isinstance(value, str) and value for value in ids.values())
        assert ids["a"] != ids["b"]
        assert isinstance(edge_ids, list) and all(isinstance(value, str) and value for value in edge_ids)
        path, missing = docs[0]["content_path"], f"{root}/missing.txt"

        try:
            status = port.graph(PERSON, graph)
        except NotAvailable as exc:
            _knowledge_unavailable(exc)
            readable = False
            _graph_reads_unavailable(port, graph, ids["a"], path, missing)
        else:
            readable = True
            assert status["exists"] is True and status["may_read"] is True and status["may_write"] is True
            listed = port.nodes(PERSON, graph)
            assert isinstance(listed, list) and {item["id"] for item in listed} == set(ids.values())
            assert port.node(PERSON, graph, ids["a"])["id"] == ids["a"]
            assert port.node_by_path(PERSON, graph, path)["id"] == ids["a"]
            assert port.node_by_path(PERSON, graph, missing) is None
            assert isinstance(port.latest(PERSON, graph, ids["a"]), str)
            assert isinstance(port.edges(PERSON, graph, ids["a"]), list)
            assert len(edge_ids) == 1

        removed = port.delete_nodes(PERSON, graph, list(ids.values()))
        assert isinstance(removed, list) and set(removed) == set(ids.values())
    finally:
        port.delete_graph(PERSON, graph)
    if readable:
        assert port.graph(PERSON, graph)["exists"] is False


def cases(make):
    return [search_after_index, graph_round_trip, unavailable_case("knowledge", "search")]
