"""The launcher names settings whose values belong to imported agents now."""
from __future__ import annotations

import importlib


RETIRED = ("TRIAGE_ITERATIONS", "CHAT_ITERATIONS", "VERIFIER_ITERATIONS", "CONTROLS_ITERATIONS",
           "TARGETED_ITERATIONS", "RESPONSE_ITERATIONS", "PLAIN_ITERATIONS", "OUTPUT_TOKENS")


def test_agent_limits_do_not_read_environment_values_and_tool_windows_still_do(monkeypatch):
    from risk_triage import limits

    try:
        for name in RETIRED:
            monkeypatch.setenv("ORRERY_" + name, "1")
        monkeypatch.setenv("ORRERY_READ_LINES", "321")
        monkeypatch.setenv("ORRERY_SEARCH_HITS", "123")
        monkeypatch.setenv("ORRERY_OBSERVATION_CHARS", "23456")
        monkeypatch.setenv("ORRERY_LLM_TIMEOUT", "432")
        importlib.reload(limits)
        assert not any(hasattr(limits, name) for name in RETIRED)
        assert (limits.READ_LINES, limits.SEARCH_HITS, limits.OBSERVATION_CHARS, limits.LLM_TIMEOUT) == (
            321, 123, 23456, 432)
    finally:
        monkeypatch.undo()
        importlib.reload(limits)
