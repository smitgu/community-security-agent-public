"""Administrator deletion reauthentication is explicit, uses PKCE, and cannot silently reuse the old IdP session."""
import sys
from pathlib import Path
from urllib.parse import parse_qs, urlparse
import time

import httpx
import pytest

from agent_backend_switch.identity import Oidc

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app/server"))


def test_explicit_reauthentication_requests_fresh_authentication_without_a_silent_login():
    with httpx.Client() as http:
        o = Oidc("http://idp.test/realms/r", "orrery", "x", "http://localhost:5173/api/auth/callback", http=http)
        o._meta = {"authorization_endpoint": "http://idp.test/auth"}
        q = parse_qs(urlparse(o.login_url("st", "no", "v", organization="kairos-pay", silent=True,
                                        reauthenticate=True)).query)
    assert q["max_age"] == ["0"] and q["prompt"] == ["login"]
    assert q["scope"] == ["openid profile email organization:kairos-pay"]
    assert q["code_challenge_method"] == ["S256"] and q["nonce"] == ["no"]


@pytest.mark.parametrize("age,accepted", [(None, False), (3600, False), (-3600, False), (float("nan"), False), (0, True)])
def test_a_reauthentication_callback_requires_a_fresh_verified_auth_time(tmp_path, monkeypatch, age, accepted):
    from test_access import _signin
    from orrery import access

    c = _signin(tmp_path, monkeypatch, "http://localhost:5173")
    oidc = c.S.sys.auth.oidc
    original = oidc.login_url
    monkeypatch.setattr(oidc, "login_url", lambda *a, reauthenticate=False, **kw: original(*a, **kw))
    monkeypatch.setattr(oidc, "verify_id_token", lambda *a: {"name": "Bob", **({"auth_time": time.time() - age} if age is not None else {})})
    c.get("/api/auth/login", params={"organization": "kairos", "reauthenticate": "1"})
    result = c.get(access.CALLBACK, params={"state": c.asked["state"], "code": "bob"})
    assert result.status_code == 302
    assert ("signin_error" not in result.headers["location"]) is accepted
    if accepted:
        assert (access.COOKIE + "=") in "\n".join(result.headers.get_list("set-cookie"))
    else:
        assert access.COOKIE not in c.cookies
