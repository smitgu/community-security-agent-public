"""Collection search through the Knowledge port, with the legacy client's return shapes."""
from __future__ import annotations

from risk_triage.request_policy import pseudonymization_minimum

class BackendKnowledge:
    """Mixin for Backend: needs ``port_call(port, action, actor, method, *args, **options)``."""

    def rag_search(self, who, collection: str, query: str, k: int = 8, terms: list | None = None,
                   minimum: str | None = None) -> list[dict]:
        """The ``k`` chunks nearest ``query`` in ``collection``, best first: ``[{content, source, score, metadata}]``."""
        if minimum is None and not self.trial:
            minimum = pseudonymization_minimum(self.agent_readiness(who))
        results = self.port_call("knowledge", "search the collection", who, "search", collection, query, k,
                                 terms=terms, minimum=minimum)
        return results or []

    def rag_index(self, who, collection: str, docs: list[dict], timeout: float = 900) -> dict:
        """Index ``docs`` (dicts with ``content`` and ``source``); what was indexed from their sources is replaced."""
        return self.port_call("knowledge", "index the documents", who, "index", collection, docs, timeout=timeout)

    def rag_remove(self, who, collection: str, source_uri: str) -> None:
        """Remove what was indexed from ``source_uri``."""
        self.port_call("knowledge", "remove the document", who, "remove", collection, source_uri)

    def rag_collections(self, who) -> list:
        return self.port_call("knowledge", "list the collections", who, "collections") or []

    def prov_graph(self, who, graph):
        answer = self.port_call("knowledge", "read the graph", who, "graph", graph)
        return {key: bool(answer.get(key)) for key in ("exists", "may_read", "may_write")}

    def prov_batch(self, who, graph, nodes, links, *, organization=False):
        new = organization and not self.prov_graph(who, graph)["exists"]
        return self.port_call("knowledge", "write the graph", who, "batch", graph, nodes, links,
                              organization=organization, new=new)

    def prov_nodes(self, who, graph, page=500):
        return self.port_call("knowledge", "list graph nodes", who, "nodes", graph, page)

    def prov_node(self, who, graph, node_id):
        return self.port_call("knowledge", "read the graph node", who, "node", graph, node_id)

    def prov_update_node(self, who, graph, node_id, body):
        return self.port_call("knowledge", "update the graph node", who, "update_node", graph, node_id, body)

    def prov_node_by_path(self, who, graph, path):
        return self.port_call("knowledge", "find the graph node", who, "node_by_path", graph, path)

    def prov_latest(self, who, graph, node_id):
        return self.port_call("knowledge", "read the node's latest version", who, "latest", graph, node_id)

    def prov_edges(self, who, graph, node_id):
        return self.port_call("knowledge", "read the node's links", who, "edges", graph, node_id)
