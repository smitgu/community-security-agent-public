"""Orrery's shared state ``S``: the feeds, the organizations, the community, the registries the deployment's operator
keeps (the relationships shared records flow along, the sources Orrery reads, the trusted verifier list), the platform,
and the publishing of the shared records to it.
Every route, background job and installed module works on this one object; ``orrery.app`` builds the server around
it."""
from __future__ import annotations

import asyncio
import contextvars
import json
import logging
import os
import re
import threading
import time
from collections.abc import Callable
from pathlib import Path

import yaml

from agent_backend_switch.backend import BackendChoice, is_trial
from agent_backend_switch.outcomes import CancelAnswer, NotCompleted
from risk_triage.resolver import Resolver
from risk_triage.model import Item, to_dict

from . import data_steps, feeds, steps
from .backend import (Backend, TRIAL_SIGN_IN, TrialActor, TrialServiceActor, handoff, org_principal,
                      platform_backend, require_choice, split_principal, started_words, trial_backend)
from .bus import Bus
from .chain import ChainMonitor
from .commons import audience_policy, community_records, finding_item, records_from_items, report_shared_item
from .intel import IntelStore
from .labels import DATA_DIR, LabelIndex
from .member_view import MemberView
from .named_agents import NamedAgents
from .osv_watch import OsvWatch
from .platform import find_integration
from .provision import Provisioner
from .registry import Registries
from .relationships import Uses, boundaries
from .signals import Signals
from .store import CommunityStore, JsonFile, OrgStore
from .task_lifecycle import DRAINING, TaskLifecycle
from .timing import Timings

log = logging.getLogger("orrery")
from .paths import DEFINITIONS, REPO, SAMPLES, SKILLS, data_dir  # noqa: E402,F401

STATE_DIR = data_dir()

HOST_CLUSTERS = [
    (r"(^|\.)x402\.org$|facilitator", "x402-facilitator"),
    (r"infura\.io|alchemy(api)?\.(io|com)|quiknode\.pro|publicnode\.com|drpc\.org|helius-rpc\.com|ankr\.com|llamarpc", "rpc-providers"),
    (r"amazonaws\.com$|kms\.|googleapis\.com$|azure\.net$", "cloud-kms"),
    (r"safe\.global$|gnosis-safe", "safe-infra"),
    (r"registry\.npmjs\.org|npmjs\.com|pypi\.org", "npm-registry"),
    (r"fireblocks|bitgo|copper\.co", "custody"),
    (r"across\.to$", "across"),
    (r"chain\.link$", "chainlink"),
]


def platform_page(kind: str, **values: str) -> str | None:
    integration = find_integration(REPO)
    return integration.page_url(kind, **values) if integration is not None else None


class NotPublished(RuntimeError):
    """Orrery's shared records could not be published to the platform the last time: an agent reads them only after the
    next publication, which the next read asks for."""


# How long a read of the shared records waits for a publication that has to come first (``State.view``)
PUBLICATION_WAIT = 1800
ACP_BACKGROUND_STOPPED = "On a harness, agent work starts only when you start it."
ACP_BACKGROUND_NOTICE = ("New records are read and matched by Orrery's own code. Its agents' work on them "
                         "(triage, plans, share drafts) does not start by itself on a harness: it would use your "
                         "harness's model without anyone asking. An analysis you start uses the records your "
                         "organization has at that moment.")


WAITING = "Orrery is publishing the shared records to {platform} first; the answer begins once they are there"
STOPPED_WAITING = "stopped while Orrery published the shared records, before the answer began"


class TurnWait:
    """A person's turn whose agent is still being built, which may wait for the shared records' publication
    (``State.view``): what the turn says while it waits (``say``) and once that wait is over (``over``: the answer
    begins), and Stop, which ends the wait at once and, once the agent's model client exists (``started``), its run."""

    def __init__(self, say: Callable[[str], None], over: Callable[[], None] = lambda: None,
                 on_stop: Callable[[object], None] = lambda answer: None) -> None:
        self.say, self.over, self.ended, self.llm = say, over, threading.Event(), None
        self.on_stop, self.reader_done = on_stop, threading.Event()
        self._lock = threading.Lock()

    @property
    def stop_pending(self) -> bool:
        with self._lock:
            return bool(self.llm is not None and self.llm.stop_pending)

    def finished(self) -> None:
        self.reader_done.set()

    def started(self, llm) -> None:
        """The client is built: Stop ends its Task, or prevents it when Stop came first."""
        with self._lock:
            if self.ended.is_set():
                raise NotCompleted("stopped", detail=STOPPED_WAITING)
            self.llm = llm

    def stop(self) -> dict | CancelAnswer | None:
        with self._lock:
            if self.llm is None:
                self.ended.set()
                answer = {"stopped": True, "pending": False}
            else:
                answer = None
            llm = self.llm
        if llm is not None:
            answer = llm.stop()
        self.on_stop(answer)
        return answer


# the person's turn this thread builds an agent for (``TurnWait``); None for work no person waits on
TURN_WAIT: contextvars.ContextVar[TurnWait | None] = contextvars.ContextVar("orrery_turn_wait", default=None)


class State:
    def __init__(self, choice: BackendChoice) -> None:
        self.labels = LabelIndex()
        self.bus = Bus()
        self.monitor = ChainMonitor(self.labels, self.bus)
        self.intel = IntelStore(self.labels, STATE_DIR, DATA_DIR / "actors.yaml")
        # how soon a weakness is exploited (CISA KEV, FIRST EPSS), new OSV advisories for the ecosystems in use, and
        # when each item was published, fetched, matched and triaged (``feeds.py``, ``fast_path.py``)
        self.signals = Signals(self.intel.cache, STATE_DIR / "cache")
        self.osv = OsvWatch(STATE_DIR / "cache", self.intel.keep_osv)
        self.timings = Timings(STATE_DIR / "detections.jsonl")
        self.triage_item = lambda oid, item_id, note="", matches=None: False  # set by app: ``targeted.triage_item``
        self._backend_choice = choice
        publisher = os.environ.get("ORRERY_COMMONS_SUBJECT", "orrery-commons")
        if is_trial(choice):
            self.sys = Backend()
        else:
            from .identity import Tokens, earlier_grants, load_config

            selected = handoff()
            if leftover := earlier_grants():
                raise RuntimeError(leftover)
            cfg = load_config()
            if not cfg:
                raise RuntimeError("Orrery's sign-in is not set up: run app/launcher/scripts/setup_identity.py first")
            self.sys = platform_backend(
                Tokens(selected.gateway_url, cfg, platform_label=selected.platform["name"]), root=REPO, data_dir=STATE_DIR,
                mcp_url=os.environ.get("ORRERY_MCP_URL", ""), publisher=publisher, platform_handoff=selected,
                organizations=lambda: {org["id"]: org["name"] for org in self.orgs.list()},
            )
        self.task_lifecycle = TaskLifecycle()
        self._task_clients: dict[tuple, object] = {}
        self._task_clients_lock = threading.Lock()
        self._named_agents = NamedAgents(DEFINITIONS, SKILLS)
        integration = None if self.trial else find_integration(REPO)
        self.recorded_model_key = getattr(integration, "recorded_model_key", lambda model: model)
        self.orgs = OrgStore(STATE_DIR, self.sys, self.actor,
                             document_factory=getattr(integration, "org_document", None))
        # the relationships, sources and trusted verifier registries, the deployment's operator's (``registry.py``);
        # every grant and change in the platform's history, every use of a relationship in uses.jsonl
        self.registry = Registries(STATE_DIR / "registry", known=self.orgs.exists, known_target=self.known_target)
        for reg in (self.registry.relationships, self.registry.sources, self.registry.verifiers):
            reg.log = _platform_log
        self.registry.relationships.on_change.append(lambda _event, _rec: self.request_sync())
        self.registry.sources.on_change.append(lambda _event, rec: self._sources_changed(rec["id"]))
        # the verifier directory says who can answer what: published again, and the members' screens read it again
        self.registry.verifiers.on_change.append(lambda _event, _rec: (self.request_sync(),
                                                                       self.emit({"type": "community", "trusted": True})))
        self.registry.load()  # the registered sources are the ones every reader uses
        self.uses = Uses(STATE_DIR / "registry" / "uses.jsonl")
        self.retiring: set[str] = set()  # shared records withdrawn on purpose (a source turned off), not counted as lost
        self.chat_running: set[str] = set()
        # what Stop ends of each task that runs now: its model client (analysis:<org>), a person's turn (chat:<key>, TurnWait)
        self.running: dict[str, object] = {}
        self.community = CommunityStore(STATE_DIR, yaml.safe_load((DATA_DIR / "community.yaml").read_text(encoding="utf-8")))
        local_manifest = integration.publication_manifest(STATE_DIR) if integration is not None else None
        self.provisioner = Provisioner(self.sys, local_manifest, publisher)
        self.sys.auth.names = self.org_name  # messages name an organization by its name
        self.sys.auth.background.on_change = self._background_changed  # its work no person starts stopped, or acts
        self.sys.on_again = self._asked_again  # a request asked again while the platform starts: said on the screens
        self._readers: dict[str, list[str]] = {}  # the service identities the last publication bound, by organization
        self.person_of = lambda session: None  # set by access.install: the actor of a session's person
        self.operator_group = None  # set by access.install: the realm group whose members operate the deployment
        self.race_busy = lambda: False  # set by race.install
        self.after_first_analysis = None  # set by app: drafts the profile after an organization's first analysis
        self.reports = STATE_DIR / "reports"
        self.reports.mkdir(parents=True, exist_ok=True)
        self.watch: dict[str, dict] = {}
        self.jobs: dict[str, str] = {}
        self.job_started_at: dict[str, str | None] = {}
        self.job_errors: dict[str, str] = {}  # org id -> why its last analysis failed
        self.responding: set[str] = set()  # incidents whose plan is being decided now
        self.loop: asyncio.AbstractEventLoop | None = None
        self.alerts: list[dict] = []
        self.scenario_records = lambda: []  # set by race.install
        self.scenario_subjects = lambda: []
        self._sync_lock = threading.Lock()
        self._sync_thread: threading.Thread | None = None
        self._sync_again = False
        self._synced_members: set[str] = set()
        self._sync_done = threading.Event()
        self._shared_keys: dict[str, tuple[float, set]] = {}  # alias -> (when, record keys the platform shares with it)
        # whether the platform answered and how (``ok``, ``state``), as the screens were last told (``watch_health``)
        self._health_said: tuple | None = None
        # Only the running server publishes to the platform, after it has loaded Orrery's data. Another
        # process importing this module (a script, a test) has not loaded the feeds: its sync would
        # take the missing records for withdrawn ones and delete them from the platform.
        self.publishing = False

    @property
    def trial(self) -> bool:
        return trial_backend(self.sys)

    @property
    def acp_trial(self) -> bool:
        if not self.trial:
            return False
        choice = self.sys.ports.choice if self.sys.ports is not None else self._backend_choice
        return choice is not None and choice.backend == "acp"

    @property
    def platform_name(self) -> str | None:
        return getattr(self.sys, "platform_name", None)

    @property
    def platform_label(self) -> str:
        return self.platform_name or "the platform"

    def named_agents(self, who, *, force: bool = False) -> dict:
        """The current actor's imported agent definitions, separate from record publication."""
        return self._named_agents.status(self.sys, who, force=force)

    # ----------------------------------------------------- whom calls act as
    def actor(self, oid: str):
        """Whom a call for organization ``oid`` acts as: the person whose request it is, when they act for ``oid``
        (``identity.CURRENT``, set for each request and kept by the work it starts); else, for work no person started,
        the organization's service identity, never another person. In the local trial a person cannot fall back to
        a service identity for another organization, and unattended identities exist only for known organizations.
        On the platform, raises ServiceStopped, with why, when Orrery holds no service identity for it."""
        from .identity import CURRENT, NoActor

        cur = CURRENT.get()
        if self.trial:
            if isinstance(cur, TrialActor) and cur.org == oid:
                return cur
            if cur is not None:
                raise NoActor(TRIAL_SIGN_IN)
            # Mock Identity.service will mint for any alias; only stored workspace IDs count.
            if not any(org["id"] == oid for org in self.orgs.list()):
                raise NoActor("No local trial service identity for an unknown organization.")
            return self.sys.service(oid)
        if cur is not None and cur.org == oid:
            return cur
        return self.sys.auth.organization_service(oid)

    # ----------------------------------------------------- work no person starts
    def background_of(self, oid: str) -> dict | None:
        """For ``oid``'s screen: the service identity its work no person starts acts as (None: Orrery holds none),
        whether it acts now (``state``: acting, stopped, unknown), why not and what to do (``message``), since when,
        when the platform was last asked (``checked``) and, when Keycloak or the platform gave no answer then, why
        (``unanswered``), and the platform's Organization panel, where its administrators enable it.
        A trial returns a quiet notice when its unattended work must wait."""
        from .identity import ServiceStopped

        if self.trial:
            if not self.work_stopped(oid):
                return None
            return {"state": "stopped", "service": None, "quiet": True, "message": ACP_BACKGROUND_NOTICE}
        auth = self.sys.auth
        svc = auth.service_identities.get(oid)
        if svc is None and auth.background.state(oid) is None:
            try:
                auth.organization_service(oid)  # records that Orrery holds none for it, with what to do
            except ServiceStopped:
                pass
        st = auth.background.state(oid) or {}
        return {"service": svc.key if svc else None, "state": "unknown", "reason": None, "message": None,
                "since": None, "checked": None, "unanswered": None, **st, "panel": self.organization_panel(oid),
                "name": self.org_name(oid) or oid}

    def work_stopped(self, oid: str) -> bool | str:
        """Whether background work must wait. ACP has no unattended agent launches; return the reason on that backend.
        The platform still reports whether its service identity is stopped, and the no-platform mock is unchanged."""
        if self.trial:
            return ACP_BACKGROUND_STOPPED if self.acp_trial else False
        return self.sys.auth.background.is_stopped(oid)

    def check_services(self, now: float | None = None, *, every: bool = False) -> list[str]:
        """Ask the platform, as each organization's service identity whose state is due (never asked, unanswered, or
        stopped a minute ago or longer: ``Background.due``; with ``every``, each one), whether it is admitted (``GET
        /v1/organization``: ``Backend.check_service``), so that its screen says whether its work no person starts
        acts, and that work resumes once it does. An organization with no service identity says so too. Returns the
        organizations whose work acts now."""
        from .identity import ServiceStopped

        if self.trial:
            return []  # local identities don't need Gateway service polling
        auth = self.sys.auth
        acting: list[str] = []
        if not self.sys.health().get("ok"):  # asked once the Gateway answers
            return acting
        for m in self.orgs.list():
            oid = m["id"]
            svc = auth.service_identities.get(oid)
            if svc is None:
                if auth.background.state(oid) is None:
                    try:
                        auth.organization_service(oid)  # records that Orrery holds none for it
                    except ServiceStopped:
                        pass
                continue
            if not every and not auth.background.due(oid, now):
                continue
            if self.sys.check_service(svc):  # a refusal or no answer is recorded, with why
                acting.append(oid)
        return acting

    def _background_changed(self, oid: str, state: dict) -> None:
        """``oid``'s work no person starts stopped, acts again, or got no answer when asked: its screen is told; when it
        acts again, what waited for it is tried at once, and the shared records are published again if its service
        identity was not bound to them yet."""
        self.emit({"type": "background", "org": oid, "background": self.background_of(oid)})
        if state.get("unanswered"):
            log.warning("%s's work no person starts: Keycloak or %s gave no answer when asked (%s)",
                        oid, self.platform_label, state["unanswered"])
            return
        if state.get("state") == "stopped":
            log.warning("%s", state.get("message"))
            return
        if state.get("state") != "acting":
            return
        log.info("%s's work no person starts acts again", oid)
        from . import fast_path, first_line, targeted

        targeted.resume_after_stop(oid)
        fast_path.read_again(oid)
        first_line.retry_now(oid)
        svc = self.sys.auth.service_identities.get(oid)
        if (self.publishing and svc is not None and svc.key not in self._readers.get(org_principal(oid), [])
                and threading.current_thread() is not self._sync_thread):  # a publication that asked binds it itself
            self.request_sync()

    def readers(self) -> dict[str, list[str]]:
        """Whom the shared records of each member are bound to. An organization's: the organization, and its service
        identity while it may be bound (``Background.bindable``: the platform has it, and nothing says another party may
        hold its secret), since the platform gives a service identity nothing bound to its organization, and its work no
        person starts reads what the organization may read. A head-to-head scenario's (``user:<its service>``, as
        Orrery names it): the subject its tokens carry (its service account's id, or the fixed one a client an earlier
        release made gives), which the platform knows it by; nobody while Orrery gets no token of it (not set up, or
        Keycloak does not answer), as the log says."""
        from .identity import _claims

        auth = self.sys.auth
        out = {}
        for alias, svc in auth.service_identities.items():
            if self.orgs.exists(alias) and auth.background.bindable(alias):
                out[org_principal(alias)] = [org_principal(alias), svc.key]
        for service in self.scenario_subjects():
            try:
                sub = _claims(self.sys.actor(service).token()).get("sub")
            except Exception as e:  # noqa: BLE001 - said; nothing is bound to it meanwhile
                log.warning("what is shared with %s is bound to nobody for now: Orrery has no token of it (%s)",
                            service, e)
                sub = None
            out[f"user:{service}"] = [f"user:{sub}"] if sub else []
        return out

    def actor_for(self, member: str):
        """The actor that reads what the principal ``member`` may read: an organization's (``actor``) or one of
        Orrery's services."""
        kind, ident = split_principal(member)
        return self.actor(ident) if kind == "organization" else self.sys.actor(ident)

    def org_name(self, alias: str) -> str | None:
        return (self.orgs.meta(alias).read() or {}).get("name") if self.orgs.exists(alias) else None

    def known_target(self, target: str) -> bool:
        """A target Orrery knows: a dependency on the globe, or one a provider covers or a need is about."""
        if target in self.labels.clusters:
            return True
        d = self.community.read()
        return (any(m.get("target") == target for v in d.get("verifiers") or [] for m in v.get("modules") or [])
                or any(n.get("target") == target for n in d.get("needs") or []))

    def organization_info(self, person) -> dict:
        """The person's scoped organization and whether they administer it, as the backend reports it."""
        if person is None:
            return {}
        try:
            return self.sys.organization(person) or {}
        except Exception as e:  # noqa: BLE001 - only display
            log.warning("organization of %s: %s", person.key, e)
            return {}

    def me(self, person) -> dict:
        """Who the person is to the backend, including their role in the organizations they can act for."""
        if person is None:
            return {}
        try:
            return self.sys.me(person) or {}
        except Exception as e:  # noqa: BLE001 - only what the screen says
            log.warning("who %s is to the backend: %s", person.key, e)
            return {}

    def organizations_of(self, person, current: str | None, current_name: str | None) -> list[dict]:
        """The organizations a person may act for, with their demo roles (``samples.yaml``). Only the platform
        path may fall back to the current organization when the backend directory cannot be read."""
        from .samples import role_of

        listed: list[dict] = []
        if person is not None:
            try:
                d = self.sys.my_organizations(person) or {}
                listed = [{"alias": o.get("alias"), "name": o.get("name")} for o in d.get("organizations") or []
                          if o.get("alias")]
            except Exception as e:  # noqa: BLE001 - only what the screen says
                log.warning("organizations of %s: %s", person.key, e)
        if (not self.trial and current
                and not any(o["alias"] == current for o in listed)):
            listed.insert(0, {"alias": current, "name": current_name or current})
        return [{**o, **role_of(o["alias"])} for o in listed]

    def organization_panel(self, alias: str) -> str | None:
        """The platform's settings for the organization, when the app can link to them."""
        return platform_page("organization", organization=alias)

    def platform_conversation(self, alias: str | None, session: str) -> str | None:
        """The conversation where the person can answer an approval request."""
        return platform_page("conversation", organization=alias or "", session=session)

    # ----------------------------------------------------- the platform commons
    def members(self) -> list[str]:
        """Everyone who reads shared records, as principals: each organization (every member acting for it; its service
        identity is bound alongside it, ``readers``) and the Orrery side of each head-to-head scenario (a service)."""
        subs = [org_principal(m["id"]) for m in self.orgs.list()]
        return sorted(set(subs) | {f"user:{s}" for s in self.scenario_subjects()})

    def member_of(self) -> dict[str, str]:
        """Community ids (organizations, and the providers that are an organization's side) -> their principals. A
        provider with no organization behind it (a sample entry) has none: it receives nothing."""
        out = {m["id"]: org_principal(m["id"]) for m in self.orgs.list()}
        out.update({v["id"]: org_principal(v["org"]) for v in self.community.read().get("verifiers", [])
                    if v.get("org") and v["org"] in out})
        return out

    def community_members(self) -> list[str]:
        """The live community's members: its organizations, not the scenarios' members."""
        scenario = {f"user:{s}" for s in self.scenario_subjects()}
        return [s for s in self.members() if s not in scenario]

    def dependents(self) -> dict[str, set[str]]:
        """Target -> the organizations whose components depend on it (their own analysis, kept here; it decides
        who receives an AMBER record about the target and is never shown to others)."""
        out: dict[str, set[str]] = {}
        for m in self.orgs.list():
            for c in (self.orgs.doc(m["id"], "org").read() or {}).get("components") or []:
                for t in c.get("depends_on") or []:
                    out.setdefault(t, set()).add(m["id"])
        return out

    def policy(self, community: dict | None = None):
        """Who may read each shared record (``commons.audience_policy``, as the relationships registry says): what
        the platform shares it with, and what every route and live event shows to whom."""
        community = self.community.read() if community is None else community
        deps = self.dependents()
        return audience_policy(community, self.members(), self.member_of(), relationships=self.registry.relationships.all(),
                               community_members=self.community_members(), dependents=lambda t: deps.get(t, ()),
                               concerns=feeds.concerns())

    def _sources_changed(self, sid: str) -> None:
        """An administrator changed the source ``sid`` in the registry: the readers, the store and the scheduler take
        it up, and it is checked at once if it is on."""
        from .freshness import registry_changed

        registry_changed(sid)

    def follow_relationships(self, now: float | None = None) -> bool:
        """Publish again when a relationship started, ended or released an embargo since the last publication began,
        so that what the platform shares follows by itself. True when it started."""
        from .timing import epoch

        rep = self.provisioner.last
        if not self.publishing or rep is None:
            return False
        now = time.time() if now is None else now
        since = epoch(rep.started) or now
        if any(since < t <= now for t in boundaries(self.registry.relationships.all())):
            if not (self._sync_thread and self._sync_thread.is_alive()):
                self.request_sync()
                return True
        return False

    def item_records(self, community: dict | None = None):
        """The shared records drawn from Orrery's items (feeds, documents, reports, results), with their audiences.
        Advisories fetched from OSV for one organization's packages are not among them (``IntelStore.shared``)."""
        return records_from_items(self.intel.shared(), self.policy(community))

    def member_records(self, community: dict | None = None):
        """The live community's shared records with their audiences: the items' records, the needs and the
        verifier directory (not the head-to-head scenarios')."""
        community = self.community.read() if community is None else community
        pol = self.policy(community)
        return (records_from_items(self.intel.shared(), pol)
                + community_records(community, self.community_members(), pol, trusted=self.registry.verifiers.all()))

    def shared_records(self):
        return self.member_records() + list(self.scenario_records())

    def shared_with(self, oid: str, record_key: str) -> bool:
        """Whether the expected publisher shares ``record_key`` with ``oid``; when it cannot be checked, no.

        The platform listing is cached briefly. Trial grants are checked on every read so revocation is immediate.
        """
        key = f"{record_key}--data"
        if self.trial:
            if self.sys.ports is None:
                return False
            try:
                actor = self.actor(oid)
                publisher = TrialServiceActor(self.provisioner.trial_owner)
                published = self.sys.record_revision(publisher, key)
                return published is not None and any(
                    row.key == key and row.owner == published.owner
                    for row in self.sys.shared_records(actor)
                )
            except Exception as e:  # noqa: BLE001 - no authorized trial actor or no answer: not shown
                log.warning("local shared records of %s: %s", oid, e)
                return False
        now = time.time()
        hit = self._shared_keys.get(oid)
        if hit is None or now - hit[0] > 30:
            if not self.sys.health().get("ok"):
                return False
            try:
                rows = self.sys.shared_records(self.actor(oid))
            except Exception as e:  # noqa: BLE001 - its work cannot act now, the platform refused: not shown
                log.warning("shared records of %s: %s", oid, e)
                return False
            keys = {row.key for row in rows if self.provisioner.published_share(row)}
            hit = self._shared_keys[oid] = (now, keys)
        return key in hit[1]

    def request_sync(self) -> None:
        """Publish Orrery's shared records to the platform in the background (coalesced)."""
        with self._sync_lock:
            if not self.publishing:
                log.warning("not publishing to %s from a process that is not the running server", self.platform_label)
                return
            if self._sync_thread and self._sync_thread.is_alive():
                self._sync_again = True
                return
            self._sync_done.clear()
            self._sync_thread = threading.Thread(target=self._sync_loop, daemon=True)
            self._sync_thread.start()

    def stop_publication(self) -> threading.Thread | None:
        """Stop queuing publications and return the current pass for graceful shutdown to join."""
        with self._sync_lock:
            self.publishing = False
            self._sync_again = False
            return self._sync_thread

    def _sync_loop(self) -> None:
        try:
            while self.publishing:
                self._sync_once()
                with self._sync_lock:
                    if not self.publishing or not self._sync_again:
                        self._sync_thread = None
                        self._sync_done.set()
                        return
                    self._sync_again = False
        finally:
            with self._sync_lock:
                if self._sync_thread is threading.current_thread():
                    self._sync_thread = None
                    self._sync_done.set()

    def retry_sync(self, now: float | None = None) -> bool:
        """Publish again when the last publication failed (the platform not ready yet at a start, say), or its search
        index was refused for a reason that passes (a reindex of the collection runs), and ended at least
        ``SYNC_RETRY_SECONDS`` ago; the top bar shows the failure until a publication succeeds. True when it started."""
        from .timing import epoch

        rep = self.provisioner.last
        now = time.time() if now is None else now
        due = rep is not None and (rep.errors or (rep.search or {}).get("again"))
        if not self.publishing or not due or (self._sync_thread and self._sync_thread.is_alive()):
            return False
        if now - (epoch(rep.finished) or 0) < SYNC_RETRY_SECONDS:
            return False
        self.request_sync()
        return True

    def _sync_once(self) -> None:
        if self.trial:
            self.emit({"type": "backend", "phase": "sync-start", "ts": time.time()})
            rep = self.provisioner.sync(self.member_records(), self.community_members())
            self.emit({"type": "backend", "phase": "sync-done", "report": rep.to_json(), "ts": time.time()})
            return
        health = self.sys.health(force=True)
        if not health.get("ok"):  # nothing published: said as a failed publication, tried again once it answers
            from .provision import Report

            rep = Report(errors=[f"{self.platform_label} did not answer at {health.get('url') or self.sys.url}"
                                 f"{': ' + str(health['error']) if health.get('error') else ''}: nothing was published "
                                 "(Orrery tries again by itself once it answers)"])
            rep.finished = rep.started
            self.provisioner.last = rep
            log.warning("shared records not published: %s", rep.errors[0])
            self.emit({"type": "backend", "phase": "sync-done", "report": rep.to_json(), "ts": time.time()})
            return
        # which service identities the platform has now (one deleted since is bound to nothing), so that the shared
        # records are bound to them
        self.check_services(every=True)
        members = self.members()
        readers = self.readers()
        self.emit({"type": "backend", "phase": "sync-start", "ts": time.time()})
        records = self.member_records()
        retiring = set(self.retiring)
        rep = self.provisioner.sync(records + list(self.scenario_records()), members, retiring=retiring,
                                    readers=readers,
                                    progress=lambda msg: self.emit({"type": "backend", "phase": "sync", "message": msg,
                                                                    "ts": time.time()}))
        self._shared_keys.clear()
        if not rep.errors:
            self._synced_members = set(members)
            self._readers = readers
            self.retiring -= retiring
            self.uses.follow(records, self.community_members())  # each record reaching a member, and along what
        self.emit({"type": "backend", "phase": "sync-done", "report": rep.to_json(), "ts": time.time()})

    def watch_health(self) -> bool:
        """Report backend health changes to open screens and the log; return whether the backend is ready."""
        h = self.sys.health(force=True)
        ok, state = bool(h.get("ok")), h.get("state")
        if (ok, state) != self._health_said:
            back = ok and self._health_said is not None and not self._health_said[0]
            self._health_said = (ok, state)
            url = h.get("url") or self.sys.url
            if self.trial:
                if ok:
                    log.info("Orrery's local trial backend is ready")
                else:
                    log.warning("Orrery's local trial backend is unavailable%s",
                                f": {h['error']}" if h.get("error") else "")
            elif state == "starting":
                log.warning("%s is starting at %s%s%s", self.platform_label, url,
                            started_words(h.get("started"), h.get("phases")),
                            "" if ok else ": it takes requests once it serves")
            elif not ok:
                log.warning("%s does not answer at %s: %s", self.platform_label, url, h.get("error"))
            elif state == "slow":
                log.warning("%s is slow to answer at %s: its health check took %s s%s", self.platform_label, url,
                            h.get("seconds"),
                            " (it answered only when looked at again)" if (h.get("looks") or 1) > 1 else "")
            self.emit({"type": "backend", "phase": "health", "ok": ok, "state": state, "error": h.get("error"),
                       "ts": time.time()})
            rep = self.provisioner.last
            if back and not self.trial and self.publishing and rep is not None and rep.errors:
                self.request_sync()  # what could not be published while it did not answer, published now
        return ok

    def _asked_again(self, org: str | None, message: str) -> None:
        """Tell the organization's open screens when a request is retried while the backend starts."""
        if org:
            self.emit({"type": "backend", "phase": "again", "org": org, "message": message, "ts": time.time()})

    def publication_waits(self) -> str | None:
        """Why what Orrery publishes to the platform (the shared records, the provider directory) has not reached it yet,
        in words; None when the last publication went through and none is waiting."""
        if self.trial:
            rep = self.provisioner.last
            if rep is None:
                return "Shared records are not published in the local trial."
            if rep.errors:
                return f"The last local record publication failed ({'; '.join(rep.errors)[:300]})."
            return None
        health = self.sys.health()
        if not health.get("ok"):
            return (f"{self.platform_label} does not answer now{': ' + str(health['error']) if health.get('error') else ''}: "
                    f"it reaches the other members once {self.platform_label} answers (Orrery publishes again by itself)")
        rep = self.provisioner.last
        if rep is not None and rep.errors:
            return (f"the last publication to {self.platform_label} failed ({'; '.join(rep.errors)[:300]}): Orrery tries again by "
                    "itself every minute")
        return None

    def view(self, member: str) -> MemberView:
        """Load the member's current shared records as the actor for this run. An existing member can read the last
        published records while another publication runs. A new platform member waits for its first publication."""
        if self.trial:
            if self.sys.ports is None:
                from .identity import NoActor

                raise NoActor("The local trial backend is not open.")
        else:
            rep = self.provisioner.last
            going = bool(self._sync_thread and self._sync_thread.is_alive())
            if self.publishing and member not in self._synced_members:
                self.request_sync()
                self.wait_for_publication()
                rep = self.provisioner.last
                if rep and rep.errors:
                    raise NotPublished(f"shared records could not be published to {self.platform_label}: "
                                       + "; ".join(rep.errors)[:400])
            elif self.publishing and rep is not None and rep.errors and not going:
                self.request_sync()

        actor = self.actor_for(member)
        kind, ident = split_principal(member)
        if self.trial:
            publisher = TrialServiceActor(self.provisioner.trial_owner)
            visible_item = self._report_is_live if self.acp_trial else None
            return MemberView(self.sys, actor, member, publisher=publisher, visible_item=visible_item).load()
        terms = (lambda: request_terms(ident)) if kind == "organization" else None
        view = MemberView(self.sys, actor, member, publisher=self.provisioner.commons,
                          terms=terms, published_share=self.provisioner.published_share).load()
        for it in self.own_advisories(member):
            view.items.setdefault(it.id, it)
        return view

    def wait_for_publication(self) -> None:
        """Wait for the publication under way (``PUBLICATION_WAIT`` at most). A person's turn says that it waits and
        why, and that the wait is over once it is, and Stop ends the wait (``TURN_WAIT``)."""
        turn = TURN_WAIT.get()
        if turn is not None:
            turn.say(WAITING.format(platform=self.platform_label))
        deadline = time.monotonic() + PUBLICATION_WAIT
        while not self._sync_done.wait(timeout=1):
            if turn is not None and turn.ended.is_set():
                raise NotCompleted("stopped", detail=STOPPED_WAITING)
            if time.monotonic() >= deadline:
                break
        if turn is not None:
            turn.over()

    def own_advisories(self, member: str | None) -> list[Item]:
        """The OSV advisories fetched so far that affect a package named in the files of ``member``'s organization.
        They are not published (``IntelStore.shared``): each organization reads those about what it runs, and
        nothing tells it what the others run."""
        kind, oid = split_principal(member) if member else ("", "")
        if kind != "organization" or not self.orgs.exists(oid):
            return []
        from risk_triage import extract_org

        packages = {(p.ecosystem, p.name) for p in extract_org.extract(self.orgs.read_files(oid)).packages}
        return self.intel.advisories_affecting(packages) if packages else []

    def load_local(self) -> None:
        """Orrery's canonical data: feeds, documents and reports uploaded earlier, published findings."""
        self.intel.load(cached=self.trial)  # the trial checks its sources in the background at startup
        self.signals.load()  # the KEV copy on disk (EPSS scores are kept in their own file)
        self.load_saved_documents()  # supplier VEX and STIX documents uploaded earlier
        self.load_reports()  # threat reports uploaded earlier
        from .delivery import public

        for f in self.community.read().get("findings", []):
            self.intel.add(finding_item(public(f)))  # as it was published: never its delivery's bookkeeping
        for r in self.community.read().get("reports", []):
            self.intel.add(report_shared_item(public(r)))

    def save_report(self, it: Item) -> None:
        (self.reports / f"{re.sub(r'[^A-Za-z0-9_-]', '_', it.id)}.json").write_text(
            json.dumps(to_dict(it), ensure_ascii=False), encoding="utf-8")

    def load_reports(self) -> None:
        from risk_triage.model import item_from_dict

        for f in sorted(self.reports.glob("*.json")):
            try:
                item = item_from_dict(json.loads(f.read_text(encoding="utf-8")))
                if self._report_is_live(item):
                    self.intel.add(item)
                elif previous := self.intel.items.get(item.id):
                    if not self._report_is_live(previous):
                        self.intel.items.pop(item.id)
            except Exception as e:  # noqa: BLE001
                log.warning("report %s: %s", f.name, e)

    def _report_is_live(self, item: Item) -> bool:
        from .trial_results import hides_reply

        extraction = item.provenance.extraction or {}
        return not (item.kind == "report" and extraction.get("method") == "llm"
                    and hides_reply(self, {"llm": extraction.get("model")}))

    # ------------------------------------------------------------ resolver
    def resolver(self) -> Resolver:
        L = self.labels

        def host(h: str):
            for rx, cid in HOST_CLUSTERS:
                if re.search(rx, h):
                    return cid
            hits = L.find_by_alias(h.replace(".", " "))
            return hits[0] if hits else None

        def category(cid: str):
            if cid in L.clusters:
                return L.clusters[cid].category
            return "infra" if cid.startswith("ext:") else None

        def name(cid: str):
            if cid in L.clusters:
                return L.clusters[cid].name
            return cid.split(":", 1)[-1].replace("-", " ").title()

        return Resolver(
            address=lambda a: L.by_address.get(a.lower()),
            host=host,
            text=lambda t: [x for x in L.find_by_alias(t) if L.clusters[x].category != "unlabeled"],
            category=category,
            name=name,
        )

    def emit(self, ev: dict) -> None:
        if self.loop:
            self.loop.call_soon_threadsafe(lambda: asyncio.ensure_future(self.bus.publish(ev)))

    def llm_for(self, who, *, oid: str | None = None, route: tuple | None = None, startup: bool = False):
        """One workflow's named Tasks, bound to the verified actor and current request settings."""
        import copy

        from agent_backend_switch.components import load_components
        from agent_backend_switch.outcomes import NotCompleted, Pseudonymization
        from agent_backend_switch.tasks import TaskClient
        from risk_triage import limits
        from risk_triage.llm import AgentClient, LLMUnavailable, LocalAgentClient

        from .identity import CURRENT, ServiceIdentity

        backend = self.sys
        if self.trial:
            if self.task_lifecycle.draining:
                raise LLMUnavailable(DRAINING)
            # Only the actor verified by the local session guard can open a task.
            actor = CURRENT.get()
            if (startup or backend.ports is None or not isinstance(actor, TrialActor)
                    or (oid is not None and oid != actor.org) or getattr(who, "org", None) != actor.org):
                raise LLMUnavailable(TRIAL_SIGN_IN)
            ports = backend.ports
            readiness = ports.models.readiness(actor.principal)
            return LocalAgentClient(ports.agent, person=actor.key, organization=actor.org,
                                    name=readiness.get("model") or "mock", running=backend.running,
                                    pseudonymization=ports.pseudonymization_default(readiness))
        if not backend.health().get("ok"):
            return None
        if AgentClient.held():
            raise NotCompleted("stopped")
        actor = backend.actor(who)
        verified = backend.me(actor)
        subject = str(verified.get("subject_id") or "")
        if not subject:
            raise LLMUnavailable(f"{self.platform_label} did not confirm the account making this request.")
        requested_organization = actor.org

        def check_organization():
            answer = backend.organization(actor)
            if not isinstance(answer, dict) or "organization" not in answer:
                raise LLMUnavailable(f"{self.platform_label} did not confirm the organization making this request.")
            organization = answer["organization"]
            if organization != requested_organization or oid is not None and oid != organization:
                raise LLMUnavailable(f"{self.platform_label} did not confirm the requested organization for this account.")
            return organization

        organization = check_organization()
        service = isinstance(actor, ServiceIdentity)
        principal = actor.key if service else "user:" + subject
        selected = route or backend.pin
        key = (backend.url, principal, actor.key, organization)
        with self._task_clients_lock:
            if self.task_lifecycle.draining:
                raise LLMUnavailable(DRAINING)
            raw = self._task_clients.get(key)
            if raw is None:
                _, agents, _ = load_components(REPO, definitions=DEFINITIONS, skills=SKILLS)
                raw = TaskClient(backend.url, actor.token, agents=agents, timeout=limits.LLM_TIMEOUT)
                self._task_clients[key] = raw
            self.task_lifecycle.recover(raw, person=principal, organization=organization, startup=startup)
        run_task = backend.ports.rule_for(raw).run
        client = AgentClient(raw, person=principal, organization=organization, run_task=run_task,
                             platform_name=self.platform_name)
        client.model = ":".join(selected) if selected else None
        current = {"readiness": backend.agent_readiness(actor, route=selected) or {}}

        def before():
            with self._task_clients_lock:
                if self.task_lifecycle.draining:
                    raise LLMUnavailable(DRAINING)
                check_organization()
                self.task_lifecycle.recover(raw, person=principal, organization=organization)
            current["readiness"] = backend.agent_readiness(actor, force=True, route=selected) or {}

        def pseudonymization():
            default = Pseudonymization.default_for(current["readiness"])
            terms = tuple(copy.deepcopy(request_terms(organization))) if organization else ()
            return Pseudonymization(default.minimum if default else "off", terms) if default or terms else None

        client.before = before
        client.readiness = lambda: copy.deepcopy(current["readiness"])
        client.pseudonymization = pseudonymization
        if service:
            client.ended = lambda started, stop: actor.ended(started, stop, lambda: backend.organization(actor))
        return client


def request_terms(oid: str) -> list:
    """The terms each request for organization ``oid`` carries: its confidential terms, components, hosts, services,
    settings and own addresses (``first_line.org_terms``; not its file paths, which name no person, host or account
    and by which the agent chooses what to read), each as the platform takes them, at most 2000."""
    from .first_line import org_terms

    out, seen = [], set()
    for t in org_terms(oid):
        value = str(t.value).strip()[:200]
        if t.type == "FILE" or not value or value.lower() in seen:
            continue
        seen.add(value.lower())
        out.append({"value": value, "type": t.type} if t.type else value)
    return sorted(out, key=lambda x: str(x if isinstance(x, str) else x["value"]).lower())[:MAX_TERMS]


def _platform_log(subject: str, ident: str, event: str, by, **details) -> None:
    """A change of a registry, in the platform's own history (who, what it was, what it is)."""
    from .history import platform

    platform(subject, ident, event, by, **details)


MAX_TERMS = 2000  # the platform's limit on a request's pseudonymization_terms
SYNC_RETRY_SECONDS = 60  # a failed publication of the shared records is tried again after this long


def _bring_data_up_to_date() -> None:
    """Orrery's data brought up to date by its steps (``steps``) before anything reads or writes it. Data it cannot
    bring up to date stops the server here, with why and what to do, and is left as it was."""
    try:
        steps.bring_up_to_date(STATE_DIR, lambda line: log.info("Orrery's data: %s", line),
                               lambda line: log.warning("Orrery's data: %s", line))
    except data_steps.StepError as e:
        log.error("Orrery does not start: %s", e)
        raise


_choice = require_choice(STATE_DIR)
_bring_data_up_to_date()
S = State(_choice)
