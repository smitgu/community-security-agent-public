"""OpenID Connect requests and token verification.

Method                          Purpose
meta                            discovery document, cached after the first fetch
signing_key                     cached public signing key for a token's kid
login_url                       PKCE sign-in, optional organization scope, silent sign-in
exchange                        authorization-code exchange
refresh / client_credentials    token grants
verify_id_token                 signature, issuer, audience, nonce
verify_access_token             signature, issuer, authorized client
verify_logout_token             back-channel logout event and replay check
revoke / end_session            server-side sign-out
logout_url / configured         browser sign-out URL, readiness

The caller supplies the settings and the HTTP client. The discovery document, signing keys and logout
replay IDs are cached in memory only, and calls that fetch them block, so run them on a worker thread.
"""
from __future__ import annotations

import base64
import hashlib
import threading
import time
from urllib.parse import urlencode

import httpx
import jwt

SIGNING_ALGORITHMS = ["RS256", "ES256", "EdDSA"]
JWKS_TIMEOUT = 5.0
KEYS_AGAIN = 30.0
BACKCHANNEL_LOGOUT_EVENT = "http://schemas.openid.net/event/backchannel-logout"
LOGOUT_TOKEN_MAX_AGE = 300
CLOCK_SKEW = 5


class OAuthRefused(PermissionError):
    """An OAuth error returned by the identity provider in a 4xx response."""

    def __init__(self, error: str, description: str = "") -> None:
        super().__init__(f"{error}: {description}" if description else error)
        self.error, self.description = error, description


class IdentityProviderUnanswered(RuntimeError):
    """The identity provider gave no usable answer to a token request."""


class KeysUnavailable(IdentityProviderUnanswered):
    """The identity provider's signing keys could not be fetched now."""


class LogoutRefused(ValueError):
    """The supplied token is not a valid, unused back-channel logout token."""


class Oidc:
    def __init__(self, issuer: str, client_id: str, secret: str, redirect_uri: str, *,
                 http: httpx.Client, public_url: str | None = None) -> None:
        self.issuer = issuer.rstrip("/")
        self.client_id = client_id
        self._secret = secret
        self.redirect_uri = redirect_uri
        self.public_url = public_url.rstrip("/") if public_url is not None else None
        self.http = http
        self._meta: dict | None = None
        self._keys: dict[str | None, object] = {}
        self._keys_at = 0.0
        self._keys_failed: str | None = None
        self._keys_lock = threading.Lock()
        self._logouts: dict[str, float] = {}
        self._logouts_lock = threading.Lock()

    @property
    def configured(self) -> bool:
        return bool(self.issuer and self._secret)

    def meta(self, timeout: float = 30.0) -> dict:
        if self._meta is None:
            response = self.http.get(f"{self.issuer}/.well-known/openid-configuration", timeout=timeout)
            response.raise_for_status()
            meta = response.json()
            if not isinstance(meta, dict) or meta.get("issuer", "").rstrip("/") != self.issuer:
                raise RuntimeError("the sign-in service's discovery names a different issuer")
            self._meta = meta
        return self._meta

    def _fetch_keys(self) -> None:
        """Fetch while holding _keys_lock; throttle failed attempts as well."""
        self._keys_at = time.monotonic()
        try:
            response = self.http.get(self.meta(JWKS_TIMEOUT)["jwks_uri"], timeout=JWKS_TIMEOUT)
            response.raise_for_status()
            found = jwt.PyJWKSet.from_dict(response.json()).keys
        except (httpx.HTTPError, ValueError, KeyError, RuntimeError, jwt.PyJWTError) as error:
            self._keys_failed = (f"the signing keys of the sign-in service at {self.issuer} could not be fetched "
                                 f"within {JWKS_TIMEOUT:g} s: {type(error).__name__}: {str(error)[:200]}")
            raise KeysUnavailable(self._keys_failed) from None
        self._keys = {key.key_id: key.key for key in found if key.public_key_use in (None, "sig")}
        self._keys_failed = None

    def signing_key(self, token: str):
        """Return the token's public key, fetching at most once per KEYS_AGAIN.

        Cached keys remain usable after an unsuccessful refresh. An unknown key
        raises jwt.InvalidTokenError; an unanswered fetch raises KeysUnavailable.
        """
        kid = jwt.get_unverified_header(token).get("kid")
        with self._keys_lock:
            key = self._keys.get(kid)
            if key is None:
                waited = time.monotonic() - self._keys_at
                if not self._keys_at or waited >= KEYS_AGAIN:
                    self._fetch_keys()
                    key = self._keys.get(kid)
                elif self._keys_failed:
                    raise KeysUnavailable(f"{self._keys_failed}; they are asked for again in "
                                          f"{max(1, round(KEYS_AGAIN - waited))} s")
        if key is None:
            raise jwt.InvalidTokenError(f"signed with a key the sign-in service does not publish (kid {kid!r})")
        return key

    def login_url(self, state: str, nonce: str, verifier: str, organization: str | None = None,
                  silent: bool = False, *, reauthenticate: bool = False, scope: str = "openid profile email") -> str:
        """Build a PKCE sign-in; silent sign-in reuses the provider's session.

        A supplied organization is appended to the scopes as `organization:<id>`, a convention of the
        identity provider rather than part of OpenID Connect.
        """
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
        query = {"response_type": "code", "client_id": self.client_id, "redirect_uri": self.redirect_uri,
                 "scope": scope + (f" organization:{organization}" if organization else ""),
                 "state": state, "nonce": nonce, "code_challenge": challenge, "code_challenge_method": "S256"}
        if silent:
            query["prompt"] = "none"
        if reauthenticate:
            query.update(max_age="0", prompt="login")
        return f"{self.meta()['authorization_endpoint']}?{urlencode(query)}"

    def _token(self, data: dict, client_id: str | None = None, secret: str | None = None) -> dict:
        try:
            response = self.http.post(self.meta()["token_endpoint"], data={
                **data, "client_id": self.client_id if client_id is None else client_id,
                "client_secret": self._secret if secret is None else secret})
        except (httpx.HTTPError, ValueError, KeyError, RuntimeError) as error:
            raise IdentityProviderUnanswered(f"the sign-in service at {self.issuer} did not answer: "
                                             f"{type(error).__name__}: {str(error)[:200]}") from None
        try:
            answer = response.json()
        except ValueError:
            answer = None
        answer = answer if isinstance(answer, dict) else None
        error = (answer or {}).get("error")
        if 400 <= response.status_code < 500 and isinstance(error, str) and error:
            raise OAuthRefused(error[:100], str(answer.get("error_description") or "")[:200])
        if response.status_code != 200 or not isinstance((answer or {}).get("access_token"), str):
            what = "no JSON" if answer is None else str(error)[:100] if error else "no access token"
            raise IdentityProviderUnanswered(f"the sign-in service at {self.issuer} gave no token: "
                                             f"HTTP {response.status_code}, {what}")
        return answer

    def exchange(self, code: str, verifier: str) -> dict:
        return self._token({"grant_type": "authorization_code", "code": code,
                            "redirect_uri": self.redirect_uri, "code_verifier": verifier})

    def refresh(self, refresh_token: str) -> dict:
        return self._token({"grant_type": "refresh_token", "refresh_token": refresh_token})

    def client_credentials(self, client_id: str, secret: str) -> dict:
        return self._token({"grant_type": "client_credentials"}, client_id, secret)

    def verify_id_token(self, id_token: str, nonce: str) -> dict:
        claims = jwt.decode(id_token, self.signing_key(id_token), algorithms=SIGNING_ALGORITHMS,
                            audience=self.client_id, issuer=self.issuer, leeway=CLOCK_SKEW,
                            options={"require": ["exp", "iat", "sub", "iss", "aud"]})
        if claims.get("nonce") != nonce:
            raise PermissionError("the sign-in response does not match this sign-in (nonce)")
        if claims.get("azp") not in (None, self.client_id):
            raise PermissionError("the ID token was issued to another client")
        return claims

    def verify_access_token(self, token: str) -> dict:
        claims = jwt.decode(token, self.signing_key(token), algorithms=SIGNING_ALGORITHMS,
                            issuer=self.issuer, leeway=CLOCK_SKEW,
                            options={"require": ["exp", "iat", "sub", "iss"], "verify_aud": False})
        if claims.get("azp") != self.client_id:
            raise PermissionError("the token was not issued to this client")
        return claims

    def verify_logout_token(self, token: str) -> dict:
        """Verify Back-Channel Logout 1.0 section 2.6 and refuse replays."""
        if not isinstance(token, str) or not token.strip():
            raise LogoutRefused("no logout_token was sent")
        try:
            claims = jwt.decode(token, self.signing_key(token), algorithms=SIGNING_ALGORITHMS,
                                audience=self.client_id, issuer=self.issuer, leeway=CLOCK_SKEW,
                                options={"require": ["iss", "aud", "iat", "jti", "events"]})
        except jwt.PyJWTError as error:
            raise LogoutRefused(f"not a logout token of {self.issuer} for {self.client_id}: {str(error)[:200]}") from None
        events = claims.get("events")
        if not isinstance(events, dict) or not isinstance(events.get(BACKCHANNEL_LOGOUT_EVENT), dict):
            raise LogoutRefused("the token's events hold no back-channel logout event")
        if "nonce" in claims:
            raise LogoutRefused("a logout token never carries a nonce (this may be an ID token)")
        now = time.time()
        if not isinstance(claims["iat"], (int, float)) or now - claims["iat"] > LOGOUT_TOKEN_MAX_AGE + CLOCK_SKEW:
            raise LogoutRefused(f"the logout token was issued more than {LOGOUT_TOKEN_MAX_AGE} s ago")
        sub, sid, jti = (claims[key].strip() if isinstance(claims.get(key), str) and claims[key].strip() else None
                         for key in ("sub", "sid", "jti"))
        if sub is None and sid is None:
            raise LogoutRefused("a logout token names a session (sid) or a person (sub)")
        if jti is None:
            raise LogoutRefused("the logout token has no id (jti)")
        with self._logouts_lock:
            self._logouts = {key: at for key, at in self._logouts.items()
                             if now - at <= LOGOUT_TOKEN_MAX_AGE + 2 * CLOCK_SKEW}
            if jti in self._logouts:
                raise LogoutRefused(f"the logout token {jti} was received already")
            self._logouts[jti] = now
        return {"sub": sub, "sid": sid}

    def revoke(self, refresh_token: str) -> None:
        """Revoke a refresh token without ending the browser's shared session."""
        endpoint = self.meta().get("revocation_endpoint")
        if not endpoint:
            raise RuntimeError("the sign-in service offers no way to revoke a sign-in")
        response = self.http.post(endpoint, data={"token": refresh_token, "token_type_hint": "refresh_token",
                                                 "client_id": self.client_id, "client_secret": self._secret})
        if response.status_code >= 400:
            raise RuntimeError(f"the sign-in service refused to revoke it (HTTP {response.status_code})")

    def end_session(self, refresh_token: str) -> None:
        """End the provider's shared browser session using this client's token."""
        endpoint = self.meta().get("end_session_endpoint")
        if not endpoint:
            raise RuntimeError("the sign-in service offers no sign-out")
        response = self.http.post(endpoint, data={"client_id": self.client_id, "client_secret": self._secret,
                                                 "refresh_token": refresh_token})
        if response.status_code >= 400:
            raise RuntimeError(f"the sign-in service refused to end it (HTTP {response.status_code})")

    def logout_url(self, id_token: str | None) -> str | None:
        endpoint = self.meta().get("end_session_endpoint")
        if not endpoint:
            return None
        query = {"client_id": self.client_id}
        if self.public_url is not None:
            query["post_logout_redirect_uri"] = f"{self.public_url}/"
        if id_token:
            query["id_token_hint"] = id_token
        return f"{endpoint}?{urlencode(query)}"
