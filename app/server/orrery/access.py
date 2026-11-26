"""Who may use what: sign-in routes, and the checks on every API call (``identity.py``).

* Every ``/api`` call needs a signed-in session, except sign-in itself and the health check. A session is one person,
  acting for one organization (the token's ``organization`` claim) or personally; the person's subject is their own
  user id, never a username.
* A sign-in comes back only to the browser that started it: ``/api/auth/login`` gives that browser a cookie naming the
  sign-in (``orrery_signin``, as long as the sign-in may take), and the callback is refused without it, so a sign-in
  link handed to someone else's browser never signs them in to another account. On https every cookie Orrery sets is
  a ``__Host-`` cookie (``Cookies``), which the browser accepts only from the host that issued it.
* Every call checks that the session's sign-in still acts, as the identity provider holds it now (``acting_now``), a
  local read of what the organization keeps here included: a person who signed out elsewhere, whose Keycloak session
  ended, or who was taken out of the organization is refused within the access token's lifetime, and at once when
  Orrery knows it already. Their session then answers only why it ended, and the sign-out (which still ends that
  sign-in whole). A live event stream checks the same at each event and keep-alive, and ends at once when its session
  ends here.
* When a Keycloak session ends at Keycloak (the person signed out there or in another client of that sign-in, or an
  administrator ended it), Keycloak posts a logout token to Orrery's back-channel logout (``BACKCHANNEL``, OpenID
  Connect Back-Channel Logout 1.0, set as the ``orrery`` client's back-channel logout URL by
  ``app/launcher/scripts/setup_identity.py`` with the platform's ``local-idp client add``, which with it turns the client's
  front-channel logout off: Keycloak's sign-out in the browser posts no logout token to a client whose front-channel
  logout is on): verified off the event loop, it ends
  that session's sign-ins here at once, with their sessions and live streams, and Orrery asks the platform to end that
  session's runs with the access token it still holds (``end_keycloak_session``). A token that is no valid logout
  token for Orrery's client is refused (400).
* A person acts for one organization at a time and chooses which: the sign-in asks Keycloak for that organization
  (``/api/auth/login?organization=<alias>``), and switching (``POST /api/auth/organization``) is a new sign-in,
  silent when Keycloak already knows the person, with a new session. The organizations a person may act for are the
  ones the platform lists for them (``GET /v1/me/organizations``). A person who may act for one only signs in for it
  straight after signing in as themselves, as a choice of it would, so its workspace opens with no choice to make.
* An organization's routes (``/api/orgs/<alias>/…``, its provider side ``/api/verifiers/org-<alias>``, its
  conversations) are open only to a session acting for that organization; its workspace is made the first time a
  member acts for it.
* The deployment's operator (``identity.operator_of``) is a member of the top-level realm group the deployment names
  in ``ORRERY_OPERATOR_GROUP``, as the person's access token says, or an administrator confirmed by the platform
  (``GET /v1/organization`` returns ``platform_administrator``). The operator alone uploads threat reports or standard
  documents for everyone (``OPERATOR``) and uses the administration API (``/api/admin/…``: the organizations, the
  relationships, sources and trusted verifier registries, the head-to-head runs and the platform's history), reading
  as well as changing (``ADMIN``). Each such request is checked against the person's current token, not only the one
  of their sign-in, so a person taken out of the group or the platform administrators loses it within the token's
  lifetime. The agents' tools call the organizations' own handlers.
* A head-to-head run (model calls for both conditions and the judge) starts only from the administration API
  (``RACE_START``), one at a time, within a daily quota (``ORRERY_RACE_RUNS_PER_DAY``).
* Every platform call a request makes acts as that request's person (``identity.CURRENT``), the work it starts in
  the background and the tools its agent calls included (``risk_triage.agent.Run`` keeps the run's context), with the
  grant of their sign-in, which ends when they sign out or their session ends. Signing out ends what the platform runs in
  the person's Keycloak session first (``POST /v1/sign-out`` with their token), then that session at Keycloak, and
  says what could not be ended. Work no person starts acts as the organization's service identity, never as a person
  (``State.actor``).
* What a person decides (a review, an execution, a publication, a disclosure, a claim) is recorded under that
  session's person (``person``: their platform subject and the name the identity provider gave), never under a name
  the request carries (``history.py``).
* The live event stream carries an organization's events only to sessions acting for it; shared events (the chain,
  shared records, the head-to-head) go to everyone signed in, shaped for each session: restricted records only to
  their audience, reach as counts (``viewer.py``).
* Who asked for a need is named only to the asker in every answer: each JSON answer under ``/api``, whatever route made
  it (``Anonymized``), each live event and each agent tool's output pass ``viewer.anonymize`` for the session's
  organization.
* Changes need the session's CSRF token in ``X-Orrery-CSRF``.
* Inbound webhooks (``/api/hooks/…``, off unless their secret is set) need no session: each delivery is
  authenticated by its signature (``routes/hooks.py``).
* Scripts on the server's own machine (``app/launcher/scripts/race_runs.py``) use the operator key the server writes at
  start to ``ORRERY_DATA_DIR/identity/cli-key``, sent as a bearer token from a loopback address only; they act in
  the platform as no person (a head-to-head run uses Orrery's own services). The server makes that folder, which holds
  every secret Orrery keeps, readable by its owner only at start (``private_files.private_dir``), and says so when it
  cannot.
* The local trial has no identity provider. A one-use link binds a browser as the local operator. Its binding,
  CSRF token and selected sample organization survive a restart. Only the local command line can issue another link.
"""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import logging
import os
import re
import secrets
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from urllib.parse import parse_qs, urlencode

from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse, RedirectResponse, Response

from agent_backend_switch.identity import IdentityProviderUnanswered, KeysUnavailable, LogoutRefused
from agent_backend_switch.identity.oidc import CLOCK_SKEW
from agent_backend_switch.trial import BrowserBinding, COOKIE as BINDING_COOKIE
from . import private_files, viewer
from .identity import CLI_SUBJECT, CURRENT, NoActor, NotSignedIn, Static, _claims, config_path, display_name
from .identity import background_for, configures, operator_group, operator_of, organization_groups, organization_of
from .identity import owner, reader_of
from .sign_in import CALLBACK, Sessions

log = logging.getLogger("orrery.access")
# why a browser's sign-in ended when the server restarted (it keeps sign-ins in memory only)
RESTARTED = ("Orrery's server restarted since you signed in, and a restart ends every sign-in (Orrery keeps them in "
             "memory only): sign in again. What you asked for just before it restarted may not have been done: look "
             "at it again once you are back")
COOKIE = "orrery_session"
ORG_COOKIE = "orrery_organization"  # the organization chosen last, asked for at the next sign-in, until a sign-out
SIGNIN_COOKIE = "orrery_signin"  # the sign-in this browser started: its callback is refused anywhere else
# Keycloak's back-channel logout: where it posts a logout token when a session ends there (``backchannel_logout``)
BACKCHANNEL = "/api/auth/backchannel-logout"
FORM = "application/x-www-form-urlencoded"
NO_STORE = {"Cache-Control": "no-store"}
TRIAL_OPEN = "/api/trial/open"
TRIAL_LINK = "/api/trial/link"
TRIAL_ORGANIZATION = "/api/trial/organization"
TRIAL_COOKIE = "orrery_trial"
TRIAL_COOKIE_AGE = 180 * 86400
TRIAL_EXTERNAL_SIGN_IN = {"/api/auth/login", CALLBACK, "/api/auth/organization", BACKCHANNEL}
TRIAL_SIGN_IN_FIRST = "Open the local trial link from the Orrery launcher first."
TRIAL_OPERATOR = "local trial browser"
# what the browser of a sign-in that Keycloak's back-channel logout ended is told (``/api/auth/session``)
ENDED_AT_KEYCLOAK = ("your sign-in ended (you signed out in another app, or an administrator ended it): sign in to "
                     "Orrery again")
HOST_ONLY = "__Host-"
PUBLIC = {"/api/health", "/api/local-stop"}
HOOKS = "/api/hooks/"  # authenticated by each delivery's signature, not by a session
RACE_START = ("POST", "/api/admin/race/runs")
OPERATOR = [("POST", "/api/intel/reports"), ("POST", "/api/intel/documents")]
ADMIN = "/api/admin/"  # the administration API: the deployment's operator's only, every method
LOOPBACK = {"127.0.0.1", "::1", "localhost"}
ORG_PATH = re.compile(r"^/api/orgs/([^/]+)")
PROVIDER_PATH = re.compile(r"^/api/verifiers/([^/]+)")
ALIAS = re.compile(r"^[^\s/:]{1,100}$")
SILENT_FAILED = {"login_required", "interaction_required", "consent_required", "account_selection_required"}
# Why a sign-in did not complete, as the code its address carries back to the sign-in screen, which says its own
# sentence for each (web/src/ui/SignIn.tsx SIGN_IN_REFUSED) and nothing for any other: an address is anyone's to write,
# so no words in it are shown as Orrery's (hunt5-sweep-04: the identity provider's error_description, or a link's own
# text, was said as written). The details go to the log.
SIGNIN_REFUSED = frozenset({"other_browser", "refused", "expired", "not_confirmed", "failed", "no_subject",
                            "own_service", "not_a_member"})


def who(request: Request) -> dict:
    """The signed-in session of this request."""
    return request.state.who


def person(w: dict | None) -> dict:
    """Who a signed-in session is, as Orrery records it on what that person decides (a review, an execution, a
    publication, a disclosure, a claim): the platform subject and the name the identity provider gave at sign-in.
    Never a name the screen sends."""
    if not w or not w.get("sub"):
        raise HTTPException(401, "sign in first: what you decide is recorded under your name")
    name = w.get("name") or w.get("username") or w.get("email")
    return {"sub": w["sub"], "name": name or "a member with no name on record"}


def signer(request: Request) -> dict:
    """The person of this request (``person``): a route's dependency (``Depends(access.signer)``). A handler the
    agent's tools call directly is given the person who asked or approved instead."""
    return person(who(request))


def groups_of(request: Request) -> list[str] | None:
    """The person's groups in the organization they act for, as the platform read them from their sign-in's token (None:
    the platform did not answer then): a route's dependency, for telling whether a step's stated runner names them."""
    return (who(request) or {}).get("org_groups")


def recorded(by) -> dict:
    """``by`` as it is recorded: a person (``person``), possibly through the agent (``"via": "agent"``), or a rule
    the team set. Anything else is a fault in Orrery, never recorded as someone."""
    if not isinstance(by, dict) or not (by.get("sub") or by.get("rule")):
        raise TypeError(f"no signed-in person or rule to record: {by!r}")
    return dict(by)


def check_key(S, request: Request, key: str) -> None:
    """A conversation (``org:<alias>`` or ``verifier:org-<alias>``) belongs to its organization."""
    oid = who(request).get("org")
    if not oid or key not in (f"org:{oid}", f"verifier:org-{oid}"):
        raise HTTPException(403, "this conversation belongs to an organization you do not act for now")


def check_provider(S, request: Request, vid: str | None) -> None:
    oid = who(request).get("org")
    if not oid or vid != f"org-{oid}":
        raise HTTPException(403, "you can act only for the organization you act for now")


def visible(ev: dict, w: dict, may=None) -> bool:
    """Whether a live event may go to this session: its organization's own, or shared. A shared event is
    shaped for the session in place (``viewer.event_view``): restricted items only to their audience
    (``may(item id, tlp)``; without it, no restricted item goes anywhere), reach as counts, who asked
    for a need only to the asker."""
    oid = w.get("org")
    if ev.get("type") in ("chat", "chat-step") and ev.get("person") and ev["person"] != w.get("sub"):
        return False
    org = ev.get("org")
    if isinstance(org, str):
        return org == oid or org == f"verifier:org-{oid}"
    t = ev.get("type")
    if t in ("chat", "chat-step"):  # the live steps of an answer belong to the same conversation
        return ev.get("key") in (f"org:{oid}", f"verifier:org-{oid}")
    return viewer.event_view(ev, oid, may or (lambda _iid, tlp: not viewer.is_restricted(tlp)))


redact_need = viewer.redact_need


def cli_key_path():
    return config_path().parent / "cli-key"


def _safe_next(path: str) -> str:
    return path if path.startswith("/") and not path.startswith("//") else "/"


def login_path(organization: str | None, *, silent: bool = False, next_path: str = "/") -> str:
    """Orrery's sign-in for ``organization`` (None: personally), silent first when ``silent``."""
    q = {"next": _safe_next(next_path), "organization": organization or ""}
    if silent:
        q["silent"] = "1"
    return f"/api/auth/login?{urlencode(q)}"


def operator_now(S, w: dict, group: str | None) -> str | None:
    """Why the session ``w`` operates the deployment now, or None. In the trial the bound browser operates it;
    the command line uses its local key. A platform session is checked from its current access token, so that leaving
    the operator group or the platform administrators takes effect within that token's lifetime.
    Raises NotSignedIn when the person's grant has ended."""
    if not w.get("grant"):
        if w.get("trial"):
            return TRIAL_OPERATOR
        return "command line on this machine" if w.get("operator") else None
    claims = _claims(S.sys.auth.grant_token(w["grant"]))
    return operator_of(claims, group, lambda: bool((S.sys.organization(S.person_of(w)) or {}).get(
        "platform_administrator")))


def operator_refusal(group: str | None) -> str:
    who = "a platform administrator" + (f" or a member of {group}" if group else "")
    return f"only the deployment's operator can do this: {who}"


@dataclass(frozen=True)
class Cookies:
    """The cookies Orrery sets, as this deployment names them. On https (``secure``) each is named with the
    ``__Host-`` prefix, Secure, for Path=/ and with no Domain: a browser takes
    such a cookie from this host only, so another host under the same parent domain (the platform or another app in the
    shared layout, or any other) can neither set nor replace it, and cannot plant a sign-in's cookie (login CSRF) or a
    session (session fixation). On http (development on localhost, where a browser keeps no Secure cookie) the plain
    names, the sign-in's for ``CALLBACK`` only."""

    secure: bool
    session_cookie: str = COOKIE

    @classmethod
    def of(cls, public_url: str, *, session_cookie: str = COOKIE) -> Cookies:
        return cls(public_url.startswith("https://"), session_cookie)

    def name(self, base: str) -> str:
        name = self.session_cookie if base == COOKIE else base
        return HOST_ONLY + name if self.secure else name

    def get(self, request: Request, base: str) -> str | None:
        return request.cookies.get(self.name(base))

    def set(self, r, base: str, value: str, max_age: int, path: str = "/") -> None:
        r.set_cookie(self.name(base), value, httponly=True, samesite="lax", secure=self.secure, max_age=max_age,
                     path="/" if self.secure else path)

    def delete(self, r, base: str, path: str = "/") -> None:
        # a browser takes the expiry of a __Host- cookie only with the attributes that made it
        r.delete_cookie(self.name(base), path="/" if self.secure else path, secure=self.secure, httponly=True,
                        samesite="lax")


@dataclass(frozen=True)
class TrialSessions:
    """Give the guard and the trial actor middleware the same session from a persisted browser binding, not a grant."""

    binding: BrowserBinding
    default_alias: str
    organizations: dict[str, dict]
    installation: str = ""  # public, random, non-secret: names this data folder to the browser's stored place

    def _selection(self, token: str):
        from .store import JsonFile

        # Store only the choice, under the hash of the binding, never the browser's credential.
        key = hashlib.sha256(token.encode("utf-8")).hexdigest()
        return JsonFile(self.binding.folder / f"organization-{key}.json", self.default_alias)

    def select(self, token: str, alias: str) -> None:
        """Save the checked sample choice for the browser authenticated by the guard."""
        self._selection(token).write(alias)

    def get(self, token: str | None) -> dict | None:
        if not token:
            return None
        try:
            csrf = self.binding.csrf(token)  # also checks that the browser is bound
            alias = self._selection(token).read()
        except (OSError, ValueError):  # not bound, or the binding or selection cannot be read
            return None
        if not isinstance(alias, str) or alias not in self.organizations:
            alias = self.default_alias
        return {"sub": "local-trial-user", "name": "Local trial user", "trial": True, "org": alias,
                "org_name": self.organizations[alias]["name"], "admin": True, "operator": True,
                "operator_as": TRIAL_OPERATOR, "org_groups": ["/admins"],
                "organizations": list(self.organizations.values()), "csrf": csrf}


def _trial_sessions(S, folder) -> TrialSessions:
    from . import samples

    alias = os.environ.get("ORRERY_TRIAL_SAMPLE") or "kairos-pay"
    organizations = {s["id"]: {"alias": s["id"], "name": s["name"], **samples.role_of(s["id"])}
                     for s in samples.listed()}
    if alias not in organizations:
        raise ValueError("ORRERY_TRIAL_SAMPLE must name one of Orrery's shipped samples.")
    binding = BrowserBinding(private_files.private_dir(folder / "trial-browser"))
    S.orgs.ensure(alias, organizations[alias]["name"])  # register the starting workspace with the local Identity port
    return TrialSessions(binding, alias, organizations, _trial_installation(folder))


def _trial_installation(folder) -> str:
    """The trial's opaque installation id: random, kept in its data folder (so a folder made again gets a new one),
    and never derived from the folder's path or from a sign-in. The browser keys its stored place by it."""
    from .store import JsonFile

    file = JsonFile(folder / "trial-installation.json", None)
    try:
        saved = file.read()
    except (OSError, ValueError):
        saved = None
    if isinstance(saved, str) and re.fullmatch(r"[A-Za-z0-9_-]{16,64}", saved):
        return saved
    saved = secrets.token_urlsafe(16)
    file.write(saved)
    return saved


def own_sign_in(request: Request, state: str, jar: Cookies) -> bool:
    """Whether the sign-in ``state`` came back to the browser that started it: the sign-in cookie that
    ``/api/auth/login`` gave it names that state. A callback opened in another browser (a link someone handed over, to
    sign its person in to their own account: login CSRF) arrives without it."""
    mine = jar.get(request, SIGNIN_COOKIE) or ""
    return bool(state and mine) and hmac.compare_digest(mine.encode(), state.encode())


def acting_now(S, w: dict) -> None:
    """The session ``w``'s sign-in still acts, as the identity provider holds it now: its grant's access token,
    refreshed when it is about to expire (which checks again that it is the same person, for the same organization).
    NotSignedIn, saying why, once it acts no more (signed out elsewhere, its Keycloak session ended, taken out of the
    organization); IdentityProviderUnanswered, or another error, when that could not be told. A session without a grant
    (the command line on this machine) has nothing to check. So nothing a sign-in may read is served past the access
    token's lifetime after it ended, and nothing once Orrery knows it ended."""
    if w.get("grant"):
        S.sys.auth.grant_token(w["grant"])


async def acting(S, w: dict) -> None:
    """``acting_now``, from the event loop: no thread while the grant's access token lasts (``Tokens.held``)."""
    if w.get("grant") and S.sys.auth.held(w["grant"]) is None:
        await asyncio.to_thread(S.sys.auth.grant_token, w["grant"])


def not_acting(e: Exception) -> JSONResponse:
    """The refusal of a request whose sign-in does not act now, or could not be told to (``acting_now``), with why."""
    if isinstance(e, NotSignedIn):
        return JSONResponse({"error": str(e), "signin": "/api/auth/login"}, status_code=401)
    if isinstance(e, IdentityProviderUnanswered):
        return JSONResponse({"error": f"{e}: try again in a moment"}, status_code=503)
    return JSONResponse({"error": "the sign-in service could not be asked whether your sign-in still acts, so this is "
                                  f"refused: {type(e).__name__}: {e}"[:400]}, status_code=503)


def lasting(S, request: Request):
    """For a request that goes on (the live event stream): the check to make again while it lasts, which answers why it
    must end now, or None. It ends once the session that made it has ended here (signed out, expired) or its sign-in
    acts no more (``acting``), and when that cannot be told. The command line's key, which has no session, lasts as
    long as the server."""
    w = who(request) or {}
    sid = S.cookies.get(request, COOKIE)
    if isinstance(S.sessions, TrialSessions):
        async def trial_ended() -> str | None:
            if w.get("sub") == CLI_SUBJECT:
                return None
            current = await asyncio.to_thread(S.sessions.get, sid)
            if not current:
                return "this trial browser is no longer bound"
            if current.get("org") != w.get("org"):
                return "this trial browser switched organizations"
            return None

        return trial_ended
    opened = S.sessions.get(sid)
    cli = opened is None and w.get("sub") == CLI_SUBJECT

    async def ended() -> str | None:
        if cli:
            return None
        if opened is None or S.sessions.get(sid) is not opened:
            return "this sign-in has ended"
        try:
            await acting(S, w)
        except Exception as e:  # noqa: BLE001 - ended, with why: it acts no more, or that cannot be told
            return f"{type(e).__name__}: {e}"[:400]
        return None

    return ended


def when_ended(S, request: Request, told: Callable[[], None]) -> Callable[[], None]:
    """For a request that goes on (the live event stream): call ``told()``, from whatever thread ends it, as soon as
    the session that made it ends here (signed out, expired, or its Keycloak session ended: ``Sessions.watch``), so
    that it ends then, not at its next event or keep-alive. Returns what stops watching. The command line and local
    trial bindings have no in-memory session to watch (trial streams check the binding as they go)."""
    if isinstance(S.sessions, TrialSessions):
        return lambda: None
    w = who(request) or {}
    sid = S.cookies.get(request, COOKIE)
    if S.sessions.get(sid) is None and w.get("sub") == CLI_SUBJECT:
        return lambda: None
    return S.sessions.watch(sid, told)


class Anonymized:
    """Every JSON answer under ``/api`` passes ``viewer.anonymize`` for the session it goes to, whatever route made it
    (the guard's ``who``; none: as for no organization): who asked for a need is named only to the asker, the rule of
    the community's view and of the live stream. An answer that cannot be read as JSON is not sent."""

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http" or not scope["path"].startswith("/api"):
            return await self.app(scope, receive, send)
        start: dict | None = None
        body: list[bytes] = []

        async def out(msg) -> None:
            nonlocal start
            if msg["type"] == "http.response.start":
                kind = dict(msg.get("headers") or []).get(b"content-type", b"").split(b";")[0].strip()
                if kind != b"application/json":
                    return await send(msg)
                start = msg
                return None
            if start is None or msg["type"] != "http.response.body":
                return await send(msg)
            body.append(msg.get("body", b""))
            if msg.get("more_body"):
                return None
            data, status = b"".join(body), start["status"]
            if b'"requesters"' not in data:  # no need in it: sent as it is
                await send(start)
                return await send({"type": "http.response.body", "body": data, "more_body": False})
            oid = ((scope.get("state") or {}).get("who") or {}).get("org")
            try:
                data = json.dumps(viewer.anonymize(json.loads(data), oid), ensure_ascii=False, allow_nan=False,
                                  separators=(",", ":")).encode("utf-8")
            except ValueError as e:
                log.error("an answer to %s could not be read as JSON, so it was not sent: %s", scope["path"], e)
                data, status = json.dumps({"error": "Orrery could not check this answer for who asked, so it is not "
                                                    "sent"}).encode("utf-8"), 500
            headers = [(k, v) for k, v in start.get("headers") or [] if k.lower() != b"content-length"]
            await send({**start, "status": status, "headers": [*headers, (b"content-length", str(len(data)).encode())]})
            await send({"type": "http.response.body", "body": data, "more_body": False})

        await self.app(scope, receive, out)


def install(app, S, *, tasks=None) -> None:
    def local_trial() -> bool:
        return getattr(S, "trial", False)

    key_path = cli_key_path()
    try:  # the secrets' folder: its owner's only, whatever folder the data is in
        private_files.private_dir(key_path.parent)
    except OSError as e:
        log.warning("%s could not be made readable by its owner only (%s): other accounts on this machine may read "
                    "the secrets in it; an organization's service identity whose secret file they could read is not "
                    "used", key_path.parent, e)
        if local_trial():
            raise  # a local trial's CLI key can mint a binding; do not serve with a readable key
    trial = _trial_sessions(S, key_path.parent) if local_trial() else None
    if trial is not None:
        web_url = os.environ.get("ORRERY_PUBLIC_URL") or "http://localhost:5173"
        sessions, jar = trial, Cookies.of(web_url, session_cookie=TRIAL_COOKIE)
    else:
        sessions = Sessions(ended=lambda s: S.sys.auth.end(s.get("grant")))  # a grant ends with its session
        jar = Cookies.of(S.sys.auth.oidc.public_url)
    S.sessions, S.cookies = sessions, jar
    cli_key = secrets.token_urlsafe(32)  # the operator key for scripts on this machine, new at every start
    key_path.write_text(cli_key, encoding="utf-8")
    race_start = asyncio.Lock()
    group = None if trial is not None else operator_group()  # only platform sign-ins use the realm group
    S.operator_group = group

    def cli_authorized(request: Request) -> bool:
        auth = request.headers.get("authorization", "")
        return (request.client is not None and request.client.host in LOOPBACK and auth.startswith("Bearer ")
                and hmac.compare_digest(auth[7:].strip().encode(), cli_key.encode()))

    def oidc():
        return S.sys.auth.oidc

    def person_of(s: dict):
        """The actor of a session's person (None for a command issued under Orrery's service identity)."""
        if not s.get("grant"):
            return None
        return S.sys.auth.person(s["grant"], s.get("org"), s.get("name") or s.get("username") or "")

    S.person_of = person_of

    @app.middleware("http")
    async def guard(request: Request, call_next):
        request.state.who = None
        path = request.url.path
        if path.rstrip("/") in (TRIAL_OPEN, TRIAL_LINK):
            # app.py has already checked the peer and Host; the handlers below check the link or the CLI key.
            if trial is None or not local_trial():
                return JSONResponse({"detail": "Not Found"}, status_code=404)
            return await call_next(request)
        if path.rstrip("/") == TRIAL_ORGANIZATION and (trial is None or not local_trial()):
            return JSONResponse({"detail": "Not Found"}, status_code=404)
        if local_trial() and path.rstrip("/") in TRIAL_EXTERNAL_SIGN_IN:
            return JSONResponse({"detail": "Not Found"}, status_code=404)
        if not path.startswith("/api") or path in PUBLIC or path.startswith("/api/auth/") or path.startswith(HOOKS):
            return await call_next(request)
        sid = jar.get(request, COOKIE)
        s = await asyncio.to_thread(sessions.get, sid) if trial is not None else sessions.get(sid)
        if not s and cli_authorized(request):
            s = {"sub": CLI_SUBJECT, "name": "command line on this machine", "operator": True, "csrf": None, "org": None}
        elif not s:
            if local_trial():
                return JSONResponse({"error": TRIAL_SIGN_IN_FIRST}, status_code=401)
            return JSONResponse({"error": "sign in first", "signin": "/api/auth/login"}, status_code=401)
        elif request.method not in ("GET", "HEAD", "OPTIONS") and request.headers.get("x-orrery-csrf") != s["csrf"]:
            return JSONResponse({"error": "missing or wrong CSRF token"}, status_code=403)
        w = dict(s)
        try:  # the sign-in still acts, as the identity provider holds it now: what is kept here is served only then
            await acting(S, w)
        except Exception as e:  # noqa: BLE001 - refused, with why
            return not_acting(e)
        if w.get("org"):
            S.orgs.ensure(w["org"], w.get("org_name"))
        request.state.who = w
        if any(request.method == m and path == p for m, p in OPERATOR) or path.startswith(ADMIN):
            if not w.get("operator"):
                return JSONResponse({"error": operator_refusal(group)}, status_code=403)
            try:  # checked again against the person's current token
                w["operator_as"] = await asyncio.to_thread(operator_now, S, w, group)
            except NotSignedIn as e:
                return JSONResponse({"error": f"{e}", "signin": "/api/auth/login"}, status_code=401)
            except Exception as e:  # noqa: BLE001 - the identity provider or platform did not answer
                return JSONResponse({"error": f"the sign-in service or {S.platform_label} did not confirm that you "
                                              f"operate the deployment: {type(e).__name__}: {e}"[:400]},
                                    status_code=503)
            if not w["operator_as"]:
                return JSONResponse({"error": operator_refusal(group) + " (your current sign-in no longer says so)"},
                                    status_code=403)
        m = ORG_PATH.match(path)
        if m and m.group(1) != w.get("org"):
            return JSONResponse({"error": "you do not act for this organization now: switch to it first"}, status_code=403)
        m = PROVIDER_PATH.match(path)
        if m and m.group(1) != f"org-{w.get('org')}":
            return JSONResponse({"error": "you can act only for the organization you act for now"}, status_code=403)
        if path == "/api/chat" and request.method in ("GET", "DELETE"):
            k = request.query_params.get("key") or ""
            if k not in (f"org:{w.get('org')}", f"verifier:org-{w.get('org')}"):
                return JSONResponse({"error": "this conversation belongs to an organization you do not act for now"},
                                    status_code=403)
        token = CURRENT.set(person_of(w))  # each platform call acts as the person who made the request
        try:
            if (request.method, path) == RACE_START:
                # one start at a time: the run is active before the next start is looked at, so a double GO
                # starts one run; the server says why it refuses (a run in progress, the daily quota)
                async with race_start:
                    refusal = getattr(S, "race_refusal", lambda: None)()
                    if refusal:
                        return JSONResponse({"error": refusal[1]}, status_code=refusal[0])
                    return await call_next(request)
            return await call_next(request)
        finally:
            CURRENT.reset(token)

    app.add_middleware(Anonymized)  # outside the guard: it reads whom the guard found each answer goes to

    @app.exception_handler(NotSignedIn)
    async def _not_signed_in(_: Request, e: NotSignedIn):
        return JSONResponse({"error": str(e), "signin": "/api/auth/login"}, status_code=401)

    @app.exception_handler(NoActor)
    async def _no_actor(_: Request, e: NoActor):  # an organization's service identity that cannot act, say
        return JSONResponse({"error": str(e)}, status_code=409)

    @app.exception_handler(IdentityProviderUnanswered)
    async def _unanswered(_: Request, e: IdentityProviderUnanswered):  # no refusal: the grant stays, ask again
        return JSONResponse({"error": f"{e}: try again in a moment"}, status_code=503)

    if trial is not None:
        @app.get(TRIAL_OPEN, include_in_schema=False)
        def open_trial(request: Request, key: str = ""):
            headers = {**NO_STORE, "Referrer-Policy": "no-referrer"}
            try:
                token = trial.binding.consume(key)
            except (OSError, ValueError):
                return JSONResponse({"error": "Orrery could not check this trial link."}, status_code=503, headers=headers)
            if token is None:
                target = "/" if trial.get(jar.get(request, COOKIE)) else "/?trial_link=used"
                return RedirectResponse(target, status_code=302, headers=headers)
            response = RedirectResponse("/", status_code=302, headers=headers)
            response.set_cookie(jar.name(COOKIE), token, max_age=TRIAL_COOKIE_AGE, secure=jar.secure, **BINDING_COOKIE)
            return response

        @app.post(TRIAL_LINK, include_in_schema=False)
        def new_trial_link(request: Request):
            if not cli_authorized(request):
                return JSONResponse({"error": "Only the local Orrery command line can make a trial link."},
                                    status_code=401, headers=NO_STORE)
            try:
                url = trial.binding.issue_link(web_url, TRIAL_OPEN)
            except (OSError, ValueError):
                return JSONResponse({"error": "Orrery could not make a trial link. Check its web address and data folder."},
                                    status_code=503, headers=NO_STORE)
            return JSONResponse({"url": url}, headers=NO_STORE)

        @app.post(TRIAL_ORGANIZATION, include_in_schema=False)
        async def switch_trial(request: Request):
            # The guard checked the binding's CSRF. A CLI key alone is not a browser binding.
            token = jar.get(request, COOKIE)
            if not token or not (who(request) or {}).get("trial"):
                raise HTTPException(401, TRIAL_SIGN_IN_FIRST)
            try:
                body = await request.json()
            except ValueError:
                body = None
            alias = body.get("alias") if isinstance(body, dict) else None
            if not isinstance(alias, str) or alias not in trial.organizations:
                raise HTTPException(400, "Choose one of Orrery's shipped sample organizations.")

            def select():
                S.orgs.ensure(alias, trial.organizations[alias]["name"])
                trial.select(token, alias)

            try:
                await asyncio.to_thread(select)
            except (OSError, ValueError):
                return JSONResponse({"error": "Orrery could not save this trial browser's sample choice."},
                                    status_code=503, headers=NO_STORE)
            return JSONResponse({"redirect": "/"}, headers=NO_STORE)

    @app.get("/api/auth/session")
    def session(request: Request):
        s = sessions.get(jar.get(request, COOKIE))
        if not s and trial is not None:
            from .backend import installation_status

            return JSONResponse({"signedIn": False, **installation_status(S.sys), "installation": trial.installation},
                                headers=NO_STORE)
        if not s:  # why, when it ended elsewhere (Keycloak's back-channel logout), or when a restart of Orrery ended it
            why = sessions.ended_why(jar.get(request, COOKIE))
            if why:
                return {"signedIn": False, "ended": why}
            if sessions.restarted(jar.get(request, COOKIE)):
                return {"signedIn": False, "ended": RESTARTED, "restarted": True}
            return {"signedIn": False}
        try:
            acting_now(S, s)
        except NotSignedIn as e:  # it acts no more: why, and the CSRF token of its sign-out, which ends what is left
            return {"signedIn": False, "ended": str(e), "csrf": s["csrf"]}
        except Exception as e:  # noqa: BLE001 - not known: refused, with why
            return not_acting(e)
        oid = s.get("org")
        orgs = s.get("organizations")
        if orgs is None:  # asked of the platform once per session, as the person
            orgs = s["organizations"] = S.organizations_of(person_of(s), oid, s.get("org_name"))
            from .samples import NotTheDemo, take_up

            try:  # the sample organizations it lists, and the demo's relationships between them (once each, where the
                # demo setup ran)
                take_up(S, orgs, {"sub": s["sub"], "name": s.get("name") or s.get("username") or s["sub"]})
            except NotTheDemo as e:
                s["samples_error"] = str(e)[:400]
            except Exception as e:  # noqa: BLE001 - the session answers, and the first screen says why
                s["samples_error"] = f"the demo's relationships could not be added: {type(e).__name__}: {e}"[:400]
        background = S.background_of(oid) if oid else None
        answer = {"signedIn": True, "subject": s["sub"], "username": s.get("username"), "name": s.get("name"),
                  "email": s.get("email"), "operator": bool(s.get("operator")), "operatorAs": s.get("operator_as"),
                  "operatorUnknown": s.get("operator_unknown"), "org": oid, "orgName": s.get("org_name"),
                  "admin": s.get("admin"), "organizations": orgs, "csrf": s["csrf"],
                  "background": background if trial is not None else background_for(background, s, S.platform_label),
                  "organizationPanel": S.organization_panel(oid) if oid and trial is None else None,
                  "samplesError": s.get("samples_error")}
        stopped = tasks.take_notice("user:" + s["sub"], oid) if tasks is not None else 0
        if stopped:
            answer["restarted_tasks"] = stopped
        if trial is not None:
            from .backend import installation_status

            return JSONResponse({**answer, **installation_status(S.sys), "installation": trial.installation},
                                headers=NO_STORE)
        return answer

    @app.get("/api/auth/login")
    def login(request: Request, next: str = "/", organization: str | None = None, silent: str = "", reauthenticate: str = ""):
        """Sign in, for ``organization`` (an empty one: personally; none given: the one chosen last in this browser,
        which another person signing in here may not be a member of: ``remembered``)."""
        remembered = organization is None
        if organization is None:
            organization = jar.get(request, ORG_COOKIE) or ""
        organization = organization.strip()
        if organization and not ALIAS.match(organization):
            raise HTTPException(400, "not an organization alias")
        state, nonce, verifier = sessions.begin(_safe_next(next), organization=organization or None,
                                                remembered=remembered and bool(organization),
                                                silent=bool(silent) and not reauthenticate, reauthenticate=bool(reauthenticate))
        url = (oidc().login_url(state, nonce, verifier, organization or None, reauthenticate=True) if reauthenticate
               else oidc().login_url(state, nonce, verifier, organization or None, bool(silent)))
        r = RedirectResponse(url,
                             status_code=302)
        # the callback comes back to this browser only (``own_sign_in``); a newer sign-in here takes its place
        jar.set(r, SIGNIN_COOKIE, state, Sessions.PENDING_TTL, path=CALLBACK)
        return r

    @app.post("/api/auth/organization")
    async def switch(request: Request):
        """Act for another organization (or personally, with ``alias`` null): a new sign-in, silent first, which the
        browser follows (``redirect``). Keycloak keeps one organization per sign-in, so this is never a token swap."""
        s = sessions.get(jar.get(request, COOKIE))
        if not s:
            raise HTTPException(401, "sign in first")
        if request.headers.get("x-orrery-csrf") != s["csrf"]:
            raise HTTPException(403, "missing or wrong CSRF token")
        body = await request.json()
        alias = body.get("alias")
        if alias is not None and (not isinstance(alias, str) or not ALIAS.match(alias)):
            raise HTTPException(400, "alias must be an organization alias, or null to act personally")
        return {"redirect": login_path(alias, silent=True, next_path=str(body.get("next") or "/"))}

    @app.get(CALLBACK)
    def callback(request: Request, code: str = "", state: str = "", error: str = "", error_description: str = ""):
        def back(why: str, used: bool = True, detail: object = None):
            """Back to the sign-in screen, its address saying why by a code it says in its own words (SIGNIN_REFUSED);
            what went wrong in detail goes to the log."""
            if detail is not None:
                log.warning("a sign-in did not complete (%s): %s", why, detail)
            assert why in SIGNIN_REFUSED, why
            r = RedirectResponse(f"/?signin_error={why}", status_code=302)
            if used:  # this browser's own sign-in, used up
                jar.delete(r, SIGNIN_COOKIE, path=CALLBACK)
            return r

        # another browser's: refused, leaving it pending there and this one's here
        if not own_sign_in(request, state, jar):
            return back("other_browser", used=False)
        p = sessions.pending(state)
        if error:
            if p and p.get("silent") and error in SILENT_FAILED:  # Keycloak needs the person: ask them
                return RedirectResponse(login_path(p.get("organization"), next_path=p["next"]), status_code=302)
            return back("refused", detail=f"{error}: {error_description}"[:300])
        if not p:
            return back("expired")
        try:
            auth = S.sys.auth
            t = auth.exchange(code, p["verifier"])
            claims = auth.oidc.verify_id_token(t["id_token"], p["nonce"])
            if p.get("reauthenticate"):
                auth_time = claims.get("auth_time")
                if type(auth_time) not in (int, float) or not p["ts"] - CLOCK_SKEW <= auth_time <= time.time() + CLOCK_SKEW:
                    return back("not_confirmed")
        except Exception as e:  # noqa: BLE001 - logged; the screen says the sign-in did not complete
            return back("failed", detail=e)
        # what the platform reads is the access token: its sub (the person's user id) and the organization it acts for;
        # it came straight from the identity provider's token endpoint. The username and name are for display.
        at = _claims(t["access_token"])
        sub = at.get("sub")
        if not sub:
            return back("no_subject", detail=f"the sign-in service issued no subject for {S.platform_label}. "
                                              "Check the API scope assigned to Orrery's sign-in client.")
        if sub in S.sys.auth.services:
            return back("own_service")
        asked, org = p.get("organization"), organization_of(at)
        if asked and org != asked and not p.get("remembered"):  # Keycloak gives a non-member a token without it
            r = back("not_a_member", detail=f"{at.get('sub')} is not a member of {asked}")
            jar.delete(r, ORG_COOKIE)  # never asked for again by itself
            return r
        # an organization this browser chose last for someone else: this person goes on as themselves, and the choice
        # is forgotten below (a person who is a member of one organization only goes on to it)
        name = display_name(claims, at)
        info = {"sub": sub, "username": claims.get("preferred_username") or at.get("preferred_username"), "name": name,
                "email": claims.get("email") or at.get("email"), "operator": False, "operator_as": None, "org": org,
                "org_groups": None, "org_name": None, "admin": None}
        if not t.get("refresh_token"):
            return back("failed", detail="the sign-in service gave no refresh token for this sign-in")
        kc_session = next((c["sid"] for c in (claims, at) if isinstance(c.get("sid"), str) and c["sid"].strip()), None)
        if kc_session is None:  # said: Keycloak's back-channel logout names sessions by it
            log.warning("the sign-in of %s names no Keycloak session (sid): a back-channel logout of its session does "
                        "not end it here; it ends when Keycloak no longer refreshes it", sub)
        info["grant"] = S.sys.auth.keep(sub, org, t["refresh_token"], access_token=t["access_token"], name=name,
                                        username=info["username"], session=kc_session)
        # what the platform makes the person for this token (GET /v1/organization): the organization's name, whether they
        # administer it, their groups in it, whether they are a platform administrator; empty when it does not answer
        known = S.organization_info(person_of(info))
        operator_as = operator_of(at, group, lambda: bool(known.get("platform_administrator")))
        info.update(operator=bool(operator_as), operator_as=operator_as)
        if not known and not operator_as:  # said, not taken for "no": the next sign-in asks again
            label = S.platform_label
            info["operator_unknown"] = (f"{label[:1].upper()}{label[1:]} did not answer at your sign-in, so whether you "
                                        "operate this deployment as a platform administrator is not known: sign in "
                                        "again once it answers to use Administration")
        if org:
            info.update(org_name=known.get("name"), admin=known.get("administrator"), org_groups=organization_groups(known))
            S.orgs.ensure(org, info["org_name"])
        # who reads what to do about what Orrery cannot do for the organization, and whether they read how Orrery is
        # connected to the platform: by the role the platform gives the person
        me = S.me(person_of(info))
        info.update(reader=reader_of(me, org), configures=configures(me), owner=owner(me))
        if tasks is not None:
            try:
                # The factory verifies the access token's actual person and
                # organization, and stops earlier Tasks before returning.
                workflow = S.llm_for(person_of(info), oid=org)
                if workflow is None or workflow.person != "user:" + sub or workflow.organization != org:
                    raise RuntimeError(f"{S.platform_label} did not confirm this sign-in's task context")
            except Exception as error:  # noqa: BLE001 - no session or new work before confirmed cleanup
                S.sys.auth.end(info["grant"])
                return back("failed", detail=error)
        sid, _ = sessions.create(info)
        # signed in as themselves, a person who may act for one organization only goes on to it: a new sign-in for it,
        # silent (Keycloak knows them now), as a choice of it on the first screen would make from this session
        mine = [] if org else S.organizations_of(person_of(info), None, None)
        only = mine[0]["alias"] if len(mine) == 1 else None
        r = RedirectResponse(login_path(only, silent=True, next_path=p["next"]) if only else p["next"], status_code=302)
        jar.delete(r, SIGNIN_COOKIE, path=CALLBACK)
        jar.set(r, COOKIE, sid, Sessions.TTL)
        if org:
            jar.set(r, ORG_COOKIE, org, 180 * 86400)
        else:
            jar.delete(r, ORG_COOKIE)
        return r

    @app.post("/api/auth/logout")
    async def logout(request: Request):
        """Sign out (``Tokens.sign_out``): the person's grant ends here, the platform's runs of their sign-in end (``POST
        /v1/sign-out``, with their token), then their Keycloak session, and the session here. The answer says what
        ended and what could not (``runs_ended``, ``runs_stopped`` or ``runs_error``; ``keycloak_session_ended`` or
        ``keycloak_session_error``; ``ended_before`` for a sign-in whose Keycloak session had ended already)."""
        if local_trial():
            return JSONResponse({"ok": True}, headers=NO_STORE)  # a trial binding is not an external sign-in
        s = sessions.get(jar.get(request, COOKIE))
        if s and request.headers.get("x-orrery-csrf") != s["csrf"]:
            raise HTTPException(403, "missing or wrong CSRF token")
        said = await asyncio.to_thread(S.sys.auth.sign_out, s["grant"], S.sys.sign_out) if s and s.get("grant") else {}
        await asyncio.to_thread(sessions.drop, jar.get(request, COOKIE))
        r = JSONResponse({"ok": True, **said})
        jar.delete(r, COOKIE)
        jar.delete(r, ORG_COOKIE)  # the next person to sign in here is asked for no organization of this one's
        return r

    @app.post(BACKCHANNEL)
    async def backchannel_logout(request: Request):
        """Keycloak's back-channel logout (OpenID Connect Back-Channel Logout 1.0): Keycloak posts a ``logout_token``
        (form-encoded) here when a session ends there (the person signed out there or in another client of that
        sign-in, or an administrator ended it). It needs no session and no CSRF token: the logout token is verified
        (``Oidc.verify_logout_token``), on a worker thread, never on the event loop, since its keys may have to be
        fetched (within the shared OIDC client's ``JWKS_TIMEOUT``). Then that Keycloak session's sign-ins end here at once, with their
        sessions and live streams (``end_keycloak_session``). 200 with no body once they ended (also when none was
        signed in here); 400 ``invalid_request`` for anything that is not a valid logout token for Orrery's client;
        503 ``temporarily_unavailable`` while the identity provider's keys cannot be fetched (after a fetch that
        failed they are not asked for again within ``KEYS_AGAIN``: answered at once, saying when)."""
        kind = (request.headers.get("content-type") or "").split(";")[0].strip().lower()
        body = await request.body()  # BodyLimit bounds it
        token = parse_qs(body.decode("utf-8", "replace")).get("logout_token", [""])[0] if kind == FORM else None
        return await asyncio.to_thread(backchannel, token)

    def backchannel(token: str | None):
        if token is None:
            return _logout_refused(400, "invalid_request", f"a logout token comes as {FORM}")
        try:
            told = oidc().verify_logout_token(token)
        except KeysUnavailable as e:
            return _logout_refused(503, "temporarily_unavailable", str(e))
        except LogoutRefused as e:
            return _logout_refused(400, "invalid_request", str(e))
        end_keycloak_session(S, told["sub"], told["sid"])
        return Response(status_code=200, headers=NO_STORE)


def _logout_refused(status: int, error: str, why: str) -> JSONResponse:
    """A back-channel logout not taken, with why, in the log too (never the token)."""
    log.warning("a back-channel logout from the identity provider was not taken (%s): %s", status, why[:300])
    return JSONResponse({"error": error, "error_description": why[:400]}, status_code=status, headers=NO_STORE)


def end_keycloak_session(S, sub: str | None, sid: str | None) -> list[threading.Thread]:
    """Keycloak ended the session ``sid`` of the person ``sub`` (a back-channel logout named either or both): every
    sign-in of it held here ends at once (``Tokens.ended_at_keycloak``: of that person in any session when it names
    none), and so do their sessions and the live streams they hold open (``Sessions.end_grants``), their browsers
    told (``ENDED_AT_KEYCLOAK``). The platform is told, with each sign-in's access token while it still takes
    it, to end the runs of that Keycloak session now (``POST /v1/sign-out``, on a thread of its own, so that Keycloak
    is answered at once); for a sign-in whose token has expired the platform ends them itself (its own back-channel
    logout or its session check). Each action is logged. Returns the threads that notify the platform."""
    grants = S.sys.auth.ended_at_keycloak(sub, sid)
    ended = S.sessions.end_grants({g["key"] for g in grants}, ENDED_AT_KEYCLOAK)
    named = f"Keycloak session {sid}" if sid else f"every Keycloak session of {sub}"
    log.info("%s ended at Keycloak: %d sign-ins and %d sessions ended here", named, len(grants), len(ended))
    told: list[threading.Thread] = []
    for g in grants:
        if g["token"] is None:
            log.info("the sign-in of %s in Keycloak session %s holds no access token %s still takes, so "
                     "%s ends the runs of that session itself through its logout or session check", g["sub"], g["session"],
                     S.platform_label, S.platform_label)
            continue
        told.append(threading.Thread(target=_end_runs, args=(S, g), daemon=True))
        told[-1].start()
    return told


def _end_runs(S, g: dict) -> None:
    """``POST /v1/sign-out`` with the access token of a sign-in whose Keycloak session ended: the platform ends that
    session's runs now; said in the log either way."""
    token = g["token"]
    try:
        d = S.sys.sign_out(Static(lambda: token, f"{g['sub']}@{g.get('org') or ''}", g.get("org"), subject=g["sub"]))
    except Exception as e:  # noqa: BLE001 - the platform ends its runs through its own session check
        log.warning("%s was not told to end the runs of Keycloak session %s of %s (%s: %s): it ends them "
                    "through its own logout or session check", S.platform_label, g["session"], g["sub"], type(e).__name__,
                    str(e)[:200])
        return
    log.info("%s ended %s runs of Keycloak session %s of %s", S.platform_label, int((d or {}).get("runs_stopped") or 0),
             g["session"], g["sub"])
