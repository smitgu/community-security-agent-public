"""What carried each decision: retrieved sources, their attribution and the pooled view (no model calls)."""
import json
import sys
from pathlib import Path

from agent_backend_switch.outcomes import Progress

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app" / "core"))
sys.path.insert(0, str(ROOT / "app" / "server"))

from orrery import evidence  # noqa: E402


def tool_end(tool, inp, out):
    return Progress(kind="tool_end", tool=tool, input=inp, output=out, ok=True)


def test_shared_items_are_read_from_search_results_and_citations():
    results = {"success": True, "results": [{"content": "[ioc:sample-theft] Theft addresses\n(ioc, critical, 2026-10-03; Halden (sample), TLP:GREEN)\nbody"}]}
    got = evidence.retrieved(tool_end("universal_search", {"query": "x"}, json.dumps(results)))
    assert got == [{"type": "shared", "id": "ioc:sample-theft", "title": "Theft addresses", "kind": "ioc",
                    "publisher": "Halden (sample)", "tlp": "GREEN", "record": None}]
    cites = {"citations": [{"quote": "q", "metadata": {"item": "HACK:kucoin", "kind": "incident", "title": "KuCoin",
                                                         "publisher": "DeFiLlama hacks dataset", "tlp": "CLEAR", "record": "r"}}]}
    assert evidence.retrieved(tool_end("universal_search", {}, cites))[0]["id"] == "HACK:kucoin"
    web = evidence.retrieved(tool_end("google_search", {}, {"results": [{"url": "https://a.example", "title": "A"}]}))
    assert web == [{"type": "web", "id": "https://a.example", "title": "A"}]
    assert evidence.retrieved(tool_end("web_content_reader", {"url": "https://b.example"}, {"title": "B"}))[0]["id"] == "https://b.example"


def test_evidence_includes_records_from_wrapped_mcp_tool_results():
    def wrapped(result):
        return json.dumps({"content": [{"type": "text", "text": json.dumps(result)}], "trust_label": "filtered"})

    found = evidence.retrieved(tool_end("orrery_shared_records", {"target": "ext:corvane"}, wrapped({"records": [
        {"id": "finding:corvane-limit", "title": "Corvane route limit", "verifier": "Ashgrove Lab", "result": "partial"}]})))
    assert found == [{"type": "shared", "id": "finding:corvane-limit", "title": "Corvane route limit", "kind": "finding",
                      "publisher": "Ashgrove Lab", "tlp": ""}]
    assert evidence.classify(found[0]) == "verifier-result"
    adv = evidence.retrieved(tool_end("orrery_advisory", {"id": "GHSA-x"}, wrapped(
        {"id": "GHSA-x", "kind": "advisory", "title": "t", "provenance": {"publisher": "OSV", "tlp": "CLEAR"}})))
    assert evidence.classify(adv[0]) == "advisory" and adv[0]["tlp"] == "CLEAR"


def test_information_is_classified_by_an_explicit_table():
    c = lambda **k: evidence.classify({"type": "shared", **k})  # noqa: E731
    assert c(kind="advisory", id="GHSA-1") == "advisory" and c(id="CVE-2024-1") == "advisory"
    assert c(kind="ioc") == "ioc" and c(kind="technique") == "technique" and c(kind="finding") == "verifier-result"
    assert c(kind="incident", id="HACK:x", publisher="DeFiLlama hacks dataset") == "incident-dataset"
    assert c(kind="incident", id="incident:sample-x", publisher="Orrery community incident desk") == "member-report"
    assert evidence.classify({"type": "file"}) == "own-files" and evidence.classify({"type": "web"}) == "web"
    assert evidence.classify({"type": "none"}) == "none"


def test_attribution_keeps_only_listed_sources_and_nothing_is_guessed():
    from agent_backend_switch.conformance.fake_platform import Script
    from test_named_triage import peer_clients, task_input

    answer = {"items": [{"id": "S1", "sources": [
        {"type": "shared", "ref": "ioc:sample-theft", "fact": "the 4d77 address belongs to the theft"},
        {"type": "shared", "ref": "made-up-id", "fact": "x"},
        {"type": "file", "ref": "docs/runbook.md:12", "fact": "who can lock"}]}]}
    srcs = [{"type": "shared", "id": "ioc:sample-theft", "title": "Theft addresses", "kind": "ioc", "publisher": "Halden"}]
    with peer_clients({"orrery.attribute": Script(answer_json=answer)}) as (peer, client):
        llm = client()
        out = evidence.attribute(llm, "answer", [{"id": "S1", "title": "t"}], ["docs/runbook.md"], srcs)
        assert peer.calls[0]["tenant"] == "orrery.attribute"
        _, data = task_input(peer, peer.calls[0])
        assert data[0]["files"] == ["docs/runbook.md"] and data[0]["answer"] == "answer"
        assert evidence.attribute(llm, "a", [], [], []) == {"items": []}
        assert len(peer.calls) == 1
    s = out["items"][0]["sources"]
    assert [x["type"] for x in s] == ["shared", "none", "file"]
    assert s[0]["info"] == "ioc" and s[1]["info"] == "none" and s[2]["ref"] == "docs/runbook.md" and s[2]["info"] == "own-files"


def test_evidence_reads_progress_tool_output():
    event = tool_end("web_content_reader", {"url": "https://source.example/report"}, {"title": "Report"})
    assert evidence.retrieved(event) == [{"type": "web", "id": "https://source.example/report", "title": "Report"}]
    assert evidence.retrieved(Progress(kind="notice", tool=event.tool, input=event.input, output=event.output)) == []
    assert evidence.retrieved(Progress(kind="tool_start", tool=event.tool, input=event.input)) == []


def test_acp_retrieves_app_tool_evidence_but_does_not_claim_web_capture():
    raw = {"id": "GHSA-x", "kind": "advisory", "title": "Advisory", "provenance": {"publisher": "OSV", "tlp": "CLEAR"}}
    blocks = [{"type": "content", "content": {"type": "text", "text": json.dumps(raw)}}]
    event = Progress(kind="tool", tool="orrery_advisory", ok=True, output=blocks)
    found = evidence.retrieved(event)
    assert found == [{"type": "shared", "id": "GHSA-x", "title": "Advisory", "kind": "advisory",
                     "publisher": "OSV", "tlp": "CLEAR"}]
    assert evidence.retrieved(tool_end("orrery_advisory", {}, raw), harness="acp") == found
    for status in (None, False):
        assert evidence.retrieved(Progress(kind="tool", tool=event.tool, ok=status, output=blocks)) == []

    web = tool_end("web_content_reader", {"url": "https://source.example/report"}, {"title": "Report"})
    assert evidence.retrieved(web, harness="acp") == []
    assert evidence.web_provenance_note("acp", found) == "Not captured on this harness."
    assert evidence.web_provenance_note("platform", []) is None
    assert evidence.web_provenance_note("none", []) is None


def test_pool_counts_decisions_per_kind_of_information_and_condition():
    att = lambda *infos: {"items": [{"id": f"C{i}", "sources": [{"type": "x", "info": inf, "ref": "r", "fact": "f"}]}  # noqa: E731
                                    for i, inf in enumerate(infos)]}
    runs = [{"id": "r1", "scenario": "s", "judge": {"arms": {"plain": {"attribution": att("own-files", "web")},
                                                             "orrery": {"attribution": att("own-files", "member-report")}}}}]
    sc = {"s": {"criteria": [{"id": "C0", "title": "first", "needs": "files"}, {"id": "C1", "title": "second", "needs": "shared"}]}}
    rows = {x["info"]: x for x in evidence.pool(runs, sc)["rows"]}
    assert rows["own-files"]["plain"] == 1 and rows["own-files"]["orrery"] == 1
    assert rows["member-report"]["orrery"] == 1 and rows["member-report"]["plain"] == 0
    assert rows["member-report"]["position"] == "partly standard" and rows["member-report"]["examples"][0]["title"] == "second"
    assert rows["web"]["plain"] == 1
