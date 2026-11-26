"""Visibility and eligibility for providers answering an Orrery need."""
from fastapi import HTTPException

from . import fund
from .state import S


OPEN_NEED = ("open", "in-progress")


def provider_sees(d: dict, nid: str, vid: str) -> dict | None:
    """Need ``nid`` when provider ``vid``'s organization may see it (``viewer.Viewer.need``, by the policy, as the needs
    listed for it: ``member_agent._verifier_tasks``), else None. Whatever a provider addresses by a need's id answers for
    one it may not see exactly as for one that does not exist."""
    from .viewer import Viewer

    return Viewer(S, {"org": fund.provider_org(vid)}).need(d, nid, check_share=False)


def verifies_answered(d: dict, n: dict, vid: str, at: str | None = None) -> bool:
    """Whether provider ``vid`` may still publish a result for need ``n``, answered by a counted result: its own result
    would count (``trusted.verdict``, at ``at``; now when None) and it has published no counted result for that need.
    The need stays answered by the first; a later counted result is a contribution the same (``fund``)."""
    from . import trusted

    return (n.get("status") == "answered"
            and trusted.verdict(S.registry.verifiers.all(), vid, n["target"], at)["status"] == "verified"
            and not any(f.get("request_id") == n["id"] and f.get("verifier_id") == vid and trusted.verified(f)
                        for f in d.get("findings") or []))


def _open_need_for(d: dict, nid: str, vid: str, result_at: str | None = None) -> tuple[dict, dict]:
    """The need and the provider, when this provider may work on it: the provider's profile (its directory entry)
    covers what the need is about, and the need is still open; or, for a result published at ``result_at`` (never a
    claim), answered by another's counted result while this provider may still verify it (``verifies_answered``)."""
    n = next((x for x in d.get("needs") or [] if x["id"] == nid), None)
    if n is None:
        raise HTTPException(404, "unknown need")
    v = next((x for x in d.get("verifiers") or [] if x["id"] == vid), None)
    if v is None:
        raise HTTPException(400, "unknown provider")
    if n.get("status") not in OPEN_NEED and not (result_at and verifies_answered(d, n, vid, result_at)):
        raise HTTPException(409, f"need {nid} is {n.get('status')}" + (f" (answered by {n['finding']})" if n.get("finding") else "")
                            + (": a provider on the list publishes one counted result for it" if result_at else ""))
    if not any(m.get("target") == n["target"] for m in v.get("modules") or []):
        raise HTTPException(403, f"{v['name']}'s profile does not cover {n['target']}: add it to what you operate, "
                                 "maintain or can verify first")
    return n, v


def _unverified_again(n: dict, vid: str, verdict: dict) -> None:
    """A provider not on the trusted verifier list for a need's target publishes one result for it; another waits
    until the operator lists it (then its answer counts and may close the need)."""
    if verdict.get("status") != "verified" and vid in (n.get("unverified_by") or []):
        raise HTTPException(409, f"you published a result for need {n['id']} already, not on the list: "
                                 f"{verdict.get('why')}. Another counts once the community's operator lists you for it")
