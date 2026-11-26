"""What leaves an organization when it shares: its draft, with what is internal to it replaced by placeholders,
as much as the draft's TLP requires.

A share draft (an incident report, an advisory, an answer to a need) and a provider's result pass through
``outgoing`` before they leave. Values internal to the organization become typed placeholders in the format
the preparation engine uses (``[[HOST:1]]``); the same value always gets the same placeholder in one
draft. Secrets are replaced whatever the TLP. Which kinds are replaced depends on the TLP (``replaced_kinds``):

* CLEAR, GREEN (every member, who may pass it on): internal names, hosts, accounts, the organization's own
  on-chain addresses, people, file references, the team's confidential terms, secrets;
* AMBER (only the organizations it concerns): the same, except the organization's own on-chain addresses,
  which those organizations may need to recognise their own exposure;
* AMBER+STRICT, RED (named recipients only): accounts, people, file references, the team's confidential terms
  and secrets; internal names, hosts and addresses stay, for the recipients work on them with the organization.

Where the values come from (``org_terms``): the organization's components and their addresses (its analysis),
the hosts and service names in its files, its response controls (where and as whom each step runs), its file
paths, and the terms its team lists in the profile; patterns find e-mail addresses, private IP addresses and
internal host names, cloud account identifiers, file references and secrets. The mapping (placeholder ->
value) stays with the organization: the team sees it in the preview, and it is never published.

Orrery identifies organization-specific terms and selects the categories that the sharing policy replaces. The
disclosure backend prepares the text with instructions to replace, mask, or keep each category. If preparation is
unavailable, the preview explains why and publishing is blocked.
"""
from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Protocol

from . import tlp as TLP

PLACEHOLDER = "[[{type}:{n}]]"  # numbered replacement marker
PLACED = re.compile(r"\[\[[A-Z0-9_]+(?::\d+)?\]\]")  # replacement or removal marker

KINDS = {
    "NAME": "an internal name (component, service, setting)",
    "HOST": "an internal host",
    "ACCOUNT": "an account, role or key alias",
    "ADDRESS": "one of your on-chain addresses",
    "PERSON": "a person (e-mail address)",
    "FILE": "one of your files",
    "TERM": "a term your team keeps confidential",
    "SECRET": "a secret",
}


def replaced_kinds(tlp) -> frozenset[str]:
    """What is replaced before a draft with this TLP leaves the organization (see the module's docstring)."""
    level = TLP.level(tlp or "CLEAR")
    if level in TLP.OPEN:
        return frozenset(KINDS)
    if level == "AMBER":
        return frozenset(KINDS) - {"ADDRESS"}
    return frozenset({"ACCOUNT", "PERSON", "FILE", "TERM", "SECRET"})


@dataclass(frozen=True)
class Term:
    value: str
    type: str
    source: str  # where Orrery found it, for the team


# ------------------------------------------------------------------ what is internal to an organization
EMAIL = re.compile(r"(?<![\w.+-])[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}(?![\w-])")
PRIVATE_IP = re.compile(r"(?<![\d.])(?:10(?:\.\d{1,3}){3}|192\.168(?:\.\d{1,3}){2}|172\.(?:1[6-9]|2\d|3[01])(?:\.\d{1,3}){2}"
                        r"|127(?:\.\d{1,3}){3})(?![\d.])")
INTERNAL_HOST = re.compile(r"(?<![\w.-])[a-z0-9-]+(?:\.[a-z0-9-]+)*\.(?:internal|local|lan|corp|intranet|svc|home\.arpa)"
                           r"(?![\w-])", re.I)
ARN = re.compile(r"\barn:aws[a-z-]*:[a-z0-9-]*:[a-z0-9-]*:\d{0,12}:[^\s\"'`,;)<>]+")
KMS_ALIAS = re.compile(r"(?<![\w/])alias/[A-Za-z0-9/_-]+")
# what a file reference looks like: folders, a name and an extension, not named after a scope (@solana/web3.js)
FILE_END = r"[\w.-]+\.[A-Za-z0-9]{1,8}(?=$|[\s:,;)\]'\"`]|\.(?:\s|$))"
FILE_START = r"(?<![\w/.:@-])"
FILE_REF = re.compile(FILE_START + r"(?:[\w.-]+/)+" + FILE_END)


def stored_folders(paths: Iterable[str]) -> list[str]:
    """The folders that hold the organization's stored files, each with its parents (``a/b/c.py`` -> ``a``, ``a/b``)."""
    out: set[str] = set()
    for p in paths:
        parts = [x for x in str(p or "").strip().strip("/").split("/") if x]
        out.update("/".join(parts[:i]) for i in range(1, len(parts)))
    return sorted(out, key=lambda d: (-len(d), d))


def stored_file_ref(paths: Iterable[str]) -> re.Pattern | None:
    """A reference to a file under the stored files: it starts in a folder that holds one of them. A package
    coordinate (``@solana/web3.js``, ``gopkg.in/yaml.v3``, a Maven ``group:artifact:version``) looks like a path but
    names no stored file, so it is not one. ``None`` when no files are stored: then nothing names a file."""
    folders = stored_folders(paths)
    if not folders:
        return None
    return re.compile(FILE_START + "(?:" + "|".join(re.escape(d) for d in folders) + ")/(?:[\\w.-]+/)*" + FILE_END)


SECRETS = [
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z ]*PRIVATE KEY-----"),
    re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{30,}\b"),
    re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}\b"),
    re.compile(r"\bsk-[A-Za-z0-9_-]{20,}\b"),
    re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b"),
    # only the value (group v): of a key, secret, token or password setting; of a key given in hex after its name;
    # of a user and password in a link
    re.compile(r"\b[A-Z][A-Z0-9_]*(?:KEY|SECRET|TOKEN|PASSWORD|PASSWD|KEYPAIR|MNEMONIC)[A-Z0-9_]*\s*=\s*[\"']?(?P<v>[^\s'\"`]{6,})"),
    re.compile(r"(?i)private[ _-]?key\W{0,3}(?P<v>(?:0x)?[0-9a-f]{64})\b"),
    re.compile(r"://(?P<v>[^\s/:@]+:[^\s/@]+)@"),
]
# what patterns find in a draft, with its kind and how the team is told where it came from
FOUND = ((EMAIL, "PERSON", "an e-mail address in the draft"),
         (PRIVATE_IP, "HOST", "a private IP address in the draft"),
         (INTERNAL_HOST, "HOST", "an internal host name in the draft"),
         (ARN, "ACCOUNT", "a cloud account identifier in the draft"),
         (KMS_ALIAS, "ACCOUNT", "a key alias in the draft"))
FILE_FOUND = "a file reference in the draft"
IDENT = re.compile(r"[A-Za-z0-9][\w.-]*[-_.][\w.-]*[A-Za-z0-9]")  # names with a separator: payout-signer, eth-node
NOT_A_NAME = re.compile(r"v?\d+(?:\.\d+)+|[a-z]{2}-[a-z]+-\d|[\w./-]+\.(?:md|txt|json|ya?ml|toml|sol|ts|js|py|env)", re.I)


def distinctive(value: str) -> bool:
    """A value specific enough to replace wherever it appears: not a plain word ("gateway", "Treasury")."""
    v = value.strip()
    if len(v) < 4:
        return False
    return bool(re.search(r"[-_./:@\d]", v) or " " in v or re.search(r"[a-z][A-Z]", v))


def internal_host(h: str) -> bool:
    """A host name only the organization's own network resolves: one label (``eth-node``), an internal domain
    (``vault.corp``) or a private IP address. A public host name is public."""
    return bool(re.fullmatch(r"[a-z0-9][a-z0-9-]*", h, re.I) or INTERNAL_HOST.fullmatch(h) or PRIVATE_IP.fullmatch(h))


def org_terms(*, components: Iterable[dict] = (), facts=None, paths: Iterable[str] = (), controls: Iterable[dict] = (),
              confidential: Iterable[str] = (), own_addresses: Iterable[str] = (),
              known_host: Callable[[str], bool] = lambda _h: False, keep: Iterable[str] = ()) -> list[Term]:
    """The values internal to one organization, each with its kind and where it was found. ``keep``: values it
    shares on purpose (what its directory entry already publishes, what the draft is about, what the team chose
    to keep); the team's confidential terms are replaced even then."""
    out: dict[str, Term] = {}
    kept = {str(k).strip().lower() for k in keep if str(k or "").strip()}

    def add(value, kind: str, source: str, check: bool = True) -> None:
        v = str(value or "").strip().strip("`'\"")
        if v and (not check or distinctive(v)) and v.lower() not in out and (kind == "TERM" or v.lower() not in kept):
            out[v.lower()] = Term(v, kind, source)

    for t in confidential:
        add(t, "TERM", "your profile: confidential terms", check=False)
    for a in own_addresses:
        add(a, "ADDRESS", "your components' addresses", check=False)
    for c in components:
        add(c.get("id"), "NAME", "your components")
        add(c.get("name"), "NAME", "your components")
    if facts is not None:
        for h in getattr(facts, "hosts", {}) or {}:
            if internal_host(h) and not known_host(h) and h.lower() != "localhost":
                add(h, "HOST", "hosts in your files", check=False)
        for s in getattr(facts, "services", {}) or {}:
            add(s, "HOST", "services in your files")
        for e in getattr(facts, "env_vars", {}) or {}:
            add(e, "NAME", "settings in your files")
    for c in controls:
        for st in c.get("steps") or []:
            for field, kind in (("as", "ACCOUNT"), ("where", "HOST")):
                for tok in IDENT.findall(str(st.get(field) or "")):
                    # a public host name or a version, region or file name is not an internal name
                    if not (NOT_A_NAME.fullmatch(tok) or known_host(tok) or ("." in tok and not internal_host(tok))):
                        add(tok, kind, f"your response controls ({'as whom' if field == 'as' else 'where'} a step runs)")
    for p in paths:
        add(p, "FILE", "your files", check=False)
    return sorted(out.values(), key=lambda t: (-len(t.value), t.value.lower()))


# ------------------------------------------------------------------ the engine
class Pseudonymizer(Protocol):
    """Replaces what is internal in some texts. ``texts`` maps where a text is to the text; ``kinds`` are the kinds
    to replace; ``keep`` the values (lower case) the team shares on purpose, never a secret or a confidential term.
    The answer is the texts with placeholders, and what was replaced:
    [{"placeholder", "type", "value", "source", "where": [...]}]; a value removed without a copy is listed by its
    marker (``[[SECRET]]``), with what happened to it as its value. ``note``: who replaced, for the preview;
    ``warning``: what the engine did not check (names, for example, when name detection is unavailable), else
    ""."""

    name: str
    note: str
    warning: str

    def apply(self, texts: dict[str, str], terms: list[Term], kinds: frozenset[str],
              keep: frozenset[str] = frozenset()) -> tuple[dict[str, str], list[dict]]:
        ...


class DisclosureRefused(RuntimeError):
    """Preparation failed before anything could leave. Only the owner reads the optional diagnostic detail."""

    def __init__(self, message: str, detail: str | None = None) -> None:
        super().__init__(message)
        self.detail = detail

    def said_to(self, owner: bool) -> str:
        """Show the diagnostic detail to the owner when it is available."""
        return f"{self} {self.detail}" if owner and self.detail else str(self)

    def logged(self) -> str:
        return f"{self} {self.detail}" if self.detail else str(self)


def route_regex(p: re.Pattern) -> str:
    """A pattern as the route takes it: the group that holds the value named ``value``, flags inline."""
    rx = p.pattern.replace("(?P<v>", "(?P<value>")
    return f"(?i){rx}" if p.flags & re.I and not rx.startswith("(?i)") else rx


def patterns(kinds: frozenset[str], paths: Iterable[str] = ()) -> list[dict]:
    """The patterns that find values in a draft. ``paths``: the stored files, which decide what names a file."""
    out = [{"type": "SECRET", "regex": route_regex(p)} for p in SECRETS] if "SECRET" in kinds else []
    out += [{"type": kind, "regex": route_regex(p)} for p, kind, _source in FOUND if kind in kinds]
    ref = stored_file_ref(paths) if "FILE" in kinds else None
    if ref is not None:
        out.append({"type": "FILE", "regex": route_regex(ref)})
    return out


def categories(kinds: frozenset[str]) -> dict[str, str]:
    """The mode of each of Orrery's kinds under a TLP that replaces ``kinds``."""
    modes = {kind: "replace" if kind in kinds else "keep" for kind in KINDS}
    modes["SECRET"] = "mask"
    return modes


def replacement_source(category: str, value: str, terms: dict[str, Term], provider: str) -> str:
    """Where Orrery found a value the provider replaced: the organization's term, or the pattern that finds it."""
    term = terms.get(value.lower())
    if term is not None:
        return term.source
    for p, kind, source in FOUND:
        if kind == category and p.search(value):
            return source
    if category == "FILE" and FILE_REF.search(value):
        return FILE_FOUND
    return f"found by {provider}"


def placeholder_counters(texts: dict[str, str]) -> dict[str, int]:
    """The highest number of each type already placed in the texts, so new placeholders never repeat one."""
    out: dict[str, int] = {}
    for text in texts.values():
        for m in re.finditer(r"\[\[([A-Z0-9_]+):(\d+)\]\]", text):
            out[m.group(1)] = max(out.get(m.group(1), 0), int(m.group(2)))
    return out


MAX_TERMS = 5000  # applicable terms sent in one request
MAX_TERM_LENGTH = 1000  # characters of one term
MAX_KEPT = 1000  # kept values sent in one request


def refusal_reason(error: Exception) -> str:
    """Why the port refused, in its own words: its reason, else its status and message, else what was raised."""
    reason = getattr(error, "reason", None)
    if reason:
        return str(reason)
    status, message = getattr(error, "status", None), getattr(error, "message", None)
    if status is not None and message:
        return f"{status}: {message}"
    return str(message or error or "")


class PortPseudonymizer:
    """``Pseudonymizer`` through a backend's Disclosure port: the local trial's or the platform's, both prepared by
    ``backend.prepare_disclosure(who, request)`` as ``who`` (the actor acting for the organization, or a function
    giving it). The platform applies the organization's dictionaries. The preview shows the provider's name
    and notice. If preparation fails, ``DisclosureRefused`` reports the reason."""

    def __init__(self, backend, who) -> None:
        info = backend.ports.disclosure.describe()
        self.backend = backend
        self.who = who
        self.name = info.name
        self.note = info.note
        self.warning = ""

    def _refused(self, reason: str):
        head = self.name[:1].upper() + self.name[1:]
        return DisclosureRefused(f"{head} could not prepare what would be shared, so nothing is shared. "
                                 "Prepare it again.", str(reason or "")[:400] or None)

    def apply(self, texts: dict[str, str], terms: list[Term], kinds: frozenset[str],
              keep: frozenset[str] = frozenset()) -> tuple[dict[str, str], list[dict]]:
        from agent_backend_switch.ports.disclosure import DisclosureRequest, Pattern
        from agent_backend_switch.ports.disclosure import Term as PortTerm

        texts = {where: str(text or "") for where, text in texts.items()}
        everything = "\n".join(texts.values()).lower()
        wanted = [t for t in terms if t.type in kinds and len(t.value) <= MAX_TERM_LENGTH
                  and t.value.lower() in everything][:MAX_TERMS]
        by_value = {t.value.lower(): t for t in wanted}
        counters = placeholder_counters(texts)
        try:
            actor = self.who() if callable(self.who) else self.who
            got = self.backend.prepare_disclosure(actor, DisclosureRequest(
                texts=texts, modes=categories(kinds), default_mode="keep",
                patterns=tuple(Pattern(p["type"], p["regex"])
                               for p in patterns(kinds, [t.value for t in terms if t.type == "FILE"])),
                terms=tuple(PortTerm(t.value, t.type) for t in wanted), keep=frozenset(sorted(keep)[:MAX_KEPT]),
                mapping={"version": 1, "format": PLACEHOLDER, "entries": [], "counters": counters} if counters else None,
                settings_terms=not self.backend.trial))
        except Exception as e:  # whatever failed, nothing leaves: one refusal, the reason only as its detail
            raise self._refused(refusal_reason(e)) from e
        out = got.texts if isinstance(got.texts, dict) else {}
        missing = [where for where in texts if not isinstance(out.get(where), str)]
        if missing:  # a text not given back is never published as written in its place
            raise self._refused(f"its answer left out {len(missing)} of the texts")
        self.warning = str(got.notice or "")
        replaced: dict[str, dict] = {}
        for r in got.replacements:
            found = replacement_source(r["category"], r["original"], by_value, self.name)
            rep = replaced.setdefault(r["placeholder"], {
                "placeholder": r["placeholder"], "type": r["category"], "value": r["original"],
                "source": found, "where": []})
            rep["where"] += [w for w in r.get("texts") or [] if w not in rep["where"]]
        masked = []
        for m in got.masked:
            n = int(m.get("count") or 0)
            # The preview offers to keep named replacements, while masked values have no copy.
            masked.append({"placeholder": m["marker"], "type": "SECRET",
                           "value": f"removed ({n} time{'s' if n != 1 else ''}); no copy is kept",
                           "source": f"removed by {self.name}", "where": list(m.get("texts") or [])})
        return {where: out[where] for where in texts}, [*replaced.values(), *masked]


def engine_for(backend, who) -> Pseudonymizer:
    """Prepare shares with the selected backend as the actor for the organization."""
    from agent_backend_switch.ports import NotAvailable

    if backend.trial:
        if who is None:
            raise DisclosureRefused("Choose a local organization before preparing what to share.")
        closed = "The trial's provider is not open, so nothing is shared. Start Orrery again."
    else:
        if not who:
            raise DisclosureRefused("nothing is shared for no organization: act for the organization that shares it")
        closed = f"{backend.platform_name}'s disclosure provider is unavailable. Prepare the share again once it answers."
    try:
        ports = backend.ports if backend.trial else backend.disclosure_ports(who)
    except NotAvailable as e:
        raise DisclosureRefused(closed) from e
    except Exception as e:  # the adapter refused to open
        raise DisclosureRefused(closed, refusal_reason(e)[:400] or None) from e
    if ports is None:
        raise DisclosureRefused(closed)
    return PortPseudonymizer(backend, who)


# ------------------------------------------------------------------ what a draft or a result shares
SHARE_FIELDS = ("title", "summary", "scope", "impact", "what_stopped_it", "remedy")
FINDING_FIELDS = ("title", "summary", "scope", "impact", "remedy")


def _flat(obj, prefix: str = "") -> Iterable[tuple[str, str]]:
    if isinstance(obj, str):
        yield prefix, obj
    elif isinstance(obj, dict):
        for k, v in obj.items():
            if k not in ("sha256", "type", "valid_until"):
                yield from _flat(v, f"{prefix}.{k}" if prefix else k)
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            yield from _flat(v, f"{prefix}[{i}]")


def _put(obj, path: str, value: str):
    keys = re.findall(r"[^.\[\]]+|\[\d+\]", path)
    cur = obj
    for k in keys[:-1]:
        cur = cur[int(k[1:-1])] if k.startswith("[") else cur[k]
    last = keys[-1]
    if last.startswith("["):
        cur[int(last[1:-1])] = value
    else:
        cur[last] = value


def share_view(d: dict, commitments: list[dict]) -> dict:
    """The parts of a share draft that are published (``share.report_item``, ``first_line._publish_share``)."""
    view = {k: str(d.get(k) or "") for k in SHARE_FIELDS}
    view["indicators"] = [{"type": str(i.get("type") or ""), "value": str(i.get("value") or ""), "note": str(i.get("note") or "")}
                          for i in d.get("indicators") or [] if isinstance(i, dict)]
    view["share"] = [{"what": str(x.get("what") or ""), "answers": str(x.get("answers") or "")}
                     for x in d.get("share") or [] if isinstance(x, dict)]
    view["commitments"] = [{"path": str(c.get("path") or ""), "sha256": str(c.get("sha256") or "")} for c in commitments]
    return view


def outgoing(view: dict, terms: list[Term], tlp, engine: Pseudonymizer, keep=(), prepare_as=None) -> dict:
    """``view`` as the engine prepares it under ``tlp``, what was
    replaced, and a digest of the result (what the team approves is what is published). ``keep``: values the team
    shares on purpose. ``prepare_as``: a less restricted TLP whose replacements apply instead, for a text that will
    reach those readers later as written (an advisory held under an embargo, released to every member as GREEN). When
    the engine cannot prepare it, it raises and nothing leaves."""
    level = TLP.level(tlp)
    prepared = TLP.level(prepare_as) if prepare_as else level
    kinds = replaced_kinds(prepared) | replaced_kinds(level)
    terms = list(terms)
    if "FILE" in kinds:  # a cited file is replaced as a whole, wherever it is named
        known = {t.value.lower() for t in terms}
        terms += [Term(c["path"], "FILE", "your files") for c in view.get("commitments") or []
                  if c.get("path") and c["path"].lower() not in known and not PLACED.fullmatch(c["path"])]
    out = json.loads(json.dumps(view))
    texts = dict(_flat(out))
    keep = frozenset(str(k).strip().lower() for k in keep if str(k or "").strip())
    replaced, reps = engine.apply(texts, sorted(terms, key=lambda t: -len(t.value)), kinds, keep)
    for where, text in replaced.items():
        _put(out, where, text)
    return {"tlp": level, "prepared_as": prepared, "view": out, "replacements": reps, "kinds": sorted(kinds),
            "engine": engine.name, "note": engine.note, **({"warning": engine.warning} if engine.warning else {}),
            "digest": hashlib.sha256(json.dumps([level, prepared, out], sort_keys=True).encode()).hexdigest()}


def finding_view(f: dict) -> dict:
    """The parts of a provider's result that are published, for ``outgoing``."""
    view = {k: str(f.get(k) or "") for k in FINDING_FIELDS}
    view["evidence"] = [str(e) for e in f.get("evidence") or []]
    if isinstance(f.get("bound"), dict):
        view["bound"] = {k: str(f["bound"].get(k) or "") for k in ("value", "method", "inputs")}
    disc = f.get("disclosure") or {}
    view["share"] = [{"what": str(x.get("what") or ""), "answers": str(x.get("answers") or "")} for x in disc.get("share") or []
                     if isinstance(x, dict)]
    view["commitments"] = [{"path": str(c.get("path") or ""), "sha256": str(c.get("sha256") or "")}
                           for c in disc.get("commitments") or [] if isinstance(c, dict)]
    return view


def apply_to_finding(f: dict, out: dict) -> dict:
    """The result ``f`` with the replaced parts of ``out`` (``outgoing`` of its ``finding_view``)."""
    v = out["view"]
    g = {**f, **{k: v[k] for k in FINDING_FIELDS}, "evidence": v["evidence"]}
    if "bound" in v:
        g["bound"] = {**f["bound"], **v["bound"]}
    if "disclosure" in f:
        g["disclosure"] = {**f["disclosure"], "share": v["share"], "commitments": v["commitments"]}
    return g
