"""The signing keys of the OpenID Connect identity provider: fetched within ``JWKS_TIMEOUT``, and asked for again at
most every ``KEYS_AGAIN`` seconds, whether the last fetch failed or a token names a key that is not held."""
from __future__ import annotations

import sys
import time
from pathlib import Path

import httpx
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "vendor" / "agent_backend_switch"))

from agent_backend_switch.identity import KeysUnavailable, Oidc  # noqa: E402
from agent_backend_switch.identity.oidc import KEYS_AGAIN  # noqa: E402
from identity_provider_fixture import ISSUER, IdentityProvider, _jwk, _rsa  # noqa: E402


def test_keys_that_could_not_be_fetched_are_asked_for_again_at_most_every_half_minute():
    """A failed fetch of Keycloak's keys counts as one: until ``KEYS_AGAIN`` has passed, a token naming a key Orrery
    does not hold is answered KeysUnavailable at once, saying why and when they are asked for again, and Keycloak is
    not asked, so tokens posted to the back-channel logout while Keycloak is down neither wait for it one after another
    nor make Orrery ask it more often. Then they are asked for once more."""
    import jwt

    kc = IdentityProvider()
    with httpx.Client(transport=httpx.MockTransport(kc)) as http:
        o = Oidc(ISSUER, "orrery", "x", "http://localhost:5173/api/auth/callback", http=http)
        token = kc.logout(sub="bob", sid="kc-1")
        kc.keys_down = httpx.ConnectTimeout
        with pytest.raises(KeysUnavailable, match="ConnectTimeout"):
            o.signing_key(token)
        for _ in range(5):
            with pytest.raises(KeysUnavailable, match="asked for again") as unavailable:
                o.signing_key(token)
            assert "ConnectTimeout" in str(unavailable.value)
        assert kc.said.count(("certs", "")) == 1
        kc.keys_down = None
        with pytest.raises(KeysUnavailable):  # still within the half minute
            o.signing_key(token)
        o._keys_at -= KEYS_AGAIN
        assert o.signing_key(token) is not None and kc.said.count(("certs", "")) == 2
        # held now: a key it does not publish is refused, not unavailable
        with pytest.raises(jwt.InvalidTokenError, match="does not publish"):
            o.signing_key(kc.logout(key="rotated", kid="k9", sub="bob", sid="kc-1"))


def test_an_id_token_is_verified_with_keycloaks_keys_which_are_asked_for_again_at_most_every_half_minute():
    """The sign-in's ID token is checked with the keys Keycloak publishes (its signing key, not its encryption key),
    fetched within ``JWKS_TIMEOUT``: its audience, issuer and nonce. A token naming a key Orrery does not hold has the
    keys fetched again, at most once every ``KEYS_AGAIN`` seconds, so such tokens never make Orrery ask Keycloak more
    often; a key Keycloak published since is found then."""
    import jwt

    kc = IdentityProvider()
    http = httpx.Client(transport=httpx.MockTransport(kc))
    o = Oidc(ISSUER, "orrery", "x", "http://localhost:5173/api/auth/callback", http=http)
    now = int(time.time())
    claims = {"iss": ISSUER, "aud": "orrery", "sub": "bob", "iat": now, "exp": now + 300, "nonce": "n-1"}

    def signed(key="provider", kid="k1", **more):
        return jwt.encode({**claims, **more}, _rsa(key), algorithm="RS256", headers={"kid": kid})

    with http:
        assert o.verify_id_token(signed(), "n-1")["sub"] == "bob"
        with pytest.raises(PermissionError, match="nonce"):
            o.verify_id_token(signed(), "n-2")
        with pytest.raises(jwt.InvalidAudienceError):
            o.verify_id_token(signed(aud="another-client"), "n-1")
        with pytest.raises(jwt.InvalidTokenError, match="does not publish"):
            o.verify_id_token(signed(kid="k-enc"), "n-1")  # its encryption key signs nothing
        with pytest.raises(jwt.InvalidTokenError, match="does not publish"):
            o.verify_id_token(signed(key="rotated", kid="k2"), "n-1")
        assert kc.said.count(("certs", "")) == 1  # within the half minute: not asked again
    o._keys_at -= KEYS_AGAIN
    published = kc.__call__

    def rotated(request):  # Keycloak publishes a new key since
        if request.url.path.endswith("/certs"):
            kc.said.append(("certs", ""))
            return httpx.Response(200, json={"keys": [_jwk(_rsa("rotated"), "k2"), _jwk(_rsa("provider"), "k1")]})
        return published(request)

    with httpx.Client(transport=httpx.MockTransport(rotated)) as http:
        o.http = http
        assert o.verify_id_token(signed(key="rotated", kid="k2"), "n-1")["sub"] == "bob"
    assert kc.said.count(("certs", "")) == 2
