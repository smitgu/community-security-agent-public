"""Application tool windows and client waits; named definitions own agent limits."""
from __future__ import annotations

import os


def _int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name) or default)
    except ValueError:
        return default


# how much of one tool result the agent sees
OBSERVATION_CHARS = _int("ORRERY_OBSERVATION_CHARS", 200_000)

# tools
READ_LINES = _int("ORRERY_READ_LINES", 2000)
SEARCH_HITS = _int("ORRERY_SEARCH_HITS", 300)

# how long one model call may take before the client gives up (seconds); a final
# answer of a long analysis can take minutes to write
LLM_TIMEOUT = _int("ORRERY_LLM_TIMEOUT", 1800)
