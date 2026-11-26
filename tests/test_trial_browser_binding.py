"""In-process TW13 route checks: no launcher, listener, external sign-in or agent call."""
import os
import sys
import unittest
from http.cookies import SimpleCookie
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock, patch
from urllib.parse import urlsplit

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from agent_backend_switch.backend import BackendChoice, write

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app" / "server"))
from orrery import access, backend, samples  # noqa: E402
from orrery.store import OrgStore  # noqa: E402

API = "http://127.0.0.1:8787"
WEB = "http://localhost:5173"
SAMPLE = "ashgrove-settlement"
WORKSPACE = f"/api/orgs/{SAMPLE}/workspace"
OPEN, LINK, SESSION = "/api/trial/open", "/api/trial/link", "/api/auth/session"
SWITCH = "/api/trial/organization"
LOGOUT = "/api/auth/logout"
EXTERNAL = [("GET", "/api/auth/login"), ("GET", "/api/auth/callback"),
            ("POST", "/api/auth/organization"), ("POST", "/api/auth/backchannel-logout")]


def client(app, base_url=WEB, peer="127.0.0.1", **kwargs):
    return TestClient(app, base_url=base_url, client=(peer, 50000), follow_redirects=False, **kwargs)


class TestTrialBrowserBinding(unittest.TestCase):
    def setUp(self):
        self.data = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, ORRERY_DATA_DIR=str(self.data), ORRERY_PUBLIC_URL=WEB,
                                     ORRERY_TRIAL_SAMPLE=SAMPLE, ORRERY_OPERATOR_GROUP=""))
        write(self.data / "identity", BackendChoice("none"))
        self.app = self.trial_app()
        self.browser = self.open_client(self.app)

    def trial_app(self):
        s = SimpleNamespace(trial=True, orgs=OrgStore(self.data, None))
        choice = backend.require_choice(self.data)
        s.sys = backend.TrialServices(backend.open_ports(s, choice, root=ROOT, data_dir=self.data,
                                                         mcp_url=f"{API}/mcp/"))
        self.addCleanup(s.sys.close)
        s.background_of = lambda _: None  # a mock-agent trial has no background notice
        app = FastAPI()
        access.install(app, s)

        # As in app.py, apply the real loopback policy outside the whole access layer.
        @app.middleware("http")
        async def loopback(request: Request, call_next):
            if not backend.loopback_request(request.scope):
                return JSONResponse({"error": "A local trial is accessible on this computer only."}, status_code=403)
            return await call_next(request)

        @app.get("/")
        @app.get("/api/health")
        @app.get("/api/local-stop")
        def public_page():
            return {"ready": True}

        @app.api_route("/api/orgs/{alias}/workspace", methods=["GET", "POST"])
        def workspace(alias: str, request: Request):
            # The same session lookup as app.py's actor middleware, exercised with the bundled Identity port.
            actor = s.sys.person(s.sessions.get(s.cookies.get(request, access.COOKIE)))
            return {"org": actor.org, "subject": access.who(request)["sub"]}

        @app.get("/api/admin/trial-test")
        def operator(request: Request):
            return {"operatorAs": access.who(request)["operator_as"]}

        @app.get("/api/stream-session")
        async def stream_session(request: Request):
            told = []
            unwatch = access.when_ended(s, request, lambda: told.append(True))
            try:
                return {"ended": await access.lasting(s, request)(), "notified": bool(told)}
            finally:
                unwatch()

        return app

    def open_client(self, app, *args, **kwargs):
        browser = client(app, *args, **kwargs)
        self.addCleanup(browser.close)
        return browser

    def cli_headers(self):
        return {"Authorization": f"Bearer {access.cli_key_path().read_text(encoding='utf-8').strip()}"}

    def issue(self, app=None):
        cli = self.open_client(app if app is not None else self.app, API)
        response = cli.post(LINK, headers=self.cli_headers())
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["cache-control"], "no-store")
        url = response.json()["url"]
        parts = urlsplit(url)
        self.assertEqual((parts.scheme, parts.netloc, parts.path), ("http", "localhost:5173", OPEN))
        return url

    def assert_link_redirect(self, response, target):
        self.assertEqual((response.status_code, response.headers["location"]), (302, target))
        self.assertEqual(response.headers["cache-control"], "no-store")
        self.assertEqual(response.headers["referrer-policy"], "no-referrer")
        self.assertNotIn("set-cookie", response.headers)

    def test_open_once_and_reload_in_the_chosen_sample(self):
        unsigned = self.browser.get(SESSION).json()
        self.assertFalse(unsigned["signedIn"])
        self.assertIn("Use sample data only", unsigned["trial"]["banner"])
        self.assertEqual(self.browser.get(WORKSPACE).status_code, 401)
        link = self.issue()
        opened = self.browser.get(link)
        self.assertEqual((opened.status_code, opened.headers["location"]), (302, "/"))
        self.assertEqual(opened.headers["cache-control"], "no-store")
        self.assertEqual(opened.headers["referrer-policy"], "no-referrer")
        cookie, = SimpleCookie(opened.headers["set-cookie"]).values()
        self.assertTrue(cookie["httponly"] and int(cookie["max-age"]) > 0)
        self.assertEqual((cookie["path"], cookie["samesite"].lower(), cookie["domain"]), ("/", "strict", ""))
        self.assertEqual(self.browser.get(opened.headers["location"]).status_code, 200)
        session = self.browser.get(SESSION).json()
        self.assertTrue(session["signedIn"])
        self.assertEqual((session["subject"], session["org"], session["orgName"]),
                         ("local-trial-user", SAMPLE, "Ashgrove Settlement"))
        self.assertEqual([o["alias"] for o in session["organizations"]], [s["id"] for s in samples.listed()])
        self.assertEqual(self.browser.get(SESSION).json(), session)
        self.assertEqual(self.browser.get(WORKSPACE).json(), {"org": SAMPLE, "subject": "local-trial-user"})
        self.assertEqual(self.browser.get("/api/stream-session").json(), {"ended": None, "notified": False})
        self.assertEqual(self.browser.get("/api/orgs/kairos-pay/workspace").status_code, 403)
        self.assertEqual(self.browser.post(WORKSPACE).status_code, 403)
        self.assertEqual(self.browser.post(WORKSPACE, headers={"X-Orrery-CSRF": "wrong"}).status_code, 403)
        self.assertEqual(self.browser.post(WORKSPACE, headers={"X-Orrery-CSRF": session["csrf"]}).status_code, 200)

        other = self.open_client(self.app)
        for old in (link, OPEN + "?key=unknown", OPEN):
            with self.subTest(path=urlsplit(old).path, unknown=old != link):
                self.assert_link_redirect(self.browser.get(old), "/")
                self.assert_link_redirect(other.get(old), "/?trial_link=used")
                self.assertFalse(other.get(SESSION).json()["signedIn"])
        self.assertEqual(self.browser.get(SESSION).json(), session)

    def test_only_a_bound_browser_can_switch_to_a_shipped_sample_with_its_csrf(self):
        alias = "kairos-pay"
        body = {"alias": alias, "next": "/"}
        workspace = f"/api/orgs/{alias}/workspace"
        self.assertEqual(self.browser.post(SWITCH, json=body).status_code, 401)
        cli = self.open_client(self.app, API)
        self.assertEqual(cli.post(SWITCH, json=body, headers=self.cli_headers()).status_code, 401)
        self.assertEqual(self.browser.get(self.issue()).status_code, 302)
        before = self.browser.get(SESSION).json()
        self.assertTrue(before["trial"] and before["operator"])
        self.assertEqual(self.browser.get("/api/admin/trial-test").json(), {"operatorAs": "local trial browser"})
        other = self.open_client(self.app)
        self.assertEqual(other.get(self.issue()).status_code, 302)
        other_session = other.get(SESSION).json()
        self.assertEqual(self.browser.post(SWITCH, json=body).status_code, 403)
        self.assertEqual(self.browser.post(SWITCH, json=body, headers={"X-Orrery-CSRF": other_session["csrf"]})
                         .status_code, 403)
        headers = {"X-Orrery-CSRF": before["csrf"]}
        for invalid in (None, "not-a-shipped-sample", [alias]):
            with self.subTest(alias=invalid):
                self.assertEqual(self.browser.post(SWITCH, json={"alias": invalid}, headers=headers).status_code, 400)
        self.assertEqual(self.browser.post(SWITCH, json=body, headers={**headers, "Host": "foreign.example.test"})
                         .status_code, 403)
        nonlocal_peer = self.open_client(self.app, peer="192.0.2.20", cookies=self.browser.cookies)
        self.assertEqual(nonlocal_peer.post(SWITCH, json=body, headers=headers).status_code, 403)
        self.assertEqual(self.browser.get(SESSION).json(), before)

        switched = self.browser.post(SWITCH, json=body, headers=headers)
        self.assertEqual((switched.status_code, switched.json()), (200, {"redirect": "/"}))
        self.assertEqual(self.browser.get(switched.json()["redirect"]).status_code, 200)
        after = self.browser.get(SESSION).json()
        self.assertEqual(after, {**before, "org": alias, "orgName": samples.sample(alias)["name"]})
        self.assertEqual(self.browser.get(WORKSPACE).status_code, 403)
        self.assertEqual(self.browser.post(workspace, headers=headers).json(),
                         {"org": alias, "subject": "local-trial-user"})
        self.assertEqual(other.get(SESSION).json(), other_session)
        restarted = self.open_client(self.trial_app(), cookies=self.browser.cookies)
        self.assertEqual(restarted.get(SESSION).json(), after)

    def test_restart_preserves_binding_csrf_and_pending_link_but_rotates_cli_key(self):
        consumed = self.issue()
        self.assertEqual(self.browser.get(consumed).status_code, 302)
        session = self.browser.get(SESSION).json()
        pending = self.issue()
        old_cli = self.cli_headers()

        restarted = self.trial_app()  # fresh access layer and backend, same disk and browser cookie
        browser = self.open_client(restarted, cookies=self.browser.cookies)
        self.assertEqual(browser.get(SESSION).json(), session)
        self.assertEqual(browser.post(WORKSPACE, headers={"X-Orrery-CSRF": session["csrf"]}).status_code, 200)
        self.assertEqual(self.open_client(restarted, API).post(LINK, headers=old_cli).status_code, 401)
        other = self.open_client(restarted)
        self.assert_link_redirect(other.get(consumed), "/?trial_link=used")
        self.assertEqual(other.get(pending).status_code, 302)
        self.assertNotEqual(other.get(SESSION).json()["csrf"], session["csrf"])
        self.issue(restarted)

    def test_only_cli_can_replace_a_pending_link_without_unbinding_existing_browser(self):
        self.assertEqual(self.browser.get(self.issue()).status_code, 302)
        session = self.browser.get(SESSION).json()
        pending = self.issue()
        cli = self.open_client(self.app, API)
        self.assertEqual(cli.post(LINK, headers={"Authorization": "Bearer wrong"}).status_code, 401)
        self.assertEqual(self.browser.post(LINK, headers={"X-Orrery-CSRF": session["csrf"]}).status_code, 401)
        self.assertEqual(self.open_client(self.app).get(pending).status_code, 302)  # refusals did not rotate it
        replaced = self.issue()
        newest = self.issue()
        other = self.open_client(self.app)
        self.assert_link_redirect(other.get(replaced), "/?trial_link=used")
        self.assertEqual(other.get(newest).status_code, 302)
        self.assertEqual(self.browser.get(SESSION).json(), session)

    def test_trial_external_sign_in_is_missing_and_logout_does_not_unbind(self):
        self.assertEqual(self.browser.get(self.issue()).status_code, 302)
        for method, path in EXTERNAL:
            with self.subTest(path=path):
                response = self.browser.request(method, path)
                self.assertEqual(response.status_code, 404)
                self.assertNotIn("location", response.headers)
        before = self.browser.get(SESSION).json()
        response = self.browser.post(LOGOUT)
        self.assertEqual((response.status_code, response.json()), (200, {"ok": True}))
        self.assertNotIn("set-cookie", response.headers)
        self.assertEqual(self.browser.get(SESSION).json(), before)

    def test_foreign_host_is_refused_even_on_public_auth_and_maintenance_paths(self):
        self.assertEqual(self.browser.get(self.issue()).status_code, 302)
        pending = self.issue()
        headers = {"Host": "foreign.example.test", **self.cli_headers()}
        paths = [("GET", p) for p in ("/", "/api/health", "/api/local-stop", "/mcp/", SESSION, WORKSPACE, pending)]
        for method, path in [*paths, *EXTERNAL, ("POST", LINK), ("POST", LOGOUT)]:
            with self.subTest(method=method, path=urlsplit(path).path):
                response = self.browser.request(method, path, headers=headers)
                self.assertEqual(response.status_code, 403)
                self.assertNotIn("set-cookie", response.headers)
        nonlocal_peer = self.open_client(self.app, peer="192.0.2.20")
        self.assertEqual(nonlocal_peer.get(pending).status_code, 403)
        self.assertEqual(nonlocal_peer.post(LINK, headers=self.cli_headers()).status_code, 403)
        self.assertEqual(self.open_client(self.app).get(pending).status_code, 302)  # neither consumed nor replaced


class TestPlatformSignIn(unittest.TestCase):
    def test_platform_sign_in_callback_and_logout_are_unchanged(self):
        data = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, ORRERY_DATA_DIR=str(data), ORRERY_OPERATOR_GROUP=""))
        auth = Mock(services={})
        auth.oidc.public_url = "https://orrery.example.test"
        auth.oidc.login_url.return_value = "https://idp.example.test/authorize"
        auth.oidc.verify_id_token.return_value = {"name": "Platform member", "sid": "test-keycloak-session"}
        auth.exchange.return_value = {"id_token": "id", "access_token": "access", "refresh_token": "refresh"}
        auth.keep.return_value = "platform-grant"
        auth.sign_out.return_value = {}
        s = SimpleNamespace(platform_label="Test platform",
                            sys=SimpleNamespace(auth=auth, sign_out=Mock()), orgs=OrgStore(data, None),
                            organization_info=lambda _: {"name": "Platform", "administrator": False},
                            organizations_of=lambda *_: [{"alias": "platform", "name": "Platform"}], me=lambda _: {},
                            background_of=lambda _: None, organization_panel=lambda _: "https://platform.example.test")
        app = FastAPI()
        access.install(app, s)
        with client(app, auth.oidc.public_url) as browser:
            self.assertEqual(browser.get(OPEN).status_code, 404)
            self.assertEqual(browser.post(LINK).status_code, 404)
            start = browser.get("/api/auth/login", params={"organization": "platform", "next": "/workspace"})
            self.assertEqual((start.status_code, start.headers["location"]), (302, auth.oidc.login_url.return_value))
            state = auth.oidc.login_url.call_args.args[0]
            with patch.object(access, "_claims", return_value={"sub": "platform-member", "organization": ["platform"]}):
                callback = browser.get(access.CALLBACK, params={"state": state, "code": "test-code"})
            self.assertEqual((callback.status_code, callback.headers["location"]), (302, "/workspace"))
            self.assertIn("__Host-orrery_session", browser.cookies)
            session = browser.get(SESSION).json()
            self.assertTrue(session["signedIn"])
            self.assertEqual((session["subject"], session["org"]), ("platform-member", "platform"))
            self.assertNotIn("trial", session)
            headers = {"X-Orrery-CSRF": session["csrf"]}
            self.assertEqual(browser.post(SWITCH, json={"alias": SAMPLE}, headers=headers).status_code, 404)
            switch = browser.post("/api/auth/organization", json={"alias": "platform", "next": "/workspace"},
                                  headers=headers)
            self.assertEqual((switch.status_code, switch.json()),
                             (200, {"redirect": access.login_path("platform", silent=True, next_path="/workspace")}))
            self.assertEqual(browser.post(LOGOUT).status_code, 403)
            self.assertEqual(browser.post(LOGOUT, headers={"X-Orrery-CSRF": session["csrf"]}).status_code, 200)
            auth.sign_out.assert_called_once_with("platform-grant", s.sys.sign_out)
            self.assertFalse(browser.get(SESSION).json()["signedIn"])
