"""The sources Orrery reads, as the sources registry says, each on its own schedule and asked politely.

The registry (``registry.py``: ``ORRERY_DATA_DIR/registry/sources.json``, started from ``app/data/sources.yaml``) holds
one record per source: where it is, the format Orrery reads it as (``FORMATS``), how often it is checked and why,
whether it answers conditional requests, its terms of use, which organizations it concerns, the TLP of what it gives
and whether it is on. A platform administrator edits it through the administrator API; ``check`` refuses a record
that is not complete or not safe, and ``load`` makes it the one ``SOURCES`` every reader uses. A new source in a
format Orrery reads is configuration; a new format is a reader written in code (``readers.py``).

A source is checked as often as what it publishes changes and as its publisher allows (its interval and why). Every
check is a conditional request (``If-None-Match`` with the ETag, ``If-Modified-Since`` with the Last-Modified time of
the copy on disk), so a check that finds nothing new costs the publisher a ``304 Not Modified`` and no body. A source
that answers without either validator is checked at its slower ``plain_interval`` instead, since each check then
downloads the whole copy. After a failed check the source is tried again after its interval or five minutes,
whichever is shorter, then each wait doubles (up to six hours); a ``Retry-After`` the publisher sends (a 429 or a
503) is honoured as it is.

Configuration: ``ORRERY_FEED_<ID>_SECONDS`` sets one source's interval (``ORRERY_FEED_DEFILLAMA_HACKS_SECONDS=300``),
never below the source's floor. ``ORRERY_FEED_REFRESH_MINUTES``: ``0`` turns the polling off; a number makes it the
shortest interval for every source (a way to slow every source down at once); unset, each source keeps its own
interval. A source that needs a credential names the environment variable holding it (``auth.env``, which must start
with ``ORRERY_SOURCE_``); the credential is never in the registry, and a source whose variable is not set says so.
"""
from __future__ import annotations

import ipaddress
import json
import logging
import os
import re
import time
from dataclasses import dataclass, field
from email.utils import parsedate_to_datetime
from pathlib import Path
from urllib.parse import urlsplit

import httpx
import yaml

from risk_triage import __version__, sources
from risk_triage.model import sha256_text

from . import tlp as TLP
from .paths import APP_DATA

log = logging.getLogger("orrery.feeds")

# Polite polling with conditional requests: every check sends If-None-Match / If-Modified-Since where the source allows.
USER_AGENT = f"Community Security Agent (Orrery)/{__version__}"
MAX_BACKOFF = 6 * 3600
MINUTE, HOUR, DAY = 60, 3600, 86400
SHIPPED = APP_DATA / "sources.yaml"
ACTORS_FILE = "app/data/actors.yaml"  # the curated attributions: a file in this repository, never fetched
LEGACY_ACTORS_FILE = "demo/data/actors.yaml"  # its name before the move: still accepted in a stored source


@dataclass(frozen=True)
class Format:
    title: str
    reads: str  # what Orrery reads at the URL, and what it becomes
    kind: str  # items (shared records) | signal (act-by) | osv (advisories kept by Orrery) | local | push
    unique: bool = False  # at most one source of this format is on at a time
    options: tuple[str, ...] = ()  # the options it takes


FORMATS: dict[str, Format] = {
    "osv-changes": Format("OSV change lists", "the head of each ecosystem's modified_id.csv in the OSV bucket at the URL, "
                          "and each record modified since: advisories matched at once against each organization's "
                          "packages, kept by Orrery and never shared (which ones it fetched would tell the others "
                          "what an organization runs)", "osv", unique=True),
    "osv-query": Format("OSV API", "a batch query (<url>/querybatch) for every package the organizations' files name, "
                        "and each new or modified record (<url>/vulns/<id>), kept as the change lists' are",
                        "osv", unique=True),
    "defillama-hacks": Format("DeFiLlama hacks", "the hacks list DeFiLlama's API gives: incident classes by technique, "
                              "and the incidents worth drawing (recent, large, or at an entity Orrery knows)", "items"),
    "kev": Format("Known Exploited Vulnerabilities catalog", "a catalog in CISA's KEV JSON schema: a CVE it lists is "
                  "exploited in the wild, so a finding about it is acted on now", "signal"),
    "epss": Format("EPSS API", "FIRST's EPSS API: the 30-day exploitation probability of the CVEs the findings cite",
                   "signal", unique=True),
    "aadapt": Format("MITRE AADAPT", "the AADAPT YAML matrix: each technique with its tactics", "items"),
    "addresses": Format("chain address list", "a text or a page whose Ethereum addresses form one indicator list",
                        "items", options=("item", "title", "summary", "publisher", "severity", "targets", "actors",
                                          "published", "cluster")),
    "rss": Format("RSS or Atom", "an RSS 2.0, RSS 1.0 (RDF) or Atom feed: each entry a notice with the CVEs it names, and "
                  "the security fields of JVN's RSS (identifier, CVE references, CVSS, product CPE) when present",
                  "items", options=("publisher",)),
    "stix": Format("STIX 2.1", "a STIX 2.1 bundle, or a TAXII 2.1 envelope of objects: one report with its indicator "
                   "addresses, vulnerabilities, techniques and actors", "items"),
    "attack-stix": Format("MITRE ATT&CK (STIX)", "an ATT&CK STIX bundle: each technique that is neither revoked nor "
                          "deprecated, with its tactics and platforms", "items", options=("platforms",)),
    "csaf": Format("CSAF 2.0", "one CSAF 2.0 document (VEX or an advisory): one item per vulnerability with its product "
                   "statements", "items"),
    "cyclonedx": Format("CycloneDX", "one CycloneDX document: its VEX statements, or an SBOM's components", "items"),
    "osv": Format("OSV records", "an OSV record, or a JSON list of them: one advisory each, shared with the members it "
                  "concerns like any public record", "items"),
    "curated-actors": Format("curated attributions", f"Orrery's curated actor attributions ({ACTORS_FILE}), linked to the "
                             "incidents they name", "local", unique=True),
    "github-advisory": Format("GitHub security advisory webhook", "deliveries GitHub pushes to /api/hooks/github, signed "
                              "with ORRERY_GITHUB_WEBHOOK_SECRET", "push", unique=True),
}
ITEMS = tuple(k for k, f in FORMATS.items() if f.kind == "items")


class Invalid(ValueError):
    """A source record that is not kept, with what is wrong."""


@dataclass
class Source:
    name: str  # its id
    label: str
    interval: float  # seconds between checks
    why: str  # why this interval, within the publisher's terms (shown in the sources list and in the docs)
    plain: float = 0  # the interval when the source answers without ETag or Last-Modified (every check downloads it)
    floor: float = MINUTE  # never checked more often than this, whatever the configuration
    format: str = ""
    url: str = ""
    page: str = ""  # where people read it (the sources list links it); the URL when none
    conditional: bool | None = None  # whether the publisher answers conditional requests, as the record says
    terms: str = ""
    terms_url: str = ""
    concerns: tuple[str, ...] | None = None  # None: every organization; else the members it is for (its only recipients)
    tlp: str = "CLEAR"  # the least restricted TLP its items carry
    enabled: bool = True
    built_in: bool = False
    options: dict = field(default_factory=dict)
    auth: dict | None = None
    headers: dict = field(default_factory=dict)

    @property
    def kind(self) -> str:
        return FORMATS[self.format].kind if self.format in FORMATS else ""


def source_of(rec: dict) -> Source:
    c = rec.get("concerns", "all")
    return Source(rec["id"], rec["name"], float(rec.get("interval") or 0), rec.get("why") or "",
                  plain=float(rec.get("plain_interval") or 0), floor=float(rec.get("floor") or MINUTE),
                  format=rec["format"], url=rec.get("url") or "", page=rec.get("page") or "",
                  conditional=rec.get("conditional"), terms=rec.get("terms") or "", terms_url=rec.get("terms_url") or "",
                  concerns=None if c == "all" else tuple(c), tlp=rec.get("tlp") or "CLEAR",
                  enabled=bool(rec.get("enabled")), built_in=bool(rec.get("built_in")), options=dict(rec.get("options") or {}),
                  auth=dict(rec["auth"]) if rec.get("auth") else None, headers=dict(rec.get("headers") or {}))


def shipped() -> list[dict]:
    """The sources Orrery ships (``app/data/sources.yaml``), as written there."""
    return list(yaml.safe_load(SHIPPED.read_text(encoding="utf-8"))["sources"])


SOURCES: dict[str, Source] = {}


def load(records: list[dict]) -> None:
    """Make ``records`` (the registry's, checked) the sources every reader uses."""
    global SOURCES
    SOURCES = {r["id"]: source_of(r) for r in records}


def enabled(kinds=None) -> list[str]:
    """The sources that are on (whose format is of one of ``kinds``: items, signal, osv, local, push), in the
    registry's order."""
    return [s.name for s in SOURCES.values() if s.enabled and (kinds is None or s.kind in kinds)]


def of_format(fmt: str) -> list[Source]:
    """The sources that are on, in format ``fmt``."""
    return [s for s in SOURCES.values() if s.enabled and s.format == fmt]


def concerns() -> dict[str, list[str]]:
    """Source id -> the members it is for, for each source that is on and concerns some members only: its records
    reach those members, and no one else (``relationships.Policy``)."""
    return {s.name: list(s.concerns) for s in SOURCES.values() if s.enabled and s.concerns is not None}


def request_headers(src: Source) -> dict:
    """The headers a check of ``src`` sends besides the validators: its own, and its credential from the environment
    variable it names. A credential that is not set raises: the source says so, nothing is sent without it."""
    h = {"user-agent": USER_AGENT, **src.headers}
    if src.auth:
        value = (os.environ.get(src.auth["env"]) or "").strip()
        if not value:
            raise RuntimeError(f"{src.auth['env']} is not set: {src.label} needs its credential there")
        scheme = src.auth.get("scheme")
        h[src.auth.get("header") or "Authorization"] = f"{scheme} {value}" if scheme else value
    return h


# ------------------------------------------------------------------ what a record may say
ID = re.compile(r"^[a-z0-9][a-z0-9_-]{1,62}$")
ENV = re.compile(r"^ORRERY_SOURCE_[A-Z0-9_]{1,60}$")
SECRET_HEADERS = {"authorization", "proxy-authorization", "cookie", "x-api-key"}
SEVERITIES = ("critical", "high", "medium", "low")


def _text(rec: dict, key: str, what: str, required: bool = True) -> str:
    v = rec.get(key)
    if v is None or v == "":
        if required:
            raise Invalid(f"{key}: {what}")
        return ""
    if not isinstance(v, str):
        raise Invalid(f"{key}: a text")
    return v.strip()


def _url(value: str, key: str) -> str:
    """A web address Orrery may fetch: http or https, a host, and no credentials in it."""
    p = urlsplit(value)
    if p.scheme not in ("https", "http") or not p.hostname:
        raise Invalid(f"{key}: an http or https address")
    if p.username or p.password:
        raise Invalid(f"{key}: no credentials in the address; name the environment variable that holds it (auth.env)")
    try:
        ip = ipaddress.ip_address(p.hostname)
    except ValueError:
        ip = None
    if p.hostname in ("localhost",) or (ip is not None and (ip.is_loopback or ip.is_link_local)):
        raise Invalid(f"{key}: not an address on Orrery's own machine")
    return value


def _seconds(rec: dict, key: str, default=None, least: float = MINUTE) -> float | None:
    v = rec.get(key, default)
    if v is None:
        return None
    if isinstance(v, bool) or not isinstance(v, (int, float)) or v != v:
        raise Invalid(f"{key}: a number of seconds")
    if v < least:
        raise Invalid(f"{key}: at least {least:g} seconds")
    return float(v)


def _options(fmt: str, opts) -> dict:
    allowed = FORMATS[fmt].options
    if opts in (None, {}):
        opts = {}
    if not isinstance(opts, dict):
        raise Invalid("options: an object")
    extra = sorted(set(opts) - set(allowed))
    if extra:
        raise Invalid(f"options: {fmt} takes {', '.join(allowed) or 'none'}, not {', '.join(extra)}")
    out = dict(opts)
    if fmt == "addresses":
        for k in ("item", "title", "publisher"):
            if not isinstance(out.get(k), str) or not out[k].strip():
                raise Invalid(f"options.{k}: required for an address list (the item it becomes)")
        if out.get("severity") not in (None, *SEVERITIES):
            raise Invalid(f"options.severity: one of {', '.join(SEVERITIES)}")
        for k in ("targets", "actors"):
            if not isinstance(out.get(k, []), list) or not all(isinstance(x, str) for x in out.get(k, [])):
                raise Invalid(f"options.{k}: a list of names")
        if out.get("published") and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(out["published"])):
            raise Invalid("options.published: a date (YYYY-MM-DD)")
    if fmt == "attack-stix" and (not isinstance(out.get("platforms", []), list)
                                 or not all(isinstance(x, str) for x in out.get("platforms", []))):
        raise Invalid("options.platforms: a list of ATT&CK platform names")
    return out


def check(rec, *, known=lambda alias: True, others=()) -> dict:
    """``rec`` as the registry keeps it, or Invalid with what is wrong. ``known(alias)``: whether an organization is a
    member. ``others``: the registry's other records (a format such as EPSS is on for one source at a time)."""
    if not isinstance(rec, dict):
        raise Invalid("a source is an object")
    sid = _text(rec, "id", "lower-case letters, digits, '-' and '_'")
    if not ID.match(sid):
        raise Invalid("id: lower-case letters, digits, '-' and '_', 2 to 63 characters")
    fmt = rec.get("format")
    if fmt not in FORMATS:
        raise Invalid(f"format: one of {', '.join(FORMATS)}")
    f = FORMATS[fmt]
    on = rec.get("enabled", False)
    if not isinstance(on, bool):
        raise Invalid("enabled: true or false")
    out = {"id": sid, "name": _text(rec, "name", "what the sources list calls it"), "format": fmt, "enabled": on}
    url = _text(rec, "url", "where it is", required=False)
    if f.kind == "local":
        if url not in (ACTORS_FILE, LEGACY_ACTORS_FILE):
            raise Invalid(f"url: the curated attributions are Orrery's own file, {ACTORS_FILE}")
        url = ACTORS_FILE  # a source saved under the earlier layout's name is the same file
    elif url or on:
        _url(url, "url")
    out["url"] = url
    if rec.get("page"):
        out["page"] = _url(_text(rec, "page", ""), "page")
    if f.kind == "push":
        out["interval"] = 0
    else:
        out["interval"] = _seconds(rec, "interval", least=MINUTE)
        if out["interval"] is None:
            raise Invalid("interval: how many seconds between checks")
        floor = _seconds(rec, "floor", MINUTE, least=MINUTE)
        if floor > out["interval"]:
            raise Invalid("floor: at most the interval")
        out["floor"] = floor
        plain = _seconds(rec, "plain_interval", least=out["interval"])
        if plain is not None:
            out["plain_interval"] = plain
    cond = rec.get("conditional")
    if cond is not None and not isinstance(cond, bool):
        raise Invalid("conditional: true, false or unknown (null)")
    out["conditional"] = cond
    out["why"] = _text(rec, "why", "why this interval, within the publisher's terms")
    out["terms"] = _text(rec, "terms", "its terms of use")
    if rec.get("terms_url"):
        out["terms_url"] = _url(_text(rec, "terms_url", ""), "terms_url")
    c = rec.get("concerns", "all")
    if c != "all":
        if not isinstance(c, list) or not all(isinstance(x, str) and x.strip() for x in c):
            raise Invalid("concerns: all, or a list of the members it is for")
        if f.kind != "items":
            raise Invalid(f"concerns: a {fmt} source serves every organization (all)")
        if on and not c:
            raise Invalid("concerns: name the members it is for, or all")
        unknown = [x for x in c if not known(x.strip())]
        if unknown:
            raise Invalid(f"concerns: not members: {', '.join(unknown)}")
        c = sorted({x.strip() for x in c})
    out["concerns"] = c
    try:
        out["tlp"] = TLP.parse(rec.get("tlp"), "CLEAR")
    except ValueError as e:
        raise Invalid(f"tlp: {e}") from None
    if f.kind != "items" and out["tlp"] != "CLEAR":
        raise Invalid(f"tlp: what a {fmt} source gives is not shared as records of its own; its TLP is CLEAR")
    out["options"] = _options(fmt, rec.get("options"))
    auth = rec.get("auth")
    if auth:
        if not isinstance(auth, dict) or not ENV.match(str(auth.get("env") or "")):
            raise Invalid("auth.env: the environment variable that holds its credential, ORRERY_SOURCE_<NAME>")
        extra = sorted(set(auth) - {"env", "header", "scheme"})
        if extra:
            raise Invalid(f"auth: env, header and scheme only, not {', '.join(extra)}")
        out["auth"] = {"env": auth["env"], "header": str(auth.get("header") or "Authorization"),
                       **({"scheme": str(auth["scheme"])} if auth.get("scheme") else {})}
    headers = rec.get("headers") or {}
    if not isinstance(headers, dict) or not all(isinstance(k, str) and isinstance(v, str) for k, v in headers.items()):
        raise Invalid("headers: names and values")
    secret = sorted(k for k in headers if k.lower() in SECRET_HEADERS)
    if secret:
        raise Invalid(f"headers: {', '.join(secret)} carries a credential: name its environment variable (auth.env)")
    if headers:
        out["headers"] = dict(headers)
    if f.kind in ("local", "push") and (out.get("auth") or headers):
        raise Invalid(f"auth, headers: a {fmt} source is not fetched, so it sends no request headers")
    if on and f.unique and any(o.get("id") != sid and o.get("enabled") and o.get("format") == fmt for o in others):
        raise Invalid(f"enabled: another {fmt} source is on; one at a time")
    return out


# ------------------------------------------------------------------ intervals
def _env(env: dict | None) -> dict:
    return env if env is not None else os.environ


def polling_off(env: dict | None = None) -> bool:
    raw = str(_env(env).get("ORRERY_FEED_REFRESH_MINUTES", "")).strip()
    try:
        return bool(raw) and float(raw) <= 0
    except ValueError:
        return False


def global_floor(env: dict | None = None) -> float:
    """The shortest interval for every source from ``ORRERY_FEED_REFRESH_MINUTES`` (seconds; 0 when unset)."""
    raw = str(_env(env).get("ORRERY_FEED_REFRESH_MINUTES", "")).strip()
    if not raw:
        return 0
    try:
        return max(0.0, float(raw) * 60)
    except ValueError:
        log.warning("ORRERY_FEED_REFRESH_MINUTES=%r is not a number; each source keeps its own interval", raw)
        return 0


def interval(name: str, env: dict | None = None) -> float:
    """How often ``name`` is checked (seconds): its own interval or ``ORRERY_FEED_<ID>_SECONDS``, never below its
    floor nor below the global floor."""
    s = SOURCES[name]
    raw = str(_env(env).get(f"ORRERY_FEED_{name.upper()}_SECONDS", "")).strip()
    try:
        v = float(raw) if raw else s.interval
    except ValueError:
        log.warning("ORRERY_FEED_%s_SECONDS=%r is not a number; using %s", name.upper(), raw, s.interval)
        v = s.interval
    return max(v, s.floor, global_floor(env))


def retry_after(headers) -> float | None:
    """A ``Retry-After`` header (seconds or an HTTP date) as seconds from now."""
    raw = (headers or {}).get("retry-after") if headers is not None else None
    if not raw:
        return None
    try:
        return max(0.0, float(raw))
    except ValueError:
        try:
            return max(0.0, parsedate_to_datetime(raw).timestamp() - time.time())
        except (TypeError, ValueError):
            return None


def headers_of(r) -> dict:
    """A response's headers with lower-case names (a stand-in response may have none)."""
    h = getattr(r, "headers", None) or {}
    return {str(k).lower(): v for k, v in dict(h).items()}


class Busy(Exception):
    """The publisher asked to wait (429, or 503 with Retry-After)."""

    def __init__(self, status: int, wait: float | None):
        super().__init__(f"HTTP {status}" + (f", retry after {wait:.0f} s" if wait else ""))
        self.status, self.wait = status, wait


class Schedule:
    """When each source is checked next. ``done`` after each check: on success the source's interval (its plain
    interval when it answered without validators); after a failure twice the last wait, up to six hours, or the
    publisher's Retry-After. ``follow`` takes up the sources the registry has on now."""

    def __init__(self, names=None, clock=time.time, env: dict | None = None):
        self.clock, self.env = clock, env
        self.names = list(names if names is not None else enabled(("items", "signal", "osv", "local")))
        now = clock()
        self.next: dict[str, float] = {n: now for n in self.names}  # every source is checked once at start
        self.failures: dict[str, int] = {}
        self.conditional: dict[str, bool | None] = {}

    def follow(self, names) -> None:
        """Check ``names`` from now on: one newly on is checked at the next look, one no longer on is dropped."""
        names = list(names)
        now = self.clock()
        for n in names:
            self.next.setdefault(n, now)
        for n in set(self.names) - set(names):
            self.next.pop(n, None)
            self.failures.pop(n, None)
        self.names = names

    def due(self) -> list[str]:
        now = self.clock()
        return [n for n in self.names if self.next.get(n, 0) <= now]

    def wait_for(self, name: str, ok: bool, wait: float | None = None, conditional: bool | None = None) -> float:
        base = interval(name, self.env)
        if conditional is not None:
            self.conditional[name] = conditional
        if ok:
            self.failures.pop(name, None)
            if self.conditional.get(name) is False and SOURCES[name].plain:
                base = max(base, SOURCES[name].plain)
            return base
        n = self.failures[name] = self.failures.get(name, 0) + 1
        first = min(base, 5 * MINUTE)  # a single failure is tried again soon, then each wait doubles
        return max(min(MAX_BACKOFF, first * 2 ** (n - 1)), wait or 0)

    def done(self, name: str, ok: bool, wait: float | None = None, conditional: bool | None = None) -> float:
        d = self.wait_for(name, ok, wait, conditional)
        self.next[name] = self.clock() + d
        return d

    def state(self, name: str) -> dict:
        return {"nextCheck": self.next.get(name), "failures": self.failures.get(name, 0),
                "conditional": self.conditional.get(name), "intervalSeconds": interval(name, self.env)}


class FeedCache:
    """Feed copies on disk with what the publisher said about them (ETag, Last-Modified), fetched with conditional
    requests. A failed fetch, or one whose content does not read as the feed, keeps the last good copy."""

    def __init__(self, root: Path):
        self.root = root
        root.mkdir(parents=True, exist_ok=True)
        # the last fetch that failed, per feed (the stale copy is used meanwhile); cleared by the next success
        self.failed: dict[str, str] = {}
        # how the last check of each feed went: {"ok", "changed", "conditional", "wait", "status"}
        self.last: dict[str, dict] = {}

    def meta(self, name: str) -> dict:
        f = self.root / f"{name}.meta.json"
        try:
            return json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}
        except (OSError, ValueError):
            return {}

    def _write_meta(self, name: str, m: dict) -> None:
        (self.root / f"{name}.meta.json").write_text(json.dumps(m), encoding="utf-8")

    def copy(self, name: str, url: str) -> tuple[str, str] | None:
        """The copy on disk as it is, without asking the publisher: (text, fetched_at), or None when there is none (or
        it was fetched from another URL than ``url``)."""
        body = self.root / f"{name}.body"
        m = self.meta(name)
        if not body.exists() or not m or m.get("url") not in (None, url):
            return None
        return body.read_text(encoding="utf-8"), m.get("fetched_at") or ""

    def get(self, name: str, url: str, ttl: float, headers: dict | None = None, validate=None,
            force: bool = False) -> tuple[str, str]:
        """(text, fetched_at). A copy younger than ``ttl`` is used as it is (unless ``force``); otherwise the
        publisher is asked whether it changed. Falls back to a stale copy when the network fails, or when what
        came back does not read as the feed (``validate`` raises on it: an error page, an empty list). A copy
        fetched from another URL than ``url`` (the registry moved the source) is not used."""
        body = self.root / f"{name}.body"
        m = self.meta(name)
        have = body.exists() and bool(m) and m.get("url") in (None, url)
        if have and not force and time.time() - float(m.get("ts") or 0) < ttl:
            return body.read_text(encoding="utf-8"), m.get("fetched_at") or ""
        cond = {}
        if have and m.get("etag"):
            cond["If-None-Match"] = m["etag"]
        if have and m.get("last_modified"):
            cond["If-Modified-Since"] = m["last_modified"]
        try:
            r = httpx.get(url, timeout=60, follow_redirects=True,
                          headers={"user-agent": USER_AGENT, **(headers or {}), **cond})
            h = headers_of(r)
            if r.status_code == 304 and have:
                now = time.time()
                m.update(ts=now, checked_at=sources.now_iso(), not_modified=int(m.get("not_modified") or 0) + 1,
                         checks=int(m.get("checks") or 0) + 1)
                self._write_meta(name, m)
                self.failed.pop(name, None)
                self.last[name] = {"ok": True, "changed": False, "conditional": True, "status": 304}
                return body.read_text(encoding="utf-8"), m.get("fetched_at") or ""
            if r.status_code == 429 or (r.status_code == 503 and h.get("retry-after")):
                raise Busy(r.status_code, retry_after(h))
            r.raise_for_status()
            text = r.text
            if validate:
                validate(text)
            fetched = sources.now_iso()
            sha = sha256_text(text)
            changed = sha != m.get("sha256")
            body.write_text(text, encoding="utf-8")
            conditional = bool(h.get("etag") or h.get("last-modified"))
            self._write_meta(name, {
                "ts": time.time(), "fetched_at": fetched if changed or not m.get("fetched_at") else m["fetched_at"],
                "checked_at": fetched, "url": url, "sha256": sha, "etag": h.get("etag"),
                "last_modified": h.get("last-modified"), "conditional": conditional,
                "changed_at": fetched if changed else m.get("changed_at"),
                "not_modified": int(m.get("not_modified") or 0), "checks": int(m.get("checks") or 0) + 1})
            self.failed.pop(name, None)
            self.last[name] = {"ok": True, "changed": changed, "conditional": conditional, "status": r.status_code}
            return text, fetched if changed or not m.get("fetched_at") else m["fetched_at"]
        except Exception as e:
            self.failed[name] = f"{type(e).__name__}: {e}"[:200]
            self.last[name] = {"ok": False, "changed": False, "wait": getattr(e, "wait", None),
                               "status": getattr(e, "status", None)}
            if have:
                log.warning("%s: using stale cache (%s)", name, e)
                return body.read_text(encoding="utf-8"), m.get("fetched_at") or ""
            raise


def shipped_checked() -> list[dict]:
    """The shipped sources as the registry keeps them: checked, and marked built in."""
    recs = shipped()
    return [{**check(r, others=recs), "built_in": True} for r in recs]


load(shipped_checked())  # until the server loads its registry (``State``): the shipped sources
