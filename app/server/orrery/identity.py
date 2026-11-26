"""Sign-in through the platform's OIDC provider, and the identities Orrery uses for platform calls.

People act for one organization at a time. The sign-in's organization scope supplies the organization claim, and
the subject claim identifies the person. The name and username are for display. Changing organizations starts
another sign-in, silently when the identity provider already recognizes the person.

Browser sign-in uses authorization code with PKCE. Orrery verifies the ID token's signature, issuer, audience,
nonce and expiry. The browser receives an HttpOnly session cookie and the grant stays in server memory.
A verified back-channel logout ends the affected grants, browser sessions and streams.

A person's requests and the work they start use their sign-in's grant. Sign-out asks the platform to end the
session's work before ending the identity provider's session. A refusal during refresh ends the grant. A
temporary failure leaves the grant in place. If a refresh changes the person or organization, Orrery ends work
under that grant and retains it for sign-out.

Work no person starts uses the organization's delegated service identity. An administrator enables the identity
and assigns its organization bindings. If the platform refuses it or Orrery's file checks fail, the work stops
and the organization sees the reason. When the platform ends a delegation or Orrery learns that the work stopped
during a run, Orrery discards that result. When a service or the identity provider gives no answer, Orrery keeps
the last confirmed state and reports the failed check.

The shared-records publisher, the comparison judge and scenario members use Orrery's own service identities.
They act without a signed-in person or an organization selected by a session. Deployment operators are members
of the configured operator group or administrators confirmed by the platform.

The installation's sign-in setup provides the connection configuration. Orrery checks it at startup and asks
the operator to migrate sign-in state when an earlier installation still has a grant store.
"""
from __future__ import annotations

import base64
import contextvars
import json
import logging
import os
import secrets
import threading
import time
from collections.abc import Callable
from pathlib import Path
from urllib.parse import urlsplit

import httpx

from agent_backend_switch.identity import OAuthRefused, Oidc
from agent_backend_switch.identity.oidc import CLOCK_SKEW

from . import private_files
from .paths import REPO, data_dir as _data_dir
from .sign_in import CALLBACK

log = logging.getLogger("orrery.identity")
CLI_SUBJECT = "orrery-cli"  # the command line on this machine (``access.py``): acts in the platform as no one


def display_name(*claim_sets: dict) -> str | None:
    """A person's name for the screen, from the identity provider's claims (the ID token's first): the name,
    else given and family name, else the username, else the email. Never the subject."""
    for key in ("name", "given_family", "preferred_username", "email"):
        for c in claim_sets:
            v = " ".join(x for x in (c.get("given_name"), c.get("family_name")) if x) if key == "given_family" else c.get(key)
            if isinstance(v, str) and v.strip():
                return v.strip()
    return None


def organization_of(claims: dict) -> str | None:
    """The one organization an access token acts for (its ``organization`` claim names exactly one), else None:
    none or several make the token personal, as the platform reads it."""
    org = claims.get("organization")
    aliases = list(org) if isinstance(org, (dict, list)) else []
    return aliases[0] if len(aliases) == 1 and isinstance(aliases[0], str) else None


def organization_groups(answer: dict) -> list[str] | None:
    """The person's groups in the organization their token acts for (paths relative to it, "/treasury-ops"), as
    the platform reports the groups in that token (``GET /v1/organization``'s ``groups``: none is ``[]``); None when the platform
    did not answer (then no one knows them here)."""
    groups = answer.get("groups") if isinstance(answer, dict) else None
    return sorted({g for g in groups if isinstance(g, str)}) if isinstance(groups, list) else None


# The deployment's operator group: a top-level realm group of the platform's identity provider whose members operate this
# Orrery deployment (its administration screen) without being the platform's platform administrators. Keycloak's group
# mapper puts the person's realm groups in the access token as full paths ("/orrery-operators"), the way the platform reads
# "/admins"; only a realm administrator adds a person to such a group (an organization's administrators manage only the
# groups of their own organization, which arrive under the organization claim and never count here).
OPERATOR_GROUP_ENV = "ORRERY_OPERATOR_GROUP"
DEFAULT_OPERATOR_GROUP = "/orrery-operators"  # the one the demo's setup makes, and a hosted slot declares
NOT_OPERATOR_GROUPS = {"/admins": "the platform administrators count already, as the platform says who they are",
                       "/members": "the platform's default group, which holds every member"}


def operator_group(env: dict | None = None) -> str | None:
    """The operator group the deployment names (``ORRERY_OPERATOR_GROUP``; ``DEFAULT_OPERATOR_GROUP`` while it is
    unset), or None when it is set empty. A value that is not a one-segment realm group path ("/name"), or that names
    one of the platform's platform groups, raises ValueError: the server does not start with an operator rule it cannot
    read."""
    raw = str((os.environ if env is None else env).get(OPERATOR_GROUP_ENV, DEFAULT_OPERATOR_GROUP)).strip()
    if not raw:
        return None
    name = raw[1:] if raw.startswith("/") else ""
    if not name or "/" in name or name != name.strip() or any(ord(c) < 33 or ord(c) == 127 for c in name):
        raise ValueError(f"{OPERATOR_GROUP_ENV}={raw!r}: a top-level realm group of the identity provider, as its "
                         "full path (for example /orrery-operators)")
    if raw in NOT_OPERATOR_GROUPS:
        raise ValueError(f"{OPERATOR_GROUP_ENV}={raw}: not an operator group ({NOT_OPERATOR_GROUPS[raw]}); name a group "
                         "created for the deployment's operators")
    return raw


def operator_of(claims: dict, group: str | None, platform_administrator: Callable[[], bool]) -> str | None:
    """Why the holder of an access token operates this deployment, or None: a member of the deployment's operator group
    (``operator_group``), read from the token's realm groups, or a platform administrator, as the platform says for the
    same token (``platform_administrator()``, asked only when the group does not say: ``GET /v1/organization``'s
    ``platform_administrator``, the platform's own rule of group and role, which Orrery does not copy)."""
    groups = claims.get("groups")
    if group and isinstance(groups, list) and group in groups:
        return f"member of {group}"
    if platform_administrator():
        return "platform administrator"
    return None


def data_dir() -> Path:
    """Orrery's data directory now: ORRERY_DATA_DIR, else the legacy demo/.data where it exists, else .data."""
    return _data_dir()


def config_path() -> Path:
    return data_dir() / "identity" / "config.json"


def load_config() -> dict | None:
    p = config_path()
    if not p.exists():
        return None
    return json.loads(p.read_text(encoding="utf-8"))


EARLIER_GRANTS = "grants.json"  # where releases before 0.2.0 kept people's refresh tokens, offline ones included


def earlier_grants() -> str | None:
    """Why this data folder may not be used (None: it may): it holds the people's grants an earlier release kept on disk
    (``identity/grants.json``: refresh tokens, offline ones among them, of everyone who signed in), which this release
    never reads, revokes or uses. Nothing is migrated: their sessions are ended in Keycloak and the folder is removed."""
    p = config_path().parent / EARLIER_GRANTS
    if not p.exists():
        return None
    return (f"{p} was written by an earlier Orrery release: it holds the refresh tokens of the people who signed in then "
            "(offline ones, kept for work no person starts, which now acts as each organization's service identity), "
            "and this release never reads or revokes them. Sign their sessions out in Keycloak (Sessions, offline ones "
            f"included), then remove {data_dir()}: Orrery's data is loaded afresh, and start.py sets up its sign-in again")


def service_identity_dir() -> Path:
    """The service identity directory used by the installation's setup."""
    return data_dir() / "identity" / "service-identities"


def mcp_token() -> str:
    """The tool endpoint's authentication value, generated on first use."""
    p = data_dir() / "identity" / "mcp-token"
    if not p.exists():
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(secrets.token_urlsafe(32), encoding="utf-8")
    return p.read_text(encoding="utf-8").strip()


class NoActor(RuntimeError):
    """No one to act as for this call: a person whose sign-in ended (``NotSignedIn``), or an organization whose service
    identity cannot act (``ServiceStopped``). A later attempt may find one."""


class NotSignedIn(NoActor):
    """No grant to act with: the person's sign-in ended."""


class Unanswered(NoActor):
    """Keycloak or the platform gave no answer when an organization's service identity was asked for (unreachable, an
    error on its side, an answer that is no token): no refusal, so what was known stays and its screen says that it
    did not answer (``Background.unanswered``); the next attempt asks again."""


class ServiceStopped(NoActor):
    """An organization's work no person starts cannot act now: Orrery holds no service identity for it, or the platform
    or Keycloak refuses it (``reason``; ``SERVICE_REASONS`` says what to do). Its screen says so (``Background``)."""

    def __init__(self, org: str, reason: str, message: str) -> None:
        super().__init__(message)
        self.org, self.reason = org, reason


def _claims(token: str) -> dict:
    """The payload of a JWT, read without verification (for expiry, subject and organization only)."""
    try:
        part = token.split(".")[1]
        return json.loads(base64.urlsafe_b64decode(part + "=" * (-len(part) % 4)))
    except Exception:
        return {}


# ------------------------------------------------------------------ work no person starts
def _service_words(platform_label: str | None = None) -> dict[str, str]:
    from .platform import find_integration

    integration = find_integration(Path(__file__).resolve().parents[3])
    guidance = getattr(integration, "service_identity_guidance", None)
    label, command = guidance() if guidance else ("the platform", "")
    return {"platform": platform_label or label, "creation_example": f" (`{command}`)" if command else "",
            "creation_method": f" with `{command}`" if command else ""}


# Why an organization's service identity stopped and how its administrator can restore it.
SERVICE_REASONS = {
    "not_set_up": "Orrery holds no service identity for {org}: a platform administrator makes one{creation_example} "
                  "and gives Orrery its client id and secret file, and an administrator of {org} enables it in "
                  "{platform}'s Organization panel (Services)",
    "delegation_missing": "no administrator of {org} has enabled {service} yet: an administrator enables it in "
                          "{platform}'s Organization panel (Services), with its purpose",
    "delegation_revoked": "an administrator of {org} revoked the delegation of {service}: an administrator enables it "
                          "again in {platform}'s Organization panel (Services)",
    "service_identity_disabled": "a platform administrator disabled {service}: a platform administrator makes another "
                                 "(a new name) and gives Orrery its secret, and an administrator of {org} enables it",
    "service_identity_deleted": "a platform administrator deleted {service}, or {org} was retired: a platform "
                                "administrator makes another and gives Orrery its secret",
    "service_identity_organization": "the token of {service} names no organization, or another one: its service "
                                     "account must stay a member of {org}",
    "service_identity_mismatch": "the client of {service} was made again outside {platform}: a platform administrator "
                                 "deletes it and makes another; meanwhile nothing new is bound to it",
    "service_identity_unknown": "{platform} did not make the client of {service}: a platform administrator makes it"
                                "{creation_method}",
    "service_identity_unbindable": "{platform} refused to bind {service} to what members create, since it does not have "
                                   "it (never made, or deleted): a platform administrator makes another and gives "
                                   "Orrery its secret; meanwhile nothing new is bound to it",
    "token_refused": "the sign-in service refused a token to {service}; meanwhile nothing new is bound to it",
    "secret_unreadable": "Orrery cannot read the secret file of {service}; meanwhile nothing new is bound to it",
    "secret_exposed": "another account on this machine could read the secret file of {service}, so Orrery does not use "
                      "it: make the file readable by Orrery's account only (Orrery's server and "
                      "app/launcher/scripts/setup_identity.py make its folder so; a file copied in keeps its own permissions), "
                      "and since its secret may have been read, a platform administrator makes another; meanwhile "
                      "nothing new is bound to it",
}
# Refusals after which nothing new is bound to the service identity (``Background.bindable``): the platform may no longer
# have it, or Orrery cannot tell, or another party may hold its secret or its client, who would reach what is bound
GONE = {"not_set_up", "service_identity_deleted", "service_identity_unknown", "service_identity_unbindable",
        "token_refused", "secret_unreadable", "secret_exposed", "service_identity_mismatch"}
# said first of a run admitted before its work stopped, so that a shortened message still says it
UNUSED = "The result of this run is not used: its work stopped while it ran."
CHECK_SECONDS = 60  # how often Orrery asks again whether a stopped service identity is admitted (``State.check_services``)


# What a member reads of an organization's work no person starts: what it means for them, in one plain sentence, and
# who can change it; an administrator reads why and what to do (``SERVICE_REASONS``, ``background_for``). An
# administrator of the organization turns it on where only its delegation is missing or was revoked; where Orrery holds
# no service identity for it, or holds one that a platform administrator must make again, whoever runs the installation
# sets that up first, and an administrator then turns it on; anything else, whoever runs the installation puts right.
MEMBER_OFF = "Orrery's own work for {org}, such as triaging new advisories as they arrive, is off"
_TURNS_ON = "; an administrator can turn it on in {platform}'s Organization panel."
_SET_UP_FIRST = (": whoever runs this installation sets it up first, and then an administrator can turn it on in "
                 "{platform}'s Organization panel.")
SET_UP_FIRST = ("not_set_up", "service_identity_disabled", "service_identity_deleted", "service_identity_unknown",
                "service_identity_unbindable", "service_identity_mismatch", "secret_exposed")
MEMBER_WHO = {"delegation_missing": _TURNS_ON, "delegation_revoked": _TURNS_ON,
              **dict.fromkeys(SET_UP_FIRST, _SET_UP_FIRST)}
MEMBER_FIXES = " until whoever runs this installation puts it right."
MEMBER_UNKNOWN = ("Whether Orrery's own work for {org} can run is not known right now: Orrery asks again every "
                  "minute.")
# What an administrator of the organization who does not configure the platform reads: the same plain sentence, said to
# them, once, naming the service as the platform's Organization panel lists it; the platform's own words for it go to the log.
# Whoever configures the platform (the person at its PC, a platform administrator) reads SERVICE_REASONS, with the commands
ADMIN_WHO = {"delegation_missing": " until you turn it on: in {platform}'s Organization panel, under Services, enable "
                                   "{service} with what it does",
             "delegation_revoked": " since an administrator revoked it: you turn it on again in {platform}'s "
                                   "Organization panel, under Services ({service})",
             **dict.fromkeys(SET_UP_FIRST, ": whoever runs this installation sets it up first, and then you turn it on "
                                           "in {platform}'s Organization panel")}
ADMIN_FIXES = " until whoever runs this installation puts it right"
ADMIN_UNANSWERED = "Orrery asks again every minute"


def reader_of(me: dict, org: str | None) -> str:
    """Who reads what to do about an organization's work no person starts, by the role the platform gives the person
    (``GET /v1/me``): ``administrator`` for a platform administrator (``role``), the person at their own PC's Gateway
    (``local_owner``) or an administrator of the organization acted for (its ``organizations`` entry); anyone else,
    and anyone while the platform does not answer, reads as a ``member``. Orrery has no rule of its own for it."""
    if me.get("role") in ("administrator", "local_owner"):
        return "administrator"
    orgs = me.get("organizations") if isinstance(me.get("organizations"), list) else []
    admin = any(isinstance(o, dict) and o.get("alias") == org and o.get("role") == "administrator" for o in orgs)
    return "administrator" if org and admin else "member"


def configures(me: dict) -> bool:
    """Whether a person reads what configures the platform (a model's id, "provider:model"; how Orrery is connected to it):
    the person at the PC whose the platform this is and a platform administrator, who configure it, as the platform says who
    the person is (``GET /v1/me``: ``gateway`` ``local``, ``role``) and by the rule its own pages read them by
    (account.js ``configures``); a member reads plain words."""
    return (me.get("gateway") or {}).get("local") is True or me.get("role") in ("local_owner", "administrator")


def owner(me: dict) -> bool:
    """Whether a person reads commands, scripts and consoles: the person at the PC whose the platform this is (``GET
    /v1/me``: ``gateway`` ``local``, ``role`` ``local_owner``), by the platform's one reader rule (readiness.runtime_reader,
    deployment_mode.read_at_its_pc); anyone else, an organization's administrators and a server's platform
    administrators alike, reads what cannot be done and who does it (the platform's organization_directory, H5SA-02)."""
    return (me.get("gateway") or {}).get("local") is True or me.get("role") == "local_owner"


# ``configures`` selects the detailed connection and publication reports. Other sessions receive readiness,
# record counts, publication times, failures and the tool status.
CONNECTION = ("url", "auth", "error")
PUBLISHED = ("records", "updated")
REPORTED = ("started", "finished", "fresh", "failed", "tools")


def health_for(health: dict, configures: bool) -> dict:
    """Filter the backend health report for the signed-in person's role."""
    return dict(health) if configures else {k: v for k, v in health.items() if k not in CONNECTION}


def report_for(report: dict | None, configures: bool) -> dict | None:
    """A publication's report (``provision.Report``) as the session's person reads it, with whether it failed."""
    if report is None:
        return None
    out = {**report, "failed": bool(report.get("errors"))}
    return out if configures else {k: out[k] for k in REPORTED if k in out}


def commons_for(commons: dict, configures: bool) -> dict:
    """What Orrery published to the platform (``Provisioner.status``) as the session's person reads it."""
    m, last = commons.get("manifest"), report_for(commons.get("last"), configures)
    if configures:
        return {**commons, "last": last}
    return {"manifest": {k: m.get(k) for k in PUBLISHED} if m else None, "last": last}


def backend_event_for(event: dict, configures: bool) -> dict:
    """Apply the session's level of detail to backend health and publication events."""
    e = {**event, "report": report_for(event.get("report"), configures)} if "report" in event else dict(event)
    if not configures:
        e.pop("error", None)
        if e.get("phase") == "sync":
            e.pop("message", None)
    return e


def background_for(bg: dict | None, who: dict, platform_label: str | None = None) -> dict | None:
    """An organization's work no person starts (``State.background_of``) as the session ``who`` reads it, by its
    ``reader`` (``reader_of``): the person at the PC whose the platform this is (``owner``) whole, with why and what to do
    in the platform's terms, commands included; an administrator of the organization (``admin``) with why and what they
    do, in one plain sentence (``ADMIN_WHO``), without the platform's own words or why it or the sign-in service did not
    answer; anyone else ``quiet``, with what it means for them in one plain sentence while it does not run
    (``message``: off, or not known), and no service identity, reason or why the platform or the sign-in service did not
    answer."""
    reader = who.get("reader")
    if not bg or (reader == "administrator" and who.get("owner")):
        return bg
    names = _service_words(platform_label)
    if reader == "administrator" and who.get("admin"):
        said = ((MEMBER_OFF + ADMIN_WHO.get(bg.get("reason") or "", ADMIN_FIXES))
                .format(org=bg.get("name") or "this organization", service=bg.get("service") or "Orrery's service",
                        **names)
                if bg.get("state") == "stopped" else bg.get("message"))
        return {**bg, "message": said, "detail": None, "unanswered": ADMIN_UNANSWERED if bg.get("unanswered") else None}
    said = (MEMBER_OFF + MEMBER_WHO.get(bg.get("reason") or "", MEMBER_FIXES) if bg.get("state") == "stopped"
            else MEMBER_UNKNOWN if bg.get("unanswered") and bg.get("state") != "acting" else None)
    return {"service": None, "state": bg.get("state"), "reason": None,
            "message": said.format(org=bg.get("name") or "this organization", **names) if said else None,
            "since": bg.get("since"), "checked": None, "unanswered": None, "panel": bg.get("panel"), "quiet": True}


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


class Background:
    """Whether each organization's work no person starts can act now, for its screen: ``acting`` (the platform admitted
    its service identity at the last call), ``stopped`` (with the reason, what to do and since when) or ``unknown``
    (not asked yet), each with ``unanswered`` when Keycloak or the platform gave no answer the last time it was asked (why,
    and when: ``checked``). ``on_change(alias, state)`` is called when an organization's state or reason changes, and
    when it starts or stops being unanswered. Each time its work stops is kept (``stopped_since``)."""

    def __init__(self) -> None:
        self._states: dict[str, dict] = {}
        self._stops: dict[str, dict] = {}  # alias -> the last time its work stopped: {"ts", "reason", "message"}
        self.lock = threading.Lock()
        self.on_change: Callable[[str, dict], None] = lambda alias, state: None

    def _set(self, alias: str, new: dict) -> None:
        with self.lock:
            old = self._states.get(alias) or {}
            kept = (old.get("state"), old.get("reason")) == (new.get("state"), new.get("reason"))
            same = kept and bool(old.get("unanswered")) == bool(new.get("unanswered"))
            now = time.time()
            if new.get("state") == "stopped" and not kept:
                self._stops[alias] = {"ts": now, "reason": new.get("reason"), "message": new.get("message")}
            self._states[alias] = {**new, "since": old["since"] if kept and old.get("since") else _now(),
                                   "checked": _now(), "checked_ts": now}
            state = self._view(self._states[alias])
        if not same:
            self.on_change(alias, state)

    @staticmethod
    def _view(st: dict) -> dict:
        return {k: v for k, v in st.items() if k != "checked_ts"}

    def stopped(self, alias: str, reason: str, message: str, detail: str | None = None) -> None:
        self._set(alias, {"state": "stopped", "reason": reason, "message": message, "detail": detail})

    def acting(self, alias: str) -> None:
        with self.lock:
            st = self._states.get(alias)
            if st is not None and st.get("state") == "acting" and not st.get("unanswered"):
                return  # every admitted call says so: nothing changed
        self._set(alias, {"state": "acting", "reason": None, "message": None, "detail": None})

    def unanswered(self, alias: str, why: str) -> None:
        """the platform or Keycloak did not answer when asked: what was known stays, with when it was asked and why
        there was no answer (its screen is told the first time)."""
        with self.lock:
            old = self._states.get(alias) or {"state": "unknown", "reason": None, "message": None, "detail": None,
                                              "since": _now()}
            was = bool(old.get("unanswered"))
            st = self._states[alias] = {**old, "unanswered": why[:300], "checked": _now(), "checked_ts": time.time()}
            state = self._view(st)
        if not was:
            self.on_change(alias, state)

    def stopped_since(self, alias: str, started: float) -> dict | None:
        """The stop of ``alias``'s work at ``started`` (a ``time.time()``) or later, even when it acts again since
        (``reason``, ``message``); None when it did not stop since then."""
        with self.lock:
            stop = self._stops.get(alias)
        return dict(stop) if stop and stop["ts"] >= started else None

    def state(self, alias: str) -> dict | None:
        with self.lock:
            st = self._states.get(alias)
            return self._view(st) if st else None

    def is_stopped(self, alias: str) -> bool:
        with self.lock:
            return (self._states.get(alias) or {}).get("state") == "stopped"

    def due(self, alias: str, now: float | None = None) -> bool:
        """Whether the platform is to be asked again: never asked, or stopped, unknown or unanswered when it was last asked
        ``CHECK_SECONDS`` ago or longer. An organization whose work acts is not asked: its next call says."""
        now = time.time() if now is None else now
        with self.lock:
            st = self._states.get(alias)
            if st is None:
                return True
            waiting = st.get("state") != "acting" or bool(st.get("unanswered"))
            return waiting and now - st.get("checked_ts", 0) >= CHECK_SECONDS

    def bindable(self, alias: str) -> bool:
        """Whether what is shared with the organization, or made for it, may be bound to its service identity as well:
        the platform has it, as far as its last answer says (admitted, or refused for want of a delegation or by its
        state), and nothing says another party may hold its secret or its client; never when it is gone, when Orrery
        cannot tell, or before the platform was asked (``GONE``)."""
        with self.lock:
            st = self._states.get(alias) or {}
        return st.get("state") == "acting" or (st.get("state") == "stopped" and st.get("reason") not in GONE)


def _loopback(url: str) -> bool:
    return (urlsplit(url).hostname or "") in ("localhost", "127.0.0.1", "::1")


# ------------------------------------------------------------------ whom a call acts as
class Actor:
    """Whom a the platform call acts as: ``token()`` gives its bearer token, ``org`` the organization it acts for (None:
    personal, or a service), ``key`` names it in caches and messages."""

    key: str = ""
    org: str | None = None
    label: str = ""

    def token(self) -> str:  # pragma: no cover - each kind says
        raise NotImplementedError


class Person(Actor):
    """A person, acting for ``org`` (or personally) with their own grant."""

    def __init__(self, tokens: "Tokens", key: str, org: str | None, label: str = "") -> None:
        self.tokens, self.key, self.org, self.label = tokens, key, org, label or "this person"

    def token(self) -> str:
        return self.tokens.grant_token(self.key)

    @property
    def subject(self) -> str:
        with self.tokens._lock:
            return self.tokens._usable(self.key)["sub"]

    def __repr__(self) -> str:
        return f"Person({self.key})"


class Service(Actor):
    """One of Orrery's own services, by its subject."""

    def __init__(self, tokens: "Tokens", subject: str) -> None:
        self.tokens, self.key, self.org, self.label = tokens, subject, None, subject

    def token(self) -> str:
        return self.tokens.service_token(self.key)

    def __repr__(self) -> str:
        return f"Service({self.key})"


class ServiceIdentity(Actor):
    """An organization's service identity, ``service:<alias>/<name>``: what its work no person starts acts as. Its
    token comes from the client credentials grant at its issuer (scope ``organization``, which names the organization
    in it), kept until shortly before it expires and then asked for again; its secret is read from its file when a
    token is asked for, and is never logged or put in a message. ``answered`` reads the Gateway's answer to each call
    as it: a refusal of the service identity itself stops the organization's work, an admitted call says it acts."""

    SCOPE = "organization"
    MARGIN = 60.0  # renewed a minute before it expires (a third of its lifetime at most)

    def __init__(self, tokens: "Tokens", org: str, entry: dict) -> None:
        missing = [k for k in ("name", "client_id", "issuer", "secret_file") if not str(entry.get(k) or "").strip()]
        if missing:
            raise ValueError(f"the service identity of {org} in Orrery's identity configuration lacks "
                             f"{', '.join(missing)}: run app/launcher/scripts/setup_identity.py")
        self.tokens, self.org = tokens, org
        self.name, self.client_id = str(entry["name"]), str(entry["client_id"])
        self.issuer = str(entry["issuer"]).rstrip("/")
        scheme = urlsplit(self.issuer).scheme
        if scheme not in ("https", "http") or (scheme == "http" and not _loopback(self.issuer)):
            raise ValueError(f"the service identity of {org}: its secret goes over HTTPS, or plain HTTP to this machine "
                             f"only, never to {self.issuer}")
        secret_file = Path(str(entry["secret_file"])).expanduser()
        self.secret_file = secret_file if secret_file.is_absolute() else config_path().parent / secret_file
        self.key = f"service:{org}/{self.name}"
        self.label = f"the service identity {self.key}"
        self._lock = threading.Lock()
        self._token: str | None = None
        self._renew_at = 0.0

    def __repr__(self) -> str:
        return f"ServiceIdentity({self.key})"

    def _stop(self, reason: str, detail: str | None = None) -> ServiceStopped:
        org = self.tokens.names(self.org) or self.org
        names = _service_words(getattr(self.tokens, "platform_label", None))
        message = (f"{org}'s work no person starts is stopped: "
                   + SERVICE_REASONS.get(reason, "{platform} refused {service}").format(
                       org=org, service=self.key, **names))
        said = f"{message} ({detail})" if detail else message
        if detail:  # the platform's own words for it, or the file and the client: the log's; the screens say it once
            log.warning("%s", said)
        self.tokens.background.stopped(self.org, reason, message, detail)
        return ServiceStopped(self.org, reason, said)

    def _unanswered(self, why: str) -> Unanswered:
        why = f"the sign-in service at {self.issuer} gave {self.key} no token: {why}"
        self.tokens.background.unanswered(self.org, why)
        return Unanswered(why)

    def token(self) -> str:
        """Its access token. ServiceStopped when Orrery cannot use its secret (unreadable, or readable by another
        account: ``private_files.exposed``) or Keycloak refuses it (an OAuth error, 4xx); Unanswered when Keycloak gives
        no answer (unreachable, an error of its own, an answer that is no token), which is no refusal."""
        with self._lock:
            if self._token is not None and time.monotonic() < self._renew_at:
                return self._token
            self._token = None
            try:
                secret = self.secret_file.read_text(encoding="utf-8").strip()
                exposed = private_files.exposed(self.secret_file)
            except OSError as e:
                raise self._stop("secret_unreadable", f"{self.secret_file}: {type(e).__name__}") from None
            if not secret:
                raise self._stop("secret_unreadable", f"{self.secret_file} is empty")
            if exposed:
                raise self._stop("secret_exposed", f"{self.secret_file}: {exposed}")
            try:
                r = self.tokens.oidc.http.post(f"{self.issuer}/protocol/openid-connect/token", data={
                    "grant_type": "client_credentials", "client_id": self.client_id, "client_secret": secret,
                    "scope": self.SCOPE}, timeout=15)
            except httpx.HTTPError as e:
                raise self._unanswered(f"{type(e).__name__}: {str(e)[:200]}") from None
            try:
                answer = r.json()
            except ValueError:
                answer = None
            answer = answer if isinstance(answer, dict) else None
            error = (answer or {}).get("error")
            if 400 <= r.status_code < 500 and isinstance(error, str) and error:  # Keycloak's OAuth refusal
                said = str(answer.get("error_description") or "")[:200]
                raise self._stop("token_refused", f"{self.client_id} at {self.issuer}: {error[:100]}"
                                                  + (f", {said}" if said else ""))
            token = (answer or {}).get("access_token")
            if r.status_code != 200 or not isinstance(token, str) or not token:
                what = "no JSON" if answer is None else str(error)[:100] if error else "no access token"
                raise self._unanswered(f"HTTP {r.status_code}, {what}")
            life = answer.get("expires_in")
            life = float(life) if isinstance(life, (int, float)) and life > 0 else 60.0
            self._token, self._renew_at = token, time.monotonic() + life - min(self.MARGIN, life / 3)
            return token

    def answered(self, status: int, body) -> None:
        """The Gateway's answer to a call as this service (its status, and its body parsed or as text): a 403 that
        refuses the service identity itself (its Problem Details ``reason``) stops the organization's work and raises
        ServiceStopped; any other answer below 500 but 401 means the Gateway admitted it (what a route refused is the
        caller's to report), so the work acts."""
        if status >= 400 and isinstance(body, str):
            try:
                body = json.loads(body)
            except ValueError:
                body = None
        reason = body.get("reason") if isinstance(body, dict) else None
        if status == 403 and reason in SERVICE_REASONS:
            raise self._stop(reason, str(body.get("detail") or "")[:300] or None)
        if status == 401:
            self.forget()  # a token the Gateway no longer takes: the next call asks Keycloak for a new one
        elif status < 500:
            self.tokens.background.acting(self.org)

    def unbindable(self, detail: str | None = None) -> None:
        """the platform refused to bind it to what a member creates, since it does not have it (``reason``
        ``service_identity_unbindable``), while its own answers did not say it is gone: its work is stopped with that
        reason, and nothing new is bound to it until the platform admits it again."""
        self._stop("service_identity_unbindable", detail)

    def ended(self, started: float, stop, ask: Callable[[], object]) -> None:
        """A named Task that started at ``started`` (``time.time()``) ended, as its typed ``stop`` outcome says
        (NotCompleted, or None for an answer). the platform ended it because the service identity's delegation
        ended (``stop_reason`` ``delegation_ended``: revoked by an administrator, the identity disabled or deleted):
        the platform is asked once why (``ask()``, its ``GET /v1/organization``), so that the organization's screen says
        it as a revocation is said, and ServiceStopped says that the result is not used (also when the platform, or
        Keycloak for a new token, gives no answer then: it says that it could not be asked). An answer is used only
        when the organization's work did not stop since it started (``Background.stopped_since``: Orrery learned it
        from another call meanwhile, a secret it may no longer use, say); else ServiceStopped too."""
        if stop is not None:
            if getattr(stop, "stop_reason", None) != "delegation_ended":
                return
            try:
                ask()
            except ServiceStopped as e:
                raise ServiceStopped(e.org, e.reason, f"{UNUSED} {e}") from None
            except Exception as e:  # noqa: BLE001 - not answered: the stop is said all the same, with why
                label = _service_words(getattr(self.tokens, "platform_label", None))["platform"]
                raise ServiceStopped(self.org, "delegation_ended", f"{UNUSED} The delegation of {self.key} ended while "
                                     f"it ran; {label} could not be asked why ({type(e).__name__}: "
                                     f"{str(e)[:200]})") from None
            org = self.tokens.names(self.org) or self.org
            raise ServiceStopped(self.org, "delegation_ended", f"{UNUSED} The delegation of {self.key} ended while it "
                                 f"ran; {org}'s work acts again under the delegation in force now")
        since = self.tokens.background.stopped_since(self.org, started)
        if since:
            raise ServiceStopped(self.org, since["reason"], f"{UNUSED} {since['message']}")

    def forget(self) -> None:
        with self._lock:
            self._token, self._renew_at = None, 0.0


class Static(Actor):
    """A token made elsewhere (a test's signed token, say), with what it acts for."""

    def __init__(self, token: Callable[[], str], key: str, org: str | None = None, *, subject: str | None = None) -> None:
        self._token, self.key, self.org, self.label = token, key, org, key
        self.subject = subject

    def token(self) -> str:
        return self._token()


# The person a request is made by (set for each request by ``access.py``), and so the person every call made for that
# request acts as, threads it starts included (``spawn``). Work no person started has none: it acts as the
# organization's service identity (``State.actor``).
CURRENT: contextvars.ContextVar[Actor | None] = contextvars.ContextVar("orrery_actor", default=None)


def spawn(fn, *args, **kwargs) -> threading.Thread:
    """Run ``fn`` in a background thread that keeps the request's person (``CURRENT``)."""
    ctx = contextvars.copy_context()
    t = threading.Thread(target=ctx.run, args=(fn, *args), kwargs=kwargs, daemon=True)
    t.start()
    return t


# ------------------------------------------------------------------ tokens for the platform
class Tokens:
    """the platform tokens from the identity provider: each signed-in person's grant (in memory), the organizations'
    service identities, and Orrery's own service clients. ``background`` says, for each organization, whether its
    work no person starts acts now."""

    mode = "oidc"

    def __init__(self, url: str, cfg: dict, *, oidc_http: httpx.Client | None = None,
                 platform_label: str | None = None) -> None:
        self.url = url
        self.platform_label = _service_words(platform_label)["platform"]
        public_url = (os.environ.get("ORRERY_PUBLIC_URL") or cfg.get("public_url") or "http://localhost:5173").rstrip("/")
        self.oidc = Oidc(cfg["issuer"], cfg["client_id"], cfg["client_secret"], f"{public_url}{CALLBACK}",
                         http=oidc_http if oidc_http is not None else httpx.Client(timeout=30), public_url=public_url)
        self.services: dict[str, dict] = cfg.get("services") or {}
        self.background = Background()
        # an organization's name for messages (set by the server); never a user id
        self.names: Callable[[str], str | None] = lambda alias: None
        # a configuration Orrery cannot read stops the server here, with why
        self.service_identities: dict[str, ServiceIdentity] = {
            alias: ServiceIdentity(self, alias, entry) for alias, entry in (cfg.get("service_identities") or {}).items()}
        # sign-in id -> {"sub", "org", "name", "refresh", "session": its Keycloak session id (``sid``), "ended": why it
        # acts for nothing more}, never written anywhere
        self._grants: dict[str, dict] = {}
        self._cache: dict[str, tuple[str, float]] = {}  # sign-in id or service subject -> (access token, expiry)
        # the grants and the cache: held for no network call, so that ending a session never waits for a refresh
        self._lock = threading.Lock()
        self._asking: dict[str, threading.Lock] = {}  # one per sign-in or service: Keycloak is asked once at a time

    # ---------------------------------------------------------------- services
    def service(self, subject: str) -> Service:
        return Service(self, subject)

    def _fresh(self, key: str) -> str | None:
        """The access token kept for ``key`` while it lasts another half minute (``_lock`` held)."""
        hit = self._cache.get(key)
        return hit[0] if hit and hit[1] > time.time() + 30 else None

    def _asker(self, key: str) -> threading.Lock:
        with self._lock:
            return self._asking.setdefault(key, threading.Lock())

    def service_token(self, subject: str) -> str:
        svc = self.services.get(subject)
        if not svc:
            raise NoActor(f"{subject} is not one of Orrery's service clients: run app/launcher/scripts/setup_identity.py")
        with self._asker(subject):
            with self._lock:
                if (token := self._fresh(subject)) is not None:
                    return token
            t = self.oidc.client_credentials(svc["client_id"], svc["secret"])
            with self._lock:
                self._cache[subject] = (t["access_token"], self._expiry(t))
            return t["access_token"]

    # ---------------------------------------------------------------- work no person starts
    def organization_service(self, org: str) -> ServiceIdentity:
        """The service identity ``org``'s work no person starts acts as; ServiceStopped when Orrery holds none for it
        (its screen says so)."""
        svc = self.service_identities.get(org)
        if svc is None:
            name = self.names(org) or org
            message = (f"{name}'s work no person starts is stopped: "
                       + SERVICE_REASONS["not_set_up"].format(org=name, **_service_words(self.platform_label)))
            self.background.stopped(org, "not_set_up", message)
            raise ServiceStopped(org, "not_set_up", message)
        return svc

    # ---------------------------------------------------------------- people
    def exchange(self, code: str, verifier: str) -> dict:
        """Use the repaired secret without changing a pending sign-in's issuer, client, or redirect URI."""
        oidc = self.oidc
        cfg = load_config() or {}
        issuer = cfg.get("issuer")
        if not isinstance(issuer, str) or issuer.rstrip("/") != oidc.issuer or cfg.get("client_id") != oidc.client_id:
            raise PermissionError("sign-in settings changed; restart Orrery and sign in again")
        secret = cfg.get("client_secret")
        if not secret:
            raise PermissionError("sign-in settings are incomplete; repair Orrery's identity configuration")
        # The bundled Oidc has no public secret setter. Keep the same client, discovery, keys, and logout replay state.
        oidc._secret = secret
        return oidc.exchange(code, verifier)
    def keep(self, sub: str, org: str | None, refresh_token: str, *, access_token: str | None = None,
             name: str | None = None, username: str | None = None, session: str | None = None) -> str:
        """A sign-in's grant, held in memory for its browser session (never written anywhere): the key its session
        names it by. ``session``: its Keycloak session (the tokens' ``sid``), by which Keycloak's back-channel logout
        names it (``ended_at_keycloak``)."""
        key = secrets.token_urlsafe(18)
        with self._lock:
            self._grants[key] = {"sub": sub, "org": org, "name": name or username, "refresh": refresh_token,
                                 "session": session or None}
            if access_token:
                self._cache[key] = (access_token, self._expiry({"access_token": access_token}))
        return key

    def ended_at_keycloak(self, sub: str | None, session: str | None) -> list[dict]:
        """Keycloak ended a session (its back-channel logout named it: ``session``, its ``sid``, and the person
        ``sub``; either may be None): every grant of that Keycloak session, or of that person when it names no session,
        ends here at once, with nothing revoked (Keycloak ended it already). Returns each one ended: ``key``,
        ``sub``, ``org``, ``session`` and ``token``, its access token while the platform still takes it (to end the runs
        of that session at once: ``POST /v1/sign-out``), else None."""
        now = time.time()
        with self._lock:
            keys = [k for k, g in self._grants.items()
                    if (g.get("session") == session if session else g.get("sub") == sub)
                    and (sub is None or g.get("sub") == sub)]
            out = []
            for k in keys:
                g = self._grants.pop(k)
                hit = self._cache.pop(k, None)
                self._asking.pop(k, None)
                out.append({"key": k, "sub": g.get("sub"), "org": g.get("org"), "session": g.get("session"),
                            "token": hit[0] if hit and hit[1] > now + CLOCK_SKEW else None})
        return out

    def person(self, key: str, org: str | None, label: str = "") -> Person:
        return Person(self, key, org, label)

    def held(self, key: str) -> str | None:
        """Without asking the identity provider: the access token of the grant ``key`` while it lasts another half
        minute, else None (only a refresh can tell: ``grant_token``); NotSignedIn, saying why, once the grant ended."""
        with self._lock:
            if (token := self._fresh(key)) is not None:
                return token
            self._usable(key)
        return None

    def grant_token(self, key: str) -> str:
        """The access token of a sign-in's grant, refreshed at the identity provider when it is about to expire; one
        refresh of a grant runs at a time, and none holds up another grant or a session's end. A grant Keycloak no
        longer refreshes (``invalid_grant``) ends here; one whose refreshed token names another person, or no longer
        the organization it was given for, or that Keycloak refuses otherwise, acts for nothing more (NotSignedIn,
        saying why), its refresh token kept for the sign-out. No answer (IdentityProviderUnanswered) is no refusal."""
        if (token := self.held(key)) is not None:
            return token
        with self._asker(key):
            with self._lock:
                if (token := self._fresh(key)) is not None:
                    return token
                g = dict(self._usable(key))
            who = g.get("name") or "this person"
            try:
                t = self.oidc.refresh(g["refresh"])
            except OAuthRefused as e:
                if e.error == "invalid_grant":  # its Keycloak session ended (signed out elsewhere, or expired)
                    self.forget(key)
                    raise NotSignedIn(f"{who}'s sign-in ended ({e}): sign in to Orrery again") from e
                raise NotSignedIn(self._end_grant(key, g, None, f"the sign-in service refused to refresh {who}'s "
                                                                f"sign-in ({e}): sign in to Orrery again")) from e
            claims = _claims(t["access_token"])
            if claims.get("sub") != g["sub"]:
                raise NotSignedIn(self._end_grant(key, g, t, f"{who}'s grant was given by another account: sign in to "
                                                             "Orrery again"))
            if g.get("org") and organization_of(claims) != g["org"]:
                # Keycloak keeps one organization per sign-in; a token without it means the person left it
                raise NotSignedIn(self._end_grant(key, g, t, f"{who} no longer acts for "
                                                             f"{self.names(g['org']) or g['org']} (the sign-in "
                                                             "service's token names no such organization): sign in "
                                                             "again"))
            with self._lock:
                kept = self._grants.get(key)
                if kept is not None:
                    if t.get("refresh_token"):
                        kept["refresh"] = t["refresh_token"]
                    self._cache[key] = (t["access_token"], self._expiry(t))
            if kept is None:  # the session ended while Keycloak answered: what it gave is revoked too
                if t.get("refresh_token"):
                    self._revoke({**g, "refresh": t["refresh_token"]})
                raise NotSignedIn("this sign-in has ended: sign in to Orrery again")
            return t["access_token"]

    def _usable(self, key: str) -> dict:
        """The grant ``key`` while it may act (``_lock`` held); else NotSignedIn, saying why."""
        g = self._grants.get(key)
        if not g:
            raise NotSignedIn("this sign-in has ended: sign in to Orrery again")
        if g.get("ended"):
            raise NotSignedIn(g["ended"])
        return g

    def _end_grant(self, key: str, g: dict, t: dict | None, why: str) -> str:
        """The grant ``key`` acts for nothing more, for ``why``: its access token is dropped, and the newest refresh
        token (``t``'s, when Keycloak gave one) is kept for its sign-out, or revoked when its session ends. Returns
        ``why``."""
        with self._lock:
            self._cache.pop(key, None)
            kept = self._grants.get(key)
            if kept is not None:
                kept["ended"] = why
                if t and t.get("refresh_token"):
                    kept["refresh"] = t["refresh_token"]
        if kept is None and t and t.get("refresh_token"):  # the session ended while Keycloak answered
            self._revoke({**g, "refresh": t["refresh_token"]})
        return why

    def forget(self, key: str) -> dict | None:
        """End a sign-in's grant here; returns it (its refresh token, to revoke at the identity provider)."""
        with self._lock:
            self._cache.pop(key, None)
            self._asking.pop(key, None)
            return self._grants.pop(key, None)

    def end(self, key: str | None) -> threading.Thread | None:
        """A session ended here without its person signing out (it expired): its grant ends here at once, and its
        refresh token is revoked at the identity provider in the background (a request never waits for it). When the
        identity provider does not take the revocation, the grant is gone from here all the same, the log says so (by
        the person's subject, never the token), and Keycloak ends it with the person's session. Returns the thread
        that revokes it, if any."""
        g = self.forget(key) if key else None
        return self._revoke(g) if g else None

    def sign_out(self, key: str | None, end_runs: Callable[[Actor], dict]) -> dict:
        """The person of the sign-in ``key`` signs out. Their grant ends here at once (a refresh of it going on ends
        first, so that its newest refresh token is used); the platform ends the runs of their Keycloak session
        (``end_runs``: ``POST /v1/sign-out`` with their token, refreshed when it has expired, also when the grant acts
        for nothing more): ``runs_ended`` and ``runs_stopped``, or ``runs_error``; then their Keycloak session ends with
        the newest refresh token (``Oidc.end_session``, which signs them out of its other clients too, and so ends
        the platform's runs of it as well): ``keycloak_session_ended``, or ``keycloak_session_error``. Each failure is in
        the log too, by the person's subject, never a token. A sign-in Keycloak no longer refreshes (``invalid_grant``:
        its session ended elsewhere, and its runs with it) has nothing left to end: ``ended_before`` says why."""
        if not key:
            return {}
        with self._asker(key):  # a refresh of this grant going on ends first
            with self._lock:
                g = self._grants.pop(key, None)
                hit = self._cache.pop(key, None)
                self._asking.pop(key, None)
        if g is None:
            return {}
        who, refresh = g.get("sub"), g["refresh"]
        token = hit[0] if hit and hit[1] > time.time() + 30 else None
        out: dict = {}
        try:
            if token is None:
                t = self.oidc.refresh(refresh)
                token, refresh = t["access_token"], t.get("refresh_token") or refresh
                if _claims(token).get("sub") != g["sub"]:
                    token = None
                    out.update(runs_ended=False, runs_error="the sign-in service named another account, so Orrery "
                                                            "did not ask the platform to end the session's runs")
            if token is not None:
                d = end_runs(Static(lambda: token, f"{who}@{g.get('org') or ''}", g.get("org"), subject=who))
                out.update(runs_ended=True, runs_stopped=int((d or {}).get("runs_stopped") or 0))
        except OAuthRefused as e:
            if e.error == "invalid_grant":
                why = (f"the sign-in service no longer refreshes this sign-in ({e}): it had ended already, and "
                       f"{self.platform_label} ended its runs with it")
                log.info("%s signed out: %s", who, why)
                return {"ended_before": why}
            out.update(runs_ended=False, runs_error=f"{type(e).__name__}: {str(e)[:200]}")
        except Exception as e:  # noqa: BLE001 - said in the answer and the log
            out.update(runs_ended=False, runs_error=f"{type(e).__name__}: {str(e)[:200]}")
        if out.get("runs_error"):
            log.warning("%s signed out, but %s did not end the runs of their sign-in (%s); it ends them with "
                        "their Keycloak session", who, self.platform_label, out["runs_error"])
        try:
            self.oidc.end_session(refresh)
        except Exception as e:  # noqa: BLE001 - said: the grant is gone from here either way
            why = f"{type(e).__name__}: {str(e)[:200]}"
            log.warning("%s signed out here, but their Keycloak session was not ended (%s): their other clients stay "
                        "signed in until it ends", who, why)
            return {**out, "keycloak_session_ended": False, "keycloak_session_error": why}
        return {**out, "keycloak_session_ended": True}

    def _revoke(self, g: dict) -> threading.Thread:
        def revoke() -> None:
            try:
                self.oidc.revoke(g["refresh"])
            except Exception as e:  # noqa: BLE001 - said: the grant is gone from here either way
                log.warning("the sign-in of %s ended here, but its refresh token was not revoked at the identity "
                            "provider (%s: %s); Keycloak ends it with the person's session", g.get("sub"),
                            type(e).__name__, str(e)[:200])

        t = threading.Thread(target=revoke, daemon=True)
        t.start()
        return t

    @staticmethod
    def _expiry(t: dict) -> float:
        return float(_claims(t["access_token"]).get("exp") or time.time() + int(t.get("expires_in") or 60))

    def describe(self) -> dict:
        stopped = sum(1 for alias in self.service_identities if self.background.is_stopped(alias))
        return {"mode": self.mode, "issuer": self.oidc.issuer, "services": sorted(self.services),
                # how many organizations' service identities Orrery holds and how many are stopped; the issuer and the
                # services' client names reach only whoever configures Orrery (identity.health_for, /api/health)
                "service_identities": len(self.service_identities), "stopped": stopped,
                "note": "people act as themselves, each for one organization at a time; work no person starts acts as "
                        "the organization's service identity; Orrery's services use their own clients"}
