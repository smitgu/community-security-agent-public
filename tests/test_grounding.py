"""Grounding is mechanical: a quote must connect the facts it is used for."""
from __future__ import annotations

from risk_triage.extract_org import CodeIndex
from risk_triage.grounding import dependency_support, value_basis
from risk_triage.model import Component, Dependency, Evidence

resolve_text = lambda t: ["x402-facilitator"] if "facilitator" in t.lower() else []


def comp(cid, name, paths=(), value=None):
    return Component(id=cid, name=name, kind="service", paths=list(paths), value_at_risk_usd=value)


def test_quote_that_does_not_connect_is_unsupported():
    treasury = comp("treasury-safe", "Treasury Safe", value=40e6)
    d = Dependency("treasury-safe", "x402-facilitator", "settles-via",
                   [Evidence("file", "docs/vendors.md:1", "submitting the USDC transfer on Base (/settle)", "quoted")], "quoted")
    status, note = dependency_support(d, treasury, resolve_text, "x402 facilitator")
    assert status == "unsupported" and "does not mention" in note


def test_quote_in_own_files_naming_target_is_supported():
    gw = comp("gateway", "gateway", paths=["gateway"])
    d = Dependency("gateway", "x402-facilitator", "calls",
                   [Evidence("file", "gateway/src/server.ts:9", "const facilitator = { url: FACILITATOR_URL }", "quoted")], "quoted")
    assert dependency_support(d, gw, resolve_text, "x402 facilitator")[0] == "supported"


def test_no_quote_is_inferred_and_code_is_parsed():
    gw = comp("gateway", "gateway", paths=["gateway"])
    assert dependency_support(Dependency("gateway", "x", "calls", [], "inferred"), gw, resolve_text, "x")[0] == "inferred"
    parsed = Dependency("gateway", "x", "calls", [Evidence("file", "gateway/a.ts:1", "0xabc")], "mechanical")
    assert dependency_support(parsed, gw, resolve_text, "x")[0] == "parsed"


def test_value_is_stated_only_when_a_file_says_it():
    index = CodeIndex({"docs/architecture.md": "Treasury Safe holds ~$40M in USDC\n"})
    assert value_basis(comp("t", "Treasury", value=40e6), index)["status"] == "stated"
    assert value_basis(comp("t", "Treasury", value=55e6), index)["status"] == "unsupported"
    assert value_basis(comp("t", "Treasury"), index)["status"] == "missing"
