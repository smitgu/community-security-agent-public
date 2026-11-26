"""What one signed-in account may see of the community's shared state.

Records shared on a need-to-know basis (TLP:AMBER, AMBER+STRICT and RED in effect, and what a source that concerns
some members only gave) reach only the members the audience policy names (``commons.audience_policy``, as the
relationships registry says). This policy also determines whom the backend shares each record with. A record
an embargo released is every member's, whatever its items' own TLP said. Every route and live event that carries
shared records applies it per request:

* a need-to-know result, report, need or alert is shown only to a session acting for an organization the policy
  names. Routes show it once the backend confirms the organization has the share;
* who a report reached, and whom a result's re-analysis touched, travel as counts, never as lists;
* a route or an agent tool addressed by a need's id answers for a need the account may not see exactly as for no such
  need (``Viewer.need``), and a need it may not see is never joined (``routes/disclosure.py``);
* who disclosed a need is visible only to the one who did, in every answer (``anonymize``: each JSON answer, live
  event and agent tool output passes it); an organization that disclosed
  anonymously is not listed as a member, and a member is listed as depending only on what it
  disclosed under its name, in a need the account may see;
* what a signal, a result or a report is recorded as for the verification fund (its ``contribution``) is shown only
  to the organization that made it, without who reviewed it (``fund.own``); the fund itself and its ledger are in
  no view of the community (``fund.org_view``, ``fund.admin_view``).
"""
from __future__ import annotations

from . import fund
from . import tlp as TLP


def is_restricted(tlp) -> bool:
    """Shared on a need-to-know basis: AMBER and above, and anything that is not a TLP 2.0 label."""
    return TLP.need_to_know(tlp)


def need_id(n: dict) -> str:
    """A disclosed need's item id in the shared records."""
    return f"NEED:{n.get('id')}"


class Viewer:
    """One session's view. ``w`` is the session (``org``: the organization it acts for); ``S`` the server state, which
    gives the live community's shared records and audiences (``S.member_records()``) and confirms a record's share
    with an organization (``S.shared_with(alias, record_key)``)."""

    def __init__(self, S, w: dict | None):
        w = w or {}
        self.S, self.oid = S, w.get("org")
        self.principal = f"organization:{self.oid}" if self.oid else None
        self._audience: dict[str, tuple[str, set[str] | None]] | None = None

    def published(self) -> dict[str, tuple[str, set[str] | None]]:
        """Item id -> (its backend record key, the principals the policy shares it with, or None when the record
        is every member's), for every item of a published record."""
        if self._audience is None:
            self._audience = {}
            for r in self.S.member_records():
                for it in r.items:
                    self._audience[it.id] = (r.key, set(r.audience or []) if r.restricted else None)
        return self._audience

    def may_see_need(self, n: dict, *, check_share: bool = True) -> bool:
        """A need: by the policy, like any record; and always by the organizations that disclosed it."""
        from .commons import need_tlp

        if self.oid and any(x.get("from") == self.oid for x in n.get("requesters") or []):
            return True
        return self.may_see(need_id(n), need_tlp(n), check_share=check_share)

    def need(self, community: dict, nid, *, check_share: bool = True) -> dict | None:
        """The need ``nid`` when this account may see it, else None: one it may not see and one that does not exist are
        the same to whatever is addressed by a need's id."""
        n = next((x for x in community.get("needs") or [] if x.get("id") == nid), None)
        return n if n is not None and self.may_see_need(n, check_share=check_share) else None

    def may_see(self, iid: str | None, tlp=None, *, check_share: bool = True) -> bool:
        ent = self.published().get(iid or "")
        if ent is None:
            return not is_restricted(tlp)  # restricted, but not among the published records: no one
        key, allowed = ent
        if allowed is None:  # every member's (an embargo released it, if its own TLP said otherwise)
            return True
        if not self.principal or self.principal not in allowed:
            return False
        return not check_share or bool(self.S.shared_with(self.oid, key))


def audience_of(S, iid: str, tlp=None) -> set[str] | None:
    """The principals an item is shared with: None when its record is every member's; no one when it is restricted
    (by ``tlp``) and not among the published records."""
    ent = Viewer(S, None).published().get(iid)
    if ent is None:
        return set() if is_restricted(tlp) else None
    return ent[1]


def shared_openly(S, it) -> bool:
    """Whether every member reads item ``it``: its published record is every member's (as the relationships decide);
    an item that is not published, by its own TLP."""
    ent = Viewer(S, None).published().get(it.id)
    return not is_restricted(it.provenance.tlp) if ent is None else ent[1] is None


# ------------------------------------------------------------------ redaction
def reach_count(d: dict, key: str = "audience_ids") -> dict:
    """``d`` with the list under ``key`` replaced by its length (``<key without _ids>_count``)."""
    if key not in d:
        return d
    out = {k: v for k, v in d.items() if k != key}
    out[key.removesuffix("_ids") + "_count"] = len(d.get(key) or [])
    return out


def without_bookkeeping(r: dict) -> dict:
    """A record without Orrery's own bookkeeping (``delivery.public``): of its delivery (whom it told is in no view) and
    of the verification fund (its ``contribution``, shown to the organization that made it only: ``own_contribution``)."""
    return {k: v for k, v in r.items() if k not in ("delivery", "delivered", "contribution", "withdrawal_private",
                                                 "withdrawal_delivery", "withdrawn_requesters")}


def own_contribution(view: dict, r: dict, mine: bool) -> dict:
    """``view`` of record ``r`` with what ``r`` is recorded as for the verification fund, when ``mine``: its
    organization's own record (``fund.own``)."""
    return {**view, "contribution": fund.own(r["contribution"])} if mine and r.get("contribution") else view


def report_view(r: dict, oid: str | None = None) -> dict:
    """A member's report as others see it: whom it reached, as a count; what it is recorded as for the verification
    fund, only to the organization ``oid`` that published it."""
    return own_contribution(reach_count(without_bookkeeping(r)), r, bool(oid) and r.get("org") == oid)


def finding_view(f: dict, oid: str | None = None) -> dict:
    """A provider's result as others see it: its public evidence links, not the files and lines it cites (a
    result stored before they were withheld keeps them only in Orrery's own copy); what it is recorded as for the
    verification fund, only to the organization ``oid`` whose provider published it."""
    from .share import public_disclosure, public_evidence

    out = {**without_bookkeeping(f), "evidence": public_evidence(f.get("evidence"))}
    if "disclosure" in f:
        out["disclosure"] = public_disclosure(f["disclosure"])
    return own_contribution(out, f, bool(oid) and f.get("verifier_id") == f"org-{oid}")


def item_view(d: dict) -> dict:
    """An item (or its brief) as others see it: a report's named recipients, as a count."""
    st = d.get("stats")
    if isinstance(st, dict) and "audience_ids" in st:
        return {**d, "stats": reach_count(st)}
    return d


def redact_need(n: dict, oid: str | None) -> dict:
    """A disclosed need shows how many organizations share it; who asked, and what its signal is recorded as for the
    verification fund, are visible only to the asker. Which providers published an unverified result for it is
    Orrery's own bookkeeping (each result shows its provider to whom may see it)."""
    def one(d):
        if not isinstance(d, dict):  # an asker named by its alias alone
            return d if d == oid else None
        if d.get("from") not in (None, oid):
            return {**{k: v for k, v in d.items() if k != "contribution"}, "from": None}
        if d.get("contribution"):
            d = {**d, "contribution": fund.own(d["contribution"])}
        return d

    return {**{k: v for k, v in n.items() if k not in ("unverified_by", "withdrawn_requesters", "topic_hash")},
            "requesters": [one(d) for d in n.get("requesters") or []]}


def anonymize(data, oid: str | None):
    """``data`` (any answer: a route's, a live event, an agent tool's output) with every need in it, wherever it is (a
    mapping with a list of ``requesters``), as ``redact_need`` shows it to ``oid``: who asked, only to the asker. The
    one rule every answer passes, whatever made it (``access.Anonymized``, ``routes/live.py``, ``Member.outgoing``)."""
    if isinstance(data, dict):
        out = {k: anonymize(v, oid) for k, v in data.items()}
        return redact_need(out, oid) if isinstance(out.get("requesters"), list) else out
    if isinstance(data, list | tuple):
        return [anonymize(x, oid) for x in data]
    return data


def public_members(community: dict, oid: str | None) -> list[dict]:
    """The members as ``oid`` sees them. An organization that joined by disclosing a need is listed only
    with what it disclosed under its name, and not at all when it disclosed only anonymously. Seeded
    sample members are listed as they are; a member sees its own entry whole."""
    named: dict[str, set] = {}
    for n in community.get("needs") or []:
        for x in n.get("requesters") or []:
            if x.get("from") and not x.get("anonymous"):
                named.setdefault(x["from"], set()).add(n.get("target"))
    out = []
    for m in community.get("members") or []:
        if m.get("sample") or m.get("id") == oid:
            out.append(m)
            continue
        deps = [t for t in m.get("depends_on") or [] if t in named.get(m.get("id"), set())]
        if deps:
            out.append({**m, "depends_on": deps})
    return out


def visible_needs(community: dict, viewer: Viewer, *, check_share: bool = True) -> dict:
    """The community document without the needs this account may not see (a need disclosed above GREEN
    reaches only the organizations it concerns), so nothing built from it (the members listed as depending
    on something, a provider's open needs) shows them either."""
    from .trial_results import hides_reply

    visible = {**community, "needs": [n for n in community.get("needs") or []
                                      if viewer.may_see_need(n, check_share=check_share)]}
    if recommendations := community.get("recommendations"):
        visible["recommendations"] = {k: v for k, v in recommendations.items() if not hides_reply(viewer.S, v)}
    return visible


def community_view(community: dict, viewer: Viewer) -> dict:
    """The community document as one account may see it: without the verification fund and its ledger, which each
    organization sees of its own (``fund.org_view``)."""
    oid = viewer.oid
    community = visible_needs(community, viewer)
    d = {k: v for k, v in community.items() if k not in ("fund", "ledger")}
    d["findings"] = [finding_view(f, oid) for f in community.get("findings") or []
                     if viewer.may_see(f.get("id"), f.get("tlp"))]
    d["reports"] = [report_view(r, oid) for r in community.get("reports") or [] if viewer.may_see(r.get("id"), r.get("tlp"))]
    d["needs"] = [redact_need(n, oid) for n in community.get("needs") or []]
    d["members"] = public_members(community, oid)
    # a provider's ranking of the needs is its own agent's work
    d["recommendations"] = {k: v for k, v in (community.get("recommendations") or {}).items() if oid and k == f"org-{oid}"}
    return d


def event_view(ev: dict, oid: str | None, may) -> bool:
    """Shapes a shared live event for one session (in place); False when it must not go there.
    ``may(item id, tlp)`` says whether the session may see a shared item."""
    t = ev.get("type")
    if t == "report":
        rep = ev.get("report") or {}
        reached = ev.get("reached") or []
        if not (rep.get("org") == oid or oid in reached) or not may(rep.get("id"), rep.get("tlp")):
            return False
        ev["report"] = report_view(rep)
        ev["reached"], ev["reached_count"] = ([oid] if oid in reached else []), len(reached)
    elif t == "finding":
        f = ev.get("finding") or {}
        touched = ev.get("reassessed") or []
        ev["reassessed"], ev["reassessed_count"] = ([oid] if oid in touched else []), len(touched)
        if f and not may(f.get("id"), f.get("tlp")):
            ev["finding"] = None
    elif t == "intel":
        it = ev.get("item")
        if it and not may(it.get("id"), (it.get("provenance") or {}).get("tlp")):
            return False
        if it:
            ev["item"] = item_view(it)
        if isinstance(ev.get("reassessed"), list):
            touched = ev["reassessed"]
            ev["reassessed"], ev["reassessed_count"] = ([oid] if oid in touched else []), len(touched)
    elif t == "community" and ev.get("need"):
        from .commons import need_tlp

        if not may(need_id(ev["need"]), need_tlp(ev["need"])):
            return False
        ev["need"] = redact_need(ev["need"], oid)
    elif t == "alert" and ev.get("record"):  # an alert drawn from a need-to-know record: only its audience
        return may(ev["record"], ev.get("tlp") or "RED")
    elif t == "block" and isinstance(ev.get("flows"), list):
        ev["flows"] = [flow_view(f, may) for f in ev["flows"]]
    return True


def flow_view(f: dict, may) -> dict:
    """A chain flow as a session sees it: which listed address it touches is named only to those who may see
    the record that lists it."""
    if not f.get("ioc") or may(f["ioc"], None):
        return f
    return {k: v for k, v in f.items() if k not in ("ioc", "sanctioned")}
