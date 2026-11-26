"""Index and graph writes are accepted and discarded; their reads are unavailable."""
from uuid import uuid4

from ..ports import NotAvailable

REASON = "Search over shared records and the provenance graph: not available in the local trial."


class MockKnowledge:
    def index(self, who, collection, docs, timeout=900):
        return {"success": True, "indexed": len(docs)}

    def remove(self, who, collection, source_uri):
        pass

    def batch(self, who, graph, nodes, links, *, organization=False, new=False):
        return {"node_ids": {node["ref"]: f"mock-{uuid4()}" for node in nodes}, "edge_ids": []}

    def delete_nodes(self, who, graph, node_ids):
        return list(node_ids)

    def delete_graph(self, who, graph):
        pass

    def _unavailable(self):
        raise NotAvailable("knowledge", REASON)

    def search(self, who, collection, query, k=8, terms=None, minimum: str | None = None):
        self._unavailable()

    def collections(self, who):
        self._unavailable()

    def graph(self, who, graph):
        self._unavailable()

    def nodes(self, who, graph, page=500):
        self._unavailable()

    def node(self, who, graph, node_id):
        self._unavailable()

    def update_node(self, who, graph, node_id, body):
        self._unavailable()

    def node_by_path(self, who, graph, path):
        self._unavailable()

    def latest(self, who, graph, node_id):
        self._unavailable()

    def edges(self, who, graph, node_id):
        self._unavailable()
