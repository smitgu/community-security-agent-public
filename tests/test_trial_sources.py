"""What the trial reads from public sources and what it sends them."""
from contextlib import contextmanager
import json

import pytest

from conftest import eventually
from test_backend_start import _serve_trial, trial_browser
from test_trial import ALPHA, _write_test_harness, local  # noqa: F401
from trial_http import FIXED_REPLIES, trial_connections  # noqa: F401


@contextmanager
def _trial(A, local, tmp_path, monkeypatch):
    from orrery import freshness
    from orrery.mcp_tools import McpApp
    from orrery.task_lifecycle import TaskLifecycle

    state, _ = local
    monkeypatch.delenv("ORRERY_FEED_REFRESH_MINUTES", raising=False)
    monkeypatch.setattr(A, "STATE_DIR", tmp_path)
    for field in ("actor", "provisioner", "intel", "signals", "osv", "monitor", "timings"):
        monkeypatch.setattr(A.S, field, getattr(state, field))
    monkeypatch.setattr(A.S, "task_lifecycle", TaskLifecycle())
    monkeypatch.setattr(A.MCP, "manager", McpApp().manager)
    monkeypatch.setattr(freshness, "_SCHEDULE", {})
    with _serve_trial(A, monkeypatch, public_sources=True) as url, trial_browser(A, url, ALPHA, monkeypatch) as browser:
        yield browser


@pytest.mark.parametrize("backend", ["none", "acp"])
def test_a_trial_reads_its_enabled_public_sources(A, local, tmp_path, monkeypatch, trial_connections, backend):
    from orrery import feeds

    if backend == "acp":
        _write_test_harness(tmp_path)
    expected = {source["id"]: source["url"] for source in feeds.shipped() if source["id"] in FIXED_REPLIES}
    assert set(expected) == set(FIXED_REPLIES)
    with _trial(A, local, tmp_path, monkeypatch) as browser:
        def checked():
            intel = browser.get("/api/intel").raise_for_status().json()
            rows = {row["feed"]: row for row in intel["sources"]}
            chain = browser.get("/api/chain").raise_for_status().json()["status"]
            return all(rows[name]["checkedAt"] for name in expected) and chain["head"] == 255

        assert eventually(checked, seconds=15)
        assert browser.get("/api/chain").raise_for_status().json()["status"]["error"] is None
    got = [str(request.url) for request in trial_connections if request.method == "GET"]
    assert {url: got.count(url) for url in expected.values()} == dict.fromkeys(expected.values(), 1)


def test_a_trial_never_reaches_a_platform_or_sign_in_address(A, local, tmp_path, monkeypatch, trial_connections):
    from orrery import chain, feeds

    fixed = {source["url"] for source in feeds.shipped() if source["id"] in FIXED_REPLIES}
    with _trial(A, local, tmp_path, monkeypatch) as browser:
        response = browser.get("/api/health", follow_redirects=False)
        assert response.status_code == 200 and response.json()["backend"]["state"] == "trial"
        assert eventually(lambda: fixed <= {str(request.url) for request in trial_connections}, seconds=15)
    seen = {(request.method, str(request.url)) for request in trial_connections}
    assert {("GET", url) for url in fixed} <= seen <= (
        {("GET", url) for url in fixed} | {("POST", url) for url in chain.DEFAULT_RPCS}
    )


def test_the_osv_request_carries_package_coordinates_and_nothing_else_of_the_files(
    A, local, tmp_path, monkeypatch, trial_connections,
):
    from orrery import feeds, freshness

    url = next(source["url"] for source in feeds.shipped() if source["id"] == "osv_query") + "/querybatch"
    monkeypatch.setattr(freshness, "TICK", 0.1)
    with _trial(A, local, tmp_path, monkeypatch) as browser:
        def checked_once():
            rows = browser.get("/api/intel").raise_for_status().json()["sources"]
            return any(row["feed"] == "osv_query" and row.get("nextCheck") for row in rows)

        assert eventually(checked_once, seconds=15)
        response = browser.post(
            f"/api/orgs/{ALPHA}/files",
            data={"paths": json.dumps(["requirements.txt", "notes/internal.txt"])},
            files=[("files", ("requirements.txt", b"example-widget==1.2.3\n# internal note\n")),
                   ("files", ("notes.txt", b"Notes for the sample workspace."))],
        )
        assert response.raise_for_status().json()["added"] == ["requirements.txt", "notes/internal.txt"]
        freshness.soon("osv-query")

        def sent():
            return any(request.method == "POST" and str(request.url) == url for request in trial_connections)

        assert eventually(sent, seconds=15)
    bodies = [json.loads(request.content) for request in trial_connections
              if request.method == "POST" and str(request.url) == url]
    assert bodies == [{"queries": [{"package": {"ecosystem": "PyPI", "name": "example-widget"}, "version": "1.2.3"}]}]
