"""An organization's profile: its roles, what it protects, operates, maintains or can verify, and how it shares;
drafted by its agent (after its first analysis, or when the team asks) and saved only when the team confirms it,
or edited by the team. Only the team's explicit switch publishes without a click."""
from __future__ import annotations


from fastapi import APIRouter, Depends, HTTPException

from risk_triage.request_policy import pseudonymization_minimum
from risk_triage.sources import now_iso

from .. import access, history
from ..first_line import _profile, _sync_provider, org_terms
from ..member_agent import _event, _member
from ..identity import spawn
from ..state import S, platform_page
from ..trial_results import visible_reply

router = APIRouter()


def _profile_draft(oid: str):
    """A profile the agent drafted, waiting for the team to confirm it (empty: none waiting)."""
    return S.orgs.doc(oid, "profile-draft")


def visible_draft(state, oid: str) -> dict | None:
    return visible_reply(state, state.orgs.doc(oid, "profile-draft").read() or None)


def _resolve_targets(p: dict) -> dict:
    """A target that names a known entity (by id, alias or name) becomes that entity's id, so
    needs disclosed about it reach this organization. Its own services keep their own ids."""
    R = S.resolver()
    for k in ("operates", "maintains", "can_verify"):
        for x in p.get(k) or []:
            t = (x.get("target") or "").strip()
            if not t:
                continue
            if R.name(t) and R.name(t) != t:  # already a known entity id
                x["known"] = True
                continue
            hits = [h for h in dict.fromkeys((R.text(t) or []) + (R.text(x.get("name") or "") or [])) if h]
            if len(hits) == 1:
                x["target"], x["known"] = hits[0], True
            else:
                x["known"] = False
    return p


@router.get("/api/orgs/{oid}/profile")
def org_profile(oid: str):
    from .. import profile as prof

    if not S.orgs.exists(oid):
        raise HTTPException(404, "unknown organization")
    p = _profile(oid).read() or None
    name = S.orgs.meta(oid).read()["name"]
    entry = prof.provider_entry(oid, name, p) if p else None
    return {"profile": p, "text": prof.text(p, name), "draft": visible_draft(S, oid),
            "provider": f"org-{oid}" if prof.targets(p) else None, "job": S.jobs.get(f"profile:{oid}"),
            # the directory entry and the reason when its TLP:GREEN publication is pending
            "directory": directory(entry),
            # what is replaced by placeholders in what it shares (pseudonymize.org_terms), and where it comes from
            "replaced_in_shares": [{"value": t.value, "type": t.type, "source": t.source} for t in org_terms(oid)][:300]}


def directory(entry: dict | None) -> dict:
    """Return the directory entry and explain any pending publication."""
    from .. import profile as prof

    view = prof.directory_view(entry)
    return {**view, "publicationWait": S.publication_waits() if view["published"] else None}


def _keep_auto_publish(oid: str, p: dict, drafted: bool = False, given: dict | None = None) -> dict:
    """A drafted or edited profile keeps the team's own choice on publishing without a click: only the
    team's explicit switch in the UI changes it, never a profile the agent writes or a general edit. A profile
    the agent drafts from the files also keeps the team's confidential terms (the files do not hold them), and one the
    agent proposes in a conversation keeps them too, with any it adds (``drafted``). An edit that does not give the
    confidential terms or the remediation targets at all (``given``: the profile as it came) keeps the stored ones:
    only an edit that names them changes them."""
    stored = _profile(oid).read() or {}
    cur = stored.get("sharing") or {}
    sh = p.setdefault("sharing", {})
    sh["auto_publish_green"] = bool(cur.get("auto_publish_green"))
    if cur.get("auto_publish_set"):
        sh["auto_publish_set"] = cur["auto_publish_set"]
    given_sharing = (given or {}).get("sharing") if isinstance((given or {}).get("sharing"), dict) else {}
    if drafted:  # never fewer than the team's own: an agent may add a confidential term, never take one away
        added = [t for t in sh.get("confidential_terms") or [] if t not in (cur.get("confidential_terms") or [])]
        sh["confidential_terms"] = [*(cur.get("confidential_terms") or []), *(added if given is not None else [])]
    elif given is not None and "confidential_terms" not in given_sharing:
        sh["confidential_terms"] = list(cur.get("confidential_terms") or [])
    # the team's remediation targets: the files do not hold them, and an edit or a proposal changes them by naming them
    names_targets = given is not None and bool(given.get("remediation_targets") if drafted else "remediation_targets" in given)
    if stored.get("remediation_targets") and (drafted or given is not None) and not names_targets:
        p["remediation_targets"] = stored["remediation_targets"]
    return p


def save_given_profile(oid: str, given: dict, source: str) -> dict:
    """Save a profile that comes with the organization's data (a sample's), as the team's own would be saved."""
    from .. import profile as prof

    p = _keep_auto_publish(oid, _resolve_targets(prof.normalize({**given, "source": source, "at": now_iso()})))
    _profile(oid).write(p)
    _sync_provider(oid, p)
    S.emit({"type": "profile", "org": oid, "profile": p})
    return p


def _reanalyze_if_changed(oid: str, before: dict | None, after: dict) -> bool:
    """The profile is part of what the agent reads (``profile.text``): when that text changed, the analysis runs
    again (or is queued behind a running one), so priorities and wording follow the new profile."""
    from .. import profile as prof

    if S.acp_trial:
        return False
    name = S.orgs.meta(oid).read()["name"]
    if prof.text(before or None, name) == prof.text(after, name):
        return False
    return bool(S.reanalyze and S.reanalyze(oid, "The organization's profile changed; read it again:\n" + prof.text(after, name)))


@router.put("/api/orgs/{oid}/profile")
def put_profile(oid: str, payload: dict, by: dict = Depends(access.signer)):
    """Save the profile (a draft the team confirms, or the team's edit), as the signed-in person ``by``: saving
    publishes its directory entry to every member, so who saved it is kept in the history."""
    from .. import profile as prof

    by = access.recorded(by)
    if not S.orgs.exists(oid):
        raise HTTPException(404, "unknown organization")
    before = _profile(oid).read() or None
    # a draft the team confirms is saved as the agent wrote it, or as the team changed it before saving
    source = "drafted by the agent, confirmed by the team" if payload.get("confirm_draft") else "edited by the team"
    given = payload.get("profile") or payload
    if not isinstance(given, dict):
        raise HTTPException(400, "profile: the whole profile object")
    p = _resolve_targets(prof.normalize({**given, "source": source, "at": now_iso()}))
    p = _keep_auto_publish(oid, p, given=given)
    _profile(oid).write(p)
    _profile_draft(oid).write({})  # a draft waiting for confirmation is settled by what was saved
    entry = prof.provider_entry(oid, S.orgs.meta(oid).read()["name"], p)
    history.append(oid, "profile", oid, "saved", by, source=source,
                   published=[m.get("target") for m in (entry or {}).get("modules") or []])
    _sync_provider(oid, p)
    S.emit({"type": "profile", "org": oid, "profile": p})
    _reanalyze_if_changed(oid, before, p)
    return {"profile": p, "directory": directory(entry)}


def propose_profile(oid: str, payload: dict, by: dict) -> dict:
    """The agent's change of the profile, asked in a conversation by ``by`` (through the agent): kept as a draft for the
    team to review and save in Profile, like a profile the agent drafts from the files. Nothing is saved or published
    here: saving publishes the directory entry to every member, which only a member's save in Profile does. The draft
    keeps the team's switch on publishing without a click, the team's confidential terms (the agent may add to them,
    never take one away) and its remediation targets unless the change names them."""
    from .. import profile as prof

    by = access.recorded(by)
    if not S.orgs.exists(oid):
        raise HTTPException(404, "unknown organization")
    given = (payload or {}).get("profile")
    if not isinstance(given, dict):
        raise HTTPException(400, "profile: the whole profile object, as the profile tool gives it, with the team's changes")
    p = _resolve_targets(prof.normalize({**given, "source": "proposed by the agent in a conversation", "at": now_iso()}))
    p = _keep_auto_publish(oid, p, drafted=True, given=given)
    p["drafted_because"] = f"asked in a conversation by {by.get('name') or 'a member'}"
    if S.trial and S.sys.ports is not None and S.sys.ports.choice.backend == "none":
        p["llm"] = "mock"
    _profile_draft(oid).write(p)
    history.append(oid, "profile", oid, "change proposed", by)
    S.emit({"type": "profile", "org": oid, "draft": p})
    entry = prof.provider_entry(oid, S.orgs.meta(oid).read()["name"], p)
    return {"draft": p, "would_publish": prof.directory_view(entry),
            "note": "kept as a draft: nothing is saved or published until a member reviews it in Profile and saves it "
                    "(saving publishes its directory entry to every member)"}


@router.put("/api/orgs/{oid}/profile/auto-publish")
def set_auto_publish(oid: str, payload: dict, by: dict = Depends(access.signer)):
    """The team's explicit switch: publish TLP:CLEAR and GREEN shares without a click. Only this route
    changes it, and no agent tool calls it. Who set it (the signed-in person) is kept with it and in the history;
    a share it publishes is recorded as approved by this rule and that person."""
    by = access.recorded(by)
    if not S.orgs.exists(oid):
        raise HTTPException(404, "unknown organization")
    on = payload.get("auto_publish_green")
    if not isinstance(on, bool):
        raise HTTPException(400, "auto_publish_green must be true or false")
    doc = _profile(oid)

    def upd(p):
        if not p:
            raise HTTPException(400, "draft or write the profile first")
        p.setdefault("sharing", {})["auto_publish_green"] = on
        p["sharing"]["auto_publish_set"] = {"at": now_iso(), "by": by}
        return p

    p = doc.update(upd)
    history.append(oid, "rule", "auto_publish_green", "switched on" if on else "switched off", by)
    S.emit({"type": "profile", "org": oid, "profile": p})
    return {"profile": p}


@router.get("/api/orgs/{oid}/external-model")
def external_model(oid: str):
    """Return the current model, its readiness and preset, the organization's settings, and the number of terms used
    for pseudonymization. The response includes the connected Organization panel when available."""
    from ..state import request_terms

    if not S.orgs.exists(oid):
        raise HTTPException(404, "unknown organization")
    actor = S.actor(oid)
    readiness = S.sys.agent_readiness(actor, force=True)
    out = {"panel": S.organization_panel(oid), "terms": len(request_terms(oid)), "readiness": readiness,
           "minimum": pseudonymization_minimum(readiness),
           "optional_model_pages": {model: _optional_model_page(oid, model) for model in OPTIONAL_MODELS}}
    try:
        out["settings"] = S.sys.organization_settings(actor)
    except Exception as e:  # noqa: BLE001 - said, not hidden
        out["settings"], out["settings_error"] = None, str(e)[:300]
    try:
        out["admin"] = bool((S.sys.organization(actor) or {}).get("administrator"))
    except Exception:  # noqa: BLE001 - only whether to show the panel as theirs
        out["admin"] = None
    return out


OPTIONAL_MODELS = ("name-detection", "document-search")


def _optional_model_page(oid: str, model_id: str) -> str | None:
    return platform_page("optional_model", organization=oid, model=model_id)


@router.get("/api/orgs/{oid}/optional-models/{model_id}")
def optional_model(oid: str, model_id: str):
    """Read an optional model's current state as this organization member."""
    return _optional_model(oid, model_id, "GET")


@router.post("/api/orgs/{oid}/optional-models/{model_id}")
def add_optional_model(oid: str, model_id: str):
    """Ask the platform to add a model using its permissions for this reader."""
    return _optional_model(oid, model_id, "POST")


def _optional_model(oid: str, model_id: str, method: str):
    from ..backend import BackendError

    if not S.orgs.exists(oid) or model_id not in OPTIONAL_MODELS:
        raise HTTPException(404, "unknown organization or optional model")
    actor = S.actor(oid)
    try:
        operation = S.sys.optional_model if method == "GET" else S.sys.add_optional_model
        value = operation(actor, model_id)
    except BackendError as e:
        raise HTTPException(e.status if 400 <= e.status < 500 else 502, e.message[:300]) from e
    return {**value, "settings_url": _optional_model_page(oid, model_id)}


@router.post("/api/orgs/{oid}/profile/draft")
async def draft_profile(oid: str):
    """The agent drafts the profile from the organization's documents; the draft waits for the team to confirm it
    (``PUT /profile`` with ``confirm_draft``) or discard it, and is not saved or published before."""
    if not S.orgs.exists(oid):
        raise HTTPException(404, "unknown organization")
    return {"status": "started" if start_draft(oid, "asked by the team") else "already running"}


def start_draft(oid: str, why: str) -> bool:
    """Draft the profile in the background, for confirmation. False when a draft is already being written."""
    from .. import profile as prof

    key = f"profile:{oid}"
    if S.jobs.get(key) == "running":
        return False
    S.jobs[key] = "running"

    def work():
        try:
            say = lambda kind, d: S.emit({"type": "profile-step", "org": oid, "kind": kind, **_event(kind, d)})
            p = _resolve_targets(prof.draft(_member("org", oid)[0], S.orgs.meta(oid).read()["name"], on_event=say))
            p = _keep_auto_publish(oid, p, drafted=True)  # the agent never switches on publishing without a click
            p["drafted_because"] = why
            _profile_draft(oid).write(p)
            S.jobs[key] = "done"
            S.emit({"type": "profile", "org": oid, "draft": p})
        except Exception as e:  # noqa: BLE001 - shown with the profile
            from ..analysis import log_failure

            log_failure(f"profile draft of {oid}", e)
            S.jobs[key] = "error"
            S.emit({"type": "profile", "org": oid, "error": f"{type(e).__name__}: {e}"[:400]})

    _background(work)
    return True


def _background(fn) -> None:
    spawn(fn)  # as the person who asked


def draft_after_first_analysis(oid: str) -> bool:
    """After an organization's first analysis: when it has no profile and none is waiting, draft one from its
    documents for the team to confirm."""
    if S.acp_trial or _profile(oid).read() or visible_draft(S, oid):
        return False
    return start_draft(oid, "after the first analysis")


@router.delete("/api/orgs/{oid}/profile/draft")
def discard_profile_draft(oid: str):
    """The team does not want the drafted profile: it is dropped, and the saved profile (if any) stays."""
    if not S.orgs.exists(oid):
        raise HTTPException(404, "unknown organization")
    _profile_draft(oid).write({})
    S.emit({"type": "profile", "org": oid, "draft": None})
    return {"draft": None}
