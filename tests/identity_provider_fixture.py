"""A stand-in OpenID Connect identity provider at the HTTP boundary, for tests of the sign-in and of its keys.

It imports no test module, so a test module of any suite may use it: ``IdentityProvider`` answers httpx's
``MockTransport``; ``_jwt`` makes an unsigned token, ``_rsa`` and ``_jwk`` make the signing keys it publishes."""
from __future__ import annotations

import base64
import json
import threading
import time
import uuid
from functools import lru_cache
from urllib.parse import parse_qs

import httpx

ISSUER = "http://idp.test/realms/r"


def _jwt(claims: dict) -> str:
    enc = lambda d: base64.urlsafe_b64encode(json.dumps(d).encode()).rstrip(b"=").decode()  # noqa: E731
    return f"{enc({'alg': 'none'})}.{enc(claims)}.sig"


LOGOUT_EVENT = "http://schemas.openid.net/event/backchannel-logout"


@lru_cache(maxsize=None)
def _rsa(name: str):
    """An RSA key (RS256, as an identity provider signs): ``name`` tells one from another."""
    from cryptography.hazmat.primitives.asymmetric import rsa

    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


def _jwk(key, kid: str, use: str = "sig", alg: str = "RS256") -> dict:
    from jwt.algorithms import RSAAlgorithm

    return {**RSAAlgorithm.to_jwk(key.public_key(), as_dict=True), "kid": kid, "use": use, "alg": alg}


class IdentityProvider:
    """An identity provider at the HTTP boundary: discovery, refresh (each answered by the next of ``refreshes``, else
    ``invalid_grant``: the sign-in's session has ended), end-session, revocation and its signing keys (``certs``: a
    signing key and an encryption key, as a provider publishes them; ``keys_down`` an exception class it raises instead,
    ``keys_held`` an event it waits for first), each recorded in ``said``. ``logout(...)`` signs a logout token."""

    def __init__(self, task_world=None):
        self.task_world = task_world
        self.issuer = task_world.issuer if task_world is not None else ISSUER
        self.refreshes: list[httpx.Response] = []
        self.said: list[tuple] = []
        self.issued: dict[str, dict] = {}
        self.keys_down: type[Exception] | None = None
        self.keys_held: threading.Event | None = None
        self.keys_timeouts: list = []  # the timeout each request for the keys was sent with

    def __call__(self, request: httpx.Request) -> httpx.Response:
        path, form = request.url.path, parse_qs(request.content.decode() or "")
        if path.endswith("/.well-known/openid-configuration"):
            return httpx.Response(200, json={"issuer": self.issuer, "token_endpoint": f"{self.issuer}/token",
                                             "authorization_endpoint": f"{self.issuer}/auth",
                                             "end_session_endpoint": f"{self.issuer}/logout",
                                             "revocation_endpoint": f"{self.issuer}/revoke", "jwks_uri": f"{self.issuer}/certs"})
        if path.endswith("/certs"):
            self.said.append(("certs", ""))
            self.keys_timeouts.append((request.extensions.get("timeout") or {}).get("read"))
            if self.keys_held is not None:
                self.keys_held.wait(10)
            if self.keys_down is not None:
                raise self.keys_down("timed out", request=request)
            return httpx.Response(200, json={"keys": [_jwk(_rsa("enc"), "k-enc", "enc", "RSA-OAEP"),
                                                      _jwk(_rsa("provider"), "k1")]})
        if path.endswith("/token"):
            self.said.append(("refresh", form.get("refresh_token", [""])[0]))
            if self.refreshes:
                response = self.refreshes.pop(0)
                return self.task_world.refresh(response, form.get("refresh_token", [""])[0]) if self.task_world else response
            if self.task_world is not None:
                self.task_world.end_refresh(form.get("refresh_token", [""])[0])
            return httpx.Response(400, json={"error": "invalid_grant", "error_description": "Session not active"})
        if path.endswith("/logout"):
            self.said.append(("end_session", form.get("refresh_token", [""])[0]))
            if self.task_world is not None:
                self.task_world.end_refresh(form.get("refresh_token", [""])[0])
            return httpx.Response(204)
        self.said.append(("revoke", form.get("token", [""])[0]))
        return httpx.Response(200)

    def issue(self, sub: str, org: str | None, session: str | None = None) -> str:
        """An authorization code for ``sub``, signed in for ``org`` in the provider session ``session`` (a new one by
        default: the tokens' ``sid``)."""
        code = f"code-{sub}-{time.time_ns()}"
        sid = session or f"kc-{uuid.uuid4().hex[:12]}"
        at = _jwt({"sub": sub, "exp": time.time() + 300, **({"organization": {org: {"id": "x"}}} if org else {}),
                   "preferred_username": sub, "sid": sid})
        if self.task_world is not None:
            at = self.task_world.issue(sub, org, sid, f"rt-{sub}-{sid}")
        self.issued[code] = {"access_token": at, "refresh_token": f"rt-{sub}-{sid}", "id_token": json.dumps(
            {"sub": sub, "preferred_username": sub, "name": sub.title(), "sid": sid})}
        return code

    def logout(self, *, key: str = "provider", kid: str = "k1", alg: str = "RS256", **claims) -> str:
        """A logout token as the provider signs it for the client (``claims`` replace or, as None, leave out what it
        holds): its back-channel logout event, issued now, an id of its own."""
        import jwt

        now = int(time.time())
        body = {"iss": self.issuer, "aud": "orrery", "iat": now, "exp": now + 120, "jti": uuid.uuid4().hex, "typ": "Logout",
                "events": {LOGOUT_EVENT: {}}, **claims}
        secret = "a-shared-secret-of-more-than-32-bytes" if alg == "HS256" else _rsa(key)
        return jwt.encode({k: v for k, v in body.items() if v is not None}, secret, algorithm=alg,
                          headers={"kid": kid})

    def answer(self, sub: str, org: str | None, refresh: str) -> httpx.Response:
        """A refresh's answer: a new access token for ``sub`` naming ``org`` (None: the person left it)."""
        if self.task_world is not None:
            return self.task_world.answer(sub, org, refresh)
        return httpx.Response(200, json={"access_token": _jwt({"sub": sub, "exp": time.time() + 300,
                                                               **({"organization": {org: {"id": "x"}}} if org else {})}),
                                         "refresh_token": refresh, "expires_in": 300})
