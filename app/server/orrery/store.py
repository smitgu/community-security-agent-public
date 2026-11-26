"""Where Orrery keeps an organization's workspace and the community.

In a platform deployment, an organization owns its files in the namespace ``org:<alias>``. The member acting for
the organization reads and writes them. In the local trial they are private records owned by that organization in
the bundled Records backend. What Orrery's agents derive from them (analysis, incidents, conversations) and the community
directory are Orrery's own state, kept as JSON under its data directory, one folder per organization by alias;
who decided what is appended there and never rewritten (``history``).
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import threading
import time
import uuid
import zipfile
import zlib
from pathlib import Path, PurePosixPath

from risk_triage import extract_org
from risk_triage.extract_org import is_text_path

from .backend import trial_backend
from .document_sources import extract_text, source_metadata

log = logging.getLogger("orrery.store")

MAX_FILE = 32 * 1024 * 1024  # bytes per file, matching the platform default. The platform reports any lower limit.
MAX_FILES = 400  # files in one workspace, and in one upload
MAX_UPLOAD = 64 * 1024 * 1024  # one upload request as it is received (``body_limits``)
MAX_EXPANDED = 64 * 1024 * 1024  # what one upload brings into memory once received: its files and zip members, in all
MAX_ZIP_ENTRIES = 25 * MAX_FILES  # what one zip's directory may list: folders, and files that are not kept, counted too
MAX_ZIP_DIRECTORY = 256 * MAX_ZIP_ENTRIES  # the bytes that directory may take
# how a zip member may be compressed to be read: stored or deflated, each read bounded by the size its directory says
# (bzip2 and LZMA are expanded by Python in one step, unbounded, so they are not read)
READ_METHODS = {zipfile.ZIP_STORED: "stored", zipfile.ZIP_DEFLATED: "deflated"}
# folders whose files are not kept (``safe_path``): dependencies, build output, version control; the screen sends none
# of their files either (app/web/src/uploads.ts NOT_READ, checked by tests/test_screens.py)
NOT_KEPT_FOLDERS = ("node_modules", ".git", "__pycache__", ".venv", "dist", "build")
# why a file is not kept (``safe_path``): where it is
UNKEPT = "in a dependency, build or version-control folder (node_modules, .git, dist, build...) or with an unsafe path"


def safe_path(p: str) -> str | None:
    p = p.replace("\\", "/").lstrip("/")
    parts = [x for x in PurePosixPath(p).parts if x not in ("", ".")]
    if not parts or any(x == ".." for x in parts):
        return None
    if any(x in NOT_KEPT_FOLDERS for x in parts):
        return None
    return "/".join(parts)


class UploadTooLarge(ValueError):
    """An upload whose files would bring more into memory than one upload may (``UploadBudget``): refused, with why."""


class UploadBudget:
    """What one upload may bring into memory once it is received: ``MAX_FILES`` files and ``MAX_EXPANDED`` bytes in
    all, a zip's members counted and sized from its directory before any of them is read."""

    def __init__(self) -> None:
        self.files = 0
        self.bytes = 0

    def take(self, size: int) -> None:
        self.files += 1
        self.bytes += size
        if self.files > MAX_FILES:
            raise UploadTooLarge(f"this upload holds more than {MAX_FILES} files (a workspace holds {MAX_FILES} at "
                                 "most): nothing of it was read or kept; upload fewer files, or a part of the folder")
        if self.bytes > MAX_EXPANDED:
            raise UploadTooLarge(f"this upload's files come to more than {MAX_EXPANDED:,} bytes in all, its zips "
                                 "expanded: nothing of it was read or kept; upload it in smaller parts")


def _too_big(path: str) -> dict:
    return {"path": path, "why": f"over the {MAX_FILE:,}-byte limit for one file: not read"}


def _zip_directory(name: str, f) -> zipfile.ZipFile:
    """The zip ``f``, its directory read only when its end record says it lists at most ``MAX_ZIP_ENTRIES`` entries
    in at most ``MAX_ZIP_DIRECTORY`` bytes, and kept only when it lists no more once read (an end record may say
    fewer than its directory holds): else ``UploadTooLarge``, before any member is read. The end record is read by
    ``zipfile``'s own reader, so what is checked is the directory ``ZipFile`` then reads."""
    end = zipfile._EndRecData(f)
    if not end:
        raise zipfile.BadZipFile("no end record: not a zip file")
    entries, size = end[zipfile._ECD_ENTRIES_TOTAL], end[zipfile._ECD_SIZE]
    too_many = (f"{name}'s directory lists more than {MAX_ZIP_ENTRIES:,} entries or takes more than "
                f"{MAX_ZIP_DIRECTORY:,} bytes (folders, and files that are not kept such as node_modules, count "
                "too): nothing of this upload was read or kept; zip the folder without its dependency, build and "
                "version-control folders, or upload a part of it")
    if entries > MAX_ZIP_ENTRIES or size > MAX_ZIP_DIRECTORY:
        raise UploadTooLarge(f"{too_many} (it says {entries:,} entries in {size:,} bytes)")
    z = zipfile.ZipFile(f)
    if len(z.infolist()) > MAX_ZIP_ENTRIES:
        raise UploadTooLarge(f"{too_many} (it holds {len(z.infolist()):,} entries; its end record says {entries:,})")
    return z


def size_upload(name: str, f, budget: UploadBudget):
    """One part of an upload, from its received file ``f``, sized before anything of it is read: a zip expands to its
    members (a single top-level folder stripped), anything else is one file. Counted against ``budget``, which the
    whole upload shares: past it, ``UploadTooLarge`` is raised, and so it is for a zip whose directory is larger than
    one may be (``_zip_directory``). Returns what reads the files kept (``read()``: path and bytes), once every part
    was sized, and what is not kept, with why: a file over ``MAX_FILE`` (never read), a zip member in a dependency,
    build or version-control folder or with an unsafe path (counted per zip), one that is encrypted or compressed
    other than stored or deflated (never read), a zip that cannot be read, and one whose members are not what its
    directory says.

    A zip member is read no further than its directory's size for it (and one byte more, to tell): one that holds
    more, or less, is not what its directory says, and nothing of that zip is kept."""
    if not name.lower().endswith(".zip"):
        f.seek(0, os.SEEK_END)
        size = f.tell()
        f.seek(0)
        if safe_path(name) is None:
            return list, [{"path": name, "why": f"not kept: {UNKEPT}"}]
        if size > MAX_FILE:
            return list, [_too_big(name)]
        budget.take(size)
        return (lambda: [(name, f.read(MAX_FILE))]), []
    try:
        z = _zip_directory(name, f)
    except (zipfile.BadZipFile, OSError) as e:
        return list, [{"path": name, "why": f"not a zip file that can be read ({e}): nothing in it was kept"}]
    infos = [i for i in z.infolist() if not i.is_dir()]
    tops = {i.filename.split("/")[0] for i in infos}
    strip = len(tops) == 1 and all("/" in i.filename for i in infos)
    take, skipped, unkept = [], [], 0
    for i in infos:
        rel = i.filename.split("/", 1)[1] if strip else i.filename
        if safe_path(rel) is None:
            unkept += 1
        elif i.flag_bits & 0x1:
            skipped.append({"path": f"{name}: {rel}", "why": "encrypted: not read"})
        elif i.compress_type not in READ_METHODS:
            skipped.append({"path": f"{name}: {rel}", "why": f"compressed by method {i.compress_type}, which is not "
                                                             "read (stored and deflated are): not read"})
        elif i.file_size > MAX_FILE:
            skipped.append(_too_big(f"{name}: {rel}"))
        else:
            budget.take(i.file_size)  # from the zip's directory: a member is read no further than this
            take.append((i, rel))
    if unkept:
        skipped.append({"path": name, "why": f"{unkept} of its files {'is' if unkept == 1 else 'are'} {UNKEPT}: not kept"})

    def read() -> list[tuple[str, bytes]]:
        out = []
        with z:
            for i, rel in take:
                try:
                    with z.open(i) as m:
                        data = m.read(i.file_size + 1)  # expanded no further than its directory says, and a byte more
                except (zipfile.BadZipFile, OSError, EOFError, RuntimeError, NotImplementedError, zlib.error) as e:
                    why = f"{type(e).__name__}: {e}"
                else:
                    if len(data) == i.file_size:
                        out.append((rel, data))
                        continue
                    why = f"it holds {len(data):,} bytes where its directory says {i.file_size:,}"
                skipped.append({"path": name, "why": f"{rel} is not what its directory says ({why}): nothing in "
                                                     "this zip was kept"})
                return []
        return out

    return read, skipped


def page_type(source: dict | None) -> str:
    """How to read a stored file: a page fetched from a URL by its content type, anything else as it is."""
    return (source or {}).get("content_type", "") if (source or {}).get("kind") == "url" else ""


def read_text(path: str, data: bytes, content_type: str = "") -> tuple[str | None, str | None]:
    """A stored file's text, and why there is none when it is a document that cannot be read: (text, None); (None,
    why) for a web page or a PDF the reader refuses (``document_sources.extract_text``: markup nested deeper than it
    reads whole, a charset browsers refuse, a PDF that cannot be read), and ("", why) for one that holds no text (a
    scanned PDF: there is no OCR), each reason saying what to add instead; (None, None) for a file that is not text.
    Never raises for what a document holds."""
    # read as its text only when it is a web page (``page_type``): an uploaded .html file is code, whose scripts and
    # the hosts they load are what the triage looks at
    if "html" in content_type or path.lower().endswith(".pdf"):
        try:
            text = extract_text(path, data, content_type)
        except ValueError as e:
            return None, str(e)
        except Exception as e:  # noqa: BLE001 - a document the reader fails on is said, like one it refuses
            return None, f"it could not be read ({type(e).__name__}: {e}); add a text version instead"
        if not text.strip():
            pdf = path.lower().endswith(".pdf") or "pdf" in content_type
            return text, ("the PDF holds no text layer (there is no OCR)" if pdf else "the page holds no text") + \
                "; add a text version instead"
        return text, None
    if not is_text_path(path) and b"\0" in data[:2000]:
        return None, None
    try:
        return data.decode("utf-8"), None
    except UnicodeDecodeError:
        return data.decode("latin-1", "replace"), None


def to_text(path: str, data: bytes, content_type: str = "") -> str | None:
    """A stored file's text, None when it has none (``read_text`` says why)."""
    return read_text(path, data, content_type)[0]


_LOCKS: dict[str, threading.RLock] = {}
_LOCKS_GUARD = threading.Lock()


def _lock_for(path: Path) -> threading.RLock:
    """One lock per file, shared by every JsonFile on that path (handlers make a new JsonFile per call)."""
    key = os.path.normcase(os.path.abspath(path))
    with _LOCKS_GUARD:
        lock = _LOCKS.get(key)
        if lock is None:
            lock = _LOCKS[key] = threading.RLock()
        return lock


class JsonFile:
    def __init__(self, path: Path, default):
        self.path = path
        self.default = default
        self.lock = _lock_for(path)

    def read(self):
        with self.lock:
            if self.path.exists():
                return json.loads(self.path.read_text(encoding="utf-8"))
            return json.loads(json.dumps(self.default))

    def write(self, obj) -> None:
        with self.lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            # a temporary file of this write's own: two writers never share one
            tmp = self.path.with_name(f"{self.path.name}.{uuid.uuid4().hex[:12]}.tmp")
            try:
                tmp.write_text(json.dumps(obj, indent=1, default=str), encoding="utf-8")
                for attempt in range(20):
                    try:
                        os.replace(tmp, self.path)
                        break
                    except PermissionError:  # Windows: another process (a viewer, a scanner) has it open
                        if attempt == 19:
                            raise
                        time.sleep(0.05)
            finally:
                tmp.unlink(missing_ok=True)

    def update(self, fn):
        """Read, change with ``fn`` (in place, or by returning nothing) and write, under the file's lock, so
        concurrent changes are not lost. Returns what ``fn`` returns. If ``fn`` raises, nothing is written."""
        with self.lock:
            d = self.read()
            r = fn(d)
            self.write(d)
            return r


class JsonLines:
    """An append-only record: one JSON object per line, added and never rewritten (``history.py``)."""

    def __init__(self, path: Path):
        self.path = path
        self.lock = _lock_for(path)

    def append(self, obj: dict) -> dict:
        with self.lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a", encoding="utf-8", newline="\n") as f:
                f.write(json.dumps(obj, default=str, ensure_ascii=False) + "\n")
        return obj

    def read(self) -> list[dict]:
        with self.lock:
            if not self.path.exists():
                return []
            return [json.loads(line) for line in self.path.read_text(encoding="utf-8").splitlines() if line.strip()]


class OrgStore:
    """Workspaces by alias: their files in ``sys`` as ``actor(alias)``, their documents here."""

    def __init__(self, root: Path, sys, actor=None, *, document_factory=None):
        self.root = root / "orgs"
        self.root.mkdir(parents=True, exist_ok=True)
        self.sys = sys
        self.actor = actor or (lambda oid: oid)
        self._document_factory = document_factory or JsonFile
        self._cache: dict[tuple[str, str], bytes] = {}  # (org, path) -> content held by the backend
        self._not_read: dict[str, dict[str, str]] = {}  # org -> {path: why}, as its files were last read
        # org -> (the files they were found in, the manifests, lockfiles and Compose files of those not parsed)
        self._not_parsed: dict[str, tuple[str, list[dict]]] = {}
        self._made = threading.Lock()

    def ensure(self, alias: str, name: str | None = None) -> dict:
        """Create the workspace for ``alias`` when a member first acts for the organization.

        Use the alias until the caller provides the organization's name from the backend.
        """
        with self._made:
            meta = self.meta(alias).read() if self.exists(alias) else None
            if meta is None:
                meta = {"id": alias, "name": name or alias, "created": time.time(), "files": [], "storage": {}}
                self.meta(alias).write(meta)
            elif name and meta.get("name") != name:
                return self.meta(alias).update(lambda m: (m.update(name=name), m)[1])  # only the name changes
            return meta

    def list(self) -> list[dict]:
        out = []
        for d in sorted(self.root.iterdir()):
            f = d / "meta.json"
            if f.exists():
                out.append(json.loads(f.read_text(encoding="utf-8")))
        return out

    def meta(self, oid: str) -> JsonFile:
        return JsonFile(self.root / oid / "meta.json", {})

    def doc(self, oid: str, name: str, default=None) -> JsonFile:
        return self._document_factory(self.root / oid / f"{name}.json", default if default is not None else {})

    def log(self, oid: str, name: str) -> JsonLines:
        return JsonLines(self.root / oid / f"{name}.jsonl")

    def exists(self, oid: str) -> bool:
        return (self.root / oid / "meta.json").exists()

    def _storing(self, oid: str) -> threading.RLock:
        """One store of files at a time for an organization (``add_files``). Not the lock of ``meta.json`` itself,
        which every read of the workspace takes and which is held only while that file is read or written."""
        return _lock_for(self.root / oid / "meta.json.files")

    def add_files(self, oid: str, files: list[tuple[str, bytes]], sources: dict | None = None) -> list[str]:
        """Store files for the member acting for the organization. On the platform skip files with the same digest;
        in the trial let the Records port decide whether the stable key needs a revision. The labels kept with
        each record are the organization, the path, the digest and where the document came from
        (``orrery:source``, without when it was read, so that the same document read again is the same record). A file
        that cannot be stored raises an error, for example if no member is signed in or the backend does not answer.
        Files stored before the error stay recorded.

        Two stores for one organization (two members, an upload and a URL or a sample) run one after the other, so
        the file limit is checked against what the other stored. What each stored is merged into ``meta.json`` in one
        update under its lock: no stored file drops out of the workspace, and nothing else in it (its name, its
        sample) is written back as it was before."""
        local = trial_backend(self.sys)
        with self._storing(oid):
            meta = self.meta(oid).read()
            listed, storage = set(meta.get("files") or []), meta.get("storage") or {}
            added, stored, read_from = [], {}, {}
            try:
                for path, data in files:
                    sp = safe_path(path)
                    if not sp or len(data) > MAX_FILE or (sp not in listed and len(listed) >= MAX_FILES):
                        continue
                    source = (sources or {}).get(sp)
                    kind = (source or {}).get("content_type") or (
                        "text/plain" if to_text(sp, data) is not None else "application/octet-stream")
                    source = source or source_metadata(data, content_type=kind)
                    digest = hashlib.sha256(data).hexdigest()
                    kept = stored.get(sp) or storage.get(sp) or {}
                    if local or kept.get("sha256") != digest:
                        labels = {"org": oid, "path": sp, "sha256": digest,
                                  "orrery:source": {k: v for k, v in source.items() if k != "fetched_at"}}
                        r = self.sys.upload(self.actor(oid), sp, data, kind, labels)
                        stored[sp] = {"record_key": r["record_key"], "sha256": digest}
                        if not local:
                            stored[sp]["namespace"] = r.get("namespace")
                    read_from[sp] = source
                    if not local:
                        self._cache[(oid, sp)] = data
                    listed.add(sp)
                    added.append(sp)
            finally:
                def merge(m: dict) -> None:
                    m["storage"] = {**(m.get("storage") or {}), **stored}
                    m["sources"] = {**(m.get("sources") or {}), **read_from}
                    m["files"] = sorted({*(m.get("files") or []), *added})

                if added:
                    self.meta(oid).update(merge)
        return added

    def remove_file(self, oid: str, path: str, *, admin_confirm: str | None = None) -> dict:
        """Delete a file's backend record as the member acting for the organization, then remove its workspace
        entry in ``meta.json`` and free its place under the file limit. ``_storing`` serializes writes and removals
        for the organization. Raise ``KeyError`` for a path absent from the workspace. A deletion error from the
        backend leaves the workspace unchanged. If the record is already absent, remove the workspace entry and
        return ``"not found"`` in ``record``. A confirmed local removal requires a receipt. If the platform replies
        with 403, read the record to check whether it exists.
        """
        from .backend import BackendError

        sp = safe_path(path)
        local = trial_backend(self.sys)
        with self._storing(oid):
            meta = self.meta(oid).read()
            if not sp or sp not in (meta.get("files") or []):
                raise KeyError(path)
            loc = (meta.get("storage") or {}).get(sp) or {}
            key = loc.get("record_key")
            record = "none held"
            receipt = None
            if local and admin_confirm is not None:
                # A confirmed removal must produce a receipt. A refusal (even if the record
                # disappeared after preview) must not fall through to workspace-only cleanup.
                if not key:
                    raise KeyError(path)
                receipt = self.sys.delete_organization_record(self.actor(oid), key, admin_confirm)
                record = "deleted"
            elif key:
                try:
                    if admin_confirm:
                        receipt = self.sys.delete_organization_record(self.actor(oid), key, admin_confirm)
                    else:
                        self.sys.delete_record(self.actor(oid), key, expect_success=True)
                    record = "deleted"
                except BackendError as e:
                    if e.status != 404 and (local or e.status != 403 or self._held(oid, key)):
                        raise
                    record = "not found"

            def drop(m: dict) -> None:
                if receipt:
                    m.setdefault("removed_storage", {})[receipt["tombstone_id"]] = {
                        "path": sp, "storage": loc, "source": (meta.get("sources") or {}).get(sp), "receipt": receipt}
                m["files"] = [f for f in m.get("files") or [] if f != sp]
                for part in ("storage", "sources"):
                    (m.get(part) or {}).pop(sp, None)

            self.meta(oid).update(drop)
            self._cache.pop((oid, sp), None)
            (self._not_read.get(oid) or {}).pop(sp, None)  # what was said of its reading goes with it
            if oid in self._not_parsed:
                key, unparsed = self._not_parsed[oid]
                self._not_parsed[oid] = (key, [u for u in unparsed if u.get("file") != sp])
        return {"path": sp, "record": record, **({"receipt": receipt} if receipt else {})}

    def _held(self, oid: str, key: str) -> bool:
        """Check whether the backend still holds record ``key`` as the member acting for the organization."""
        from .backend import BackendError

        try:
            self.sys.record_content(self.actor(oid), key)
        except BackendError as e:
            if e.status == 404:
                return False
            raise
        return True

    def read_files(self, oid: str) -> dict[str, str]:
        """The text of each of the organization's files that has one, as its agents read them. A document that cannot
        be read (a web page or PDF the reader refuses, ``read_text``) is left out and said: which one and why
        (``not_read``: on the organization's screen and in the file viewer) and in the log when it is new; the
        others are read as before. A manifest, lockfile or Compose file read but not parsed is said the same way
        (``not_parsed``), found again only when the files change."""
        out, refused = {}, {}
        meta = self.meta(oid).read()
        for p in meta.get("files", []):
            t, why = read_text(p, self.raw(oid, p) or b"", page_type(meta.get("sources", {}).get(p)))
            if why:
                refused[p] = why
            elif t:
                out[p] = t
        before = self._not_read.get(oid) or {}
        if refused:
            self._not_read[oid] = refused
        else:
            self._not_read.pop(oid, None)
        for p, why in refused.items():
            if before.get(p) != why:
                log.warning("%s of %s is left out of what its agents read: %s", p, oid, why)
        key = json.dumps([meta.get("files"), meta.get("storage")], sort_keys=True, default=str)
        if (self._not_parsed.get(oid) or ("", []))[0] != key:
            known, unparsed = self.not_parsed(oid), extract_org.extract(out).unparsed
            for u in unparsed:
                if u not in known:
                    log.warning("%s of %s could not be parsed: %s", u["file"], oid, u["why"])
            self._not_parsed[oid] = (key, unparsed)
        return out

    def not_read(self, oid: str) -> list[dict]:
        """The organization's documents left out of what its agents read when its files were last read
        (``read_files``), each with why; [] when every one was read."""
        return [{"path": p, "why": why} for p, why in sorted((self._not_read.get(oid) or {}).items())]

    def not_parsed(self, oid: str) -> list[dict]:
        """The organization's manifests, lockfiles and Compose files that could not be parsed when its files were last
        read (``read_files``), each with why (``extract_org``): new records are matched without what could not be
        parsed of them, and their agents are told which (``inventory``). [] when each was parsed."""
        return list((self._not_parsed.get(oid) or ("", []))[1])

    def raw(self, oid: str, path: str) -> bytes | None:
        from .backend import BackendError

        sp = safe_path(path)
        if not sp:
            return None
        local = trial_backend(self.sys)
        if not local and (oid, sp) in self._cache:
            return self._cache[(oid, sp)]
        meta = self.meta(oid).read()
        loc = (meta.get("storage") or {}).get(sp)
        if not loc:
            return None
        try:
            data = self.sys.record_content(self.actor(oid), loc["record_key"])
        except BackendError as e:
            if local and e.status == 404:
                return None
            raise
        if not local:
            self._cache[(oid, sp)] = data
        return data


class CommunityStore:
    """Members (institutions and supervisors), information needs with who shares them, verifiers, findings."""

    def __init__(self, root: Path, seed: dict):
        self.file = JsonFile(root / "community.json", seed)
        if not self.file.path.exists():
            self.file.write(seed)

    def read(self) -> dict:
        return self.file.read()

    def update(self, fn):
        return self.file.update(fn)
