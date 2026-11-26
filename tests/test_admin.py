"""Agent tool scope and administration estimates shared by both launch modes."""
from __future__ import annotations

import inspect
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app" / "core"))
sys.path.insert(0, str(ROOT / "vendor" / "agent_backend_switch"))
sys.path.insert(0, str(ROOT / "app" / "server"))

from test_trial_files import local  # noqa: E402,F401


def test_no_agent_or_mcp_tool_reaches_the_administration(A):
    """The agents' tools (served over MCP too) call the organizations' own handlers; none is an administration route,
    and none touches a registry, the head-to-head start, the verification fund's review or closing, or the
    administration API."""
    from orrery import agent_actions, agent_runner
    from orrery.routes import admin

    admin_handlers = {r.endpoint.__name__ for r in admin.router.routes}
    called = set(re.findall(r"_app\(\)\.(\w+)", inspect.getsource(agent_actions)))
    assert called and not called & admin_handlers
    paths = {r.endpoint.__name__: r.path for r in A.app.routes if getattr(r, "endpoint", None)}
    assert not [n for n in called if paths.get(n, "").startswith("/api/admin")]
    operators = ("/api/admin", "registry.", "race_start", "routes.admin", "routes import admin", "fund.review",
                 "fund.close", "import review", "import close")
    assert not [m for m in operators[5:] if m in inspect.getsource(agent_actions)]
    for t in agent_runner.catalog().values():
        src = inspect.getsource(t.fn)
        for marker in operators:
            assert marker not in src, (t.name, marker)


def test_the_runs_admin_says_which_files_its_estimates_leave_out(A, request):
    trial = A.S.trial
    if trial:
        _, browser = request.getfixturevalue("local")
    else:
        browser, _ = request.getfixturevalue("route_browser")("op-1", operator=True)
    bad = A.STATE_DIR / "race" / "20990101-000000-cut.json"
    try:
        bad.write_text('{"id": ', encoding="utf-8")
        response = browser.get("/api/admin/race")
        assert response.status_code == 200, response.text
        assert any(u["file"] == bad.name and u["why"].startswith("not JSON: ")
                   for u in response.json()["unreadable"])
    finally:
        bad.unlink(missing_ok=True)


def test_the_estimate_comes_from_the_recorded_runs_on_the_same_model_first():
    from orrery import race

    def run(sc, model, a, b, t):
        return {"scenario": sc, "status": "done", "model": model, "arms": {"plain": {"tokens": a}, "orrery": {"tokens": b}},
                "events": [{"arm": "judge", "kind": "done", "t": t}]}

    est = race.estimates([run("s", "m1", 10, 20, 60), run("s", "m1", 30, 40, 180), run("s", "m2", 1, 1, 6),
                          {"scenario": "s", "status": "running", "arms": {}}], "m1")
    assert est["s"] == {"runs": 2, "sameModel": True, "models": ["m1"], "tokens": {"median": 50, "low": 30, "high": 70},
                        "minutes": {"median": 2.0, "high": 3.0}, "judgeTokens": None}
    # once every run used kept what the judge's calls took, it is part of the estimate
    judged = [{**run("s", "m1", 10, 20, 60), "judge": {"tokens": t}} for t in (100, 300)]
    assert race.estimates(judged, "m1")["s"]["judgeTokens"] == 200
    other = race.estimates([run("s", "m2", 1, 1, 6)], "m1")["s"]
    assert other["sameModel"] is False and other["models"] == ["m2"]
