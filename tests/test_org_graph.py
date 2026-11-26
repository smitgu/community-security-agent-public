"""A component's relations in the organization's private graph say what the other end is, so the screen can
open it: a dependency (its entity), a response control (its id), or the organization."""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app" / "server"))

from orrery import org_graph  # noqa: E402


class FakeSys:
    nodes = {
        "c1": {"name": "payout worker", "metadata": {"org": "o"}},
        "org": {"name": "Org", "metadata": {"org": "o"}},
        "t1": {"name": "Lumbrook API", "metadata": {"org": "o", "entity": "ext:lumbrook"}},
        "k1": {"name": "Pause payouts", "metadata": {"org": "o", "control": "pause-payouts"}},
    }

    def prov_node_by_path(self, subject, gid, path):
        return {"id": "c1"}

    def prov_latest(self, subject, gid, nid):
        return nid

    def prov_edges(self, subject, gid, nid):
        return [
            {"source_id": "c1", "target_id": "org", "category": "COMPONENT_OF", "labels": ["component_of"]},
            {"source_id": "c1", "target_id": "t1", "category": "USED", "labels": ["calls"], "metadata": {"evidence": ["a.py:3"]}},
            {"source_id": "k1", "target_id": "c1", "category": "SUPERVISE", "labels": ["controls"]},
            {"source_id": "c1", "target_id": "c0", "category": "REVISED_BY"},
        ]

    def prov_node(self, subject, gid, nid):
        return self.nodes.get(nid)


def test_relations_name_the_entity_the_control_and_the_organization():
    r = org_graph.relations(FakeSys(), "subject", "o", "c1")
    by = {x["category"]: x for x in r["relations"]}
    assert set(by) == {"COMPONENT_OF", "USED", "SUPERVISE"}  # earlier versions are not relations
    assert by["USED"]["entity"] == "ext:lumbrook" and by["USED"]["evidence"] == ["a.py:3"]
    assert by["SUPERVISE"]["control"] == "pause-payouts" and by["SUPERVISE"]["direction"] == "in"
    assert by["COMPONENT_OF"]["entity"] is None and by["COMPONENT_OF"]["control"] is None
