"""Allocate loopback ports for the test suite."""
from __future__ import annotations

import os

import pytest

PORTS = "ORRERY_TEST_PORTS"  # the ports these tests may listen on, "FIRST-LAST" (both included)
DEFAULT_PORTS = range(18800, 18850)


def ports() -> range:
    """The ports these tests may listen on: ``ORRERY_TEST_PORTS`` (``FIRST-LAST``), 18800-18849 unless it says; in a
    run with xdist, this worker's share of them (``_share``). A value it cannot read fails the test, saying so."""
    raw = os.environ.get(PORTS, "").strip()
    if not raw:
        return _share(DEFAULT_PORTS)
    first, _, last = raw.partition("-")
    try:
        span = range(int(first), int(last or first) + 1)
    except ValueError:
        span = range(0)
    if not span or span[0] < 1 or span[-1] > 65535:
        pytest.fail(f"{PORTS}={raw!r} is not a range of ports such as 18800-18849", pytrace=False)
    return _share(span)


def _share(span: range) -> range:
    """``span``, or in a run with xdist this worker's share of it (``PYTEST_XDIST_WORKER`` gw<i> of
    ``PYTEST_XDIST_WORKER_COUNT``), apart from every other worker's: a port one worker finds free is never one another
    takes meanwhile. Fewer ports than workers fail the test, saying so."""
    worker = os.environ.get("PYTEST_XDIST_WORKER", "")
    if not worker.startswith("gw"):
        return span
    index, workers = int(worker[2:]), int(os.environ["PYTEST_XDIST_WORKER_COUNT"])
    mine = span[index * len(span) // workers:(index + 1) * len(span) // workers]
    if not mine:
        pytest.fail(f"{PORTS}: {len(span)} ports for {workers} test workers; name at least one for each",
                    pytrace=False)
    return mine


def free_port() -> int:
    """A port of ``ports()`` that nothing listens on now, for a server a test runs of its own (Orrery's MCP server)."""
    import socket

    for port in ports():
        with socket.socket() as s:
            try:
                s.bind(("127.0.0.1", port))
            except OSError:
                continue
            return port
    pytest.fail(f"no free port in {ports()[0]}-{ports()[-1]} ({PORTS})", pytrace=False)
