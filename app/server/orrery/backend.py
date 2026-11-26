"""Orrery's saved backend and the app inputs to the bundled factory.

Importing this module does not open Orrery's data or construct its server state.
"""
from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import asdict
import json
import logging
import os
from pathlib import Path
from threading import Condition, Lock
from time import gmtime, monotonic, sleep, strftime
from urllib.parse import urlsplit

from httpx import ReadTimeout, WriteTimeout

from agent_backend_switch.backend import BackendChoice, BackendNotChosen, is_trial, read
from agent_backend_switch.loader import AdapterRefused, Handoff
from agent_backend_switch.outcomes import NotCompleted
from agent_backend_switch.ports import Conflict, NotAvailable, Principal, Refused
from agent_backend_switch.ports.disclosure import DisclosureUnavailable
from agent_backend_switch.status import LINK_LABEL, TRIAL_WARNING
from agent_backend_switch.trial import listen_refusal

from .backend_knowledge import BackendKnowledge
from .backend_models import BackendModels
from .backend_records import BackendRecords
from .identity import CURRENT, Actor, Background, NoActor, Person, Service, ServiceIdentity, ServiceStopped, Static
from .paths import DEFINITIONS, REPLIES, SKILLS
from .platform import configured_pin

log = logging.getLogger(__name__)

NOT_CHOSEN = ("Orrery's backend is not chosen: start it with python start.py "
              "(add --backend none to try it without a platform).")
_START_CHOICE: ContextVar[tuple[Path, BackendChoice] | None] = ContextVar("orrery_start_choice", default=None)


def member_principal(kind: str, ident: str) -> str:
    """A binding's principal as Orrery names it: ``organization:<alias>``, ``user:<sub>`` (a person or one of Orrery's
    own services) or ``service:<alias>/<name>`` (an organization's service identity)."""
    return f"{kind}:{ident}"


def org_principal(alias: str) -> str:
    return member_principal("organization", alias)


def file_key(path: str) -> str:
    """The record key of an organization's file at ``path`` in its namespace."""
    return f"orrery-{path.replace('/', '__')}"[:180]


def organization_bindings(actor: Actor, service: str | None = None, relation: str = "viewer") -> list[dict]:
    """The bindings of what ``actor`` creates for its organization: every member acting for it may read and revise it
    (an ``editor`` binding to the organization); a service identity binds itself as well, since the organization's
    bindings do not reach it. A member's create binds ``service`` too (the
    organization's own service identity, ``<alias>/<name>``) as ``relation``, so that the work no person starts reads
    or updates it from the start, without an administrator's grant on each."""
    out = [{"relation": "editor", "subject_type": "organization", "subject_id": actor.org}]
    if isinstance(actor, ServiceIdentity):
        out.append({"relation": "editor", "subject_type": "service", "subject_id": f"{actor.org}/{actor.name}"})
    elif service:
        out.append({"relation": relation, "subject_type": "service", "subject_id": service})
    return out


def split_principal(p: str) -> tuple[str, str]:
    kind, _, ident = p.partition(":")
    if kind not in ("organization", "user", "service") or not ident:
        raise ValueError(f"not a principal Orrery binds: {p!r}")
    return kind, ident


def saved_choice(data_dir: Path) -> BackendChoice | None:
    choice = read(data_dir / "identity")
    start = _START_CHOICE.get()
    if start is not None and (data_dir.resolve(), choice) != start:
        raise ValueError("Orrery's saved backend changed during startup; start it again.")
    return choice


def require_choice(data_dir: Path) -> BackendChoice:
    choice = saved_choice(data_dir)
    if choice is None:
        error = BackendNotChosen()
        error.args = (NOT_CHOSEN,)
        raise error
    return choice


@contextmanager
def starting_with(data_dir: Path, choice: BackendChoice):
    """Keep ASGI startup on the same choice that passed the launcher's bind check."""
    token = _START_CHOICE.set((data_dir.resolve(), choice))
    try:
        yield
    finally:
        _START_CHOICE.reset(token)


def trial_mcp_url(value: str) -> str:
    """The local worker sends a live task bearer only to Orrery on loopback."""
    try:
        url = urlsplit(value)
        if (url.scheme == "http" and url.hostname and listen_refusal(url.hostname) is None
                and url.username is None and url.password is None and url.port != 0
                and url.path == "/mcp/" and not url.query and not url.fragment
                and not any(ord(char) <= 32 or char in "\\?#" for char in value)):
            return value
    except ValueError:
        pass
    raise ValueError("A local trial needs ORRERY_MCP_URL to be a loopback HTTP URL ending in /mcp/.")


def open_ports(state, choice: BackendChoice, *, root: Path, data_dir: Path, mcp_url: str):
    """Open the local backend ports for the saved trial choice."""
    from agent_backend_switch.factory import App, open_backend
    from risk_triage.task_handles import HANDLES

    if not is_trial(choice):
        raise ValueError("Orrery's platform tasks still use the Gateway factory.")
    spec = App(name="orrery", root=root, data_dir=data_dir, mcp_url=trial_mcp_url(mcp_url),
               handles=HANDLES, organizations=lambda: {org["id"]: org["name"] for org in state.orgs.list()},
               definitions_dir=DEFINITIONS, skills_dir=SKILLS, replies_dir=REPLIES)
    # Use the persisted selection without rewriting identity/ or reserving another choice.
    ports = open_backend(spec)
    if ports.choice != choice:
        ports.close()
        raise ValueError("Orrery's saved backend changed during startup; start it again.")
    return ports


def handoff(environ=None) -> Handoff:
    env = os.environ if environ is None else environ
    path = env.get("ORRERY_PLATFORM_HANDOFF")
    if not path:
        raise AdapterRefused("Orrery's platform backend has no handoff. "
                             "Set ORRERY_PLATFORM_HANDOFF to the handoff file before starting Orrery.")
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise AdapterRefused("Orrery could not read its platform handoff.") from error
    return Handoff.parse(data)


def started_words(timestamp: float | None, phases: list[str] | None = None) -> str:
    """Format when the backend began starting and the work it reports."""
    details = ", ".join(phases or [])
    if timestamp:
        since = strftime("%H:%M:%S UTC", gmtime(timestamp))
        details = f"since {since}: {details}" if details else f"since {since}"
    return f" ({details})" if details else ""


def platform_backend(auth, *, root, data_dir, mcp_url, organizations, publisher, platform_handoff):
    from agent_backend_switch.factory import App, open_backend
    from risk_triage.task_handles import HANDLES

    def open_ports():
        app = App(name="orrery", root=root, data_dir=data_dir, mcp_url=mcp_url, handles=HANDLES,
                  organizations=organizations, platform_token=auth.service(publisher).token,
                  service=backend.service_principal,
                  definitions_dir=DEFINITIONS, skills_dir=SKILLS, replies_dir=REPLIES)
        return open_backend(app, handoff=platform_handoff)

    backend = Backend(auth=auth, ports_opener=open_ports, platform_handoff=platform_handoff,
                      pin=configured_pin(root))
    return backend


def loopback_request(scope) -> bool:
    client = scope.get("client")
    # A peer must have a loopback IP; Host must also be local (no DNS rebinding).
    if not client or client[0] == "localhost" or listen_refusal(client[0]) is not None:
        return False
    hosts = [value for name, value in scope.get("headers", ()) if name == b"host"]
    if len(hosts) != 1:
        return False
    try:
        host = hosts[0].decode("ascii")
        authority = urlsplit(f"//{host}")
        return bool(authority.netloc == host and authority.hostname and authority.username is None
                    and authority.port != 0 and listen_refusal(authority.hostname) is None)
    except ValueError:
        return False


TRIAL_SIGN_IN = "A local trial needs a verified local session for this organization."
_NO_PLATFORM = "This operation needs a platform and is not available in the local trial."
DISCLOSURE_RETRY_SECONDS = 5
DISCLOSURE_WAIT_SECONDS = 300


class TrialActor(Actor):
    def __init__(self, principal: Principal):
        self.principal = principal
        self.org, self.label = principal.organization, principal.name
        self.key = "user:" + principal.subject

    def token(self):
        raise NoActor("A local trial session has no platform token.")


class TrialServiceActor(Actor):
    """An unattended identity, deliberately not a TrialActor that can open a chat task."""

    def __init__(self, principal: Principal):
        self.principal = principal
        self.org, self.label = principal.organization, principal.name
        self.key = "service:" + principal.subject

    def token(self):
        raise NoActor("A local trial service has no platform token.")


def principal(actor: Actor) -> Principal:
    if isinstance(actor, (TrialActor, TrialServiceActor)):
        return actor.principal
    if isinstance(actor, ServiceIdentity):
        return Principal("service", f"{actor.org}/{actor.name}", actor.org, actor.label, actor.token)
    if isinstance(actor, Service):
        return Principal("service", actor.key, None, actor.label, actor.token)
    if isinstance(actor, Person):
        return Principal("person", actor.subject, actor.org, actor.label, actor.token)
    if isinstance(actor, Static) and actor.subject:
        return Principal("person", actor.subject, actor.org, actor.label, actor.token)
    raise NoActor("Orrery could not identify the caller for this backend request.")


class BackendError(RuntimeError):
    def __init__(self, status, message, action="", code=None, reason=None, subject=None, optional_model=None, notice=None):
        super().__init__(f"{action} -> {status}: {message}" if action else f"{status}: {message}")
        self.status, self.message, self.action, self.code = status, message, action, code
        self.reason, self.subject, self.optional_model, self.notice = reason, subject, optional_model, notice

    @classmethod
    def from_refusal(cls, refusal: Refused, action: str):
        details = refusal.details
        return cls(refusal.status, refusal.message, action, refusal.code, details.get("reason"),
                   details.get("subject"), details.get("optional_model"), details.get("notice"))


class BackendStarting(RuntimeError):
    """A disclosure request went unanswered after waits during platform startup."""


class _NoOidc:
    public_url = "http://127.0.0.1"

    def __getattr__(self, name):
        raise NotAvailable("identity", "Platform sign-in is not available in a local trial.")


class _TrialAuth:
    mode = "trial"
    oidc = _NoOidc()

    def __init__(self):
        self.background = Background()
        self.services = {}
        self.service_identities = {}

    def end(self, grant):
        pass  # local Sessions hold no Gateway grant

    def __getattr__(self, name):
        raise NotAvailable("identity", _NO_PLATFORM)


def background_work_wait(state, oid: str) -> str | None:
    """Give the waiting reason when ACP work has no person acting for its organization."""
    stopped = state.work_stopped(oid)
    actor = CURRENT.get()
    if isinstance(stopped, str) and not (isinstance(actor, TrialActor) and actor.org == oid):
        return stopped
    return None


def installation_status(backend) -> dict:
    """Describe the selected backend without asking a platform for its status."""
    if isinstance(backend, Backend) and not backend.trial:
        return {"platform": {"name": backend.platform_name}}
    if not isinstance(backend, Backend):
        ports = getattr(backend, "ports", None)
        name = getattr(ports, "platform_name", None) or getattr(backend, "platform_name", None)
        return {"platform": {"name": name or "Platform"}}

    if backend.ports is None:
        return {"trial": {"banner": TRIAL_WARNING + " The local backend is not ready.", "status": []}}

    ports = backend.ports
    rows = [asdict(row) for row in ports.status()]
    if ports.choice.backend == "acp":
        version = ports.records_by_port["agent"].card_version or os.environ.get("ORRERY_TRIAL_HARNESS_VERSION")
        if version is not None:
            agent = next(row for row in rows if row["port"] == "agent")
            agent["tag"] = version or "not found"
            if not version:
                _, newline, details = agent["description"].partition("\n")
                agent["description"] = (f"Agent: {ports._profile.label} was not found. See docs/LOCAL_TRIAL.md."
                                        f"{newline}{details}")
    banner = ports.banner()
    if ports.choice.backend == "none" and banner is not None:
        banner = banner.replace(TRIAL_WARNING, f"{TRIAL_WARNING} No agent is connected: agent replies are mock text, "
                                 "not analyses.", 1)
    return {"trial": {"banner": banner, "link_label": LINK_LABEL, "status": rows}}


def trial_backend(backend) -> bool:
    return isinstance(backend, Backend) and backend.trial


class Backend(BackendRecords, BackendKnowledge, BackendModels):
    """Orrery's opened backend ports and the identity used for its calls."""

    def __init__(self, ports=None, *, auth=None, ports_opener=None, platform_handoff=None, pin: tuple[str, str] | None = None):
        self.auth = _TrialAuth() if auth is None else auth
        self.trial = auth is None
        self.url = platform_handoff.gateway_url if platform_handoff is not None else None
        self.platform_name = platform_handoff.platform["name"] if platform_handoff is not None else None
        self.pin = None if self.trial else pin
        self.pinned = self.pin is not None
        self.on_again = None
        self.last_readiness = {}
        self._ports = ports
        self._ports_opener = ports_opener
        self._ports_lock = Lock()
        self._open_failure = {}
        self._health_lock = Lock()
        self._last_health = None
        self._checked_at = float("-inf")
        self._warned_versions = set()
        self._idle = Condition()
        self._active = 0
        self._closing = False

    @property
    def ports(self):
        if self._ports is not None or self._ports_opener is None:
            return self._ports
        with self._ports_lock:
            if self._ports is None and not self._closing:
                try:
                    self._ports = self._ports_opener()
                except AdapterRefused:
                    raise
                except Exception as error:
                    reported = error.details if isinstance(error, NotAvailable) else {}
                    state = reported.get("state", "offline")
                    if state in ("answers", "slow"):
                        state = "unanswered"
                    self._open_failure = {**reported, "state": state, "ok": False, "url": self.url,
                                          "error": str(error) or type(error).__name__}
                else:
                    self._open_failure = {}
        return self._ports

    def health(self, force=False):
        if self.trial:
            return {"state": "trial", **(self.ports.health() if self.ports is not None else {"ok": False, "trial": True})}
        began = monotonic()
        with self._health_lock:
            if self._last_health is not None and (began < self._checked_at or not force and began - self._checked_at < 20):
                return self._last_health
            ports = self.ports
            answer = ports.health() if ports is not None else (self._open_failure or {
                "ok": False, "state": "offline", "url": self.url,
            })
            self._last_health = {**answer, "auth": self.auth.describe(), "pinned": list(self.pin) if self.pin else None}
            self._last_health.pop("supported", None)
            version = answer.get("version")
            if answer.get("compatible") is False and version not in self._warned_versions:
                self._warned_versions.add(version)
                log.warning("%s %s does not serve the Orrery adapter.", self.platform_name, version)
            self._checked_at = monotonic()
            return self._last_health

    def actor(self, who):
        return who if isinstance(who, Actor) else self.auth.service(who)

    def service_principal(self, organization):
        if self.trial:
            return self.service(organization).principal
        actor = self.auth.service_identities.get(organization)
        known = self.auth.background.state(organization)
        if actor is None or known is not None and not self.auth.background.bindable(organization):
            raise NotAvailable("identity", "Orrery has no available service identity for this organization.")
        return principal(actor)

    def _require_ports(self, port):
        ports = self.ports
        if ports is None:
            state = self._open_failure.get("state", "offline")
            raise NotAvailable(port, self._open_failure.get("error", "The backend is not ready."),
                               details={"state": state})
        return ports

    def port_call(self, port, action, actor, method, *args, **options):
        actor = self.actor(actor)
        ports = self._require_ports(port)
        try:
            answer = getattr(getattr(ports, port), method)(principal(actor), *args, **options)
        except Refused as refusal:
            if isinstance(actor, ServiceIdentity):
                actor.answered(refusal.status, {"reason": refusal.details.get("reason"), "detail": refusal.message})
            raise BackendError.from_refusal(refusal, action) from refusal
        except Conflict as conflict:
            raise BackendError(409, str(conflict), action) from conflict
        except OSError as error:
            if not self.trial:
                raise
            raise BackendError(503, "Could not access the local records folder.", action) from error
        if isinstance(actor, ServiceIdentity):
            actor.answered(200, None)
        return answer

    def disclosure_ports(self, who):
        return self._while_disclosure_starts(who, lambda: self._require_ports("disclosure"))

    def prepare_disclosure(self, who, request):
        actor = self.actor(who)
        return self._while_disclosure_starts(actor, lambda: self.port_call(
            "disclosure", "prepare what would be shared", actor, "prepare", request))

    def _while_disclosure_starts(self, who, action):
        began = monotonic()
        attempts = 0
        while True:
            attempts += 1
            try:
                return action()
            except (BackendError, DisclosureUnavailable, NotAvailable, ReadTimeout, WriteTimeout) as error:
                if self.trial or isinstance(error, BackendError) and error.status != 503:
                    raise
                elapsed = monotonic() - began
                state = error.details.get("state") if isinstance(error, NotAvailable) else None
                if elapsed >= DISCLOSURE_WAIT_SECONDS or (state or self.health(force=True).get("state")) != "starting":
                    if attempts == 1:
                        raise
                    raise BackendStarting(
                        f"{self.platform_name} did not finish preparing what would be shared after "
                        f"{attempts} tries over {elapsed:.0f} seconds."
                    ) from error
                seconds = min(DISCLOSURE_RETRY_SECONDS, DISCLOSURE_WAIT_SECONDS - elapsed)
                message = (f"{self.platform_name} is starting. Orrery will ask again in {seconds:g} seconds "
                           "to prepare what would be shared.")
                log.info("%s", message)
                if self.on_again is not None:
                    actor = self.actor(who() if callable(who) else who)
                    self.on_again(actor.org, message)
                sleep(seconds)

    def person(self, session) -> Actor:
        if not self.trial:
            if not session.get("grant"):
                raise NoActor("Sign in to Orrery first.")
            return self.auth.person(session["grant"], session.get("org"), session.get("name") or "")
        subject, org = session.get("sub"), session.get("org")
        if (self.ports is None or session.get("grant") or not isinstance(subject, str) or not subject
                or not isinstance(org, str) or not org):
            raise NoActor(TRIAL_SIGN_IN)
        who = Principal("person", subject, org, session.get("name") or subject)
        identity = self.ports.identity
        if (identity.me(who).get("subject_id") != subject or not identity.administers(who, org)
                or identity.organization(who).get("organization") != org):
            raise NoActor(TRIAL_SIGN_IN)
        return TrialActor(who)

    def _person_identity(self, actor):
        if not isinstance(actor, TrialActor) or self.ports is None:
            raise NoActor(TRIAL_SIGN_IN)
        return self.ports.identity

    @staticmethod
    def _scoped_identity(actor, info):
        # The mock describes all local memberships; only the verified session's
        # organization can be acted for in this Orrery request.
        organizations = [o for o in info.get("organizations") or [] if o.get("alias") == actor.org]
        return {**info, "organizations": organizations}

    def me(self, actor):
        if not self.trial:
            return self.port_call("identity", "read the signed-in person", actor, "me")
        return self._scoped_identity(actor, self._person_identity(actor).me(actor.principal))

    def organization(self, actor):
        if not self.trial:
            return self.port_call("identity", "read the organization", actor, "organization")
        return self._person_identity(actor).organization(actor.principal)

    def my_organizations(self, actor):
        if not self.trial:
            return self.port_call("identity", "list organizations", actor, "my_organizations")
        return self._scoped_identity(actor, self._person_identity(actor).my_organizations(actor.principal))

    def service(self, oid: str) -> Actor:
        """Wrap a port principal for an organization already checked by State.actor."""
        if not self.trial:
            return self.auth.organization_service(oid)
        if self.ports is None:
            raise NoActor("The local trial backend is not open.")
        who = self.ports.identity.service(oid)
        if who.kind != "service" or who.organization != oid:
            raise NoActor("The local trial did not confirm this organization's service identity.")
        return TrialServiceActor(who)

    def organization_settings(self, actor):
        return self.port_call("identity", "read organization settings", actor, "organization_settings")

    def sign_out(self, actor):
        return self.port_call("identity", "sign out", actor, "sign_out")

    def own_service(self, actor):
        actor = self.actor(actor)
        if isinstance(actor, (ServiceIdentity, TrialServiceActor)) or not actor.org:
            return None
        try:
            return self.service_principal(actor.org).subject.removeprefix("service:")
        except NotAvailable:
            return None

    def check_service(self, actor):
        try:
            if self.ports is None:
                raise NotAvailable("identity", self._open_failure.get("error", "The backend is not ready."))
            reason = self.ports.identity.service_standing(actor.org)
            if reason:
                actor.answered(403, {"reason": reason})
                return False
            actor.answered(200, None)
            return True
        except ServiceStopped:
            return False
        except Exception as error:
            self.auth.background.unanswered(actor.org, str(error)[:300])
            return False

    def _workspace_records(self, actor, *, read_only=False):
        actors = (TrialActor, TrialServiceActor) if read_only else (TrialActor,)
        if not isinstance(actor, actors) or not actor.org or self.ports is None:
            raise NoActor(TRIAL_SIGN_IN)
        return self.ports.records

    def upload(self, actor, path, data, content_type, metadata):
        if not self.trial:
            return super().upload(actor, path, data, content_type, metadata)
        """Write a private workspace file under its stable key, without Gateway bindings."""
        records = self._workspace_records(actor)
        if actor.org != metadata.get("org"):
            raise NoActor(TRIAL_SIGN_IN)
        key = file_key(path)
        try:
            records.put(actor.principal, key, data, name=Path(path).name, content_type=content_type, labels=metadata)
        except Refused as e:
            raise BackendError(e.status, e.message, "store the local record") from e
        except OSError as e:
            raise BackendError(503, "Could not write to the local records folder.", "store the local record") from e
        return {"record_key": key}

    def record_content(self, actor, key):
        if not self.trial:
            return super().record_content(actor, key)
        records = self._workspace_records(actor, read_only=True)
        try:
            record = records.get(actor.principal, key)
        except Refused as e:
            raise BackendError(e.status, e.message, "read the local record") from e
        except OSError as e:
            raise BackendError(503, "Could not read from the local records folder.", "read the local record") from e
        if record is not None and isinstance(actor, TrialServiceActor):
            labels = record.info.labels
            path = labels.get("path")
            if labels.get("org") != actor.org or not isinstance(path, str) or file_key(path) != key:
                record = None
        if record is None:
            raise BackendError(404, "The local record was not found.", "read the record")
        return record.content

    @contextmanager
    def _record_removal(self, actor, action, *, administrator=False):
        records = self._workspace_records(actor)
        try:
            if administrator and not self.ports.identity.administers(actor.principal, actor.org):
                raise Refused(403, "administrator_required", "An organization administrator must review this removal.")
            yield records
        except Refused as e:
            raise BackendError(e.status, e.message, action, code=e.code) from e
        except Conflict as e:
            raise BackendError(409, str(e), action) from e
        except OSError as e:
            raise BackendError(503, "Could not access the local records folder.", action) from e

    def delete_record(self, actor, key, *, expect_success=False):
        if not self.trial or (isinstance(actor, TrialServiceActor) and actor.org is None):
            return super().delete_record(actor, key, expect_success=expect_success)
        with self._record_removal(actor, "delete the local record") as records:
            deleted = records.delete(actor.principal, key)
            if not deleted and expect_success:
                raise Refused(404, "record_not_found", "The local record was not found.")
            return deleted

    def preview_record_deletion(self, actor, key):
        if not self.trial:
            return self.port_call("records", "preview removal", actor, "preview_organization_delete", key)
        with self._record_removal(actor, "preview the local record removal", administrator=True) as records:
            return records.preview_organization_delete(actor.principal, key)

    def delete_organization_record(self, actor, key, confirm):
        if not self.trial:
            return self.port_call("records", "confirm removal", actor, "delete_organization_record", key, confirm)
        with self._record_removal(actor, "confirm the local record removal", administrator=True) as records:
            return records.delete_organization_record(actor.principal, key, confirm)

    def restore_organization_record(self, actor, tombstone, confirm):
        if not self.trial:
            return self.port_call("records", "restore the record", actor, "restore_organization_record", tombstone, confirm)
        with self._record_removal(actor, "restore the local record", administrator=True) as records:
            return records.restore_organization_record(actor.principal, tombstone, confirm)

    @contextmanager
    def running(self):
        with self._idle:
            if self._closing:
                raise NotCompleted("stopped", detail="Orrery is stopping its local trial.")
            self._active += 1
        try:
            yield
        finally:
            with self._idle:
                self._active -= 1
                self._idle.notify_all()

    def close(self):
        # There is no remote cancellation for a synchronous mock call. Let its
        # loopback tool request settle before closing the owning bundle and MCP.
        with self._idle:
            if self._closing:
                return
            self._closing = True
            self._idle.wait_for(lambda: not self._active)
        with self._ports_lock:
            if self._ports is not None:
                self._ports.close()

    def __getattr__(self, name):
        raise NotAvailable("platform", _NO_PLATFORM)


TrialServices = Backend
