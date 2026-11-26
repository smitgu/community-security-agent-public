"""Server routes for organization work, community records, and publication in isolated data directories."""
from __future__ import annotations

import json
import sys
import time
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app" / "core"))
sys.path.insert(0, str(ROOT / "vendor" / "agent_backend_switch"))
sys.path.insert(0, str(ROOT / "app" / "server"))


# ``A``, the app module with a data directory of its own, is in conftest.py (one per test session: the server's
# state is made once per process)


from conftest import ACCOUNTS, client, disclose_need, make_org  # noqa: E402
from test_backend_start import grant_free_browser  # noqa: E402
from test_conversations import conversation_browser  # noqa: E402,F401
from test_trial_files import ALPHA, BETA, local  # noqa: E402,F401


@pytest.fixture
def app_browser(A, monkeypatch, conversation_browser):
    def open_for(oid, subject):
        browser = conversation_browser(oid, subject)
        if A.S.trial:
            name = A.S.orgs.meta(oid).read()["name"]
            monkeypatch.setitem(A.S.sessions.organizations, oid, {"alias": oid, "name": name})
        return browser

    return open_for


def _signed_in_person(browser, oid):
    response = browser.get("/api/auth/session")
    assert response.status_code == 200, response.text
    session = response.json()
    assert session["signedIn"] and session["org"] == oid
    return {"sub": session["subject"], "name": session["name"]}


@pytest.fixture
def report_browser(A, request):
    """An operator session for checking uploaded reports."""
    if A.S.trial:
        _, browser = request.getfixturevalue("local")
        yield browser
    else:
        with closing(client(A, "orrery-operator", operator=True)) as browser:
            yield browser


def principal(sub: str) -> str:
    """The principal of the organization a test person's session acts for."""
    return f"organization:{ACCOUNTS[sub]}"


def test_the_page_reads_orrerys_version_and_when_its_server_started(A, local):
    from risk_triage import __version__

    with closing(client(A, None)) as unsigned:
        health = unsigned.get("/api/health").json()
        assert health["version"] == __version__ and isinstance(health["started"], float)
        assert unsigned.get("/api/health").json()["started"] == health["started"]
    _, browser = local
    metadata = browser.get("/api/meta")
    assert metadata.status_code == 200, metadata.text
    assert metadata.json()["version"] == __version__


ACROSS = {"assessments": [], "chokepoints": [{
    "id": "CP:across", "target": "across", "title": "Across — loss bound", "question": "How much?",
    "exposures": [], "evidence_needed": ["a bound"]}],
    "requests": [{"target": "across", "title": "Across loss bound", "question": "q", "public_question": "How much can be lost?",
                  "evidence_needed": ["a bound"]}]}


@pytest.fixture(scope="module")
def orgs(A):
    """Three organizations: Kairos (asks about Across), Pellridge (asks too, under its name), Ashgrove (provides for
    Across), and one that only watches."""
    S = A.S
    out = {}
    for name, sub in (("Kairos", "acct-k"), ("Pellridge", "acct-p"), ("Ashgrove", "acct-a"), ("Watcher", "acct-w")):
        out[name] = make_org(A, name, sub)
    k = out["Kairos"]
    S.orgs.doc(k, "triage").write(ACROSS)
    S.orgs.doc(out["Pellridge"], "triage").write(S.orgs.doc(k, "triage").read())
    S.orgs.doc(out["Ashgrove"], "profile").write({"summary": "", "operates": [{"target": "across", "name": "Across harness"}],
                                                   "sharing": {"auto_publish_green": False}})

    def upd(d):
        d["verifiers"].append({"id": f"org-{out['Ashgrove']}", "name": "Ashgrove", "org": out["Ashgrove"],
                               "modules": [{"target": "across", "name": "Across harness"}]})

    S.community.update(upd)
    return out


# ------------------------------------------------------------------ changes carry the CSRF token
def test_the_need_draft_is_a_change(A, local, monkeypatch):
    state, browser = local
    monkeypatch.setattr(A.S, "actor", state.actor)
    state.orgs.doc(ALPHA, "triage").write(ACROSS)
    path = f"/api/orgs/{ALPHA}/need-draft"
    payload = {"chokepoint_id": "CP:across"}
    assert browser.get(path, params=payload).status_code == 405
    token = browser.headers.pop("x-orrery-csrf")
    assert browser.post(path, json=payload).status_code == 403
    browser.headers["x-orrery-csrf"] = token
    r = browser.post(path, json=payload)
    assert r.status_code == 200 and r.json()["target"] == "across", r.text


# ------------------------------------------------------------------ an anonymous need stays anonymous
def test_an_anonymous_asker_is_known_only_to_itself(A, orgs, app_browser):
    k, p, a = orgs["Kairos"], orgs["Pellridge"], orgs["Ashgrove"]
    ck, cp = app_browser(k, "acct-k"), app_browser(p, "acct-p")
    assert disclose_need(ck, k, chokepoint_id="CP:across", anonymous=True).status_code == 200
    assert disclose_need(cp, p, chokepoint_id="CP:across", anonymous=False).status_code == 200
    raw = A.S.community.read()
    assert not any(m["id"] == k for m in raw["members"])  # an anonymous asker is not listed as a member
    assert any(m["id"] == p for m in raw["members"])
    need = next(n for n in raw["needs"] if n["target"] == "across" and any(d.get("from") == k for d in n["requesters"]))

    seen = app_browser(orgs["Watcher"], "acct-w").get("/api/community").json()
    n = next(x for x in seen["needs"] if x["id"] == need["id"])
    assert all(d["from"] is None for d in n["requesters"])
    mine = next(x for x in ck.get("/api/community").json()["needs"] if x["id"] == need["id"])
    assert [d["from"] for d in mine["requesters"] if d["from"]] == [k]

    v = app_browser(a, "acct-a").get(f"/api/verifiers/org-{a}").json()
    t = next(t for t in v["tasks"] if t["need"]["id"] == need["id"])
    assert all(s["from"] is None for s in t["signals"]) and all(d["from"] is None for d in t["need"]["requesters"])
    assert "Kairos" not in json.dumps(v) and k not in json.dumps(v)  # neither its name nor its id
    assert "Pellridge" in [s["name"] for s in t["signals"]]  # a signed disclosure is named
    deps = [d["name"] for u in v["usage"] for d in u["dependents"]]
    assert "Pellridge" in deps and "Kairos" not in deps


# ------------------------------------------------------------------ an answer, and a restricted result
def test_a_need_is_answered_once_by_a_provider_that_covers_it(A, orgs, monkeypatch, app_browser):
    S = A.S
    k, p, a, w = orgs["Kairos"], orgs["Pellridge"], orgs["Ashgrove"], orgs["Watcher"]
    ck, cp, ca, cw = (app_browser(oid, account) for oid, account in
                       ((k, "acct-k"), (p, "acct-p"), (a, "acct-a"), (w, "acct-w")))
    if not any(d.get("from") == k for n in S.community.read()["needs"] for d in n["requesters"]):
        assert disclose_need(ck, k, chokepoint_id="CP:across", anonymous=True).status_code == 200
        assert disclose_need(cp, p, chokepoint_id="CP:across", anonymous=False).status_code == 200
    if S.trial:
        monkeypatch.setenv("ORRERY_COMMONS_SUBJECT", "across-result-test")
        monkeypatch.setattr(S.provisioner, "last", None)
        monkeypatch.setattr(S, "request_sync", S._sync_once)
    need = next(n for n in S.community.read()["needs"] if any(d.get("from") == k for d in n["requesters"]))
    nid = need["id"]
    calls = []
    from orrery import first_line  # where a provider's result looks them up

    monkeypatch.setattr(first_line.S, "reanalyze", lambda oid, note: calls.append(("reanalyze", oid, note)) or True)
    monkeypatch.setattr(first_line, "_open_incident", lambda oid, ev: calls.append(("incident", oid, ev)))
    # everyone depends on Across
    for oid in orgs.values():
        S.orgs.doc(oid, "org").write({"components": [{"id": "c", "depends_on": ["across"]}]})

    # a provider whose profile does not cover the target may neither claim nor answer
    def add_other(d):
        d["verifiers"].append({"id": f"org-{w}", "name": "Watcher", "org": w, "modules": [{"target": "lido"}]})

    S.community.update(add_other)
    assert cw.post(f"/api/community/needs/{nid}/claim", json={"verifier": f"org-{w}"}).status_code == 403
    assert cw.post("/api/community/findings", json={"verifier_id": f"org-{w}", "need_id": nid, "result": "issue-found",
                                                    "tlp": "GREEN"}).status_code == 403

    assert ca.post(f"/api/community/needs/{nid}/claim", json={"verifier": f"org-{a}"}).status_code == 200
    # its answer counts (answers the need, is a verification contribution) because the operator listed it for Across
    # (test_admin: when not)
    op = ca if S.trial else client(A, "op", operator=True)
    assert op.post("/api/admin/verifiers", json={"organization": a, "targets": ["across"],
                                                 "basis": "its fork-test harness was reviewed"}).status_code == 200
    r = ca.post("/api/community/findings", json={"verifier_id": f"org-{a}", "need_id": nid, "result": "issue-found",
                                                 "title": "Across bound exceeded", "summary": "secret detail", "tlp": "AMBER+STRICT"})
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["reassessed"] == 3 and out["answers"] == 2  # counts: who asked and who depends on it stay unknown
    assert out["verification"]["status"] == "verified" and out["finding"]["verification"]["entry"] == f"org-{a}"
    assert out["contribution"]["type"] == "verification"
    assert op.delete(f"/api/admin/verifiers/org-{a}").status_code == 200  # the result keeps its verdict
    assert next(f for f in S.community.read()["findings"] if f["id"] == out["finding"]["id"])["verification"]["status"] == "verified"
    # the restricted result went to its audience only: the askers (Kairos, Pellridge) and the provider, not the
    # watcher, which depends on Across too but did not ask (its agent could not read the result)
    assert {oid for kind, oid, _ in calls} == {k, orgs["Pellridge"], a}, calls
    assert "secret detail" not in json.dumps([ev for kind, oid, ev in calls if oid == w])

    # answered: no second claim (which used to reopen it) and no second result of its provider
    assert ca.post(f"/api/community/needs/{nid}/claim", json={"verifier": f"org-{a}"}).status_code == 409
    assert ca.post("/api/community/findings", json={"verifier_id": f"org-{a}", "need_id": nid, "result": "issue-found",
                                                    "tlp": "GREEN"}).status_code == 409
    assert [f["id"] for f in S.community.read()["findings"] if f["request_id"] == nid] == [out["finding"]["id"]]
    assert next(n for n in S.community.read()["needs"] if n["id"] == nid)["status"] == "answered"

    # Access needs a current share and a place in the intended audience.
    fid = out["finding"]["id"]
    if S.trial:
        record = next(rec for rec in S.member_records() if any(item.id == fid for item in rec.items))
        port, owner = S.sys.ports.records, S.provisioner.trial_owner
        key = f"{record.key}--data"
        port.unshare(owner, key, f"organization:{p}")
        port.share(owner, key, f"organization:{w}")
    else:
        shares = {k, a, w}
        monkeypatch.setattr(S, "shared_with", lambda oid, key: oid in shares)
    for browser, sees in ((ck, True), (ca, True), (cw, False)):
        assert (fid in {f["id"] for f in browser.get("/api/community").json()["findings"]}) is sees
    assert cw.get(f"/api/community/findings/{fid}/attestation").status_code == 404
    assert ck.get(f"/api/community/findings/{fid}/attestation").status_code == 200
    assert cw.get(f"/api/items/{fid}").status_code == 404 and ck.get(f"/api/items/{fid}").status_code == 200
    assert "Across bound exceeded" not in json.dumps(cw.get("/api/community/export/stix").json())
    assert "Across bound exceeded" in json.dumps(ck.get("/api/community/export/stix").json())
    assert fid not in {i["id"] for i in cw.get("/api/intel").json()["items"]}
    assert fid not in {f["id"] for f in cp.get("/api/community").json()["findings"]}


# ------------------------------------------------------------------ alerts per organization
def test_the_chain_snapshot_carries_only_this_organizations_alerts(A, local, monkeypatch):
    _, browser = local
    monkeypatch.setattr(A.S, "alerts", [{"kind": "org-address", "org": ALPHA, "title": "yours"},
                                        {"kind": "dependency-outflow", "org": BETA, "title": "theirs"},
                                        {"kind": "ioc", "title": "everyone's"}])
    response = browser.get("/api/chain")
    assert response.status_code == 200, response.text
    titles = [a["title"] for a in response.json()["alerts"]]
    assert titles == ["yours", "everyone's"]


# ------------------------------------------------------------------ publishing without a click
def test_only_the_teams_explicit_switch_publishes_without_a_click(A, orgs, monkeypatch, app_browser):
    from orrery import agent_actions

    a = orgs["Ashgrove"]
    c = app_browser(a, "acct-a")
    by = _signed_in_person(c, a)
    monkeypatch.setattr(A.S, "reanalyze", lambda *args: False)
    prof = c.get(f"/api/orgs/{a}/profile").json()["profile"]
    on = {**prof, "sharing": {**prof["sharing"], "auto_publish_green": True}}
    assert c.put(f"/api/orgs/{a}/profile", json={"profile": on}).json()["profile"]["sharing"]["auto_publish_green"] is False

    class Ctx:  # the agent's tool, asked by a member in the conversation
        S, oid, asker = A.S, a, by

    assert "error" not in agent_actions.save_profile(Ctx, on)
    assert A.S.orgs.doc(a, "profile").read()["sharing"]["auto_publish_green"] is False
    assert c.put(f"/api/orgs/{a}/profile/auto-publish", json={"auto_publish_green": "yes"}).status_code == 400
    assert c.put(f"/api/orgs/{a}/profile/auto-publish", json={"auto_publish_green": True}).json()["profile"]["sharing"][
        "auto_publish_green"] is True
    # an edit and an agent's save keep the team's choice, also when they say otherwise
    off = {**prof, "sharing": {**prof["sharing"], "auto_publish_green": False}}
    assert c.put(f"/api/orgs/{a}/profile", json={"profile": off}).json()["profile"]["sharing"]["auto_publish_green"] is True
    agent_actions.save_profile(Ctx, off)
    assert A.S.orgs.doc(a, "profile").read()["sharing"]["auto_publish_green"] is True
    # who switched the rule on is kept with it (a share it publishes is approved by this rule and this person)
    assert A.S.orgs.doc(a, "profile").read()["sharing"]["auto_publish_set"]["by"] == by
    from orrery import history

    assert [e["by"] for e in history.entries(a, "rule", "auto_publish_green")][-1] == by
    saves = [e["by"] for e in history.entries(a, "profile")]
    assert {**by, "via": "agent"} in saves and by in saves


def test_a_drill_and_a_real_alert_about_one_target_get_separate_share_drafts(A, orgs, monkeypatch):
    from orrery import first_line

    a = orgs["Ashgrove"]
    monkeypatch.setattr(A.S.sys, "health", lambda force=False: {"ok": True})
    monkeypatch.setattr(first_line, "spawn", lambda fn, *a, **k: None)  # the agent's draft: not here
    drill = first_line._start_share(a, {"kind": "alert", "target": "across", "drill": True, "title": "DRILL"})
    real = first_line._start_share(a, {"kind": "alert", "target": "across", "title": "real"})
    assert drill["id"] != real["id"]
    assert first_line._start_share(a, {"kind": "alert", "target": "across", "title": "again"})["id"] == real["id"]


# ------------------------------------------------------------------ head-to-head runs
def test_only_the_operator_starts_runs_within_the_daily_quota(A, monkeypatch, report_browser):
    from agent_backend_switch.backend import BackendChoice
    from orrery.routes import race_runs

    if A.S.trial:
        monkeypatch.setattr(A.S.sys.ports, "choice", BackendChoice("acp", "test-harness"))
    subject, status = (None, 401) if A.S.trial else ("acct-k", 403)
    payload = {"scenario": "kairos-now"}
    with closing(client(A, subject)) as member:
        assert member.post("/api/admin/race/runs", json=payload).status_code == status
    # a live run starts only from the administration API: there is no other route that starts one
    assert report_browser.post("/api/race/runs", json=payload).status_code == 405
    monkeypatch.setattr(race_runs, "RACE_RUNS_PER_DAY", 2)
    race_dir = A.STATE_DIR / "race"
    for i in range(2):
        (race_dir / f"{time.strftime('%Y%m%d-%H%M%S')}-q{i}.json").write_text("{}", encoding="utf-8")
    (race_dir / "20200101-000000-old1.json").write_text("{}", encoding="utf-8")
    try:
        r = report_browser.post("/api/admin/race/runs", json=payload)
        assert r.status_code == 429 and "quota" in r.json()["error"], r.text
        q = report_browser.get("/api/admin/race").json()["quota"]
        assert q["perDay"] == 2 and q["used"] >= 2 and q["left"] == 0
        monkeypatch.setattr(A.S, "race_busy", lambda: True)
        r = report_browser.post("/api/admin/race/runs", json=payload)
        assert r.status_code == 409 and r.json()["error"] == "a run is already in progress", r.text
    finally:
        for f in race_dir.glob("*-q*.json"):
            f.unlink()
        (race_dir / "20200101-000000-old1.json").unlink()


# ------------------------------------------------------------------ first-run dead ends
def test_an_incident_left_deciding_can_be_retried_or_resolved(A, orgs, monkeypatch, app_browser):
    S = A.S
    k = orgs["Kairos"]
    started = []
    from orrery.routes import incidents  # where the retry route looks it up

    monkeypatch.setattr(incidents, "_respond", lambda oid, iid: started.append(iid))
    S.orgs.doc(k, "incidents").write({"items": [
        {"id": "i1", "ts": time.time(), "event": {"title": "t"}, "status": "analyzing", "plan": None},
        {"id": "i2", "ts": time.time(), "event": {"title": "t2"}, "status": "error", "plan": None, "error": "boom"}]})
    c = app_browser(k, "acct-k")
    d = c.get(f"/api/orgs/{k}/incidents").json()
    assert {x["id"]: x["status"] for x in d["items"]} == {"i1": "error", "i2": "error"}  # no one decides i1 any more
    i1 = next(x for x in d["items"] if x["id"] == "i1")
    assert "server stopped" in i1["error"] and i1["retry"]["attempt"] == 2  # decided again by itself, and says when
    assert d["drills"]["hot-wallet"]["name"] == "Hot-wallet transfer" and d["drills"]["hot-wallet"]["title"]
    r = c.post(f"/api/orgs/{k}/incidents/i1/retry")
    assert r.status_code == 200 and r.json()["status"] == "analyzing"
    deadline = time.time() + 5
    while not started and time.time() < deadline:
        time.sleep(0.05)
    assert started == ["i1"]
    assert c.post(f"/api/orgs/{k}/incidents/i1/retry").status_code == 409  # being decided now
    assert c.post(f"/api/orgs/{k}/incidents/i2/resolve").json()["status"] == "resolved"
    assert c.post(f"/api/orgs/{k}/incidents/i2/retry").status_code == 409


def test_a_conversation_left_running_does_not_block_and_the_provider_side_has_one(A, orgs, app_browser):
    from orrery.conversations import Conversations

    S = A.S
    w = orgs["Watcher"]  # no provider role
    c = app_browser(w, "acct-w")
    subject = _signed_in_person(c, w)["sub"]
    own = Conversations(S.orgs.doc(w, "conversations", {}), subject, "org")
    cid = own.create()["id"]
    own.file(cid).write({"turns": [{"id": "t1", "question": "q", "status": "running"}]})
    response = c.get(f"/api/chat?key=org:{w}&conversation={cid}")
    assert response.status_code == 200, response.text
    r = response.json()
    assert r["running"] is False and r["turns"][0]["status"] == "error"
    assert c.get(f"/api/chat?key=verifier:org-{w}").status_code == 200


def test_stop_stays_available_when_the_backend_cannot_stop_the_answer(A, orgs, monkeypatch, app_browser):
    """Show the cancellation result and keep Stop available if the backend did not stop the run."""

    S, w = A.S, orgs["Watcher"]
    c = app_browser(w, "acct-w")
    cid = c.get(f"/api/chat?key=org:{w}").json()["conversation"]["id"]
    from agent_backend_switch.outcomes import CancelAnswer

    for answer, expected in ((CancelAnswer("stop-task", "canceled", "canceled"),
                              {"stopped": True, "pending": False, "state": "canceled", "task_id": "stop-task"}),
                             (CancelAnswer("stop-task", "completed", "already completed"),
                              {"stopped": False, "pending": False, "state": "completed", "task_id": "stop-task",
                               "reason": "the answer had ended already"}),
                             (CancelAnswer("stop-task", "input_required",
                                           "the paused run could not be stopped, it still waits"),
                              {"stopped": False, "pending": True, "failed": True, "state": "input_required",
                               "task_id": "stop-task", "reason": "The answer did not stop: the paused run could "
                               "not be stopped, it still waits. Press Stop again."})):
        monkeypatch.setitem(S.running, f"chat:org:{w}:{cid}", SimpleNamespace(stop=lambda a=answer: a))
        assert c.post("/api/chat/stop", json={"key": f"org:{w}"}).json() == expected
        monkeypatch.setitem(S.running, f"analysis:{w}", SimpleNamespace(
            stop=lambda a=answer: a, stop_pending=answer.state not in {"canceled", "completed", "failed", "rejected"},
            task_id=answer.task_id, context_id=None))
        assert c.post(f"/api/orgs/{w}/analyze/stop").json() == {
            k: (v.replace("the answer", "the analysis").replace("The answer", "The analysis")
                if isinstance(v, str) else v) for k, v in expected.items()}


def test_the_analysis_job_and_its_error_are_shown(A, local):
    S = A.S
    _, browser = local
    k = ALPHA
    S.jobs[k], S.job_errors[k] = "error", "RuntimeError: no readable files uploaded"
    try:
        b = browser.get(f"/api/orgs/{k}").json()
        assert b["job"] == "error" and "no readable files" in b["jobError"]
    finally:
        S.jobs.pop(k, None)
        S.job_errors.pop(k, None)


def test_the_standards_map_downloads_and_leads_to_each_organizations_own_records(A, orgs, app_browser):
    k, a, p = orgs["Kairos"], orgs["Ashgrove"], orgs["Pellridge"]
    c, other = app_browser(k, "acct-k"), app_browser(p, "acct-p")
    md = c.get("/api/standards/export?format=md")
    assert md.status_code == 200 and md.headers["content-type"].startswith("text/markdown")
    assert "Information requirements and their shared need" in md.text and "attachment" in md.headers["content-disposition"]
    assert len(c.get("/api/standards/export?format=json").json()["rows"]) == len(c.get("/api/standards").json()["map"])
    assert c.get("/api/standards/export?format=xml").status_code == 400
    # an organization's own records, to that organization only
    assert other.get(f"/api/orgs/{k}/standards").status_code == 403
    for oid, browser in ((k, c), (p, other)):
        y = browser.get(f"/api/orgs/{oid}/standards").json()["yours"]
        asked = any(d.get("from") == oid for n in A.S.community.read()["needs"] for d in n.get("requesters") or [])
        assert [x["id"] for x in y.get("requirements", [])] == (["CP:across"] if asked else [])
        assert k not in json.dumps(y) or oid == k  # who else holds a requirement is a count, never a name
    reg = app_browser(a, "acct-a").get(f"/api/orgs/{a}/standards").json()["yours"]["register"]
    assert reg[0]["kind"] == "tab" and ("mode", "share") in [(x["kind"], x["id"]) for x in reg]


# ------------------------------------------------------------------ who receives what, by TLP
@pytest.fixture(scope="module")
def chain_orgs(A):
    """Around Chainlink: Quillon asks about it, Ostrava provides for it, Bystander depends on it without asking,
    Outsider has nothing to do with it."""
    S = A.S
    out = {name: make_org(A, name, sub) for name, sub in
           (("Quillon", "acct-q"), ("Ostrava", "acct-os"), ("Bystander", "acct-b"), ("Outsider", "acct-x"))}
    for name, target in (("Quillon", "chainlink"), ("Bystander", "chainlink"), ("Outsider", "lido")):
        S.orgs.doc(out[name], "org").write({"components": [{"id": "c", "depends_on": [target]}]})
    S.orgs.doc(out["Quillon"], "triage").write({"assessments": [], "chokepoints": [
        {"id": "CP:link", "target": "chainlink", "title": "Chainlink — feed failure", "question": "How stale?",
         "exposures": [], "evidence_needed": ["heartbeat"]},
        {"id": "CP:link2", "target": "chainlink", "title": "Chainlink — operator set", "question": "Who signs?",
         "exposures": [], "evidence_needed": ["operators"]}],
        "requests": [{"target": "chainlink", "title": "Chainlink feed staleness", "question": "q",
                      "public_question": "How stale can the feed get?", "evidence_needed": ["heartbeat"]}]})
    S.community.update(lambda d: d["verifiers"].append({"id": f"org-{out['Ostrava']}", "name": "Ostrava", "org": out["Ostrava"],
                                                        "modules": [{"target": "chainlink", "name": "Feeds"}]}))
    return out


def _policy_shares(S):
    """Return the record keys granted by the fixture audience policy."""
    return lambda oid, key: any(f"organization:{oid}" in (r.audience or []) for r in S.member_records() if r.key == key)


def _need_record(S, nid: str):
    return next(x for x in S.member_records() if any(i.id == f"NEED:{nid}" for i in x.items))


def test_a_need_disclosed_amber_reaches_only_the_organizations_it_concerns(A, chain_orgs, monkeypatch, app_browser):
    S = A.S
    members = ("acct-q", "acct-os", "acct-b", "acct-x")
    browsers = {subject: app_browser(ACCOUNTS[subject], subject) for subject in members}
    q = chain_orgs["Quillon"]
    before = S.community.read()
    bad = browsers["acct-q"].post(f"/api/orgs/{q}/disclose", json={"chokepoint_id": "CP:link", "tlp": "WHITE"})
    assert bad.status_code == 400 and S.community.read() == before  # refused before anything is stored
    r = disclose_need(browsers["acct-q"], q, chokepoint_id="CP:link", tlp="amber")
    assert r.status_code == 200, r.text
    need = r.json()["need"]
    assert need["tlp"] == "AMBER" and need["requesters"][0]["tlp"] == "AMBER"
    rec = _need_record(S, need["id"])
    assert rec.key != "commons-needs" and rec.tlp == "AMBER"
    # who asked, the provider, who depends on it
    assert set(rec.audience) == {principal(x) for x in ("acct-q", "acct-os", "acct-b")}
    if S.trial:
        monkeypatch.setattr(S.provisioner, "commons", "trial-amber-need")
        monkeypatch.setattr(S.provisioner, "last", None)
        report = S.provisioner.sync([rec], [principal(sub) for sub in members])
        assert not report.errors
    else:
        monkeypatch.setattr(S, "shared_with", _policy_shares(S))
    for sub, sees in (("acct-q", True), ("acct-os", True), ("acct-b", True), ("acct-x", False)):
        ids = {n["id"] for n in browsers[sub].get("/api/community").json()["needs"]}
        assert (need["id"] in ids) is sees, sub
    os_ = chain_orgs["Ostrava"]
    tasks = browsers["acct-os"].get(f"/api/verifiers/org-{os_}").json()["tasks"]
    assert need["id"] in {t["need"]["id"] for t in tasks}  # the provider it asks can answer it
    assert need["title"] not in json.dumps(browsers["acct-x"].get("/api/community/export/stix").json())



def test_automatic_and_retained_need_drafts_require_the_providers_current_access(A, monkeypatch, app_browser):
    from orrery import agent_actions, first_line
    from orrery.routes import sharing

    S = A.S
    stamp = time.time_ns()
    target, nid = f"restricted-{stamp}", f"need-{stamp}"
    asker = make_org(A, f"Asker {stamp}")
    allowed = make_org(A, f"Allowed {stamp}", f"allowed-{stamp}")
    excluded = make_org(A, f"Excluded {stamp}", f"excluded-{stamp}")
    profile = {"operates": [{"target": target, "name": "Restricted feed"}]}
    n = {"id": nid, "target": target, "title": "Restricted feed", "status": "open", "tlp": "RED",
         "question": "a restricted question", "evidence_needed": ["a restricted source"],
         "requesters": [{"from": asker, "tlp": "RED"}]}
    readers = {allowed}
    monkeypatch.setattr(S, "shared_with", lambda oid, _key: oid in readers)
    monkeypatch.setattr(S, "request_sync", lambda: None)
    monkeypatch.setattr(first_line, "_waits_for_platform", lambda oid, *, force=False: None)
    drafted = []
    monkeypatch.setattr(first_line, "_draft_share", lambda oid, it: drafted.append((oid, it["trigger"]["need"])))
    for oid in (allowed, excluded):
        S.orgs.doc(oid, "profile").write(profile)
        first_line._sync_provider(oid, profile)
    S.community.update(lambda d: d["needs"].append(n))

    first_line._on_need(n, requester=asker)
    assert drafted == [(allowed, nid)]
    co = app_browser(allowed, f"allowed-{stamp}")
    [visible] = co.get(f"/api/orgs/{allowed}/shares").json()["items"]
    assert visible["trigger"]["question"] == n["question"]

    # Registering after disclosure follows the same access decision.
    late = make_org(A, f"Late {stamp}", f"late-{stamp}")
    S.orgs.doc(late, "profile").write(profile)
    first_line._sync_provider(late, profile)
    assert drafted == [(allowed, nid)]

    # A retained draft becomes hidden and cannot be previewed or resumed after access is withdrawn.
    sid = visible["id"]
    path = f"/api/orgs/{allowed}/shares/{sid}"
    first_line._share_update(allowed, sid, status="ready", draft={"title": n["question"], "tlp": "RED"})
    monkeypatch.setattr(sharing, "share_outgoing", lambda _oid, item: item["draft"])
    assert co.get(f"{path}/outgoing").status_code == 200
    readers.clear()
    assert co.get(f"/api/orgs/{allowed}/shares").json()["items"] == []
    assert co.get(f"{path}/outgoing").status_code == 404
    assert co.post(f"{path}/dismiss").status_code == 404
    assert agent_actions.shares(SimpleNamespace(oid=allowed)) == {"drafts": []}
    first_line._share_update(allowed, sid, status="drafting")
    first_line._resume_shares(allowed)
    assert drafted == [(allowed, nid)]
    assert first_line._shares(allowed).read()["items"][0]["status"] == "waiting"

    # Publishing the need saves an offer for an eligible provider.
    readers.add(late)
    monkeypatch.setattr(S, "work_stopped", lambda _oid: False)
    first_line.retry_need_offers()
    first_line.retry_need_offers()
    assert drafted == [(allowed, nid), (late, nid)]
    excluded_browser = app_browser(excluded, f"excluded-{stamp}")
    assert excluded_browser.get(f"/api/orgs/{excluded}/shares").json()["items"] == []

    # Publishing rechecks access after preparing the outgoing text.
    [late_draft] = first_line._shares(late).read()["items"]
    first_line._share_update(late, late_draft["id"], status="ready", draft={"title": "Answer", "tlp": "RED"})
    result_keys = ("title", "summary", "scope", "impact", "what_stopped_it", "remedy",
                   "indicators", "share", "commitments")

    def lose_access(_oid, _item):
        readers.remove(late)
        return {"view": dict.fromkeys(result_keys, ""), "digest": "approval", "tlp": "RED"}

    monkeypatch.setattr(first_line, "share_outgoing", lose_access)
    before = S.community.read()["findings"]
    response = app_browser(late, f"late-{stamp}").post(
        f"/api/orgs/{late}/shares/{late_draft['id']}/publish", json={"digest": "approval"})
    assert response.status_code == 404
    assert S.community.read()["findings"] == before

def test_a_red_need_reaches_only_its_askers_and_providers_and_its_answer_is_no_looser(
        A, chain_orgs, monkeypatch, app_browser):
    from orrery import first_line

    S = A.S
    q, os_ = chain_orgs["Quillon"], chain_orgs["Ostrava"]
    monkeypatch.setattr(first_line.S, "reanalyze", lambda oid, note: False)
    monkeypatch.setattr(first_line, "_open_incident", lambda oid, ev: None)
    asker, co = app_browser(q, "acct-q"), app_browser(os_, "acct-os")
    disclosed = disclose_need(asker, q, chokepoint_id="CP:link2", tlp="TLP:RED")
    assert disclosed.status_code == 200, disclosed.text
    need = disclosed.json()["need"]
    # not Bystander, which only depends on it
    record = _need_record(S, need["id"])
    members = [principal("acct-q"), principal("acct-os")]
    assert set(record.audience) == set(members)
    if S.trial:
        monkeypatch.setattr(S.provisioner, "commons", "trial-red-need")
        monkeypatch.setattr(S.provisioner, "last", None)
        report = S.provisioner.sync([record], members + [principal("acct-b")])
        assert not report.errors
    bad = co.post("/api/community/findings", json={"verifier_id": f"org-{os_}", "need_id": need["id"], "tlp": "AMBER-ish"})
    assert bad.status_code == 400
    r = co.post("/api/community/findings", json={
        "verifier_id": f"org-{os_}", "need_id": need["id"], "result": "partial", "title": "Operator set", "summary": "s",
        "tlp": "GREEN", "evidence": ["ops/signers.md:12 - the signer list", "https://status.example/feeds"]})
    assert r.status_code == 200, r.text
    f = r.json()["finding"]
    assert f["tlp"] == "RED"  # a result is at least as restricted as the need it answers
    assert f["evidence"] == ["https://status.example/feeds"]  # the provider's file and line are not published
    assert f["disclosure"]["private_references"] == 1 and "signers.md:12" not in json.dumps(f)


def test_the_team_changes_a_drafts_tlp_before_approving_and_only_to_a_tlp_2_label(A, chain_orgs, app_browser):
    q = chain_orgs["Quillon"]
    A.S.orgs.doc(q, "shares").write({"items": [
        {"id": "s1", "status": "ready", "trigger": {"kind": "incident"}, "draft": {"title": "t", "tlp": "GREEN"}},
        {"id": "s2", "status": "published", "trigger": {"kind": "incident"}, "draft": {"title": "t", "tlp": "GREEN"}}]})
    c = app_browser(q, "acct-q")
    by = _signed_in_person(c, q)
    assert c.put(f"/api/orgs/{q}/shares/s1", json={"tlp": "WHITE"}).status_code == 400
    assert c.put(f"/api/orgs/{q}/shares/s1", json={}).status_code == 400
    r = c.put(f"/api/orgs/{q}/shares/s1", json={"tlp": "amber+strict"})
    assert r.status_code == 200, r.text
    # set by the signed-in person, as the session holds them, never a name the screen sends
    d = r.json()["draft"]
    assert d["tlp"] == "AMBER+STRICT" and d["tlp_set"]["by"] == by
    assert c.put(f"/api/orgs/{q}/shares/s2", json={"tlp": "RED"}).status_code == 409  # already published
    assert c.put(f"/api/orgs/{q}/shares/nope", json={"tlp": "RED"}).status_code == 404
    outsider = app_browser(chain_orgs["Outsider"], "acct-x")
    assert outsider.put(f"/api/orgs/{q}/shares/s1", json={"tlp": "CLEAR"}).status_code == 403


def test_an_uploaded_report_with_a_tlp_that_is_not_a_label_is_refused(report_browser):
    r = report_browser.post(
        "/api/intel/reports", files={"file": ("r.txt", b"some report")}, data={"publisher": "x", "tlp": "WHITE"})
    assert r.status_code == 400


@pytest.mark.parametrize("page,why", [
    (b"<html><body>" + b"<div>" * 300 + b"Exploited." + b"</div>" * 300 + b"</body></html>", "cannot be read whole"),
    (b'<html><head><meta charset="iso-2022-kr"></head><body><p>Exploited.</p></body></html>', "iso-2022-kr")],
    ids=["nested too deep", "charset browsers refuse"])
def test_an_uploaded_report_that_cannot_be_read_is_refused_and_says_why(report_browser, page, why):
    """A threat report whose HTML the reader refuses (markup nested deeper than it reads whole, a charset browsers
    refuse) is answered 400 with the reader's reason, which says to add a text version instead."""
    r = report_browser.post(
        "/api/intel/reports", files={"file": ("report.html", page)}, data={"publisher": "x", "tlp": "GREEN"})
    assert r.status_code == 400, r.text
    assert "report.html" in r.json()["detail"] and why in r.json()["detail"]
    assert "add a text version instead" in r.json()["detail"]


@pytest.fixture
def chain_case_browsers(A, tmp_path, monkeypatch):
    from contextlib import ExitStack

    from test_need_visibility import _trial_browsers

    with ExitStack() as cleanup:
        def open_for(*members):
            if A.S.trial:
                first, second, *others = (oid for oid, _ in members)
                return _trial_browsers(A, first, second, tmp_path, monkeypatch, cleanup, others=others)
            return [cleanup.enter_context(closing(client(A, sub, org=oid))) for oid, sub in members]

        yield open_for


def test_an_address_in_a_need_to_know_record_alerts_only_its_audience(A, chain_orgs, monkeypatch, chain_case_browsers):
    import asyncio

    from risk_triage.model import Item, Provenance

    from orrery import watch

    S = A.S
    members = [(chain_orgs[name], sub) for name, sub in (("Quillon", "acct-q"), ("Bystander", "acct-b"),
                                                       ("Outsider", "acct-x"), ("Ostrava", "acct-os"))]
    browsers = chain_case_browsers(*members)
    addr = "0x" + "c1" * 20
    it = Item(id="RPT:amber-feeds", kind="report", title="Feed operator compromise", summary="s", targets=["chainlink"],
              addresses=[addr], provenance=Provenance("upload", "x", None, "2026-10-08T00:00:00Z", "h", tlp="AMBER"))
    S.intel.add(it)
    try:
        watch.list_ioc(it)
        assert addr not in S.monitor.ioc and watch.RESTRICTED_IOC[addr] == it.id  # flows are not marked for everyone
        monkeypatch.setattr(S, "alerts", [])
        flow = {"tx": "0x1", "src": "a", "dst": "b", "usd": 10.0, "from": addr, "to": "0x" + "d2" * 20, "asset": "USDC"}
        asyncio.run(watch.flow_hook({"number": 1}, [flow]))
        (alert,) = [a for a in S.alerts if a.get("record") == it.id]
        assert alert["tlp"] == "AMBER"
        for (oid, _), browser, sees in zip(members, browsers, (True, True, False, False), strict=True):
            response = browser.get("/api/chain")
            assert response.status_code == 200, response.text
            titles = [a["title"] for a in response.json()["alerts"]]
            assert any("Feed operator compromise" in t for t in titles) is sees, oid
    finally:
        S.intel.items.pop(it.id, None)
        watch.RESTRICTED_IOC.pop(addr, None)


def test_advisories_fetched_for_an_organization_stay_with_it(A, chain_orgs, monkeypatch, chain_case_browsers):
    from risk_triage.model import Item, Provenance

    S = A.S
    q = chain_orgs["Quillon"]
    member, outsider = chain_case_browsers((q, "acct-q"), (chain_orgs["Outsider"], "acct-x"))
    if not S.trial:
        monkeypatch.setattr(S.sys, "upload", lambda *a, **k: {"record_key": "k"})
    original = S.orgs.meta(q).read()
    manifest = b'{"dependencies": {"left-pad": "1.0.0"}}'
    response = member.post(f"/api/orgs/{q}/files", files={"files": ("package.json", manifest, "application/json")},
                           data={"paths": json.dumps(["app/package.json"])})
    assert response.status_code == 200 and response.json()["added"] == ["app/package.json"], response.text
    adv = Item(id="GHSA-test-0001", kind="advisory", title="left-pad", summary="s",
               packages=[{"ecosystem": "npm", "name": "left-pad", "ranges": [], "versions": ["1.0.0"]}],
               provenance=Provenance("advisory-db", "OSV.dev (npm)", "https://osv.dev/vulnerability/GHSA-test-0001",
                                     "2026-10-08T00:00:00Z", "h"))
    S.intel.add(adv)
    try:
        assert adv.id not in {i.id for r in S.shared_records() for i in r.items}  # not in the commons
        from orrery import access
        from orrery.identity import CURRENT

        for browser, sub, sees in ((member, "acct-q", True), (outsider, "acct-x", False)):
            actor = None
            if S.trial:
                session = S.sessions.get(browser.cookies.get(S.cookies.name(access.COOKIE)))
                assert session is not None and principal(sub) == f"organization:{session['org']}"
                actor = S.sys.person(session)
            current = CURRENT.set(actor)
            try:
                advisories = S.own_advisories(principal(sub))
                if sees:
                    assert adv.id in {item.id for item in advisories}
                else:
                    assert advisories == []
            finally:
                CURRENT.reset(current)
        response = member.get(f"/api/items/{adv.id}")
        assert response.status_code == 200 and response.json()["id"] == adv.id, response.text
        assert outsider.get(f"/api/items/{adv.id}").status_code == 404  # nothing says who runs what
    finally:
        S.intel.items.pop(adv.id, None)
        S.orgs.meta(q).write(original)


def test_the_profile_says_what_it_publishes_to_every_member(A, local, monkeypatch):
    from fastapi.testclient import TestClient

    from orrery import access

    state, browser = local
    monkeypatch.setattr(A.S, "actor", state.actor)
    state.orgs.ensure(ALPHA, "Ashgrove")
    if isinstance(A.S.sessions, access.TrialSessions):
        monkeypatch.setitem(A.S.sessions.organizations, ALPHA, {"alias": ALPHA, "name": "Ashgrove"})
    state.orgs.doc(ALPHA, "profile").write({"summary": "", "operates": [{"target": "across", "name": "Across harness"}],
                                            "sharing": {"auto_publish_green": False}})
    response = browser.get(f"/api/orgs/{ALPHA}/profile")
    assert response.status_code == 200, response.text
    d = response.json()["directory"]
    assert d["tlp"] == "GREEN" and d["published"] and d["name"] == "Ashgrove"
    assert [m["target"] for m in d["modules"]] == ["across"]
    with (
        closing(TestClient(A.app, base_url="http://127.0.0.1", client=("127.0.0.1", 50000))) as other,
        grant_free_browser(A, other, BETA, monkeypatch),
    ):
        assert other.get(f"/api/orgs/{BETA}/profile").json()["directory"]["published"] is False


# ------------------------------------------------------------------ what leaves the organization
LUMEN_OWN = "0x" + "4e" * 20


@pytest.fixture(scope="module")
def lumen(A):
    """Lumen: an organization with files, components, an own address and a confidential term."""
    S = A.S
    oid = make_org(A, "Lumen", "acct-l")
    S.orgs.doc(oid, "org").write({"components": [{"id": "relay-keeper", "name": "Relay keeper", "addresses": [LUMEN_OWN],
                                                  "depends_on": ["base"]}]})
    S.orgs.doc(oid, "profile").write({"summary": "", "sharing": {"confidential_terms": ["Project Kestrel"]}})
    S.orgs.doc(oid, "controls").write({"controls": [{"id": "revoke", "name": "Revoke the keeper", "steps": [
        {"where": "vault-db.corp", "as": "keeper-signer role", "do": "revoke"}]}]})
    real_upload = S.sys.upload
    S.sys.upload = lambda *a, **k: {"record_key": "k"}
    try:
        S.orgs.add_files(oid, [("ops/keeper.md", b"keeper runs on vault-db.corp as keeper-signer; ops@lumen.example\n"),
                               ("infra/docker-compose.yml", b"services:\n  relay-keeper:\n    image: x\n")])
    finally:
        S.sys.upload = real_upload
    return oid


def _ready_share(A, oid: str, sid: str, tlp: str = "GREEN") -> None:
    A.S.orgs.doc(oid, "shares").write({"items": [{"id": sid, "status": "ready", "trigger": {"kind": "incident"}, "draft": {
        "kind": "incident-report", "title": "Relay keeper drained (Project Kestrel)", "target": "base", "tlp": tlp,
        "result": "observed", "audience": "everyone",
        "summary": f"relay-keeper on vault-db.corp signed as keeper-signer; {LUMEN_OWN} lost funds. See ops/keeper.md:1.",
        "remedy": "Block 0x" + "ab" * 20, "evidence": ["ops/keeper.md:1 - the keeper host"],
        "indicators": [{"type": "address", "value": "0x" + "ab" * 20, "note": "attacker"}],
        "share": [{"what": "attacker address", "answers": "everyone"}], "keep_private": [{"what": "amounts", "why": "no"}]}}]})


from test_conversations import conversation_browser as sharing_browser  # noqa: E402,F401


@pytest.fixture
def preview_browser(A, monkeypatch, sharing_browser):
    """Publish to an isolated Records owner when using the local trial."""
    if A.S.trial:
        from orrery import first_line

        monkeypatch.setenv("ORRERY_COMMONS_SUBJECT", "app-share-previews-test")
        monkeypatch.setattr(A.S.provisioner, "last", None)
        monkeypatch.setattr(A.S, "request_sync", A.S._sync_once)
        monkeypatch.setattr(A.S, "triage_item", lambda *a, **kw: False)
        monkeypatch.setattr(first_line, "_open_incident", lambda *a, **kw: None)
    return sharing_browser


@pytest.fixture
def preview_workspace(A, request, preview_browser):
    """The trial owns its uploaded files and leaves the deployment's Lumen fixture available."""
    if not A.S.trial:
        oid = request.getfixturevalue("lumen")
        browser = preview_browser(oid, "acct-l")
        return SimpleNamespace(oid=oid, browser=browser, by=_signed_in_person(browser, oid))

    import hashlib

    stamp = hashlib.sha256(request.node.name.encode()).hexdigest()[:8]
    oid = make_org(A, f"Preview {stamp}")
    browser = preview_browser(oid, "local-trial-user")
    S = A.S
    S.orgs.doc(oid, "org").write({"components": [{"id": "relay-keeper", "name": "Relay keeper", "addresses": [LUMEN_OWN],
                                                  "depends_on": ["base"]}]})
    S.orgs.doc(oid, "profile").write({"summary": "", "sharing": {"confidential_terms": ["Project Kestrel"]}})
    S.orgs.doc(oid, "controls").write({"controls": [{"id": "revoke", "name": "Revoke the keeper", "steps": [
        {"where": "vault-db.corp", "as": "keeper-signer role", "do": "revoke"}]}]})
    files = [("ops/keeper.md", b"keeper runs on vault-db.corp as keeper-signer; ops@lumen.example\n"),
             ("infra/docker-compose.yml", b"services:\n  relay-keeper:\n    image: x\n")]
    paths = [path for path, _ in files]
    uploaded = browser.post(f"/api/orgs/{oid}/files", data={"paths": json.dumps(paths)},
                            files=[("files", (Path(path).name, data)) for path, data in files])
    assert uploaded.status_code == 200 and uploaded.json()["added"] == paths, uploaded.text
    return SimpleNamespace(oid=oid, browser=browser, by={"sub": "local-trial-user", "name": "Local trial user"})


def _preview_record(S, item_id):
    record = next(rec for rec in S.member_records() if any(item.id == item_id for item in rec.items))
    stored = S.sys.ports.records.get(S.provisioner.trial_owner, f"{record.key}--data")
    return next(item for item in json.loads(stored.content)["items"] if item["id"] == item_id)


def _preview_report_summary(view):
    return f"{view['summary']}\nWhat others can do: {view['remedy']}"


def test_the_team_sees_what_will_actually_be_shared_and_that_is_what_is_published(
        A, preview_workspace, preview_browser, monkeypatch):
    from orrery import first_line

    lumen, c, by = preview_workspace.oid, preview_workspace.browser, preview_workspace.by
    monkeypatch.setattr(first_line.S, "reanalyze", lambda oid, note: False)
    _ready_share(A, lumen, "p1")
    if A.S.trial:
        outside = preview_browser(make_org(A, "Outside preview"), "local-trial-user")
        engine, note = "the trial's provider", "Prepared on this computer by the local trial's provider: "
    else:
        outside = client(A, "acct-x")
        engine = A.S.platform_name
        note = f"{engine} prepared it: "
    o = c.get(f"/api/orgs/{lumen}/shares/p1/outgoing").json()
    # who prepared it, in words a member reads: never the request Orrery made
    assert o["tlp"] == "GREEN" and o["engine"] == engine and o["note"].startswith(note)
    assert "/v1/" not in o["note"]
    text = json.dumps(o["view"])
    for internal in ("relay-keeper", "Relay keeper", "Project Kestrel", "vault-db.corp", "keeper-signer", LUMEN_OWN,
                     "ops/keeper.md"):
        assert internal not in text, internal
    assert "0x" + "ab" * 20 in text  # the attacker's address is what others need
    assert {r["value"] for r in o["replacements"]} >= {"relay-keeper", "Project Kestrel", "vault-db.corp", LUMEN_OWN}
    assert outside.get(f"/api/orgs/{lumen}/shares/p1/outgoing").status_code == 403  # another's draft

    # the preview the team saw is what is published: after a change, the approval of the old preview is refused
    c.put(f"/api/orgs/{lumen}/shares/p1", json={"keep": ["relay-keeper"]})
    assert c.post(f"/api/orgs/{lumen}/shares/p1/publish", json={"digest": o["digest"]}).status_code == 409
    o2 = c.get(f"/api/orgs/{lumen}/shares/p1/outgoing").json()
    assert "relay-keeper" in json.dumps(o2["view"]) and "Project Kestrel" not in json.dumps(o2["view"])  # kept on purpose
    r = c.post(f"/api/orgs/{lumen}/shares/p1/publish", json={"digest": o2["digest"]})
    assert r.status_code == 200, r.text
    rep = next(x for x in A.S.community.read()["reports"] if x["id"] == r.json()["report"])
    assert rep["title"] == o2["view"]["title"] and "vault-db.corp" not in json.dumps(rep) and LUMEN_OWN not in json.dumps(rep)
    assert rep["disclosure"]["commitments"] and all(
        "[[FILE:" in x["path"] for x in rep["disclosure"]["commitments"])
    if A.S.trial:
        published = _preview_record(A.S, rep["id"])
        assert (published["title"], published["summary"]) == (o2["view"]["title"], _preview_report_summary(o2["view"]))
        assert "vault-db.corp" not in json.dumps(published)
    # what was replaced stays with the organization
    item = A.S.orgs.doc(lumen, "shares").read()["items"][0]
    assert item["status"] == "published" and {x["value"] for x in item["published"]["replaced"]} >= {"vault-db.corp"}
    # approved by the signed-in person, kept with the draft and in the history, not in what was published
    from orrery import history

    assert item["published"]["approved_by"] == by and by["sub"] not in json.dumps(rep)
    assert [(e["event"], e["by"]["sub"]) for e in history.entries(lumen, "share", "p1")][-2:] == [
        ("kept as written", by["sub"]), ("published", by["sub"])]


def test_a_share_is_published_by_a_person_or_by_the_rule_the_team_set_never_by_a_name(A, preview_workspace, monkeypatch):
    from orrery import access, first_line, history
    from orrery.identity import CURRENT

    lumen, by = preview_workspace.oid, preview_workspace.by
    monkeypatch.setattr(first_line.S, "reanalyze", lambda oid, note: False)
    _ready_share(A, lumen, "p4")
    with pytest.raises(TypeError):  # "the team" is no one
        first_line._publish_share(lumen, "p4", "the team")
    rule = {"rule": "auto_publish_green", "set_by": by, "set_at": "2026-10-15T00:00:00Z"}
    if A.S.trial:
        # The app's rule runs in the context of the browser's verified workspace actor.
        sid = preview_workspace.browser.cookies.get(A.S.cookies.name(access.COOKIE))
        actor = A.S.sys.person(A.S.sessions.get(sid))
        token = CURRENT.set(actor)
        try:
            published = first_line._publish_share(lumen, "p4", rule)
        finally:
            CURRENT.reset(token)
    else:
        published = first_line._publish_share(lumen, "p4", rule)
    item = next(x for x in A.S.orgs.doc(lumen, "shares").read()["items"] if x["id"] == "p4")
    assert item["published"]["approved_by"] == rule and history.entries(lumen, "share", "p4")[-1]["by"] == rule
    if A.S.trial:
        assert _preview_record(A.S, published["report"])["id"] == published["report"]


def test_amber_keeps_the_organizations_own_address_for_those_it_concerns(A, preview_workspace):
    lumen = preview_workspace.oid
    _ready_share(A, lumen, "p2", tlp="AMBER")
    o = preview_workspace.browser.get(f"/api/orgs/{lumen}/shares/p2/outgoing").json()
    assert LUMEN_OWN in o["view"]["summary"] and "vault-db.corp" not in o["view"]["summary"]


def test_a_providers_result_is_replaced_before_it_is_stored(A, chain_orgs, preview_browser, monkeypatch):
    from orrery import first_line

    S = A.S
    os_ = chain_orgs["Ostrava"]
    monkeypatch.setattr(first_line.S, "reanalyze", lambda oid, note: False)
    S.orgs.doc(os_, "org").write({"components": [{"id": "feed-relayer-7", "name": "Feed relayer", "addresses": []}]})
    need = {"id": "n-chainlink-heartbeat", "target": "chainlink", "title": "Heartbeat", "question": "How late?",
            "status": "open", "requesters": [{"from": chain_orgs["Quillon"], "role": "institution"}]}
    S.community.update(lambda d: d["needs"].append(need))
    r = preview_browser(os_, "acct-os").post("/api/community/findings", json={
        "verifier_id": f"org-{os_}", "need_id": need["id"], "result": "partial", "title": "Heartbeat",
        "summary": "feed-relayer-7 lags 3 minutes; ask oncall@ostrava.example", "tlp": "GREEN"})
    assert r.status_code == 200, r.text
    f = r.json()["finding"]
    assert "feed-relayer-7" not in f["summary"] and "oncall@ostrava.example" not in f["summary"] and f["pseudonymized"] == 2
    assert {x["value"] for x in r.json()["replaced"]} == {"feed-relayer-7", "oncall@ostrava.example"}
    stored = next(x for x in S.community.read()["findings"] if x["id"] == f["id"])
    assert "feed-relayer-7" not in json.dumps(stored)
    if S.trial:
        published = _preview_record(S, f["id"])
        assert "feed-relayer-7" not in published["summary"] and "oncall@ostrava.example" not in published["summary"]


@pytest.fixture
def profile_case_browser(A, request, tmp_path, monkeypatch):
    from contextlib import ExitStack

    from test_need_visibility import _trial_browsers

    if not A.S.trial:
        oid = request.getfixturevalue("lumen")
        with closing(client(A, "acct-l")) as browser:
            yield oid, browser
        return

    S = A.S
    oid = make_org(A, f"Lumen profile {tmp_path.name}")
    S.orgs.doc(oid, "org").write({"components": [
        {"id": "relay-keeper", "name": "Relay keeper", "addresses": [LUMEN_OWN], "depends_on": ["base"]}]})
    S.orgs.doc(oid, "profile").write({"summary": "", "sharing": {"confidential_terms": ["Project Kestrel"]}})
    S.orgs.doc(oid, "controls").write({"controls": [
        {"id": "revoke", "name": "Revoke the keeper", "steps": [{"where": "vault-db.corp", "do": "revoke"}]}]})
    with ExitStack() as cleanup:
        browser, = _trial_browsers(A, oid, None, tmp_path, monkeypatch, cleanup)
        uploaded = browser.post(f"/api/orgs/{oid}/files",
                                files={"files": ("keeper.md", b"The keeper runs on vault-db.corp.", "text/markdown")})
        assert uploaded.status_code == 200 and uploaded.json()["added"] == ["keeper.md"], uploaded.text
        yield oid, browser


def test_the_profile_lists_what_is_replaced_and_a_drafted_profile_keeps_the_teams_terms(
    A, profile_case_browser, monkeypatch,
):
    from orrery import profile as prof
    from orrery.routes import profile as profile_routes

    lumen, browser = profile_case_browser
    path = f"/api/orgs/{lumen}/profile"
    response = browser.get(path)
    assert response.status_code == 200, response.text
    replaced = {x["value"]: x["type"] for x in response.json()["replaced_in_shares"]}
    assert replaced["Project Kestrel"] == "TERM"
    assert replaced["vault-db.corp"] == "HOST"
    assert replaced[LUMEN_OWN] == "ADDRESS"

    monkeypatch.setitem(A.S.jobs, f"profile:{lumen}", None)
    monkeypatch.setattr(profile_routes, "_member", lambda kind, oid: (None,))
    monkeypatch.setattr(prof, "draft", lambda member, name, on_event=None: prof.normalize(
        {"summary": "Runs a relay.", "sharing": {"confidential_terms": []}}))
    monkeypatch.setattr(profile_routes, "_background", lambda fn: fn())
    started = browser.post(f"{path}/draft")
    assert started.status_code == 200 and started.json()["status"] == "started", started.text
    preview = browser.get(path)
    assert preview.status_code == 200, preview.text
    assert preview.json()["draft"]["sharing"]["confidential_terms"] == ["Project Kestrel"]
    assert preview.json()["profile"] == response.json()["profile"]
    dismissed = browser.delete(f"{path}/draft")
    assert dismissed.status_code == 200 and dismissed.json()["draft"] is None, dismissed.text


# ------------------------------------------------------------------ an advisory under an embargo, and what is approved
def _embargo_on(A, lumen: str, rid: str = "lumen-base-embargo") -> dict:
    """An embargo about base with Lumen its sending side (in force for a day), added by the operator."""
    from orrery.relationships import iso

    now = time.time()
    peer = make_org(A, "Peerco", "acct-peer")
    rec = {"id": rid, "name": "Embargo L-1", "from_role": "researcher", "to_role": "affected party",
           "created_by": "administrator", "tlp": ["AMBER+STRICT"], "about": ["base"], "valid_from": iso(now - 3600),
           "release_at": iso(now + 86400), "links": [{"from": lumen, "to": peer}]}
    return A.S.registry.relationships.add(rec, {"sub": "op", "name": "op"})


def _advisory(A, oid: str, sid: str, trigger: dict) -> None:
    A.S.orgs.doc(oid, "shares").write({"items": [{"id": sid, "status": "ready", "trigger": trigger, "draft": {
        "kind": "advisory", "title": "Relay keeper signing can be replayed", "target": "base", "tlp": "AMBER+STRICT",
        "result": "issue-found", "audience": "dependents",
        "summary": "relay-keeper on vault-db.corp signs a replayed request; check your own keeper.",
        "remedy": "require a fresh nonce", "evidence": [], "indicators": [], "share": [], "keep_private": []}}]})


def test_an_advisory_held_under_an_embargo_is_prepared_as_every_member_reads_it_at_its_release(
        A, preview_workspace, monkeypatch):
    """What the embargo releases to every member as GREEN is the text the team approved, so that text is prepared with
    GREEN's replacements from the start: an internal host it names never reaches every member as written."""
    from orrery import first_line
    from orrery.commons import audience_policy, records_from_items
    from orrery.relationships import when

    S, lumen, c = A.S, preview_workspace.oid, preview_workspace.browser
    monkeypatch.setattr(first_line.S, "reanalyze", lambda oid, note: False)
    before = S.registry.relationships.all()
    try:
        e = _embargo_on(A, lumen)
        # the same advisory at AMBER+STRICT to its named recipients only keeps the internal host for them
        _advisory(A, lumen, "e0", {"kind": "alert", "target": "base", "title": "t"})
        plain = c.get(f"/api/orgs/{lumen}/shares/e0/outgoing").json()
        assert plain["prepared_as"] == "AMBER+STRICT" and "embargo" not in plain
        assert "vault-db.corp" in plain["view"]["summary"]
        # under the embargo: shown as every member will read it at the release, and said so
        _advisory(A, lumen, "e1", {"kind": "disclosure", "relationship": e["id"], "name": e["name"], "target": "base"})
        o = c.get(f"/api/orgs/{lumen}/shares/e1/outgoing").json()
        assert (o["tlp"], o["prepared_as"]) == ("AMBER+STRICT", "GREEN") and o["embargo"]["held"]
        assert o["embargo"]["release_at"] == e["release_at"] and o["embargo"]["parties"] == ["Peerco"]
        for internal in ("vault-db.corp", "relay-keeper"):
            assert internal not in json.dumps(o["view"]), internal
        r = c.post(f"/api/orgs/{lumen}/shares/e1/publish", json={"digest": o["digest"]})
        assert r.status_code == 200, r.text
        rep = next(x for x in S.community.read()["reports"] if x["id"] == r.json()["report"])
        assert rep["embargo"] == e["id"] and rep["tlp"] == "AMBER+STRICT"
        if S.trial:
            assert _preview_record(S, rep["id"])["summary"] == _preview_report_summary(o["view"])
        # at the release every member reads it: the text as approved, with the host replaced
        bystander = make_org(A, "Bystander Lab", "acct-bystander")  # neither a party nor a dependent
        later = audience_policy(S.community.read(), S.members(), S.member_of(), relationships=S.registry.relationships.all(),
                                community_members=S.community_members(), now=when(e["release_at"]) + 1)
        (rec,) = records_from_items([S.intel.items[rep["id"]]], later)
        assert rec.tlp == "GREEN" and f"organization:{bystander}" in rec.audience
        assert "vault-db.corp" not in rec.text() and "relay-keeper" not in rec.text()
    finally:
        S.registry.relationships.file.write({"records": before})


def test_a_share_is_published_only_with_the_digest_of_the_preview_a_person_reviewed(
        A, preview_workspace, monkeypatch):
    from fastapi import HTTPException

    from orrery import first_line

    lumen, c, by = preview_workspace.oid, preview_workspace.browser, preview_workspace.by
    monkeypatch.setattr(first_line.S, "reanalyze", lambda oid, note: False)
    _ready_share(A, lumen, "p5")
    for body in ({}, {"digest": None}, {"digest": 7}, {"digest": ""}):
        r = c.post(f"/api/orgs/{lumen}/shares/p5/publish", json=body)
        assert r.status_code == 400 and "review the preview first" in r.json()["detail"], body
    with pytest.raises(HTTPException) as e:  # a person's approval without what they reviewed publishes nothing
        first_line._publish_share(lumen, "p5", by)
    assert e.value.status_code == 400
    item = next(x for x in A.S.orgs.doc(lumen, "shares").read()["items"] if x["id"] == "p5")
    assert item["status"] == "ready"


def test_a_need_discloses_exactly_what_was_prepared_and_reviewed(A, preview_workspace, monkeypatch):
    """Its title, question and evidence are prepared for the TLP chosen (the team's terms and internal
    names replaced); the disclosure carries the digest of what was shown and is refused otherwise, and is never drafted
    again when it is published."""
    from orrery.routes import disclosure

    S, lumen, c = A.S, preview_workspace.oid, preview_workspace.browser
    tri = {"assessments": [], "chokepoints": [{"id": "CP:base", "target": "base", "title": "Base — sequencer",
                                                "question": "How long?", "exposures": [], "evidence_needed": ["x"]}],
           "requests": [{"target": "base", "title": "Base sequencer outage bound",
                         "question": "q", "public_question": "How long can relay-keeper (Project Kestrel) wait on Base?",
                         "evidence_needed": ["the outage history"]}]}
    S.orgs.doc(lumen, "triage").write(tri)
    monkeypatch.setattr(disclosure, "_member", lambda *a: pytest.fail("disclosing never drafts the request again"))
    d = c.post(f"/api/orgs/{lumen}/need-draft", json={"chokepoint_id": "CP:base", "tlp": "AMBER"}).json()
    o = d["outgoing"]
    assert o["tlp"] == "AMBER" and o["engine"] == ("the trial's provider" if S.trial else S.platform_name)
    assert "relay-keeper" not in o["view"]["question"] and "Project Kestrel" not in o["view"]["question"]
    assert {r["value"] for r in o["replacements"]} >= {"relay-keeper", "Project Kestrel"}
    choice = {"chokepoint_id": "CP:base", "tlp": "AMBER"}
    assert c.post(f"/api/orgs/{lumen}/disclose", json=choice).status_code == 400  # nothing reviewed
    assert c.post(f"/api/orgs/{lumen}/disclose", json={**choice, "digest": "other"}).status_code == 409
    # reviewed at GREEN, disclosed at AMBER: not what was shown
    green = c.post(f"/api/orgs/{lumen}/need-draft", json={"chokepoint_id": "CP:base"}).json()["outgoing"]["digest"]
    assert c.post(f"/api/orgs/{lumen}/disclose", json={**choice, "digest": green}).status_code == 409
    # the analysis ran again meanwhile and its request is gone: refused, never drafted again
    S.orgs.doc(lumen, "triage").write({**tri, "requests": []})
    r = c.post(f"/api/orgs/{lumen}/disclose", json={**choice, "digest": o["digest"]})
    assert r.status_code == 409 and "prepare the need again" in r.json()["detail"]
    S.orgs.doc(lumen, "triage").write(tri)
    r = c.post(f"/api/orgs/{lumen}/disclose", json={**choice, "digest": o["digest"]})
    assert r.status_code == 200, r.text
    n = r.json()["need"]
    assert (n["title"], n["question"], n["evidence_needed"]) == (o["view"]["title"], o["view"]["question"],
                                                                 o["view"]["evidence_needed"])
    assert "relay-keeper" not in json.dumps(n) and n["requesters"][-1]["role"] == "institution"
    if S.trial:
        published = _preview_record(S, f"NEED:{n['id']}")
        assert published["title"] == n["title"] and "relay-keeper" not in json.dumps(published)


def test_the_agent_changes_the_profile_only_as_a_draft_the_team_saves(A, profile_case_browser, monkeypatch):
    """Saving the profile publishes its directory entry to every member: the agent's change waits as a draft, never
    takes a confidential term away, and an edit that does not name the terms keeps them."""
    from orrery import agent_actions, history

    S = A.S
    lumen, browser = profile_case_browser
    path = f"/api/orgs/{lumen}/profile"
    monkeypatch.setattr(S, "reanalyze", lambda oid, note: False)
    stored = S.orgs.doc(lumen, "profile").read()
    directory = json.dumps(S.community.read()["verifiers"])
    if S.trial:
        session = browser.get("/api/auth/session").json()
        assert session["signedIn"] and session["org"] == lumen
        asker = {"sub": session["subject"], "name": session["name"]}
    else:
        asker = {"sub": "acct-l", "name": "Lena"}
    ctx = SimpleNamespace(S=S, oid=lumen, asker=asker)
    r = agent_actions.save_profile(ctx, {"summary": "Relays for others", "operates": [
        {"target": "relay-keeper-svc", "name": "payments-core-ledger"}], "sharing": {"confidential_terms": ["Falcon"]}})
    assert "error" not in r and "nothing is saved or published" in r["note"]
    assert S.orgs.doc(lumen, "profile").read() == stored  # not saved
    assert json.dumps(S.community.read()["verifiers"]) == directory  # nothing published to every member
    try:
        preview = browser.get(path)
        assert preview.status_code == 200, preview.text
        pending = preview.json()["draft"]
        assert pending["sharing"]["confidential_terms"] == ["Project Kestrel", "Falcon"]
        assert pending["drafted_because"] == f"asked in a conversation by {asker['name']}"
        proposed = history.entries(lumen, "profile", lumen)[-1]
        assert proposed["event"] == "change proposed" and proposed["by"] == {**asker, "via": "agent"}
        # An edit that omits confidential terms keeps the previously saved ones.
        saved = browser.put(path, json={"profile": {"summary": "edited"}})
        assert saved.status_code == 200, saved.text
        assert saved.json()["profile"]["sharing"]["confidential_terms"] == ["Project Kestrel"]
        assert browser.get(path).json()["draft"] is None
    finally:
        S.orgs.doc(lumen, "profile").write(stored)
        S.orgs.doc(lumen, "profile-draft").write({})


# ------------------------------------------------------------------ freshness: feeds, re-analysis
def test_a_reanalysis_asked_while_one_runs_is_queued_once_and_runs_after_it(
    A, chain_orgs, monkeypatch, chain_case_browsers,
):
    import threading

    from orrery import analysis

    S, q = A.S, chain_orgs["Quillon"]
    browser, outsider = chain_case_browsers((q, "acct-q"), (chain_orgs["Outsider"], "acct-x"))
    seen, done = [], threading.Event()
    monkeypatch.setattr(analysis, "_analyze", lambda oid, note="": (seen.append((oid, note)), done.set()))
    S.jobs[q] = "running"
    try:
        assert analysis._reanalyze(q, "a report arrived") and analysis._reanalyze(q, "the profile changed")
        assert analysis._reanalyze(q, "a report arrived")  # the same reason is kept once
        path = f"/api/orgs/{q}/analyze"
        assert outsider.post(path, json={}).status_code == 403
        response = browser.post(path, json={})
        assert response.status_code == 200 and response.json()["status"] == "queued", response.text
        assert seen == []  # nothing starts while one runs
        analysis._follow_up(q)  # the running analysis ended
        assert done.wait(5)
        (oid, note), = seen
        assert oid == q and note.count("a report arrived") == 1 and "the profile changed" in note and "asked for the analysis" in note
        assert q not in analysis._PENDING and S.jobs[q] == "running"
        analysis._follow_up(q)  # nothing more was asked: nothing more runs
        time.sleep(0.05)
        assert len(seen) == 1
    finally:
        S.jobs.pop(q, None)
        analysis._PENDING.pop(q, None)


def test_an_analysis_that_ends_or_fails_starts_the_queued_one(A, chain_orgs, monkeypatch):
    from orrery import analysis

    q, calls = chain_orgs["Quillon"], []
    monkeypatch.setattr(analysis, "_follow_up", lambda oid: calls.append(("follow-up", oid)))
    monkeypatch.setattr(analysis, "_run_analysis", lambda oid, note: calls.append(("run", note)))
    analysis._analyze(q, "new records")
    assert calls == [("run", "new records"), ("follow-up", q)]

    def boom(oid, note):
        raise RuntimeError("unexpected")

    monkeypatch.setattr(analysis, "_run_analysis", boom)
    with pytest.raises(RuntimeError):
        analysis._analyze(q)
    assert calls[-1] == ("follow-up", q)


def test_a_threat_report_is_triaged_for_the_organizations_it_concerns_not_reanalysed(A, chain_orgs, monkeypatch):
    from risk_triage.model import Item, Provenance

    from orrery.routes import intel as intel_routes

    S, asked, full = A.S, [], []
    # the report alone is triaged (``targeted``); the full re-analysis stays for files and profiles
    monkeypatch.setattr(S, "triage_item", lambda oid, iid, note="", matches=None: asked.append((oid, note)) or True)
    monkeypatch.setattr(S, "reanalyze", lambda oid, note: full.append(oid) or True)
    monkeypatch.setattr(S, "emit", lambda ev: None)

    def report(rid, tlp, targets):
        return Item(id=rid, kind="report", title=f"Report {rid}", summary="", targets=targets,
                    provenance=Provenance("upload", "me", None, "2026-10-08T00:00:00Z", rid, tlp=tlp))

    touched = intel_routes.reassess_after_report(report("RPT:link", "GREEN", ["chainlink"]))
    assert set(touched) == {chain_orgs["Quillon"], chain_orgs["Bystander"]}  # they depend on it; Outsider does not
    assert all("Report RPT:link" in note for _, note in asked)
    asked.clear()
    assert intel_routes.reassess_after_report(report("RPT:red", "RED", ["chainlink"])) == []  # shared with no one yet
    assert asked == [] and full == []


def test_a_profile_change_reanalyses_and_the_same_profile_does_not(A, local, monkeypatch):
    S, q, asked = A.S, ALPHA, []
    state, c = local
    monkeypatch.setattr(S, "actor", state.actor)
    monkeypatch.setattr(S, "reanalyze", lambda oid, note: asked.append((oid, note)) or True)
    body = {"summary": "A payments operator.", "kind": "payments", "sharing": {"default_tlp": "GREEN"}}
    assert c.put(f"/api/orgs/{q}/profile", json={"profile": body}).status_code == 200
    assert [o for o, _ in asked] == [q] and "A payments operator." in asked[0][1]
    assert c.put(f"/api/orgs/{q}/profile", json={"profile": body}).status_code == 200
    assert len(asked) == 1  # what the agent reads did not change


def test_the_feed_refresh_interval_and_one_pass(A, monkeypatch):
    from orrery import freshness

    # unset: each source keeps its own interval (feeds.SOURCES); a number slows every source to it; 0 is off
    assert freshness.interval_minutes({}) is None
    assert freshness.interval_minutes({"ORRERY_FEED_REFRESH_MINUTES": "0"}) == 0  # off
    assert freshness.interval_minutes({"ORRERY_FEED_REFRESH_MINUTES": "10"}) == 10
    assert freshness.interval_minutes({"ORRERY_FEED_REFRESH_MINUTES": "soon"}) is None
    S, events, synced = A.S, [], []
    monkeypatch.setattr(S.intel, "refresh", lambda: ["OFAC SDN (ETH)"])
    monkeypatch.setattr(S, "request_sync", lambda: synced.append(1))
    monkeypatch.setattr(S, "emit", events.append)
    assert freshness.refresh_once() == ["OFAC SDN (ETH)"]
    assert synced == [1] and events[-1]["type"] == "intel-sources" and events[-1]["changed"] == ["OFAC SDN (ETH)"]
    monkeypatch.setattr(S.intel, "refresh", lambda: [])
    freshness.refresh_once()
    assert synced == [1]  # nothing changed: nothing is published again


# ------------------------------------------------------------------ standard formats
def test_a_need_answer_keeps_every_indicator_with_its_type(A, chain_orgs, monkeypatch, chain_case_browsers):
    import asyncio

    from anyio.from_thread import start_blocking_portal

    from orrery import commons, first_line, share

    S, os_ = A.S, chain_orgs["Ostrava"]
    monkeypatch.setattr(first_line.S, "reanalyze", lambda oid, note: False)
    address = "0x" + "cd" * 20
    domain = "report.example"
    inds = [{"type": "address", "value": address, "note": ""}, {"type": "domain", "value": domain, "note": "source"}]
    for nid in ("n-link-ops-1", "n-link-ops-2"):
        S.community.update(lambda d, nid=nid: d["needs"].append({
            "id": nid, "target": "chainlink", "title": "Operators", "question": "Who signs?", "status": "open",
            "requesters": [{"from": chain_orgs["Quillon"], "role": "institution"}]}))
    base = {"verifier_id": f"org-{os_}", "result": "partial", "title": "Operators", "summary": "s", "tlp": "GREEN",
            "addresses": share.chain_addresses(inds), "indicators": inds}
    if S.trial:
        provider, requester = chain_case_browsers((os_, "acct-os"), (chain_orgs["Quillon"], "acct-q"))
        me = provider.get("/api/auth/session").json()
        assert me["signedIn"] and me["org"] == os_
        by = {"sub": me["subject"], "name": me["name"]}
        sid = "s-link-ops"
        draft = {**base, "target": "chainlink", "share": [], "keep_private": [], "evidence": []}
        S.orgs.doc(os_, "shares", {"items": []}).update(lambda doc: doc.setdefault("items", []).append({
            "id": sid, "status": "ready", "trigger": {"kind": "need", "need": "n-link-ops-1"}, "draft": draft}))
        path = f"/api/orgs/{os_}/shares/{sid}"
        preview = provider.get(f"{path}/outgoing")
        assert preview.status_code == 200, preview.text
        with start_blocking_portal() as portal, monkeypatch.context() as publication:
            publication.setattr(S, "loop", portal.call(asyncio.get_running_loop))
            publication.setattr(S, "publishing", True)
            published = provider.post(f"{path}/publish", json={"digest": preview.json()["digest"]})
            assert published.status_code == 200 and published.json()["undelivered"] is None, published.text
            finding = published.json()["finding"]
            response = requester.get("/api/community")
            assert response.status_code == 200, response.text
            f = next(item for item in response.json()["findings"] if item["id"] == finding)
            direct = provider.post("/api/community/findings", json={**base, "need_id": "n-link-ops-2"})
            assert direct.status_code == 200, direct.text
            g = direct.json()["finding"]
    else:
        by = {"sub": "acct-os", "name": "Ostrava's verifier"}
        f = asyncio.run(first_line.submit_finding({**base, "need_id": "n-link-ops-1"}, outgoing={"replacements": []},
                                                  by=by))["finding"]
        g = asyncio.run(first_line.submit_finding({**base, "need_id": "n-link-ops-2"}, by=by))["finding"]
    assert [(i["type"], i["value"]) for i in f["indicators"]] == [("address", address), ("domain", domain)]
    assert f["addresses"] == [address]
    assert commons.finding_item(f).stats["indicators"][1]["value"] == domain
    assert "indicators" not in g and g["addresses"] == [address]
    # who published each is kept with the provider's organization, never in the result others read
    from orrery import history

    published = [e for e in history.entries(os_, "need")
                 if e["event"] == "result published" and e["id"].startswith("n-link-ops")]
    assert [(e["id"], e["by"]) for e in published] == [("n-link-ops-1", by), ("n-link-ops-2", by)]
    assert by["sub"] not in json.dumps(f) and by["sub"] not in json.dumps(g)


def test_a_standard_document_uploaded_as_a_report_is_read_without_the_model(A, report_browser, monkeypatch):
    from orrery.routes import intel as intel_routes

    S = A.S
    monkeypatch.setattr(intel_routes, "reassess_after_report", lambda it: [])
    csaf = {"document": {"category": "csaf_vex", "title": "t", "publisher": {"name": "Example Supplier"},
                         "distribution": {"tlp": {"label": "AMBER"}}, "tracking": {"id": "EX-1"}},
            "product_tree": {"full_product_names": [{"product_id": "P1", "name": "lib 1.0",
                                                     "product_identification_helper": {"purl": "pkg:npm/lib@1.0"}}]},
            "vulnerabilities": [{"cve": "CVE-2099-0101", "product_status": {"known_not_affected": ["P1"]}}]}
    me = report_browser.get("/api/auth/session").json()  # who this browser is signed in as now
    assert me["signedIn"] is True, me
    author = {"sub": me["subject"],
              "name": me.get("name") or me.get("username") or me.get("email") or "a member with no name on record"}
    r = report_browser.post("/api/intel/reports", files={"file": ("vex.json", json.dumps(csaf).encode())},
                            data={"publisher": "uploaded report", "tlp": "GREEN"})
    assert r.status_code == 200, r.text
    assert r.json()["format"] == "CSAF 2.0 VEX"
    it = S.intel.items[r.json()["id"]]
    assert it.provenance.tlp == "AMBER" and it.stats["standard"]["how"] == "parsed"  # its own TLP, the stricter one
    # who published it for everyone is kept in the platform's own history, not in the record others read
    from orrery.store import JsonLines

    (e,) = [x for x in JsonLines(S.orgs.root.parent / "history.jsonl").read() if x["id"] == it.id]
    assert e["event"] == "published" and e["by"] == author
    brief = S.intel.brief(it)
    assert "by" not in brief and '"sub"' not in json.dumps(brief)


# ------------------------------------------------------------------ profiles: roles, drafts for confirmation, samples
def test_roles_are_known_ones_main_first_and_every_agent_reads_who_it_writes_for():
    from orrery import profile as prof

    p = prof.normalize({"summary": "s", "roles": ["Supervisor", "protocol-developer", "astronaut", "supervisor"]})
    assert p["roles"] == ["supervisor", "protocol developer"]
    t = prof.text(p, "Org")
    assert "Roles in the community: supervisor (main), protocol developer" in t
    assert "Write for a supervisor: put first exposure and incidents shared across the institutions it supervises" in t
    assert prof.normalize({"roles": ["regulator"]})["roles"] == []  # the role is named supervisor
    assert "Roles" not in prof.text(prof.normalize({"summary": "s"}), "Org")
    assert '"roles"' in prof.PROFILE_SHAPE


def test_a_drafted_profile_waits_for_the_team_and_is_saved_only_when_confirmed(A, local, monkeypatch):
    from orrery import profile as prof
    from orrery.routes import profile as profile_routes

    S, b = A.S, ALPHA
    state, c = local
    monkeypatch.setattr(S, "actor", state.actor)
    asked = []
    monkeypatch.setattr(S, "reanalyze", lambda oid, note: asked.append(oid) or True)
    monkeypatch.setattr(profile_routes, "_member", lambda kind, oid: (None,))
    monkeypatch.setattr(prof, "draft", lambda member, name, on_event=None: prof.normalize(
        {"summary": "Runs a lending desk.", "roles": ["operator"], "source": "drafted by the agent"}))
    monkeypatch.setattr(profile_routes, "_background", lambda fn: fn())  # the draft is written at once, not in a thread
    assert c.post(f"/api/orgs/{b}/profile/draft").json()["status"] == "started"
    got = c.get(f"/api/orgs/{b}/profile").json()
    assert got["profile"] is None and got["draft"]["roles"] == ["operator"]  # waiting, not saved, not published
    assert c.get(f"/api/orgs/{b}").json()["profileDraft"] is True
    assert c.delete(f"/api/orgs/{b}/profile/draft").json() == {"draft": None}
    assert c.get(f"/api/orgs/{b}/profile").json()["draft"] is None and asked == []
    # drafted again and confirmed (the team changed the summary first): saved as the team's confirmation
    assert profile_routes.draft_after_first_analysis(b) is True
    assert profile_routes.draft_after_first_analysis(b) is False  # one waits already
    draft = c.get(f"/api/orgs/{b}/profile").json()["draft"]
    saved = c.put(f"/api/orgs/{b}/profile", json={"profile": {**draft, "summary": "Runs a lending desk on Base."},
                                                    "confirm_draft": True}).json()["profile"]
    assert saved["source"] == "drafted by the agent, confirmed by the team" and saved["roles"] == ["operator"]
    assert c.get(f"/api/orgs/{b}/profile").json()["draft"] is None and asked == [b]  # the analysis follows it
    assert profile_routes.draft_after_first_analysis(b) is False  # it has a profile now


def test_the_first_analysis_drafts_the_profile_and_later_ones_do_not(A, chain_orgs, monkeypatch):
    from risk_triage.model import OrgContext

    from orrery import agent_runner, analysis

    S, o = A.S, chain_orgs["Outsider"]
    drafted = []
    monkeypatch.setattr(S, "after_first_analysis", drafted.append)
    monkeypatch.setattr(S.orgs, "read_files", lambda oid: {"README.md": "x"})

    class Result:
        assessments, chokepoints = [], []

        def to_json(self):
            return {"assessments": [], "chokepoints": []}

    res = type("R", (), {"org": OrgContext("o", "Outsider", "1", [], [], [], [], {}), "result": Result(), "answer": "",
                         "requests": []})()
    monkeypatch.setattr(agent_runner, "run", lambda *a, **k: res)
    monkeypatch.setattr(analysis, "spawn", lambda fn, *a: None)  # the graph after it: not here
    S.orgs.doc(o, "triage").write({})
    analysis._run_analysis(o, "")
    assert drafted == [o] and S.jobs[o] == "done"
    analysis._run_analysis(o, "")  # it has an analysis now
    assert drafted == [o]


def test_a_sample_organization_comes_with_its_profile(A, local, monkeypatch):
    from orrery.routes import orgs as org_routes

    S = A.S
    state, browser = local
    monkeypatch.setattr(S, "actor", state.actor)
    oid = ALPHA
    m = S.orgs.meta(oid).read()
    S.orgs.meta(oid).write({**m, "sample": "ashgrove-settlement"})
    assert org_routes.ensure_sample_profile(oid) is True
    p = S.orgs.doc(oid, "profile").read()
    assert p["roles"] == ["service provider", "verifier", "operator"] and "samples.yaml" in p["source"]
    assert {x["target"] for x in p["operates"] + p["maintains"]} == {"x402-facilitator"}  # Across, it can verify
    assert {x["target"] for x in p["can_verify"]} == {"x402-facilitator", "across"}
    assert any(v["id"] == f"org-{oid}" for v in S.community.read()["verifiers"])  # a provider for both
    assert org_routes.ensure_sample_profile(oid) is False  # never over the team's own
    assert all("profile" not in s for s in browser.get("/api/meta").json()["samples"])


def test_community_step_0003_reopens_a_need_a_counted_partial_result_closed(tmp_path):
    from orrery import data_steps, steps

    store = next(s for s in steps.STORES if s.name == "community")
    step = next(s for s in data_steps.load_steps(store.steps) if s.label == "0003_partial_results_leave_needs_open")
    step.run(tmp_path)  # no community stored yet: nothing to change
    assert not (tmp_path / "community.json").exists()
    counted, other = {"status": "verified", "entry": "org-a"}, {"status": "unverified", "why": "not on the list"}
    ledger = [{"at": "2026-10-20T00:00:00Z", "to": "org-a", "need": "n-1", "amount": 100.0, "source": "pool"}]
    (tmp_path / "community.json").write_text(json.dumps({"ledger": ledger, "needs": [
        {"id": "n-1", "status": "answered", "finding": "F1", "claims": ["org-a"], "claimed_by": "org-a"},
        {"id": "n-2", "status": "answered", "finding": "F2"},
        {"id": "n-3", "status": "answered", "finding": "F3"},
        {"id": "n-4", "status": "open", "unverified": ["F4"]},
    ], "findings": [
        {"id": "F1", "result": "partial", "verification": counted},
        {"id": "F2", "result": "partial", "verification": counted},
        {"id": "F3", "result": "no-issue-found", "verification": counted},
        {"id": "F4", "result": "partial", "verification": other},
    ]}), encoding="utf-8")
    step.run(tmp_path)
    got = json.loads((tmp_path / "community.json").read_text(encoding="utf-8"))
    assert got["needs"] == [
        {"id": "n-1", "status": "in-progress", "claims": ["org-a"], "claimed_by": "org-a", "partly": ["F1"]},
        {"id": "n-2", "status": "open", "partly": ["F2"]},
        {"id": "n-3", "status": "answered", "finding": "F3"},
        {"id": "n-4", "status": "open", "unverified": ["F4"]},
    ]
    assert got["ledger"] == ledger
