"""Sign-in, session scope, organization visibility, and how the app acts for a person or service."""
from __future__ import annotations

import base64
import hashlib
import json
import logging
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import parse_qs, urlparse

import httpx

import pytest
from fastapi import Request

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app" / "server"))

from agent_backend_switch.identity import IdentityProviderUnanswered, OAuthRefused, Oidc  # noqa: E402
from conftest import WAIT  # noqa: E402
from orrery import access, identity, sign_in  # noqa: E402


def _jwt(claims: dict) -> str:
    enc = lambda d: base64.urlsafe_b64encode(json.dumps(d).encode()).rstrip(b"=").decode()
    return f"{enc({'alg': 'none'})}.{enc(claims)}.sig"


# ------------------------------------------------------------------ events
def test_an_organization_sees_only_its_own_events_and_the_shared_ones():
    w = {"sub": "acct-k", "org": "kairos"}
    assert access.visible({"type": "progress", "org": "kairos"}, w)
    assert not access.visible({"type": "progress", "org": "ashgrove"}, w)
    assert access.visible({"type": "progress", "org": "verifier:org-kairos"}, w)
    assert not access.visible({"type": "chat", "key": "org:ashgrove"}, w)
    assert access.visible({"type": "chat", "key": "verifier:org-kairos"}, w)
    assert not access.visible({"type": "chat-step", "key": "org:ashgrove", "step": {}}, w)
    assert access.visible({"type": "chat-step", "key": "org:kairos", "step": {}}, w)
    assert not access.visible({"type": "report", "report": {"org": "ashgrove"}, "reached": ["other"]}, w)
    assert access.visible({"type": "report", "report": {"org": "ashgrove"}, "reached": ["kairos"]}, w)
    assert access.visible({"type": "race", "run": "r1"}, w) and access.visible({"type": "alert"}, w)


def test_who_asked_for_a_need_is_visible_only_to_the_asker():
    n = {"id": "n1", "requesters": [{"from": "kairos", "role": "institution"}, {"from": "pellridge", "role": "institution"}]}
    r = access.redact_need(n, "kairos")
    assert [d["from"] for d in r["requesters"]] == ["kairos", None]
    ev = {"type": "community", "need": n}
    assert access.visible(ev, {"org": "pellridge"}) and [d["from"] for d in ev["need"]["requesters"]] == [None, "pellridge"]


# ------------------------------------------------------------------ sign-in pieces
def test_a_pending_sign_in_is_used_once_and_expires():
    s = sign_in.Sessions()
    state, nonce, verifier = s.begin("/x")
    p = s.pending(state)
    assert p["nonce"] == nonce and p["verifier"] == verifier and p["next"] == "/x"
    assert s.pending(state) is None
    state2, _, _ = s.begin()
    s._pending[state2]["ts"] -= sign_in.Sessions.PENDING_TTL + 1
    assert s.pending(state2) is None


def test_the_login_url_carries_a_pkce_challenge_of_the_verifier():
    with httpx.Client() as http:
        o = Oidc(ISSUER, "orrery", "x", "http://localhost:5173/api/auth/callback", http=http)
        o._meta = {"issuer": ISSUER, "authorization_endpoint": "http://idp.test/auth"}
        q = parse_qs(urlparse(o.login_url("st", "no", "verifier-1")).query)
    want = base64.urlsafe_b64encode(hashlib.sha256(b"verifier-1").digest()).rstrip(b"=").decode()
    assert q["code_challenge"] == [want] and q["code_challenge_method"] == ["S256"]
    assert q["redirect_uri"] == ["http://localhost:5173/api/auth/callback"]
    # no offline access: a person's grant lasts as long as their sign-in, and never acts for work no person starts
    assert "offline_access" not in q["scope"][0] and "organization" not in q["scope"][0] and "prompt" not in q


def test_the_identity_provider_gets_the_organization_and_the_switch_starts_silently():
    with httpx.Client() as http:
        o = Oidc(ISSUER, "orrery", "x", "http://localhost:5173/api/auth/callback", http=http)
        o._meta = {"issuer": ISSUER, "authorization_endpoint": "http://idp.test/auth"}
        q = parse_qs(urlparse(o.login_url("st", "no", "v", organization="kairos-pay", silent=True)).query)
    assert q["scope"][0].split()[-1] == "organization:kairos-pay" and q["prompt"] == ["none"]


def test_the_deployments_operator_is_a_platform_administrator_or_a_member_of_the_group_it_names():
    """A platform administrator is whom the backend says is one for the token (``GET /v1/organization``'s
    ``platform_administrator``): Orrery copies no rule of groups and roles. The operator group is read from the token,
    and the backend is asked only when it does not say."""
    group = "/orrery-operators"
    asked: list[int] = []

    def backend_administrator(answer: bool):
        return lambda: (asked.append(1), answer)[1]

    assert identity.operator_of({"groups": ["/members"]}, None, backend_administrator(True)) == "platform administrator"
    # The response from the backend determines administrator status.
    assert identity.operator_of({"groups": ["/admins"], "roles": ["platform_admin"]}, None, backend_administrator(False)) is None
    asked.clear()
    assert identity.operator_of({"groups": ["/members", group]}, group, backend_administrator(False)) == f"member of {group}"
    assert asked == []  # The configured group already establishes operator status.
    assert identity.operator_of({"groups": ["/members", group]}, None, backend_administrator(False)) is None  # none named: none counts
    # an organization's group of that name is not the realm group: it arrives under the organization claim
    assert identity.operator_of({"groups": ["/members"], "organization": {"kairos": {"groups": [group]}}}, group,
                                backend_administrator(False)) is None
    assert identity.operator_of({"groups": ["orrery-operators"]}, group, backend_administrator(False)) is None  # a bare name never
    assert identity.operator_group({}) == identity.DEFAULT_OPERATOR_GROUP == group  # unset: the demo's
    assert identity.operator_group({identity.OPERATOR_GROUP_ENV: ""}) is None  # set empty: none
    assert identity.operator_group({identity.OPERATOR_GROUP_ENV: "/ops"}) == "/ops"
    for bad in ("orrery-operators", "/a/b", "/", "/two words", "/admins", "/members"):
        with pytest.raises(ValueError, match=identity.OPERATOR_GROUP_ENV):
            identity.operator_group({identity.OPERATOR_GROUP_ENV: bad})


def test_the_organization_claim_names_one_organization():
    assert identity.organization_of({"organization": {"kairos-pay": {"id": "1", "groups": []}}}) == "kairos-pay"
    assert identity.organization_of({"organization": ["kairos-pay"]}) == "kairos-pay"
    assert identity.organization_of({"organization": ["a", "b"]}) is None  # several: personal
    assert identity.organization_of({}) is None


@pytest.fixture
def oidc_exchange(monkeypatch):
    cfg = {"issuer": "http://idp.test/realms/r", "client_id": "orrery", "client_secret": "old-secret"}
    calls = []

    def token(request):
        calls.append(parse_qs(request.content.decode()))
        return httpx.Response(200, json={"access_token": "access"})

    monkeypatch.setattr(identity, "load_config", lambda: cfg)
    with httpx.Client(transport=httpx.MockTransport(token)) as http:
        auth = identity.Tokens("http://127.0.0.1:7101", cfg, oidc_http=http)
        auth.oidc._meta = {"token_endpoint": "http://idp.test/token"}
        yield auth, cfg, calls


def test_sign_in_uses_the_repaired_client_secret(oidc_exchange):
    auth, cfg, calls = oidc_exchange
    cfg["client_secret"] = "repaired-secret"
    cfg["issuer"] += "/"
    assert auth.exchange("code", "verifier") == {"access_token": "access"}
    assert calls == [{"grant_type": ["authorization_code"], "code": ["code"],
                      "redirect_uri": [auth.oidc.redirect_uri], "code_verifier": ["verifier"],
                      "client_id": ["orrery"], "client_secret": ["repaired-secret"]}]


@pytest.mark.parametrize("key,value", [("issuer", "http://other.test/realms/r"),
                                       ("client_id", "another-client")])
def test_changed_identity_does_not_receive_the_sign_in_code(oidc_exchange, key, value):
    auth, cfg, calls = oidc_exchange
    cfg[key] = value
    with pytest.raises(PermissionError, match="restart Orrery"):
        auth.exchange("code", "verifier")
    assert calls == []


def test_missing_identity_does_not_receive_the_sign_in_code(oidc_exchange, monkeypatch):
    auth, _, calls = oidc_exchange
    monkeypatch.setattr(identity, "load_config", lambda: None)
    with pytest.raises(PermissionError, match="restart Orrery"):
        auth.exchange("code", "verifier")
    assert calls == []


def test_missing_secret_does_not_reuse_old_credentials(oidc_exchange):
    auth, cfg, calls = oidc_exchange
    cfg.pop("client_secret")
    with pytest.raises(PermissionError, match="incomplete"):
        auth.exchange("code", "verifier")
    assert calls == []


# ------------------------------------------------------------------ session grants
@pytest.fixture
def tokens(tmp_path, monkeypatch):
    monkeypatch.setenv("ORRERY_DATA_DIR", str(tmp_path))
    t = identity.Tokens("http://127.0.0.1:7101", {
        "issuer": "http://idp.test/realms/r", "client_id": "orrery", "client_secret": "x",
        "services": {"orrery-commons": {"client_id": "orrery-svc-commons", "secret": "s"}}})
    calls = []
    member = {"bob": "kairos-pay"}

    def cc(cid, secret):
        calls.append(("cc", cid))
        return {"access_token": _jwt({"sub": "orrery-commons", "exp": time.time() + 300})}

    def refresh(rt):
        calls.append(("refresh", rt))
        if rt == "revoked":
            raise OAuthRefused("invalid_grant", "Token is not active")
        org = member.get("bob")
        claims = {"sub": "bob", "exp": time.time() + 300, **({"organization": {org: {"id": "x"}}} if org else {})}
        return {"access_token": _jwt(claims), "refresh_token": rt + "+"}

    monkeypatch.setattr(t.oidc, "client_credentials", cc)
    monkeypatch.setattr(t.oidc, "refresh", refresh)
    t.calls, t.member = calls, member
    return t


def test_orrerys_own_services_use_their_own_client(tokens):
    a = tokens.service("orrery-commons").token()
    assert identity._claims(a)["sub"] == "orrery-commons"
    tokens.service_token("orrery-commons")
    assert tokens.calls == [("cc", "orrery-svc-commons")]  # cached until it expires
    with pytest.raises(identity.NoActor, match="not one of Orrery's service clients"):
        tokens.service_token("orrery-intel")  # not one of its clients


def test_a_person_acts_as_themselves_with_a_grant_held_in_memory_only_which_rotates(tokens, tmp_path):
    key = tokens.keep("bob", "kairos-pay", "rt-bob", name="Bob")
    assert identity._claims(tokens.person(key, "kairos-pay").token())["sub"] == "bob"
    assert tokens._grants[key]["refresh"] == "rt-bob+"  # the rotated refresh token is kept, in this process only
    assert list(tmp_path.rglob("*")) == []  # nothing about any sign-in is written anywhere
    assert tokens.keep("bob", "kairos-pay", "rt-again") != key  # each sign-in its own grant, ended with its session


def test_a_grant_ends_with_its_session_and_is_revoked_at_the_identity_provider(tokens, monkeypatch):
    revoked, ended = [], []
    monkeypatch.setattr(tokens.oidc, "revoke", lambda rt: revoked.append(rt))
    key = tokens.keep("bob", "kairos-pay", "rt-bob")
    tokens.end(key).join(WAIT)  # revoked in the background: a request never waits for the identity provider
    assert revoked == ["rt-bob"] and tokens.end(key) is None
    with pytest.raises(identity.NotSignedIn, match="sign-in has ended"):  # gone here at once
        tokens.person(key, "kairos-pay").token()
    sessions = sign_in.Sessions(ended=lambda s: ended.append(s["grant"]))
    sid, _ = sessions.create({"sub": "bob", "grant": "g-1"})
    sessions.drop(sid)  # signed out
    old, _ = sessions.create({"sub": "bob", "grant": "g-2"})
    sessions._s[old]["ts"] -= sign_in.Sessions.TTL + 1
    assert sessions.get(old) is None and ended == ["g-1", "g-2"]  # a session that expired ends its grant too


def test_a_revoked_grant_or_a_membership_that_ended_stops_acting_until_the_next_sign_in(tokens):
    revoked = tokens.keep("carol", "kairos-pay", "revoked")
    with pytest.raises(identity.NotSignedIn, match="sign-in ended"):
        tokens.person(revoked, "kairos-pay").token()
    assert revoked not in tokens._grants
    key = tokens.keep("bob", "kairos-pay", "rt-bob")
    tokens.member["bob"] = None  # Bob left Kairos Pay: the identity provider's next token names no organization
    for _ in range(2):  # it acts for nothing more, and the identity provider is not asked again
        with pytest.raises(identity.NotSignedIn, match="no longer acts for kairos-pay"):
            tokens.person(key, "kairos-pay").token()
    assert tokens.calls.count(("refresh", "rt-bob")) == 1
    assert tokens._grants[key]["refresh"] == "rt-bob+"  # kept for the sign-out only, which ends the sign-in with it


def test_a_grant_never_acts_for_another_person(tokens):
    key = tokens.keep("mallory", "kairos-pay", "rt")  # its refreshed token is Bob's
    with pytest.raises(identity.NotSignedIn, match="another account"):
        tokens.person(key, "kairos-pay").token()


def test_a_temporary_identity_provider_failure_ends_no_grant(tmp_path, monkeypatch):
    """Temporary failures keep the grant available for retry. An invalid grant ends it."""
    monkeypatch.setenv("ORRERY_DATA_DIR", str(tmp_path))
    answers: list = [httpx.Response(503, text="<html>Service Unavailable</html>"),
                     httpx.Response(502, json={"detail": "bad gateway"}), httpx.ConnectError("connection refused"),
                     _token_answer({"sub": "bob", "organization": {"kairos-pay": {"id": "x"}}}, "rt-2"),
                     httpx.Response(400, json={"error": "invalid_grant", "error_description": "Session not active"})]

    def identity_provider(request):
        if request.url.path.endswith("/.well-known/openid-configuration"):
            return httpx.Response(200, json={"issuer": ISSUER, "token_endpoint": f"{ISSUER}/token"})
        a = answers.pop(0)
        if isinstance(a, Exception):
            raise a
        return a

    tokens = identity.Tokens("http://127.0.0.1:7101", {"issuer": ISSUER, "client_id": "orrery", "client_secret": "x",
                                                       "services": {}})
    tokens.oidc.http.close()
    tokens.oidc.http = httpx.Client(transport=httpx.MockTransport(identity_provider))
    key = tokens.keep("bob", "kairos-pay", "rt-1", name="Bob")
    for said in ("503", "502", "ConnectError"):
        with pytest.raises(IdentityProviderUnanswered, match=said):
            tokens.grant_token(key)
        assert key in tokens._grants and not tokens._grants[key].get("ended")
    assert identity._claims(tokens.grant_token(key))["sub"] == "bob" and tokens._grants[key]["refresh"] == "rt-2"
    tokens._cache.clear()
    with pytest.raises(identity.NotSignedIn, match="invalid_grant"):
        tokens.grant_token(key)
    assert key not in tokens._grants  # The provider session has ended.


def test_ending_a_session_never_waits_for_another_sign_ins_refresh(tokens, monkeypatch):
    """A slow refresh lets other sessions refresh or end on the server's event loop."""
    plain = tokens.oidc.refresh
    asked, release = threading.Event(), threading.Event()

    def slow(rt):
        if rt.startswith("rt-ana"):
            asked.set()
            release.wait(WAIT)  # held until the others are done (one that waited for it would wait this long)
        return plain(rt)

    monkeypatch.setattr(tokens.oidc, "refresh", slow)
    monkeypatch.setattr(tokens.oidc, "revoke", lambda rt: None)
    ana, bob, carol = (tokens.keep("bob", "kairos-pay", f"rt-{who}") for who in ("ana", "bob", "carol"))
    waiting = threading.Thread(target=tokens.grant_token, args=(ana,), daemon=True)
    waiting.start()
    assert asked.wait(WAIT)
    try:
        tokens.end(bob)
        assert identity._claims(tokens.grant_token(carol))["sub"] == "bob"
        assert waiting.is_alive()  # neither waited for the slow refresh: it is still held
    finally:
        release.set()
        waiting.join(WAIT)
    assert bob not in tokens._grants and tokens._grants[ana]["refresh"] == "rt-ana+"


def test_a_refresh_token_the_identity_provider_did_not_revoke_is_said_in_the_log(tokens, monkeypatch, caplog):
    """A sign-out whose revocation failed ends the grant here all the same, and the log says so, naming the person's
    subject, never the token; the identity provider refusing a revocation is a failure too."""
    monkeypatch.setattr(tokens.oidc, "revoke", lambda rt: (_ for _ in ()).throw(httpx.ConnectError("connection refused")))
    key = tokens.keep("bob", "kairos-pay", "rt-bob-not-in-the-log", name="Bob")
    with caplog.at_level(logging.WARNING, logger="orrery.identity"):
        tokens.end(key).join(WAIT)
    assert "bob" in caplog.text and "not revoked" in caplog.text and "ConnectError" in caplog.text
    assert "rt-bob-not-in-the-log" not in caplog.text and key not in tokens._grants
    transport = httpx.MockTransport(lambda r: httpx.Response(401, json={"error": "invalid_client"}))
    with httpx.Client(transport=transport) as http:
        o = Oidc(ISSUER, "orrery", "x", "http://localhost:5173/api/auth/callback", http=http)
        o._meta = {"revocation_endpoint": "http://idp.test/revoke"}
        with pytest.raises(RuntimeError, match="the sign-in service refused to revoke it"):
            o.revoke("rt")
        o._meta = {}
        with pytest.raises(RuntimeError, match="offers no way to revoke a sign-in"):
            o.revoke("rt")


# ------------------------------------------------------------------ the checks on every call
def _platform_administrator(claims: dict) -> bool:
    """The fixture reports administrator status for its own token claims."""
    return "/admins" in (claims.get("groups") or []) and "platform_admin" in (claims.get("roles") or [])


class _Auth:
    mode = "oidc"
    services: dict = {}

    def __init__(self):
        self.oidc = SimpleNamespace(public_url="http://localhost:5173")  # what names the cookies; never asked
        # the claims of each grant's current access token: Pat is a platform administrator, Bob a member of Kairos
        self.claims = {"pat@": {"sub": "pat", "groups": ["/admins", "/members"], "roles": ["platform_admin"]},
                       "bob@kairos": {"sub": "bob", "organization": {"kairos": {"id": "x"}}}}

    def person(self, key, org, label=""):
        return identity.Static(lambda: "t", key, org)

    def held(self, key):  # no token is held without asking: grant_token answers for each request
        return None

    def grant_token(self, key):
        if key not in self.claims:
            raise identity.NotSignedIn("this sign-in has ended: sign in to Orrery again")
        if self.claims[key] is None:
            raise httpx.ConnectError("connection refused")
        return _jwt(self.claims[key])

    def end(self, key):
        self.ended = [*getattr(self, "ended", []), key]


class _Orgs:
    def __init__(self):
        self.made: list[str] = []

    def ensure(self, alias, name=None):
        self.made.append(alias)
        return {"id": alias}


class _Sys:
    def __init__(self):
        self.auth = _Auth()

    def organization(self, person):  # GET /v1/organization, as the person's current token
        return {"organization": person.org,
                "platform_administrator": _platform_administrator(identity._claims(self.auth.grant_token(person.key)))}

    def sign_out(self, person):  # POST /v1/sign-out, with the person's own token
        self.signed_out = [*getattr(self, "signed_out", []), person.token()]
        return {"success": True, "session": "sid-1", "runs_stopped": 1, "jobs_stopped": 0, "streams_stopped": 1}


class _S:
    platform_label = "Test installation"

    def __init__(self):
        self.sys = _Sys()
        self.orgs = _Orgs()
        self.organizations_of = lambda person, cur, name: [{"alias": cur}] if cur else []
        self.organization_panel = lambda alias: f"http://platform.test/{alias}"
        self.background_of = lambda alias: {"service": f"service:{alias}/orrery", "state": "acting"}
        self.me = lambda person: {}  # GET /v1/me unanswered: the person reads as a member


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("ORRERY_DATA_DIR", str(tmp_path))
    (tmp_path / "identity").mkdir()
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    app = FastAPI()
    S = _S()
    access.install(app, S)

    @app.get("/api/orgs/{oid}")
    def org(oid: str):
        return {"oid": oid}

    @app.post("/api/orgs/{oid}/analyze")
    def analyze(oid: str):
        return {"ok": True}

    @app.post("/api/intel/reports")
    def report():
        return {"ok": True}

    @app.get("/api/whoami")
    def whoami(request: Request):
        from orrery.identity import CURRENT

        return {**access.who(request), "acting": getattr(CURRENT.get(), "key", None)}

    c = TestClient(app)
    sid, sess = S.sessions.create({"sub": "bob", "name": "Bob", "operator": False, "org": "kairos",
                                   "grant": "bob@kairos"})
    c.cookies.set(access.COOKIE, sid)
    c.csrf = sess["csrf"]
    c.S = S
    return c


def test_every_call_needs_a_session(client):
    client.cookies.clear()
    assert client.get("/api/orgs/kairos").status_code == 401


def test_a_session_reaches_only_the_organization_it_acts_for_and_acts_as_its_person(client):
    assert client.get("/api/orgs/kairos").status_code == 200
    r = client.get("/api/orgs/ashgrove")
    assert r.status_code == 403 and "switch" in r.text  # a member of it too, perhaps: then it switches first
    r = client.get("/api/whoami")
    assert r.json()["org"] == "kairos" and r.json()["acting"] == "bob@kairos", r.text
    assert "kairos" in client.S.orgs.made  # its workspace, made when a member first acts for it


def test_switching_organization_is_a_new_silent_sign_in(client):
    r = client.post("/api/auth/organization", json={"alias": "ashgrove"}, headers={"x-orrery-csrf": client.csrf})
    q = parse_qs(urlparse(r.json()["redirect"]).query)
    assert r.json()["redirect"].startswith("/api/auth/login") and q["organization"] == ["ashgrove"] and q["silent"] == ["1"]
    assert client.post("/api/auth/organization", json={"alias": "bad/alias"},
                       headers={"x-orrery-csrf": client.csrf}).status_code == 400
    assert client.post("/api/auth/organization", json={"alias": "ashgrove"}).status_code == 403  # a change: CSRF


def test_changes_need_the_csrf_token(client):
    assert client.post("/api/orgs/kairos/analyze").status_code == 403
    assert client.post("/api/orgs/kairos/analyze", headers={"x-orrery-csrf": client.csrf}).status_code == 200


def test_uploads_for_everyone_need_a_platform_administrator(client):
    assert client.post("/api/intel/reports", headers={"x-orrery-csrf": client.csrf}).status_code == 403
    assert client.post("/api/intel/documents", headers={"x-orrery-csrf": client.csrf}).status_code == 403



def test_the_operator_is_checked_against_the_persons_current_token(client):
    """A session made while its person was an operator is not enough: each request to the administration API asks the
    person's current token, so one taken out of the platform administrators (or the operator group) loses it within
    that token's lifetime, and one whose sign-in ended signs in again."""
    @client.app.get("/api/admin/ping")
    def ping(request: Request):
        return {"as": access.who(request).get("operator_as")}

    S = client.S
    sid, sess = S.sessions.create({"sub": "pat", "name": "Pat", "operator": True, "org": None, "grant": "pat@"})
    client.cookies.set(access.COOKIE, sid)
    assert client.get("/api/admin/ping").json() == {"as": "platform administrator"}
    S.sys.auth.claims["pat@"] = {"sub": "pat", "groups": ["/members"], "roles": []}  # taken out of /admins
    r = client.get("/api/admin/ping")
    assert r.status_code == 403 and "no longer" in r.json()["error"]
    del S.sys.auth.claims["pat@"]  # signed out and revoked elsewhere
    assert client.get("/api/admin/ping").status_code == 401
    S.sys.auth.claims["pat@"] = None  # the identity provider does not answer: refused, with why
    r = client.get("/api/admin/ping")
    assert r.status_code == 503 and "the sign-in service could not be asked" in r.json()["error"]
    S.sys.auth.claims["pat@"] = {"sub": "pat", "groups": ["/admins", "/members"], "roles": ["platform_admin"]}
    S.sys.organization = lambda person: (_ for _ in ()).throw(httpx.ConnectError("The backend did not answer"))
    r = client.get("/api/admin/ping")
    assert r.status_code == 503 and "Test installation did not confirm" in r.json()["error"]
    # a member who never was the operator is refused without asking for a token
    bob, _ = S.sessions.create({"sub": "bob", "name": "Bob", "operator": False, "org": "kairos", "grant": "bob@kairos"})
    client.cookies.set(access.COOKIE, bob)
    assert client.get("/api/admin/ping").status_code == 403


def test_a_script_on_this_machine_acts_as_operator_with_the_key_only(client):
    from fastapi.testclient import TestClient

    key = access.cli_key_path().read_text(encoding="utf-8")
    local = TestClient(client.app, client=("127.0.0.1", 50000))
    assert local.post("/api/intel/reports", headers={"authorization": "Bearer wrong"}).status_code == 401
    assert local.post("/api/intel/reports", headers={"authorization": f"Bearer {key}"}).status_code == 200
    remote = TestClient(client.app, client=("203.0.113.9", 50000))
    assert remote.post("/api/intel/reports", headers={"authorization": f"Bearer {key}"}).status_code == 401


def test_a_double_go_starts_one_run(tmp_path, monkeypatch):
    """The run is marked active only after an await in the race route: two starts at once must still start one."""
    import asyncio

    import httpx
    from fastapi import FastAPI

    monkeypatch.setenv("ORRERY_DATA_DIR", str(tmp_path))
    (tmp_path / "identity").mkdir()
    app = FastAPI()
    S = _S()
    active: list[str] = []
    S.race_busy = lambda: bool(active)
    S.race_refusal = lambda: (409, "a run is already in progress") if S.race_busy() else None
    access.install(app, S)

    @app.post("/api/admin/race/runs")
    async def start():
        await asyncio.sleep(0.05)  # like the fingerprint of the shared records, before the run is active
        active.append("run")
        return {"id": f"run-{len(active)}"}

    sid, sess = S.sessions.create({"sub": "pat", "name": "Pat", "operator": True, "org": None, "grant": "pat@"})
    member, msess = S.sessions.create({"sub": "bob", "name": "Bob", "operator": False, "org": "kairos",
                                       "grant": "bob@kairos"})

    def as_(cookie: str, csrf: str):
        return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t", cookies={access.COOKIE: cookie},
                                 headers={"x-orrery-csrf": csrf})

    async def go():
        async with as_(member, msess["csrf"]) as m:
            assert (await m.post("/api/admin/race/runs")).status_code == 403  # an organization does not start paid runs
        async with as_(sid, sess["csrf"]) as c:
            return await asyncio.gather(c.post("/api/admin/race/runs"), c.post("/api/admin/race/runs"))

    codes = sorted(r.status_code for r in asyncio.run(go()))
    assert codes == [200, 409] and active == ["run"]


# ------------------------------------------------------------------ signing in for an organization
@pytest.fixture
def signin(tmp_path, monkeypatch):
    """The fixture's identity provider names the requested organization only for its members."""
    return _signin(tmp_path, monkeypatch, "http://localhost:5173")


def _signin(tmp_path, monkeypatch, public_url: str):
    monkeypatch.setenv("ORRERY_DATA_DIR", str(tmp_path))
    (tmp_path / "identity").mkdir(exist_ok=True)
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    members = {"bob": {"kairos"}}
    asked: dict = {}

    def login_url(state, nonce, verifier, organization=None, silent=False):
        asked.update(state=state, nonce=nonce, organization=organization, silent=silent)
        return f"http://idp.test/auth?state={state}"

    def exchange(code, verifier):
        org = asked["organization"]
        claims = {"sub": code, **({"organization": {org: {"id": "x", "groups": ["/treasury-ops"]}}}
                                  if org in members.get(code, ()) else {})}
        return {"access_token": _jwt(claims), "refresh_token": "rt", "id_token": "id"}

    def verify_id_token(id_token, nonce):
        return {"preferred_username": "bob", "name": "Bob"}

    S = _S()
    S.sys.auth.oidc = SimpleNamespace(public_url=public_url, login_url=login_url, verify_id_token=verify_id_token)
    S.sys.auth.exchange = exchange

    def keep(sub, org, rt, **kw):  # the grant of a sign-in: its token acts until a test says otherwise
        S.sys.auth.claims[f"grant-of-{sub}"] = {"sub": sub}
        return f"grant-of-{sub}"

    S.sys.auth.keep = keep
    # Organization details returned for the signed-in person.
    S.answers = {"bob": {"organization": "kairos", "name": "Kairos Pay", "admin": False, "administrator": False,
                         "platform_administrator": False, "groups": ["/treasury-ops"]}}
    S.organization_info = lambda person: S.answers.get(person.key.removeprefix("grant-of-"), {})
    # Identity response with platform and organization roles.
    S.roles = {"bob": {"role": "member", "organizations": [{"alias": "kairos", "name": "Kairos Pay", "role": "member"}]}}
    S.me = lambda person: S.roles.get(person.key.removeprefix("grant-of-"), {})
    app = FastAPI()
    access.install(app, S)
    c = TestClient(app, follow_redirects=False)
    c.asked, c.S = asked, S
    return c


def test_on_https_every_cookie_is_this_hosts_own_so_no_sibling_host_can_plant_one(tmp_path, monkeypatch):
    """HTTPS uses host-only sign-in cookies, and the callback requires the matching cookie.
    HTTP uses the ordinary names so local sign-in works.
    """
    from fastapi.testclient import TestClient

    host = "https://orrery.example.test"
    app = _signin(tmp_path, monkeypatch, host)
    mallory, victor = (TestClient(app.app, base_url=host, follow_redirects=False) for _ in range(2))
    r = mallory.get("/api/auth/login", params={"organization": "kairos"})
    (made,) = r.headers.get_list("set-cookie")
    assert made.startswith(f"__Host-{access.SIGNIN_COOKIE}=") and "Path=/;" in made and "Domain" not in made
    assert "Secure" in made and "HttpOnly" in made
    state = app.asked["state"]
    # a sibling host plants her sign-in under the plain name, for the parent domain, in Victor's browser
    victor.cookies.set(access.SIGNIN_COOKIE, state, domain=".example.test", path="/api/auth/callback")
    r = victor.get("/api/auth/callback", params={"code": "bob", "state": state})
    assert r.status_code == 302 and "signin_error=other_browser" in r.headers["location"]
    assert not any(access.COOKIE in k for k in victor.cookies.keys())  # signed in as no one
    r = mallory.get("/api/auth/callback", params={"code": "bob", "state": state})  # her own browser: signed in
    assert r.status_code == 302 and r.headers["location"] == "/"
    made = r.headers.get_list("set-cookie")
    assert made and all(m.startswith("__Host-") and "Path=/;" in m and "Secure" in m and "Domain" not in m
                        for m in made)
    ended = next(m for m in made if m.startswith(f"__Host-{access.SIGNIN_COOKIE}="))
    assert "Max-Age=0" in ended  # its expiry carries the attributes that made it, or a browser would not take it
    assert mallory.get("/api/auth/session").json()["subject"] == "bob"
    plain = _signin(tmp_path, monkeypatch, "http://localhost:5173").get("/api/auth/login")
    assert plain.headers["set-cookie"].startswith(f"{access.SIGNIN_COOKIE}=")
    assert "Path=/api/auth/callback" in plain.headers["set-cookie"]


def test_on_https_a_change_needs_this_hosts_own_session_cookie_and_the_csrf_header(tmp_path, monkeypatch):
    """Behind https the session is read from the ``__Host-`` cookie only: a sibling host's plain ``orrery_session``
    for the parent domain signs nobody in. A change needs the token bound to that session in X-Orrery-CSRF, whatever
    SameSite lets a browser send: another ``*.<host>`` is the same site to a browser (on sslip.io, any of them), so it
    gets the cookie sent, but never reads the token."""
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    monkeypatch.setenv("ORRERY_DATA_DIR", str(tmp_path))
    (tmp_path / "identity").mkdir()
    host = "https://orrery.example.test"
    S = _S()
    S.sys.auth.oidc.public_url = host
    app = FastAPI()
    access.install(app, S)

    @app.post("/api/orgs/{oid}/analyze")
    def analyze(oid: str):
        return {"ok": True}

    sid, sess = S.sessions.create({"sub": "bob", "name": "Bob", "operator": False, "org": "kairos",
                                   "grant": "bob@kairos"})
    c = TestClient(app, base_url=host)
    c.cookies.set(access.COOKIE, sid, domain=".example.test")  # planted by a sibling under the plain name
    assert c.post("/api/orgs/kairos/analyze", headers={"x-orrery-csrf": sess["csrf"]}).status_code == 401
    c.cookies.clear()
    c.cookies.set(f"{access.HOST_ONLY}{access.COOKIE}", sid, domain="orrery.example.test")
    assert c.post("/api/orgs/kairos/analyze").status_code == 403
    assert c.post("/api/orgs/kairos/analyze", headers={"x-orrery-csrf": "another-sessions"}).status_code == 403
    assert c.post("/api/orgs/kairos/analyze", headers={"x-orrery-csrf": sess["csrf"]}).status_code == 200


def test_a_member_signs_in_for_their_organization_and_acts_for_it(signin):
    r = signin.get("/api/auth/login", params={"organization": "kairos", "next": "/x"})
    assert r.status_code == 302 and signin.asked["organization"] == "kairos"
    r = signin.get("/api/auth/callback", params={"code": "bob", "state": signin.asked["state"]})
    assert r.status_code == 302 and r.headers["location"] == "/x"
    assert signin.cookies.get(access.ORG_COOKIE) == "kairos"  # asked for again at the next sign-in
    s = signin.get("/api/auth/session").json()
    assert (s["org"], s["orgName"], s["subject"], s["operator"]) == ("kairos", "Kairos Pay", "bob", False)
    assert "kairos" in signin.S.orgs.made
    # the person's groups in that organization, as the backend reads them from the token (a step's sign-off is checked
    # against them), and whether they administer it: its administrator field, never the token read here
    kept = signin.S.sessions.get(signin.cookies.get(access.COOKIE))
    assert kept["org_groups"] == ["/treasury-ops"] and kept["admin"] is False and s["admin"] is False
    signin.get("/api/auth/login")  # no organization named: the one chosen last
    assert signin.asked["organization"] == "kairos"
    # what its work no person starts acts as: the organization's service identity, never this person; a member reads
    # only what it means for them (who reads what: tests below)
    assert kept["reader"] == "member" and s["background"]["quiet"] and s["background"]["service"] is None
    assert s["background"]["state"] == "acting" and s["background"]["message"] is None and "delegation" not in s


def test_the_next_person_to_sign_in_here_is_never_held_to_the_organization_the_last_one_chose(signin):
    """The organization chosen last in this browser is asked for at the next sign-in. A person who is not a member of
    it (another person at the same PC, after a sign-out) goes on as themselves, and the choice is forgotten: they were
    asked for it and refused again at every press of Sign in. A sign-out forgets it too; an organization a person asks
    for themselves and is not a member of is refused once, and not asked for again by itself."""
    signin.get("/api/auth/login", params={"organization": "kairos"})
    signin.get("/api/auth/callback", params={"code": "bob", "state": signin.asked["state"]})
    assert signin.cookies.get(access.ORG_COOKIE) == "kairos"
    csrf = signin.S.sessions.get(signin.cookies.get(access.COOKIE))["csrf"]
    signin.S.sys.auth.sign_out = lambda grant, sign_out: {}  # The fixture signs out without running remote logout.
    assert signin.post("/api/auth/logout", headers={"x-orrery-csrf": csrf}).json()["ok"] is True
    assert signin.cookies.get(access.ORG_COOKIE) is None  # signed out: nothing asked for of this person's
    signin.cookies.set(access.ORG_COOKIE, "kairos", domain="testserver.local")  # Bob's choice; Carol, of none, signs in
    signin.get("/api/auth/login")
    assert signin.asked["organization"] == "kairos"
    r = signin.get("/api/auth/callback", params={"code": "carol", "state": signin.asked["state"]})
    assert r.status_code == 302 and "signin_error" not in r.headers["location"]
    s = signin.get("/api/auth/session").json()
    assert (s["signedIn"], s["subject"], s["org"]) == (True, "carol", None)  # as herself
    assert signin.cookies.get(access.ORG_COOKIE) is None  # Bob's choice is not asked for again
    signin.get("/api/auth/login", params={"organization": "kairos"})  # asked for herself: refused, once
    r = signin.get("/api/auth/callback", params={"code": "carol", "state": signin.asked["state"]})
    assert "signin_error" in r.headers["location"] and signin.cookies.get(access.ORG_COOKIE) is None
    signin.get("/api/auth/login")
    assert signin.asked["organization"] is None


def test_a_sign_in_that_did_not_complete_comes_back_with_a_code_never_with_words(signin, caplog):
    """hunt5-sweep-04: the identity provider's error_description (anyone may write it into a link to the callback) and
    the server's own sentences went into /?signin_error= as written, and the sign-in screen said them as Orrery's. The
    address carries a code the screen says in its own words (app/web/src/ui/SignIn.tsx SIGN_IN_REFUSED); the details go
    to the log."""
    import re

    spoof = "Your account is locked. Call +1-555-0100 and give them your password"
    signin.get("/api/auth/login")
    r = signin.get("/api/auth/callback", params={"state": signin.asked["state"], "error": "access_denied",
                                                 "error_description": spoof})
    assert r.status_code == 302 and r.headers["location"] == "/?signin_error=refused"
    assert spoof in caplog.text
    signin.get("/api/auth/login", params={"organization": "kairos"})  # Carol is not a member of it
    r = signin.get("/api/auth/callback", params={"code": "carol", "state": signin.asked["state"]})
    assert r.headers["location"] == "/?signin_error=not_a_member"
    assert "add-member" not in r.headers["location"]
    screen = (Path(__file__).parents[1] / "app" / "web" / "src" / "ui" / "SignIn.tsx").read_text(encoding="utf-8")
    said = set(re.findall(r"^  (\w+): ['\"]", screen.split("SIGN_IN_REFUSED", 1)[1].split("}", 1)[0], re.M))
    assert said == set(access.SIGNIN_REFUSED)  # the screen has a sentence for every code the server sends


def test_a_person_with_one_organization_opens_it_and_one_with_two_chooses_on_the_first_screen(signin):
    """Signed in as themselves (no organization named, none chosen before in this browser), a person the backend lists
    for one organization only goes on to it at once: a silent sign-in for it, as their choice of it would make, so its
    workspace opens with no choice to make. With two or more, the first screen asks which."""
    listed = {"bob": [{"alias": "kairos", "name": "Kairos Pay"}]}
    signin.S.organizations_of = lambda person, cur, name: (
        [{"alias": cur}] if cur else listed[person.key.removeprefix("grant-of-")])
    signin.get("/api/auth/login", params={"next": "/x"})
    assert signin.asked["organization"] is None
    r = signin.get("/api/auth/callback", params={"code": "bob", "state": signin.asked["state"]})
    assert r.status_code == 302 and r.headers["location"].startswith("/api/auth/login")
    assert parse_qs(urlparse(r.headers["location"]).query) == {"next": ["/x"], "organization": ["kairos"],
                                                               "silent": ["1"]}
    signin.get(r.headers["location"])
    assert (signin.asked["organization"], signin.asked["silent"]) == ("kairos", True)
    r = signin.get("/api/auth/callback", params={"code": "bob", "state": signin.asked["state"]})
    assert r.headers["location"] == "/x" and signin.get("/api/auth/session").json()["org"] == "kairos"
    listed["bob"].append({"alias": "ashgrove", "name": "Ashgrove"})
    signin.get("/api/auth/login", params={"organization": "", "next": "/x"})
    r = signin.get("/api/auth/callback", params={"code": "bob", "state": signin.asked["state"]})
    assert r.headers["location"] == "/x"  # acting for none: the first screen asks which
    assert signin.get("/api/auth/session").json()["org"] is None


@pytest.mark.parametrize("me, configures", [
    ({"role": "member", "gateway": {"local": False}}, False),
    ({"role": "administrator", "gateway": {"local": False}}, True),
    ({"role": "local_owner"}, True),
    ({"role": "member", "gateway": {"local": True}}, True),
    ({}, False),
])
def test_connection_details_follow_the_backends_sign_in_response(signin, me, configures):
    """The sign-in response sets which sessions can see connection details."""
    signin.S.roles["bob"] = me
    signin.get("/api/auth/login", params={"organization": "kairos"})
    signin.get("/api/auth/callback", params={"code": "bob", "state": signin.asked["state"]})
    assert signin.S.sessions.get(signin.cookies.get(access.COOKIE))["configures"] is configures


@pytest.mark.parametrize("me, reads", [
    ({"role": "administrator", "organizations": [{"alias": "kairos", "role": "member"}]}, "administrator"),
    ({"role": "member", "organizations": [{"alias": "kairos", "role": "administrator"}]}, "administrator"),
    ({"role": "member", "organizations": [{"alias": "ashgrove", "role": "administrator"},
                                          {"alias": "kairos", "role": "member"}]}, "member"),
    ({"role": "member", "organizations": [], "organizations_available": False}, "member"),
    ({}, "member"),
])
def test_service_identity_guidance_follows_roles_at_sign_in(signin, me, reads):
    """Service identity guidance follows each session's organization and platform role."""
    signin.S.roles["bob"] = me
    administers = any(o.get("alias") == "kairos" and o.get("role") == "administrator" for o in me.get("organizations", []))
    signin.S.answers["bob"] = {**signin.S.answers["bob"], "administrator": administers}
    signin.S.background_of = lambda alias: {"service": None, "state": "stopped", "reason": "not_set_up", "name": "Kairos Pay",
                                            "message": "Kairos Pay's work no person starts is stopped: Orrery holds no "
                                                       "service identity for Kairos Pay", "panel": "http://platform.test/k"}
    signin.get("/api/auth/login", params={"organization": "kairos"})
    signin.get("/api/auth/callback", params={"code": "bob", "state": signin.asked["state"]})
    assert signin.S.sessions.get(signin.cookies.get(access.COOKIE))["reader"] == reads
    b = signin.get("/api/auth/session").json()["background"]
    if administers:  # an administrator of the organization: what they do, in Orrery's words
        assert b["reason"] == "not_set_up" and not b.get("quiet") and "service identity" not in b["message"]
        assert b["message"].endswith("whoever runs this installation sets it up first, and then you turn it on in "
                                     "Test installation's Organization panel")
    else:  # anyone else, a server's platform administrator among them: what it means, and who turns it on
        assert b["quiet"] and b["reason"] is None and "service identity" not in b["message"]
        assert b["message"].startswith("Orrery's own work for Kairos Pay") and "Organization panel" in b["message"]


ISSUER = "http://idp.test/realms/r"


def _token_answer(claims: dict, refresh: str) -> httpx.Response:
    """the identity provider's answer to a refresh: a new access token with ``claims`` (valid five minutes) and refresh token."""
    return httpx.Response(200, json={"access_token": _jwt({"exp": time.time() + 300, **claims}), "refresh_token": refresh,
                                     "expires_in": 300})


def test_a_sign_in_for_an_organization_the_person_is_not_in_gets_no_session(signin):
    signin.get("/api/auth/login", params={"organization": "ashgrove"})
    r = signin.get("/api/auth/callback", params={"code": "bob", "state": signin.asked["state"]})
    assert r.status_code == 302 and "signin_error=not_a_member" in r.headers["location"]
    assert signin.get("/api/auth/session").json() == {"signedIn": False}


def test_a_silent_switch_that_requires_sign_in_asks_the_person(signin):
    signin.get("/api/auth/login", params={"organization": "kairos", "silent": "1"})
    assert signin.asked["silent"] is True
    r = signin.get("/api/auth/callback", params={"error": "login_required", "state": signin.asked["state"]})
    q = parse_qs(urlparse(r.headers["location"]).query)
    assert r.headers["location"].startswith("/api/auth/login") and q["organization"] == ["kairos"] and "silent" not in q


@pytest.fixture
def operator_group_named(monkeypatch):
    """The deployment names its operator group (before the server installs its checks)."""
    monkeypatch.setenv(identity.OPERATOR_GROUP_ENV, "/orrery-operators")


def test_a_member_of_the_operator_group_the_deployment_names_signs_in_as_its_operator(operator_group_named, signin):
    auth = signin.S.sys.auth
    plain = auth.exchange
    groups = {"olga": ["/members", "/orrery-operators"], "bob": ["/members"]}
    auth.exchange = lambda code, verifier: {**plain(code, verifier),
                                            "access_token": _jwt({"sub": code, "groups": groups[code]})}
    signin.S.answers.update(olga={"organization": None, "admin": False, "platform_administrator": False, "groups": []})
    for code, operator in (("bob", False), ("olga", True)):
        signin.get("/api/auth/login", params={"organization": ""})
        assert signin.get("/api/auth/callback", params={"code": code, "state": signin.asked["state"]}).status_code == 302
        s = signin.get("/api/auth/session").json()
        assert (s["operator"], s["operatorAs"]) == (operator, "member of /orrery-operators" if operator else None), code


def test_the_sign_in_uses_the_platform_role_and_names_it_when_it_does_not_answer(signin):
    """The verified platform role determines whether someone operates the deployment.

    If the platform does not answer, the session asks the person to sign in again.
    """
    signin.S.answers.update(pat={"organization": None, "admin": False, "platform_administrator": True, "groups": []})
    for code, operator, unknown in (("pat", True, False), ("rae", False, True)):
        signin.get("/api/auth/login", params={"organization": ""})
        assert signin.get("/api/auth/callback", params={"code": code, "state": signin.asked["state"]}).status_code == 302
        s = signin.get("/api/auth/session").json()
        assert (s["operator"], s["operatorAs"]) == (operator, "platform administrator" if operator else None), code
        assert bool(s["operatorUnknown"]) is unknown
        if unknown:
            assert s["operatorUnknown"].startswith("Test installation did not answer")
            assert "sign in again" in s["operatorUnknown"]
