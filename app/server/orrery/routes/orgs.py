"""An organization's workspace (made when a member first acts for it): its files (uploaded or its sample's; one a
member removes is recorded in its history), its analysis started and stopped, a component's relations, and one of its
files read back."""
from __future__ import annotations

import asyncio
import json
import re
from typing import Annotated

import httpx
from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from pydantic import BaseModel, Field, StringConstraints

from .. import access, analysis, fast_path, history, samples, urgency
from ..analysis import _publish_org_graph, queue_analysis
from ..platform import find_integration
from ..state import REPO, S, SAMPLES
from ..store import MAX_FILE, MAX_FILES, UploadBudget, UploadTooLarge, page_type, read_text, safe_path, size_upload
from ..document_sources import extract_text, fetch_document, fetch_documents, source_metadata
from ..identity import NoActor, background_for
from ..backend import BackendError

router = APIRouter()


class UrlDocument(BaseModel):
    url: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4096)]
    include_subpages: bool = False
    max_pages: Annotated[int, Field(ge=1, le=50)] = 10


class TextDocument(BaseModel):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)] = "note.txt"
    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=20, max_length=MAX_FILE)]


@router.post("/api/orgs/{oid}/documents/url")
async def add_url(oid: str, payload: UrlDocument):
    if not S.orgs.exists(oid):
        raise HTTPException(404, "unknown organization")
    try:
        if payload.include_subpages:
            batch = await asyncio.to_thread(fetch_documents, payload.url, include_subpages=True,
                                            max_pages=payload.max_pages, max_bytes=MAX_FILE)
        else:
            batch = {"documents": [await asyncio.to_thread(fetch_document, payload.url, max_bytes=MAX_FILE)],
                     "errors": [], "limited": False}
    except (ValueError, httpx.HTTPError) as e:
        raise HTTPException(400, str(e)) from e
    files, sources = [], {}
    for name, data, source in batch["documents"]:
        try:
            if not extract_text(name, data, source["content_type"]).strip():
                raise ValueError("document has no readable text; add a text version instead")
            files.append((name, data))
            sources[name] = source
        except ValueError as e:
            batch["errors"].append({"url": source["source_url"], "error": str(e)})
    if not files:
        raise HTTPException(400, batch["errors"][0]["error"])
    added = await asyncio.to_thread(_store_files, oid, files, sources)
    if not added:
        raise HTTPException(400, "document was not stored: the workspace's file limit was reached")
    for name, _ in files:
        if name not in added:
            batch["errors"].append({"url": sources[name]["source_url"], "error": "workspace file limit reached"})
    return {"added": added, "meta": S.orgs.meta(oid).read(),
            "errors": batch["errors"], "limited": batch["limited"]}


@router.post("/api/orgs/{oid}/documents/text")
async def add_text(oid: str, payload: TextDocument):
    if not S.orgs.exists(oid):
        raise HTTPException(404, "unknown organization")
    name = safe_path(payload.name)
    if not name or not name.lower().endswith((".txt", ".md", ".rst")):
        raise HTTPException(400, "give the note a safe .txt, .md or .rst filename")
    data = payload.text.encode("utf-8")
    if len(data) > MAX_FILE:
        raise HTTPException(400, "text exceeds the document size limit")
    added = await asyncio.to_thread(_store_files, oid, [(name, data)],
                                    {name: source_metadata(data, kind="text")})
    if not added:
        raise HTTPException(400, "document was not stored: the workspace's file limit was reached")
    return {"added": added, "meta": S.orgs.meta(oid).read()}


def _samples() -> list[dict]:
    """The sample organizations the demo ships (``samples.py``)."""
    return samples.listed()


def files_removed(oid: str, files: list[str]) -> list[dict]:
    """The organization's files a member removed and no one stored again since, newest first: each path with who
    removed it and when, as its history records it."""
    last = {e["id"]: e for e in history.entries(oid, "file") if e.get("event") == "removed"}
    return [{"path": p, "at": e["at"], "by": e["by"]} for p, e in sorted(last.items(), key=lambda x: x[1]["ts"], reverse=True)
            if p not in files]


SOURCE_REMOVED = "source removed"
_REF_PATH = re.compile(r"^(?P<path>.+?)(?::\d+(?:[-–]\d+)?)?$")  # a file reference: its path, then a line or lines


def _mark_removed(tri: dict | None, removed: list[dict]) -> dict | None:
    """Each finding of ``tri`` whose file evidence comes from a removed file names those files (``sources_removed``):
    it stays as the analysis gave it until the next one, and says its source was removed (each reference to the file,
    wherever it is shown, says so too: ``filesRemoved``)."""
    gone = {r["path"] for r in removed}
    if not tri or not gone:
        return tri
    for a in tri.get("assessments") or []:
        refs = (_REF_PATH.match(str(e.get("ref") or "")) for e in a.get("evidence") or [] if e.get("kind") == "file")
        paths = sorted({m["path"] for m in refs if m and m["path"] in gone})
        if paths:
            a["sources_removed"] = paths
    return tri


@router.get("/api/orgs/{oid}")
def get_org(oid: str, request: Request):
    if not S.orgs.exists(oid):
        raise HTTPException(404, "unknown organization")
    meta = S.orgs.meta(oid).read()
    removed = files_removed(oid, meta.get("files") or [])
    w = access.who(request) or {}
    reader = w.get("reader")
    from ..trial_results import workspace_analysis
    from .file_deletions import restorable
    from .profile import visible_draft

    stop = analysis.stop_state(oid)
    background = S.background_of(oid)
    org, triage = workspace_analysis(S, oid)
    return {
        "meta": meta,
        # its files a member removed: what was drawn from one says its source was removed
        "filesRemoved": removed,
        "filesRestorable": restorable(meta),
        "org": org,
        # each finding with its act-by (from cited signals) and how fast it was detected, in the order of urgency, and
        # marked where it rests on a removed file
        "triage": _mark_removed(urgency.annotate(oid, triage), removed),
        "job": S.jobs.get(oid),  # running | done | error, or None (none since the server started)
        "jobStartedAt": S.job_started_at.get(oid),
        "jobError": S.job_errors.get(oid) if S.jobs.get(oid) == "error" or stop["stop_pending"] else None,
        "jobStopPending": stop["stop_pending"],
        "jobTaskId": stop["task_id"],
        "jobContextId": stop["context_id"],
        # a profile the agent drafted is waiting for the team to confirm it
        "profileDraft": bool(visible_draft(S, oid)),
        # Report the backend read failure and the next retry.
        # as this person reads it
        "filesUnread": fast_path.unread_for(fast_path.unread_of(oid), reader),
        # its documents the reader refuses (a web page nested too deep or in a charset browsers refuse, a PDF that
        # cannot be read or has no text layer): left out of what its agents read, each with why, as last read
        "filesNotRead": S.orgs.not_read(oid),
        # its manifests, lockfiles and Compose files that could not be parsed, each with why, as last read: new records
        # are matched without what could not be parsed of them, and its agents are told which
        "filesNotParsed": S.orgs.not_parsed(oid),
        # its work no person starts: the service identity it acts as, and whether it acts now (why not, what to do),
        # as this person reads it
        "background": background if S.trial else background_for(background, w, S.platform_label),
        # the sample this organization is, and the role it shows in the demo
        **samples.role_of(oid),
    }


@router.post("/api/orgs/{oid}/files")
async def add_files(oid: str, files: list[UploadFile] = File(...), paths: str = Form("[]")):
    """Files (zips expanded) into the organization's workspace. The request is received within its limit
    (``body_limits``); then each file is read only within what one upload may bring into memory (``UploadBudget``:
    past it, 413 with why and nothing kept). A file not kept is in ``skipped``, with why."""
    if not S.orgs.exists(oid):
        raise HTTPException(404, "unknown organization")
    try:
        rel = json.loads(paths or "[]")
    except ValueError as e:
        raise HTTPException(400, "paths: a JSON list of the files' paths") from e
    if not isinstance(rel, list):
        raise HTTPException(400, "paths: a JSON list of the files' paths")
    budget, parts = UploadBudget(), []
    try:  # every part sized first (a zip from its directory), then read: past the budget, nothing is read
        for i, f in enumerate(files):
            name = str(rel[i]) if i < len(rel) and rel[i] else (f.filename or f"file-{i}")
            parts.append(await asyncio.to_thread(size_upload, name, f.file, budget))
    except UploadTooLarge as e:
        raise HTTPException(413, str(e)) from e
    batch = [x for read, _ in parts for x in await asyncio.to_thread(read)]
    skipped = [s for _, why in parts for s in why]  # after reading: a zip that could not be read says so there
    added = await asyncio.to_thread(_store_files, oid, batch) if batch else []
    skipped += [{"path": name, "why": f"the workspace holds {MAX_FILES} files at most: not kept"}
                for name, _ in batch if safe_path(name) not in added]
    return {"added": added, "skipped": skipped, "meta": S.orgs.meta(oid).read()}


@router.delete("/api/orgs/{oid}/files/{path:path}")
async def remove_file(oid: str, path: str, by: dict = Depends(access.signer)):
    """Remove a workspace file through the signed-in person and record the action in the history.

    Orrery marks existing analysis results as having a removed source. A failed backend deletion leaves the file
    in place. A permission refusal returns 403 with the installation's removal instructions.
    """
    if not S.orgs.exists(oid):
        raise HTTPException(404, "unknown organization")
    by = access.recorded(by)
    try:
        out = await asyncio.to_thread(S.orgs.remove_file, oid, path)
    except KeyError:
        raise HTTPException(404, f"no such file: {path}") from None
    except BackendError as e:
        if e.status == 403:
            integration = None if S.trial else find_integration(REPO)
            describe = getattr(integration, "file_removal_help", None)
            guidance = (describe(S.platform_label) if describe
                        else "An organization administrator can review removal of the file.")
            raise HTTPException(403, f"the file's record could not be deleted ({e.message}): "
                                     f"nothing was removed. {guidance}") from e
        raise HTTPException(502, f"the file could not be deleted ({e.status}: {e.message}): "
                                 "nothing was removed; try again") from e
    fast_path.forget(oid)  # what the fast path matches is read again from the files left
    entry = history.append(oid, "file", out["path"], "removed", by, record=out["record"])
    S.emit({"type": "storage", "org": oid})  # its members' screens read the workspace again
    return {"removed": out["path"], "record": out["record"], "at": entry["at"], "by": entry["by"],
            "meta": S.orgs.meta(oid).read()}


@router.post("/api/orgs/{oid}/sample/{name}")
async def load_sample(oid: str, name: str):
    root = SAMPLES / name
    if not any(s["id"] == name for s in _samples()) or not S.orgs.exists(oid):
        raise HTTPException(404, "unknown sample or organization")
    batch = [(str(p.relative_to(root)).replace("\\", "/"), p.read_bytes()) for p in root.rglob("*") if p.is_file()]
    added = await asyncio.to_thread(_store_files, oid, batch)
    m = S.orgs.meta(oid).update(lambda m: (m.update(sample=name), m)[1])  # only which sample it is changes
    ensure_sample_profile(oid)
    return {"added": added, "meta": m}


def ensure_sample_profile(oid: str) -> bool:
    """A sample organization gets the profile its sample data gives (``samples.yaml``), when it has none and no
    draft is waiting; the team can edit it, or have the agent draft another for confirmation."""
    from .profile import save_given_profile, visible_draft

    name = (S.orgs.meta(oid).read() or {}).get("sample")
    given = next((s.get("profile") for s in _samples() if s["id"] == name), None) if name else None
    if not given or S.orgs.doc(oid, "profile").read() or visible_draft(S, oid):
        return False
    save_given_profile(oid, given, "the sample's profile (samples/organizations/samples.yaml)")
    return True


def _store_files(oid: str, batch: list[tuple[str, bytes]], sources: dict | None = None) -> list[str]:
    """Store the files and match existing records against the updated workspace."""
    added = []
    try:
        with S.orgs._storing(oid):
            before = S.orgs.meta(oid).read().get("storage") or {}
            try:
                if sources is None:
                    added = S.orgs.add_files(oid, batch)
                else:
                    added = S.orgs.add_files(oid, batch, sources=sources)
            except BackendError:
                stored = S.orgs.meta(oid).read().get("storage") or {}
                added = [path for path, location in stored.items() if before.get(path) != location]
                raise
    except BackendError as e:
        raise HTTPException(502, f"the files could not be stored: {e.message}") from e
    finally:
        if added:
            fast_path.forget(oid)
            fast_path.match_stored(oid)
    return added


@router.post("/api/orgs/{oid}/analyze")
async def analyze(oid: str, payload: dict | None = None):
    if not S.orgs.exists(oid):
        raise HTTPException(404, "unknown organization")
    # asked while the agent is still at it (new files, say): one follow-up runs when it ends
    queued = queue_analysis(oid, "The team asked for the analysis again (files may have changed).")
    if queued is None:
        raise HTTPException(409, "Stop has not been confirmed for the previous analysis.")
    if queued:
        return {"status": "queued"}
    return {"status": "started"}


@router.post("/api/orgs/{oid}/analyze/stop")
async def stop_analysis(oid: str):
    """Request Stop for the actual named Task and keep the completed analysis.

    An unconfirmed request remains reachable; a terminal acknowledgement clears it.
    """
    from ..agent_runner import stop_answer

    llm = S.running.get(f"analysis:{oid}")
    if llm is None:
        return {"stopped": False, "reason": "no analysis is running"}
    analysis.request_stop(oid, llm)
    answer = await asyncio.to_thread(llm.stop)
    analysis.record_stop(oid, llm, answer)
    return stop_answer(answer, "the analysis")


@router.get("/api/orgs/{oid}/graph/{cid}")
def org_component_graph(oid: str, cid: str):
    """A component's relations from the organization's private graph."""
    from agent_backend_switch.ports import NotAvailable

    from .. import org_graph

    if not S.orgs.exists(oid):
        raise HTTPException(404, "unknown organization")
    if S.trial:
        try:
            return org_graph.relations(S.sys, S.actor(oid), oid, cid)
        except NotAvailable as e:
            return {"in_graph": False, "error": e.reason}
    st = S.orgs.doc(oid, "graph").read()
    if not st.get("nodes") or st.get("error"):
        _publish_org_graph(oid)  # not written yet, or its last writing failed: written now
        st = S.orgs.doc(oid, "graph").read()
    try:
        rel = org_graph.relations(S.sys, S.actor(oid), oid, cid)
    except (BackendError, NoActor, httpx.HTTPError) as e:
        return {"in_graph": False, "error": f"your private graph could not be read from {S.platform_label} ({e}); try again"}
    if not rel.get("in_graph") and st.get("error"):  # why it is not there: the graph could not be written
        rel["error"] = (f"your private graph could not be written in {S.platform_label} ({st['error']}); it is written again "
                        "the next time you open this")
    return rel


@router.get("/api/orgs/{oid}/file")
def org_file(oid: str, path: str):
    meta = S.orgs.meta(oid).read()
    gone = next((r for r in files_removed(oid, meta.get("files") or []) if r["path"] == path), None)
    if gone:  # what cites it says so; its content is no longer held
        raise HTTPException(410, f"{SOURCE_REMOVED}: {path} was removed by {gone['by'].get('name')} at {gone['at']}")
    try:
        data = S.orgs.raw(oid, path)
    except BackendError as e:
        raise HTTPException(502, f"the file could not be read ({e.status}: {e.message}); try again") from e
    if data is None:
        raise HTTPException(404, "no such file")
    source = S.orgs.meta(oid).read().get("sources", {}).get(path, {})
    text, why = read_text(path, data, page_type(source))
    # a document the reader refuses: why, in place of its text (its agents do not read it either)
    return {"path": path, "text": text or "", "source": source, **({"notRead": why} if why else {})}
