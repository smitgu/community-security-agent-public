"""Mechanical extraction of the user's situation from uploaded files.

Everything here is parsed, not guessed: package manifests and lockfiles,
CycloneDX SBOM components (by their package URL) and services, addresses with
their line numbers, Solidity imports, container exposure, environment variable
names and external hosts. The Orrery agent reads these facts through its
``inventory`` tool, but it can only add facts as ``quoted`` or ``inferred``.

Packages are matched against advisories by ecosystem, name and version (``match``,
``tools.advisories``): npm (``package.json`` with ``package-lock.json``), PyPI
(``requirements.txt``), Go (``go.mod``), crates.io (``Cargo.toml``), and an SBOM's
components of those ecosystems, named by ``purl``. An SBOM component that cannot be
matched that way (no package URL, no version, another ecosystem) is listed as such
(``sbom_unmatched``), never dropped unsaid; so is a manifest, lockfile or Compose file
that cannot be parsed (``unparsed``): its packages and containers are then neither
listed nor matched, and the inventory says which file it was and why.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import PurePosixPath
from urllib.parse import unquote

import yaml

from . import versions
from .model import Evidence, PackageRef

ADDRESS = re.compile(r"0x[0-9a-fA-F]{40}(?![0-9a-fA-F])")
URL = re.compile(r"https?://[A-Za-z0-9.-]+(?::\d+)?(?:/[^\s\"'`)<>]*)?")
SOL_IMPORT = re.compile(r'^\s*import\s+(?:\{[^}]*\}\s+from\s+)?["\']([^"\']+)["\']', re.M)
TEXT_EXT = {
    ".ts", ".tsx", ".js", ".mjs", ".cjs", ".json", ".sol", ".py", ".go", ".rs", ".toml", ".yaml", ".yml",
    ".md", ".txt", ".env", ".example", ".cfg", ".ini", ".sh", ".tf", ".hcl", ".java", ".kt", ".rb", ".lock",
}


def is_text_path(path: str) -> bool:
    p = PurePosixPath(path)
    return p.suffix.lower() in TEXT_EXT or p.name in ("Dockerfile", "Makefile") or p.name.startswith(".env")


@dataclass
class Hit:
    file: str
    line: int
    text: str

    def evidence(self, origin="mechanical") -> Evidence:
        return Evidence(kind="file", ref=f"{self.file}:{self.line}", excerpt=self.text.strip()[:240], origin=origin)


@dataclass
class MechanicalFacts:
    packages: list[PackageRef] = field(default_factory=list)
    addresses: dict[str, list[Hit]] = field(default_factory=dict)
    hosts: dict[str, list[Hit]] = field(default_factory=dict)
    sol_imports: dict[str, list[Hit]] = field(default_factory=dict)  # module basename -> hits
    env_vars: dict[str, Hit] = field(default_factory=dict)
    services: dict[str, dict] = field(default_factory=dict)  # compose services
    sbom_services: list[dict] = field(default_factory=list)
    sbom_unknown: list[str] = field(default_factory=list)
    sbom_unmatched: list[dict] = field(default_factory=list)  # components no advisory can be matched to, and why
    unparsed: list[dict] = field(default_factory=list)  # manifests, lockfiles and Compose files not parsed, and why
    install_practices: list[dict] = field(default_factory=list)  # Dockerfile install steps


# a package URL's type -> the ecosystem its packages are matched in (OSV's names, as the lockfiles give them)
PURL_ECOSYSTEM = {"npm": "npm", "pypi": "PyPI", "golang": "Go", "cargo": "crates.io"}


def _kind(doc) -> str:
    """What a parsed JSON or YAML document is, when it is not the object (mapping) a manifest is."""
    return {list: "an array", str: "a string", int: "a number", float: "a number", bool: "a boolean",
            type(None): "null"}.get(type(doc), type(doc).__name__)


def json_object(text: str) -> tuple[dict | None, str | None]:
    """A JSON document that should be an object: (it, None), or (None, why it is not one)."""
    try:
        doc = json.loads(text)
    except ValueError as e:
        return None, f"not JSON: {e}"[:200]
    if not isinstance(doc, dict):
        return None, f"not a JSON object ({_kind(doc)})"
    return doc, None


def _lock_versions(lock: dict) -> dict[str, str]:
    """An npm lockfile's installed version of each package (lockfile v2/v3 ``packages``, v1 ``dependencies``)."""
    vers = {k.split("node_modules/")[-1]: v.get("version") for k, v in (lock.get("packages") or {}).items()
            if k.startswith("node_modules/")}
    for k, v in (lock.get("dependencies") or {}).items():
        vers.setdefault(k, v.get("version"))
    return {k: v for k, v in vers.items() if v}


def is_sbom(path: str) -> bool:
    """A CycloneDX SBOM in JSON, by its name."""
    name = PurePosixPath(path).name
    return name.endswith(".cdx.json") or name == "bom.json"


def purl(p: str) -> tuple[str, str, str | None] | None:
    """(type, name, version) of a package URL ``pkg:type/namespace/name@version?qualifiers#subpath``, the name as its
    ecosystem writes it (npm ``@scope/name``, a Go module path), percent-decoded; None when it is not one."""
    if not isinstance(p, str) or not p.startswith("pkg:"):
        return None
    rest = p[4:].split("#", 1)[0].split("?", 1)[0].strip("/")
    kind, _, path = rest.partition("/")
    version = None
    if "@" in path.rsplit("/", 1)[-1]:
        path, _, version = path.rpartition("@")
        version = unquote(version) or None
    parts = [unquote(x) for x in path.split("/") if x]
    if not kind or not parts:
        return None
    return kind.lower(), "/".join(parts), version


def _sbom_components(bom: dict) -> list[dict]:
    """Every component an SBOM lists, nested ones included (not the subject in ``metadata.component``)."""
    out, todo = [], list(bom.get("components") or [])
    while todo:
        c = todo.pop(0)
        if isinstance(c, dict):
            out.append(c)
            todo.extend(c.get("components") or [])
    return out


def sbom_packages(bom: dict, path: str) -> tuple[list[PackageRef], list[dict]]:
    """An SBOM's components as packages to match (by purl: ecosystem, name, version, as installed), and the
    components that cannot be matched, each with why."""
    pkgs: dict[tuple, PackageRef] = {}
    unmatched = []
    for c in _sbom_components(bom):
        what = str(c.get("bom-ref") or c.get("purl") or c.get("name") or "?")
        p = purl(c.get("purl") or "")
        if p is None:
            unmatched.append({"component": what, "file": path, "why": "no package URL (purl)"})
            continue
        kind, name, version = p
        eco = PURL_ECOSYSTEM.get(kind)
        version = version or (str(c["version"]) if c.get("version") else None)
        if eco is None:
            unmatched.append({"component": what, "file": path, "why": f"pkg:{kind} is not an ecosystem Orrery matches"})
        elif not version:
            unmatched.append({"component": what, "file": path, "why": "no version"})
        else:
            version = version[1:] if eco == "Go" and version.startswith("v") else version
            pkgs.setdefault((eco, name, version), PackageRef(eco, name, version, version, True, path))
    return list(pkgs.values()), unmatched


class CodeIndex:
    """Line-oriented search over the uploaded text files."""

    def __init__(self, files: dict[str, str]):
        self.files = {p: t for p, t in files.items() if is_text_path(p)}

    def search(self, pattern: str | re.Pattern, paths: list[str] | None = None, limit: int = 50) -> list[Hit]:
        rx = re.compile(pattern) if isinstance(pattern, str) else pattern
        out: list[Hit] = []
        for path, text in self.files.items():
            if paths and not any(path == p or path.startswith(p.rstrip("/") + "/") for p in paths):
                continue
            for i, line in enumerate(text.splitlines(), 1):
                if rx.search(line):
                    out.append(Hit(path, i, line))
                    if len(out) >= limit:
                        return out
        return out

    def contains(self, path: str, quote: str) -> int | None:
        """Line number where `quote` occurs (whitespace-insensitive), else None."""
        text = self.files.get(path)
        if text is None or not quote.strip():
            return None
        norm = lambda s: re.sub(r"\s+", " ", s).strip().lower()
        q = norm(quote)[:300]
        if q not in norm(text):
            return None
        for i, line in enumerate(text.splitlines(), 1):
            if norm(line) and norm(line)[:60] in q or q[:60] in norm(line):
                return i
        return 1


def _lines(text: str):
    return enumerate(text.splitlines(), 1)


def extract(files: dict[str, str]) -> MechanicalFacts:
    f = MechanicalFacts()
    text_files = {p: t for p, t in files.items() if is_text_path(p)}
    locks: dict[str, dict[str, str]] = {}  # dir -> {name: version}
    for path, text in text_files.items():
        name = PurePosixPath(path).name
        d = str(PurePosixPath(path).parent)
        if name == "package-lock.json":
            lock, why = json_object(text)
            if lock is not None:
                try:
                    locks[d] = _lock_versions(lock)
                except (AttributeError, TypeError) as e:  # an entry that is not an object
                    why = f"not an npm lockfile: {e}"[:200]
            if why:
                f.unparsed.append({"file": path, "why": why})
    for path, text in text_files.items():
        p = PurePosixPath(path)
        d = str(p.parent)
        # ---- packages
        if p.name == "package.json":
            pj, why = json_object(text)
            if why:
                f.unparsed.append({"file": path, "why": why})
            for section in ("dependencies", "devDependencies", "peerDependencies"):
                deps = (pj or {}).get(section) or {}
                if not isinstance(deps, dict):
                    f.unparsed.append({"file": path, "why": f"{section} is not a JSON object"})
                    continue
                for name, spec in deps.items():
                    if not isinstance(spec, str):
                        f.unparsed.append({"file": path, "why": f"{section}.{name}: its version is not a string"})
                        continue
                    locked = locks.get(d, {}).get(name)
                    exact = spec.lstrip("=") if versions.is_exact(spec) else None
                    f.packages.append(PackageRef("npm", name, locked or exact, spec, bool(locked), path))
        elif p.name == "requirements.txt":
            for _, line in _lines(text):
                m = re.match(r"\s*([A-Za-z0-9_.\-\[\]]+)\s*(==|>=|~=)?\s*([0-9][^\s;#]*)?", line)
                if m and m.group(1) and not line.strip().startswith("#"):
                    pin = m.group(3) if m.group(2) == "==" else None
                    f.packages.append(PackageRef("PyPI", m.group(1).split("[")[0], pin, (m.group(2) or "") + (m.group(3) or ""), pin is not None, path))
        elif p.name == "go.mod":
            for _, line in _lines(text):
                m = re.match(r"\s*(?:require\s+)?([a-z0-9.\-]+\.[a-z]+/[^\s]+)\s+(v[0-9][^\s]*)", line)
                if m:
                    f.packages.append(PackageRef("Go", m.group(1), m.group(2).lstrip("v"), m.group(2), True, path))
        elif p.name == "Cargo.toml":
            sec = ""
            for _, line in _lines(text):
                if line.strip().startswith("["):
                    sec = line.strip()
                elif sec == "[dependencies]":
                    m = re.match(r'\s*([A-Za-z0-9_\-]+)\s*=\s*"([^"]+)"', line)
                    if m:
                        f.packages.append(PackageRef("crates.io", m.group(1), None, m.group(2), False, path))
        elif is_sbom(path):
            bom, why = json_object(text)
            if why:
                f.sbom_unmatched.append({"component": "(the whole SBOM)", "file": path, "why": why})
            if bom is not None:
                pkgs, unmatched = sbom_packages(bom, path)
                f.packages.extend(pkgs)
                f.sbom_unmatched.extend(unmatched)
                for s in bom.get("services") or []:
                    if isinstance(s, dict):
                        f.sbom_services.append({**s, "_file": path})
                for c in bom.get("compositions") or []:
                    if isinstance(c, dict) and c.get("aggregate") in ("unknown", "incomplete"):
                        for ref in (c.get("assemblies") or []) + (c.get("dependencies") or []):
                            f.sbom_unknown.append(str(ref))
        # ---- compose
        if p.name in ("docker-compose.yml", "docker-compose.yaml", "compose.yaml", "compose.yml"):
            try:
                comp = yaml.safe_load(text)
            except yaml.YAMLError as e:
                f.unparsed.append({"file": path, "why": f"not YAML: {e}"[:200]})
                comp = None
            if comp is not None and not isinstance(comp, dict):
                f.unparsed.append({"file": path, "why": f"not a YAML mapping ({_kind(comp)})"})
            elif comp:
                _compose_services(comp, text, path, f)
        # ---- Dockerfile install practice
        if p.name == "Dockerfile":
            copies_lock = bool(re.search(r"COPY[^\n]*(package-lock\.json|yarn\.lock|pnpm-lock\.yaml)", text))
            for i, line in _lines(text):
                if re.search(r"\bRUN\b.*\b(npm (install|i)\b|yarn install|pnpm install|npm ci)", line):
                    f.install_practices.append({
                        "file": path, "line": i, "text": line.strip(),
                        "reproducible": ("npm ci" in line or "--frozen-lockfile" in line) and copies_lock,
                        "copies_lock": copies_lock,
                    })
        # ---- env
        if p.name.startswith(".env"):
            for i, line in _lines(text):
                m = re.match(r"\s*([A-Z][A-Z0-9_]+)\s*=\s*(.*)", line)
                if m:
                    f.env_vars[m.group(1)] = Hit(path, i, line)
        # ---- addresses, hosts, imports
        for i, line in _lines(text):
            for a in ADDRESS.findall(line):
                f.addresses.setdefault(a.lower(), []).append(Hit(path, i, line))
            for u in URL.findall(line):
                host = re.sub(r"^https?://", "", u).split("/")[0].split(":")[0].lower()
                f.hosts.setdefault(host, []).append(Hit(path, i, line))
        if p.suffix == ".sol":
            for m in SOL_IMPORT.finditer(text):
                mod = PurePosixPath(m.group(1)).stem
                line = text[: m.start()].count("\n") + 1
                f.sol_imports.setdefault(mod, []).append(Hit(path, line, m.group(0).strip()))
    return f


def _compose_services(comp: dict, text: str, path: str, f: MechanicalFacts) -> None:
    """A Compose file's services: image, build, published ports, networks (internal only or not) and command."""
    try:
        nets = comp.get("networks") or {}
        for sname, s in (comp.get("services") or {}).items():
            s = s or {}
            snets = s.get("networks") or []
            if isinstance(snets, dict):
                snets = list(snets)
            cmd = s.get("command") or ""
            if isinstance(cmd, list):
                cmd = " ".join(map(str, cmd))
            line = next((i for i, ln in _lines(text) if re.match(rf"\s{{2}}{re.escape(sname)}:\s*$", ln)), 1)
            f.services[sname] = {
                "file": path,
                "line": line,
                "image": s.get("image"),
                "build": s.get("build"),
                "ports": [str(x) for x in s.get("ports") or []],
                "networks": snets,
                "internal_only": bool(snets) and all((nets.get(n) or {}).get("internal") for n in snets),
                "command": cmd,
            }
    except (AttributeError, TypeError) as e:  # a service or network that is not a mapping
        f.unparsed.append({"file": path, "why": f"not a Compose file: {e}"[:200]})


# ---------------------------------------------------------------- components
