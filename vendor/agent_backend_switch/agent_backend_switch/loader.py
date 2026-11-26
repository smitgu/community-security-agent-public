"""Verify, copy and load versioned adapters without installing them."""
from __future__ import annotations

import builtins
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
import errno
import hashlib
import importlib
import importlib.abc
import importlib.util
import io
import keyword
from pathlib import Path, PurePosixPath
import re
import shutil
import stat
import sys
import tempfile
import threading
from types import MappingProxyType, ModuleType
import zipfile

from . import API_VERSION, PORT_MAJORS
from .ports import NotAvailable, Principal

_DIGEST_PREFIX = b"adapter-folder-v1\0"
_IGNORED_SUFFIXES = frozenset({".pyc", ".pyo"})
_LOCK = threading.RLock()


class AdapterRefused(RuntimeError):
    def __init__(self, reason: str):
        self.reason = reason
        super().__init__(reason)


def _object(value, key):
    if not isinstance(value, Mapping):
        raise AdapterRefused(f"The handoff's {key} must be an object.")
    return value


def _required(value, key, prefix=""):
    if key not in value:
        raise AdapterRefused(f"The handoff is missing {prefix}{key}.")
    return value[key]


def _text(value, key):
    if not isinstance(value, str) or not value.strip():
        raise AdapterRefused(f"The handoff's {key} must be a nonempty string.")
    return value


def _checksum(value, key):
    if not isinstance(value, str) or not re.fullmatch(r"[A-Fa-f0-9]{64}", value):
        raise AdapterRefused(f"The handoff's {key} must be a SHA-256 hexadecimal digest.")
    return value.lower()


def _serves(value):
    value = _object(value, "adapter.serves")
    declared = _object(_required(value, "ports", "adapter.serves."), "adapter.serves.ports")
    ports = {}
    for name, majors in declared.items():
        if name not in PORT_MAJORS or not isinstance(majors, (list, tuple)) or not majors:
            raise AdapterRefused(f"The adapter's serves.ports declaration for {name!r} is invalid.")
        if any(type(major) is not int or major < 1 for major in majors):
            raise AdapterRefused(f"The adapter's {name} port majors must be positive integers.")
        ports[name] = tuple(majors)
    version = _required(value, "api", "adapter.serves.")
    if type(version) is not int or version < 1:
        raise AdapterRefused("The adapter's serves.api must be a positive integer.")
    extensions = _required(value, "extensions", "adapter.serves.")
    if not isinstance(extensions, (list, tuple)) or any(
            not isinstance(name, str) or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]*", name) for name in extensions):
        raise AdapterRefused("The adapter's serves.extensions must contain internal names.")
    return MappingProxyType({"ports": MappingProxyType(ports), "api": version, "extensions": tuple(extensions)})


@dataclass(frozen=True)
class Handoff:
    platform: Mapping
    adapter: Mapping
    gateway_url: str
    issuer: str
    platform_client_id: str
    handoff: int = 1

    @classmethod
    def parse(cls, document: dict) -> Handoff:
        document = _object(document, "document")
        version = _required(document, "handoff")
        if type(version) is not int or version != 1:
            raise AdapterRefused("This app needs handoff version 1.")
        platform = _object(_required(document, "platform"), "platform")
        platform = {key: _text(_required(platform, key, "platform."), f"platform.{key}")
                    for key in ("name", "version", "program")}
        source = _object(_required(document, "adapter"), "adapter")
        adapter = {key: _text(_required(source, key, "adapter."), f"adapter.{key}")
                   for key in ("entry", "version")}
        module, separator, function = adapter["entry"].partition(":")
        if (separator != ":" or not function.isidentifier() or keyword.iskeyword(function)
                or any(not part.isidentifier() or keyword.iskeyword(part) for part in module.split("."))):
            raise AdapterRefused("The handoff's adapter.entry must be module:function.")
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9.+_-]*", adapter["version"]):
            raise AdapterRefused("The handoff's adapter.version is not a portable version name.")
        adapter["sha256"] = _checksum(_required(source, "sha256", "adapter."), "adapter.sha256")
        adapter["serves"] = _serves(_required(source, "serves", "adapter."))
        if ("folder" in source) == ("wheel" in source):
            raise AdapterRefused("The handoff's adapter needs exactly one folder or wheel source.")
        if "folder" in source:
            adapter["folder"] = _text(source["folder"], "adapter.folder")
        else:
            wheel = _object(source["wheel"], "adapter.wheel")
            adapter["wheel"] = MappingProxyType({
                "path": _text(_required(wheel, "path", "adapter.wheel."), "adapter.wheel.path"),
                "sha256": _checksum(_required(wheel, "sha256", "adapter.wheel."), "adapter.wheel.sha256"),
            })
        connection = {key: _text(_required(document, key), key)
                      for key in ("gateway_url", "issuer", "platform_client_id")}
        return cls(MappingProxyType(platform), MappingProxyType(adapter), **connection)


@dataclass(frozen=True)
class AdapterApi:
    version: int
    port_majors: Mapping[str, int]
    TaskClient: type
    Oidc: type
    outcomes: ModuleType
    ports: ModuleType
    standing: Callable[[str, str], str | None] | None
    service: Callable[[str], Principal]
    app_name: str

    def __post_init__(self):
        if (type(self.version) is not int or self.version < 1 or not isinstance(self.port_majors, Mapping)
                or any(type(major) is not int or major < 1 for major in self.port_majors.values())):
            raise AdapterRefused("The app's AdapterApi must use positive integer versions and port majors.")
        if not callable(self.service):
            raise AdapterRefused("The app must supply its own service principal function.")
        if self.standing is not None and not callable(self.standing):
            raise AdapterRefused("The app's standing hook must be callable or None.")
        if not isinstance(self.app_name, str) or not self.app_name.strip():
            raise AdapterRefused("The app must supply its own name.")


@dataclass(frozen=True)
class Attached:
    gateway_version: str
    identity: object | None
    records: object | None
    knowledge: object | None
    disclosure: object | None
    models: object | None
    health: Callable[[], dict]
    extensions: frozenset[str]


def _generated(relative):
    return "__pycache__" in relative.parts or relative.suffix.lower() in _IGNORED_SUFFIXES


def _linked(path):
    return path.is_symlink() or path.is_junction()


def _files(folder):
    folder = Path(folder)
    if _linked(folder) or not folder.is_dir():
        raise AdapterRefused("The adapter folder must be an ordinary directory.")
    files = {}
    for path in folder.rglob("*"):
        relative = path.relative_to(folder)
        if _generated(relative):
            continue
        if _linked(path):
            raise AdapterRefused("The adapter folder must not contain links.")
        if path.is_file():
            files[relative.as_posix()] = path.read_bytes()
        elif not path.is_dir():
            raise AdapterRefused("The adapter folder contains a non-regular file.")
    return files


def _digest(files):
    digest = hashlib.sha256(_DIGEST_PREFIX)
    for relative in sorted(files, key=lambda name: name.encode("utf-8")):
        name, content = relative.encode("utf-8"), files[relative]
        digest.update(len(name).to_bytes(8, "big"))
        digest.update(name)
        digest.update(len(content).to_bytes(8, "big"))
        digest.update(content)
    return digest.hexdigest()


def digest_folder(folder: Path) -> str:
    """Hash sorted UTF-8 relative paths and file bytes with length framing; ignore bytecode."""
    try:
        return _digest(_files(folder))
    except OSError as exc:
        raise AdapterRefused(f"The adapter folder cannot be read: {exc}") from exc


def _compatible(handoff, serves):
    prefix = f"{handoff.platform['name']}'s adapter {handoff.adapter['version']}"
    if serves["api"] != API_VERSION:
        raise AdapterRefused(f"{prefix} needs api {serves['api']}, and this app has {API_VERSION}.")
    for name, majors in serves["ports"].items():
        needed = PORT_MAJORS[name]
        if needed not in majors:
            raise AdapterRefused(f"{prefix} serves the {name} port's majors {list(majors)}, and this app needs {needed}: "
                                 f"update this app or {handoff.platform['name']} so they match.")


def _wheel_files(wheel, package):
    data = Path(wheel["path"]).read_bytes()
    if hashlib.sha256(data).hexdigest() != wheel["sha256"]:
        raise AdapterRefused("The adapter wheel does not match its wheel-byte hash.")
    files, seen = {}, set()
    devices = {"con", "prn", "aux", "nul"} | {f"{prefix}{number}" for prefix in ("com", "lpt") for number in range(1, 10)}
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        members = []
        for info in archive.infolist():
            name = info.filename.rstrip("/")
            parts = name.split("/")
            mode = stat.S_IFMT(info.external_attr >> 16)
            if (not name or "\\" in name or any(part in ("", ".", "..") for part in parts)
                    or any(re.search(r'[<>:"|?*]', part) or part.endswith((".", " "))
                           or part.split(".", 1)[0].casefold() in devices for part in parts)
                    or mode not in (0, stat.S_IFREG, stat.S_IFDIR)):
                raise AdapterRefused("The adapter wheel contains an unsafe member path or link.")
            normalized = name.casefold()
            if normalized in seen:
                raise AdapterRefused("The adapter wheel contains duplicate or case-colliding members.")
            seen.add(normalized)
            members.append((info, parts))
        for info, parts in members:
            if len(parts) > 1 and parts[0] == package and not info.is_dir():
                relative = PurePosixPath(*parts[1:])
                if not _generated(relative):
                    files[relative.as_posix()] = archive.read(info)
    return files


def _copy_files(files, cache, target):
    stage = Path(tempfile.mkdtemp(prefix=f".{target.name}.", dir=cache))
    try:
        for relative, content in files.items():
            path = stage / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)
        if _digest(_files(stage)) != _digest(files):
            raise AdapterRefused("The adapter's copy changed while it was being written.")
        try:
            stage.rename(target)
        except OSError as exc:
            if exc.errno not in (errno.EEXIST, errno.ENOTEMPTY) or not (target.exists() or _linked(target)):
                raise
            # A concurrent publisher won; load_adapter still verifies its complete pinned digest.
    finally:
        if stage.exists():
            resolved = stage.resolve()
            if resolved.parent != cache or not resolved.is_relative_to(cache):
                raise AdapterRefused("The adapter staging directory leaves its cache.")
            shutil.rmtree(stage)


class _SourceLoader(importlib.abc.Loader):
    def __init__(self, name, path, source, namespace, original):
        self.name, self.path, self.source = name, path, source
        self.namespace, self.original = namespace, original

    def create_module(self, spec):
        return None

    def get_source(self, fullname):
        return importlib.util.decode_source(self.source)

    def exec_module(self, module):
        standard_import = builtins.__import__

        def copied_import(name, globals=None, locals=None, fromlist=(), level=0):
            if level == 0 and (name == self.original or name.startswith(self.original + ".")):
                private = self.namespace + name[len(self.original):]
                result = standard_import(private, globals, locals, fromlist, 0)
                return result if fromlist else sys.modules[self.namespace]
            return standard_import(name, globals, locals, fromlist, level)

        module.__dict__["__builtins__"] = {**vars(builtins), "__import__": copied_import}
        exec(compile(self.source, str(self.path), "exec", dont_inherit=True), module.__dict__)


class _CopiedModules(importlib.abc.MetaPathFinder):
    def __init__(self):
        self.trees = {}

    def find_spec(self, fullname, path=None, target=None):
        namespace, _, suffix = fullname.partition(".")
        tree = self.trees.get(namespace)
        if tree is None:
            return None
        folder, files, original = tree
        relative = suffix.replace(".", "/")
        package = f"{relative}/__init__.py" if relative else "__init__.py"
        module = f"{relative}.py"
        if package in files:
            relative, is_package = package, True
        elif relative and module in files:
            relative, is_package = module, False
        else:
            raise ModuleNotFoundError(f"No verified adapter source for {fullname}")
        location = folder / relative
        loader = _SourceLoader(fullname, location, files[relative], namespace, original)
        return importlib.util.spec_from_file_location(fullname, location, loader=loader,
            submodule_search_locations=[str(location.parent)] if is_package else None)


_MODULES = _CopiedModules()


def _entry_module(folder, files, handoff):
    entry = handoff.adapter["entry"].split(":", 1)[0]
    root, _, suffix = entry.partition(".")
    identity = f"{folder}\0{handoff.adapter['version']}\0{handoff.adapter['sha256']}\0{root}"
    namespace = "_verified_adapter_" + hashlib.sha256(identity.encode()).hexdigest()
    with _LOCK:
        if _MODULES not in sys.meta_path:
            sys.meta_path.insert(0, _MODULES)
        _MODULES.trees[namespace] = (folder, files, root)
        name = namespace + ("." + suffix if suffix else "")
        return importlib.import_module(name)


@dataclass
class AdapterCopy:
    folder: Path
    handoff: Handoff
    module: ModuleType
    connect: Callable
    _gateway_served: bool = field(default=False, repr=False)

    @property
    def matches(self) -> bool:
        try:
            return self._gateway_served and digest_folder(self.folder) == self.handoff.adapter["sha256"]
        except (AdapterRefused, OSError):
            return False


def load_adapter(handoff: Handoff, cache: Path) -> AdapterCopy:
    """Load only pinned source bytes from an app-owned verified package copy."""
    _compatible(handoff, handoff.adapter["serves"])
    cache = Path(cache).resolve()
    entry, function = handoff.adapter["entry"].split(":", 1)
    target = cache / f"{entry}-{handoff.adapter['version']}-{handoff.adapter['sha256'][:12]}"
    try:
        with _LOCK:
            cache.mkdir(parents=True, exist_ok=True)
            if not target.exists() and not _linked(target):
                files = (_files(Path(handoff.adapter["folder"])) if "folder" in handoff.adapter
                         else _wheel_files(handoff.adapter["wheel"], entry.split(".", 1)[0]))
                if _digest(files) != handoff.adapter["sha256"]:
                    raise AdapterRefused("The adapter's copy does not match the handoff's hash.")
                _copy_files(files, cache, target)
            files = _files(target)
            if _digest(files) != handoff.adapter["sha256"]:
                raise AdapterRefused("The adapter's copy does not match the handoff's hash.")
            module = _entry_module(target, files, handoff)
            if getattr(module, "VERSION", None) != handoff.adapter["version"]:
                raise AdapterRefused("The adapter's VERSION does not match the handoff.")
            serves = _serves(getattr(module, "SERVES", None))
            _compatible(handoff, serves)
            if serves != handoff.adapter["serves"]:
                raise AdapterRefused("The adapter's SERVES does not match the handoff.")
            connect = getattr(module, function, None)
            if not callable(connect) or not callable(getattr(module, "serves_gateway", None)):
                raise AdapterRefused("The adapter needs callable connect and serves_gateway functions.")
            return AdapterCopy(target, handoff, module, connect)
    except AdapterRefused:
        raise
    except Exception as exc:
        raise AdapterRefused(f"The adapter could not be loaded: {exc}") from exc


def attach(handoff: Handoff, api: AdapterApi, cache: Path) -> tuple[Attached, AdapterCopy]:
    if type(api.version) is not int or api.version != API_VERSION or dict(api.port_majors) != PORT_MAJORS:
        raise AdapterRefused("The app's AdapterApi does not match this loader's API and port majors.")
    copied = load_adapter(handoff, cache)
    try:
        attached = copied.connect(api, handoff)
    except (AdapterRefused, NotAvailable):
        raise
    except Exception as exc:
        raise AdapterRefused(f"The adapter could not attach: {exc}") from exc
    try:
        fields = ("gateway_version", "identity", "records", "knowledge", "disclosure", "models", "health", "extensions")
        if any(not hasattr(attached, name) for name in fields):
            raise AdapterRefused("The adapter did not return the Attached attributes.")
        if not isinstance(attached.gateway_version, str) or not attached.gateway_version:
            raise AdapterRefused("The adapter did not return Attached with a Gateway version.")
        if not callable(attached.health) or not isinstance(attached.extensions, frozenset):
            raise AdapterRefused("The adapter did not return a health function and extension set.")
        declared = handoff.adapter["serves"]
        for port in ("identity", "records", "knowledge", "disclosure", "models"):
            if (getattr(attached, port) is not None) != (port in declared["ports"]):
                raise AdapterRefused(f"The adapter's {port} attachment does not match SERVES.")
        if not attached.extensions <= frozenset(declared["extensions"]):
            raise AdapterRefused("The adapter attached undeclared extensions.")
        if copied.module.serves_gateway(attached.gateway_version) is not True:
            raise AdapterRefused(f"The adapter does not serve Gateway {attached.gateway_version}.")
        if digest_folder(copied.folder) != handoff.adapter["sha256"]:
            raise AdapterRefused("The adapter's copy does not match the handoff's hash.")
        copied._gateway_served = True
        return attached, copied
    except AdapterRefused:
        raise
    except Exception as exc:
        raise AdapterRefused(f"The adapter could not attach: {exc}") from exc
