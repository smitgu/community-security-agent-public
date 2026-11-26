"""Who asked for a need is named only to the asker, in every answer Orrery gives: each route's (the claim and the
disclosure included), each live event, and each output of an agent's tools, whatever shape carries it. The rule is
``viewer.anonymize``; ``access.Anonymized`` applies it to every JSON answer, ``routes/live.py`` to every event and
``agent_runner.Member.outgoing`` to every tool's output. The walks below go through every GET route and every tool of
each member's agent with an anonymous asker in the community, and look for its alias and its name anywhere."""
from __future__ import annotations

import asyncio
import json
import sys
from contextlib import ExitStack, closing
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app" / "core"))
sys.path.insert(0, str(ROOT / "vendor" / "agent_backend_switch"))
sys.path.insert(0, str(ROOT / "app" / "server"))

from conftest import client, disclose_need, make_org  # noqa: E402
from test_need_visibility import _trial_browsers  # noqa: E402

TARGET = "wormhole"
CP = "CP:wormhole"
QUIET = "Quiet Asker Bank"  # asks anonymously: its alias and name may reach no one else


@pytest.fixture(scope="module", autouse=True)
def local_addresses():
    """Resolve only local addresses during these tests."""
    import socket

    real = socket.getaddrinfo

    def local_only(host, *a, **kw):
        if host not in ("127.0.0.1", "::1", "localhost"):
            raise socket.gaierror(f"{host}: not looked up in this test")
        return real(host, *a, **kw)

    with pytest.MonkeyPatch.context() as monkeypatch:
        monkeypatch.setattr(socket, "getaddrinfo", local_only)
        yield


@pytest.fixture(scope="module")
def world(A, tmp_path_factory):
    """Quiet Asker Bank discloses a need about Wormhole anonymously, Open Asker Bank joins it under its name, Wormhole
    Keeper provides for Wormhole (its profile, and its entry in the directory), Wormhole Onlooker only watches."""
    S = A.S
    members = {QUIET: "acct-quiet", "Open Asker Bank": "acct-open", "Wormhole Keeper": "acct-keeper",
               "Wormhole Onlooker": "acct-onlooker"}
    out = {name: make_org(A, name) for name in members}
    tri = {"assessments": [], "chokepoints": [{"id": CP, "target": TARGET, "title": "Wormhole — loss bound",
                                               "question": "How much?", "exposures": [], "evidence_needed": ["a bound"]}],
           "requests": [{"target": TARGET, "title": "Wormhole loss bound", "question": "q",
                         "public_question": "How much can be lost through Wormhole?", "evidence_needed": ["a bound"]}]}
    for name in (QUIET, "Open Asker Bank"):
        S.orgs.doc(out[name], "triage").write(tri)
    keeper = out["Wormhole Keeper"]
    S.orgs.doc(keeper, "profile").write({"summary": "", "operates": [{"target": TARGET, "name": "Wormhole guardian"}],
                                         "sharing": {"auto_publish_green": False}})

    def upd(d):
        d["verifiers"].append({"id": f"org-{keeper}", "name": "Wormhole Keeper", "org": keeper,
                               "modules": [{"target": TARGET, "name": "Wormhole guardian"}]})

    S.community.update(upd)
    with pytest.MonkeyPatch.context() as monkeypatch, ExitStack() as cleanup:
        if S.trial:
            a, b, *others = out.values()
            browsers = _trial_browsers(A, a, b, tmp_path_factory.mktemp("who-asked"), monkeypatch, cleanup, others=others)
            for name, oid in out.items():
                monkeypatch.setitem(S.sessions.organizations, oid, {"alias": oid, "name": name})
        else:
            browsers = [client(A, sub, org=out[name]) for name, sub in members.items()]
            for browser in browsers:
                cleanup.callback(browser.close)
        out["browsers"] = dict(zip(members, browsers, strict=True))
        r = disclose_need(out["browsers"][QUIET], out[QUIET], chokepoint_id=CP, anonymous=True)
        assert r.status_code == 200, r.text
        out["need"] = r.json()["need"]["id"]
        assert [d["from"] for d in r.json()["need"]["requesters"]] == [out[QUIET]]  # the asker sees itself
        yield out


def _session(A, browser) -> dict:
    from orrery.access import COOKIE

    who = A.S.sessions.get(browser.cookies.get(A.S.cookies.name(COOKIE)))
    assert who is not None
    return who


def _named(text: str, world: dict) -> bool:
    return world[QUIET] in text or QUIET in text


def _askers(data) -> list:
    """Every requester's ``from`` anywhere in ``data``."""
    if isinstance(data, dict):
        own = [x.get("from") if isinstance(x, dict) else x for x in data.get("requesters") or []] \
            if isinstance(data.get("requesters"), list) else []
        return own + [a for v in data.values() for a in _askers(v)]
    if isinstance(data, list):
        return [a for v in data for a in _askers(v)]
    return []


# ------------------------------------------------------------------ the answers of a disclosure and a claim
def test_a_joining_asker_and_a_claiming_provider_are_not_told_who_asked(A, world):
    """The disclosure's answer is the need as the joining asker sees it, the claim's as the provider sees it: neither
    names the anonymous asker (they did, before)."""
    o, k = world["Open Asker Bank"], world["Wormhole Keeper"]
    r = disclose_need(world["browsers"]["Open Asker Bank"], o, chokepoint_id=CP, anonymous=False)
    assert r.status_code == 200 and r.json()["need"]["id"] == world["need"], r.text
    assert sorted(_askers(r.json()), key=str) == [None, o] and not _named(r.text, world)
    r = world["browsers"]["Wormhole Keeper"].post(f"/api/community/needs/{world['need']}/claim", json={"verifier": f"org-{k}"})
    assert r.status_code == 200, r.text
    assert _askers(r.json()) == [None, None] and not _named(r.text, world)
    raw = next(n for n in A.S.community.read()["needs"] if n["id"] == world["need"])
    assert world[QUIET] in [d["from"] for d in raw["requesters"]]  # Orrery itself still knows who asked


def test_an_approval_the_agent_prepared_keeps_no_asker_in_the_conversation(A, world):
    """The agent's way to the same handlers: the result stored with the approval, in the conversation's own file and
    in what ``GET /api/chat`` gives, names no other asker."""
    S, k = A.S, world["Wormhole Keeper"]
    key = f"verifier:org-{k}"
    from orrery.conversations import Conversations

    c = world["browsers"]["Wormhole Keeper"]
    owned = Conversations(S.orgs.doc(k, "conversations", {}), _session(A, c)["sub"], "verifier")
    conversation = owned.create()["id"]
    owned.file(conversation).write({"turns": [{"id": "t-claim", "status": "done", "approvals": [
        {"id": "a-claim", "action": "claim_need", "args": {"need": world["need"]}, "summary": "s", "status": "pending"}]}]})
    r = c.post("/api/chat/approve", json={"key": key, "conversation": conversation, "turn": "t-claim", "approval": "a-claim", "decision": "approve",
                                          "confirm": {"target": world["need"]}})
    assert r.status_code == 200 and r.json()["status"] == "done", r.text
    assert not _named(json.dumps(owned.file(conversation).read()), world)
    h = c.get("/api/chat", params={"key": key, "conversation": conversation})
    assert h.status_code == 200 and h.json()["turns"][0]["approvals"][0]["result"]["id"] == world["need"]
    assert not _named(h.text, world)


# ------------------------------------------------------------------ every route
def _get_routes(A) -> list:
    from fastapi.routing import APIRoute

    def walk(rs):
        for r in rs:
            if hasattr(r, "original_router"):  # an included router, as this FastAPI keeps it
                yield from walk(r.original_router.routes)
            elif isinstance(r, APIRoute):
                yield r

    return [r for r in walk(A.app.routes) if "GET" in r.methods and r.path.startswith("/api") and r.path != "/api/stream"]


def _calls(route, org: str | None, nid: str) -> list[tuple[str, dict]]:
    """The URL and query of each call made of ``route`` for a session acting for ``org``: its own organization in the
    path, the need where one is named, and every required query parameter filled."""
    fill = {"oid": org or "none", "vid": f"org-{org}", "nid": nid, "item_id": f"NEED:{nid}"}
    url = route.path_format.format(**{p.name: fill.get(p.name, "x") for p in route.dependant.path_params})
    query = {"kind": "need", "id": nid, "path": "README.md", "subject": "need"}
    need = {q.name: query.get(q.name, "x") for q in route.dependant.query_params if q.field_info.is_required()}
    if "key" in need:
        return [(url, {**need, "key": f"org:{org}"}), (url, {**need, "key": f"verifier:org-{org}"})]
    return [(url, need)]


def test_no_route_names_an_anonymous_asker_to_anyone_else(A, world, monkeypatch):
    """Every GET route, for each other organization in the need (the joining asker, the provider) and one outside it:
    the anonymous asker's alias and name appear nowhere. The deployment's operator, who lists every organization, is
    told no asker of a need either."""
    if not A.S.trial:
        monkeypatch.setattr(A.S.sys.auth.oidc, "_meta", {"issuer": "http://idp.test/realms/r",
                                                       "authorization_endpoint": "http://idp.test/realms/r/auth"})
    routes = _get_routes(A)
    paths = {r.path for r in routes}
    assert {"/api/community", "/api/verifiers/{vid}", "/api/chat", "/api/orgs/{oid}", "/api/admin/history"} <= paths
    seen = 0
    for name in ("Open Asker Bank", "Wormhole Keeper", "Wormhole Onlooker"):
        c, org = world["browsers"][name], world[name]
        for r in routes:
            for url, q in _calls(r, org, world["need"]):
                got = c.get(url, params=q, follow_redirects=False)
                seen += 1
                body = got.text
                if A.S.trial and got.headers.get("content-type", "").startswith("application/json"):
                    answer = got.json()
                    assert world[QUIET] not in _askers(answer), (url, got.text[:300])
                    # The trial browser is also an operator. Its directory is independent of the need's askers.
                    if r.path.startswith("/api/admin/"):
                        continue
                    if r.path == "/api/auth/session":
                        answer.pop("organizations", None)
                    if r.endpoint.__module__ == "orrery.routes.status" and isinstance(answer, dict):
                        answer.pop("members", None)
                    body = json.dumps(answer, ensure_ascii=False)
                assert not _named(body, world), (name, url, got.status_code, body[:300])
    if not A.S.trial:
        with closing(client(A, "acct-operator", operator=True)) as operator:
            for r in routes:
                for url, q in _calls(r, None, world["need"]):
                    got = operator.get(url, params=q)
                    if got.headers.get("content-type", "").startswith("application/json"):
                        assert world[QUIET] not in _askers(got.json()), (url, got.text[:300])
    assert seen > 3 * 50  # the walk went through every route


def test_every_json_answer_passes_the_same_rule_whatever_route_made_it(tmp_path, monkeypatch):
    """A route that hands out a stored need as it is, in any shape (a dict, a list, an explicit JSONResponse, deep in
    another object) still names only the session's own organization among its askers; an answer that is not JSON is
    left as it is, and one that claims to be JSON and is not is not sent."""
    from fastapi import FastAPI
    from fastapi.responses import JSONResponse, PlainTextResponse, Response
    from fastapi.testclient import TestClient

    from orrery import access

    monkeypatch.setenv("ORRERY_DATA_DIR", str(tmp_path))
    (tmp_path / "identity").mkdir()
    raw = {"id": "n-1", "requesters": [{"from": "kairos", "anonymous": True}, {"from": "ashgrove"}],
           "unverified_by": ["org-x"]}
    app = FastAPI()
    S = SimpleNamespace(sys=SimpleNamespace(auth=SimpleNamespace(end=lambda key: None, services={},
                                                                 oidc=SimpleNamespace(public_url="http://t"))),
                        orgs=SimpleNamespace(ensure=lambda alias, name=None: None))
    access.install(app, S)
    app.get("/api/dict")(lambda: {"need": raw})
    app.get("/api/list")(lambda: [raw, raw])
    app.get("/api/explicit")(lambda: JSONResponse({"deep": {"items": [{"need": raw}]}}))
    app.get("/api/text")(lambda: PlainTextResponse("requesters: kairos"))
    app.get("/api/broken")(lambda: Response(b'{"requesters": [', media_type="application/json"))
    c = TestClient(app)
    sid, _ = S.sessions.create({"sub": "acct-a", "name": "Ana", "operator": False, "org": "ashgrove", "grant": None})
    c.cookies.set(access.COOKIE, sid)
    for path in ("/api/dict", "/api/list", "/api/explicit"):
        r = c.get(path)
        assert r.status_code == 200 and "kairos" not in r.text and "unverified_by" not in r.text, (path, r.text)
        assert set(_askers(r.json())) == {None, "ashgrove"}, r.text
        assert int(r.headers["content-length"]) == len(r.content)
    assert c.get("/api/text").text == "requesters: kairos"
    r = c.get("/api/broken")
    assert r.status_code == 500 and "not sent" in r.json()["error"]


def test_a_live_event_names_no_other_asker_whatever_it_carries(A, world):
    """The organization's own events reach it whole but for who asked: a need inside one names only itself."""
    from orrery.routes import live

    c = world["browsers"]["Open Asker Bank"]
    S, o = A.S, world["Open Asker Bank"]
    # This event test also runs alone and on its own parallel worker; another test's disclosure is no setup.
    existing = next(n for n in S.community.read()["needs"] if n["id"] == world["need"])
    if not any(row.get("from") == o for row in existing.get("requesters", [])):
        joined = disclose_need(c, o, chokepoint_id=CP, anonymous=False)
        assert joined.status_code == 200, joined.text
    session = _session(A, c)
    assert session["org"] == o
    raw = next(n for n in S.community.read()["needs"] if n["id"] == world["need"])
    share_id = "test-share-live-anonymization"
    S.orgs.doc(o, "shares", {"items": []}).update(lambda doc: doc.setdefault("items", []).append(
        {"id": share_id, "trigger": {"kind": "need", "need": raw["id"]}}))

    class Req:
        cookies = dict(c.cookies)
        state = SimpleNamespace(who=dict(session))
        query_params = {"backend_events": "1"}

        async def is_disconnected(self):
            return False

    async def go():
        it = (await live.stream(Req())).body_iterator
        assert "hello" in await it.__anext__()
        await S.bus.publish({"type": "share", "org": o, "item": {"id": share_id, "trigger": {"need": raw}}})
        got = await asyncio.wait_for(it.__anext__(), 5)
        await it.aclose()
        return got

    got = asyncio.run(go())
    data = json.loads(got.split("data: ", 1)[1])
    assert data["item"]["trigger"]["need"]["id"] == world["need"] and not _named(got, world)
    assert o in _askers(data) and set(_askers(data)) <= {o, None}


# ------------------------------------------------------------------ every tool of every member's agent
def _args(tool, nid: str) -> dict:
    """Arguments for each required parameter of ``tool``: the need, the target, the chokepoint, a file, a word."""
    by_name = {"id": nid, "need": nid, "need_id": nid, "target": TARGET, "chokepoint": CP, "path": "README.md",
               "status": "confirmed", "type": "patch", "scenario": "x"}
    by_type = {"array": [], "object": {}, "integer": 1, "number": 1, "boolean": False}
    s = tool.schema()
    return {n: by_name.get(n, by_type.get((s["properties"].get(n) or {}).get("type"), TARGET)) for n in s["required"]}


@pytest.fixture
def server_loop(A):
    """The server's event loop, which the agent's tools run its async handlers on, in a thread of its own."""
    import threading

    loop = asyncio.new_event_loop()
    t = threading.Thread(target=loop.run_forever, daemon=True)
    t.start()
    A.S.loop = loop
    yield loop
    A.S.loop = None
    loop.call_soon_threadsafe(loop.stop)
    t.join(5)
    loop.close()


def test_no_agent_tool_tells_its_agent_who_asked(A, world, monkeypatch, server_loop):
    """Each tool of the agents of the joining asker, of the provider (on both its sides) and of the organization outside
    the need, called through the agent adapter (``Run.call``, with the member's ``outgoing``), for a member who
    asked: the anonymous asker's alias and name are in no output. The model is never called (a stand-in that answers
    nothing)."""
    from risk_triage.agent import Run

    from orrery import access, agent_runner, member_agent
    from orrery.identity import CURRENT

    S, k = A.S, world["Wormhole Keeper"]
    monkeypatch.setattr(S, "llm_for", lambda *a, **kw: SimpleNamespace(name="stand-in model, never called"))
    records = S.member_records()
    items = {item.id: item for record in records for item in record.items}
    target = f"NEED:{world['need']}"
    assert items[target].kind == "need" and TARGET in items[target].targets
    if S.trial:
        report, = (record for record in records if any(item.id == target for item in record.items))
        monkeypatch.setattr(S.provisioner, "commons", "trial-anonymous-need")
        monkeypatch.setattr(S.provisioner, "last", None)
        members = [f"organization:{world[name]}" for name in world["browsers"]]
        assert not S.provisioner.sync([report], members).errors
    else:
        monkeypatch.setattr(S, "view", lambda member: SimpleNamespace(items=items, search=lambda *a, **kw: [],
                                                                      related=lambda *a, **kw: []))
    outputs: dict[tuple[str, str], str] = {}
    for kind, name in (("org", "Open Asker Bank"), ("org", "Wormhole Keeper"), ("verifier", "Wormhole Keeper"),
                       ("org", "Wormhole Onlooker")):
        oid = world[name]
        ident = f"org-{oid}" if kind == "verifier" else oid
        session = _session(A, world["browsers"][name])
        actor = S.sys.person(session) if S.trial else None
        current = CURRENT.set(actor)
        try:
            m, agent, _, _ = member_agent._member(kind, ident, asker=access.person(session))
            if actor is not None:
                assert m.actor.principal == actor.principal
            assert m.outgoing({"requesters": [{"from": world[QUIET]}]}) == {"requesters": [{"from": None}]}
            definition = json.loads((ROOT / "app" / "agent" / "definitions" / (agent + ".json")).read_text(encoding="utf-8"))
            tools = [agent_runner.catalog()[n] for n in definition["tools"]["app"]]
            run = Run(tools, m.context, lambda *_: None, m.outgoing)
            for t in tools:
                out = outputs[(ident, t.name)] = run.call(t.name, _args(t, world["need"]))
                assert not _named(out, world), (kind, ident, t.name, out[:300])
        finally:
            CURRENT.reset(current)
    assert len(outputs) > 40
    # the walk read the need where the tools give it: the provider's open needs and the need itself
    assert all(world["need"] in outputs[(f"org-{k}", n)] for n in ("open_needs", "need")), outputs[(f"org-{k}", "need")]

    # and a member's agent is given that shaping for each of its tasks
    given: dict = {}

    class Agent:
        def __init__(self, *a, **kw):
            given.update(kw)

        def run(self, *a, **kw):
            return {"final": {}, "steps": [], "calls": {}}

    monkeypatch.setattr(agent_runner, "Agent", Agent)
    m = member_agent._member("verifier", f"org-{k}")[0]
    if S.trial:
        assert m.actor.principal.kind == "service" and m.actor.principal.organization == k
    m.run("orrery.verification", "t", purpose="test")
    assert given["outgoing"] == m.outgoing
