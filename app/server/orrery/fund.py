"""The verification fund's records: each contribution recorded on the community's records, shown to the organization
that made it and to the deployment's operator, reviewed by the operator, and each quarter closed into the ledger. The
rule that turns confirmed contributions into amounts is ``fund_rule`` (provisional), the only place that computes one.

A contribution is recorded on the record it is about, always within a person's action (``contribution``):

* a member's signal on a need, when it discloses it (``routes/disclosure.py``): sharing from its own risk analysis,
  one per organization and need (disclosed again, the signal keeps its contribution);
* a provider's result, when it is published (``first_line.submit_finding``): verifying another organization's risk,
  when the result counts and another organization asked the need, one per provider and need (``not_verifying``);
* a report or advisory, when it is published (``first_line._publish_share``): the kind the person who approved it
  chose, sharing from its own risk analysis unless they chose otherwise (the team's rule records that kind).

Who disclosed or approved is in the organization's history, never on the contribution, so that an anonymous asker stays
anonymous. A result's contribution is its provider's organization's, as its provider id says (``org-<alias>``), whatever
the directory says later. A contribution belongs to the quarter in which it was first recorded (its own ``at``); one
recorded before the fund's first quarter (``since``) is what was done all the same, and its quarter, before the fund,
has no share and is neither reviewed nor closed. An organization sees its own contributions and, of the others, each
kind's count (``org_view``); the operator sees every contribution with its contributor as the members see it, an
anonymous asker as "anonymous institution", and of a record shared on a need-to-know basis that the operator is not
an audience of, only its kind, id and TLP (``admin_view``); confirms, changes or refuses each kind with why, naming the
obligation or agreement when it confirms one as required (``review``), and closes a quarter once it is over and none
waits (``close``), on the administration screen only. A closed quarter keeps its amounts and the rule it was closed
under.
"""
from __future__ import annotations

import re
import secrets

from risk_triage.sources import now_iso

from . import fund_rule
from . import tlp as TLP

BASIS_MAX = 300  # characters of the obligation or agreement a required contribution names
WHY_MAX = 400  # characters of why the operator changed or refused a kind
QUARTER = re.compile(r"^\d{4}-Q[1-4]$")
ANONYMOUS = "anonymous institution"


def _basis(basis) -> str:
    """The obligation or agreement a required contribution names; ValueError, with why, for none or a longer one."""
    basis = str(basis or "").strip()
    if not basis or len(basis) > BASIS_MAX:
        raise ValueError(f"basis: which obligation or agreement requires it, in at most {BASIS_MAX} characters")
    return basis


def contribution(type: str, basis: str | None = None) -> dict:
    """A new contribution of kind ``type``, recorded now; a required one names the obligation or agreement that requires
    it (``basis``). ValueError, with why, for any other."""
    if type not in fund_rule.TYPES:
        raise ValueError(f"contribution type: one of {', '.join(fund_rule.TYPES)}")
    out = {"id": f"CT-{secrets.token_hex(6)}", "type": type, "at": now_iso()}
    if type == "required":
        out["basis"] = _basis(basis)
    return out


def own(c: dict) -> dict:
    """A contribution as the organization that made it sees it: who reviewed it stays with the operator."""
    return {**c, "review": {k: v for k, v in c["review"].items() if k != "by"}} if c.get("review") else dict(c)


def not_verifying(community: dict, need: dict, provider: dict, counted: bool) -> str | None:
    """Why a result of ``provider`` (a directory entry) for ``need`` is not recorded as verifying another organization's
    risk, or None when it is: it counts (``trusted.verdict``), an organization acts for the provider, another
    organization asked the need, and no result of this provider for it is recorded so already."""
    if not counted:
        return "a result not on the list is not a contribution"
    if not provider.get("org"):
        return "a sample entry of the directory: no organization acts for it"
    if not {s.get("from") for s in need.get("requesters") or []} - {None, provider["org"]}:
        return "only your own organization asked it: not another organization's risk"
    prior = next((f for f in community.get("findings") or [] if f.get("request_id") == need["id"]
                  and f.get("verifier_id") == provider["id"] and f.get("contribution")), None)
    if prior:
        return f"your result {prior['id']} for this need is recorded as a contribution already: one per provider and need"
    return None


# ------------------------------------------------------------------ what was contributed
def provider_org(vid) -> str | None:
    """The organization whose provider side ``vid`` is (``org-<alias>``: ``trusted.verifier_id``); None for a sample
    entry of the directory, which no organization acts for."""
    vid = str(vid or "")
    return vid[4:] if vid.startswith("org-") else None


def collect(community: dict) -> list[dict]:
    """Every contribution on the community's records: its kind, review and quarter, the record it is on (``record``:
    its kind, id, title and TLP, and what the operator reviews it by: of a result, whether it is its provider's own
    declaration, what it found and whether the need was answered already when it was published; of a report or
    advisory, its kind and targets), the organization that made it (``org``, for the ledger: a result's is its
    provider's, ``provider_org``) and that organization as the members see it (``from``)."""
    from .commons import need_tlp

    names = {m.get("id"): m.get("name") for m in community.get("members") or []}
    needs = {n.get("id"): n for n in community.get("needs") or []}
    found = {f.get("id"): f for f in community.get("findings") or []}
    out = []
    seen: set[str] = set()

    def add(c, kind, rec, org, shown, tlp, **facts):
        if c["id"] in seen:
            return  # re-disclosure keeps the original contribution; the withdrawn signal is history, not another credit
        seen.add(c["id"])
        out.append({**c, "quarter": fund_rule.quarter(c["at"]), "org": org, "from": shown,
                    "record": {"kind": kind, "id": rec.get("id"), "title": rec.get("title"), "tlp": tlp, **facts}})

    for n in needs.values():
        for s in [*(n.get("requesters") or []), *(n.get("withdrawn_requesters") or [])]:
            if s.get("contribution"):
                add(s["contribution"], "need", n, s.get("from"),
                    ANONYMOUS if s.get("anonymous") else names.get(s.get("from")) or "an institution", need_tlp(n))
    for f in found.values():
        if f.get("contribution"):
            answer = found.get((needs.get(f.get("request_id")) or {}).get("finding"))
            add(f["contribution"], "result", f, provider_org(f.get("verifier_id")), f.get("verifier_name"), f.get("tlp"),
                first_party=(f.get("verification") or {}).get("first_party"), result=f.get("result"),
                after_answered=bool(answer and answer.get("id") != f.get("id")
                                    and str(answer.get("at") or "") <= str(f.get("at") or "")))
    for r in community.get("reports") or []:
        if r.get("contribution"):
            add(r["contribution"], "report", r, r.get("org"), r.get("publisher"), r.get("tlp"),
                report_kind=r.get("report_kind"), targets=r.get("targets") or [])
    return out


def counted_as(c: dict) -> str | None:
    """The kind a contribution counts as: the operator's when confirmed; None while it waits or once refused."""
    r = c.get("review") or {}
    return (r.get("type") or c["type"]) if r.get("status") == "confirmed" else None


def _fund(community: dict) -> dict:
    f = community.get("fund") or {}
    return {"name": f.get("name"), "funded_by": f.get("funded_by"), "since": f.get("since")}


def _closed(community: dict, q: str) -> dict | None:
    return next((x for x in (community.get("fund") or {}).get("closed") or [] if x.get("quarter") == q), None)


def _before_fund(community: dict, q: str) -> bool:
    """Whether quarter ``q`` is before the fund's first quarter: it has no fund to give a share of."""
    since = (community.get("fund") or {}).get("since")
    return bool(since) and q < since


def _quarter(community: dict, q: str, items: list[dict]) -> tuple[dict, dict[str, float]]:
    """Quarter ``q``: each kind's share of its fund, how many contributions of it were confirmed and what one is as a
    share of the fund, and what is unspent; closed, as its closing kept them, else as it would be if it closed now;
    before the fund's first quarter (``before_fund``), each kind's confirmed count and no share. With each confirmed
    contribution's share of the quarter's fund."""
    closed = _closed(community, q)
    if _before_fund(community, q):
        counted = [counted_as(c) for c in items if c["quarter"] == q]
        return {"quarter": q, "closed": None, "before_fund": True, "total": 0, "unspent": 0,
                "kinds": [{"type": k, "share": None, "confirmed": counted.count(k), "each": None, "unspent": False}
                          for k in fund_rule.TYPES]}, {}
    if closed:
        kinds, total = {p["type"]: p for p in closed["parts"]}, closed["total"]
        shares = {x["contribution"]: x["share"] for x in community.get("ledger") or [] if x.get("quarter") == q}
    else:
        total = float((community.get("fund") or {}).get("total_usdc_per_quarter") or 0)
        kinds = fund_rule.split(total, {c["id"]: counted_as(c) for c in items
                                        if c["quarter"] == q and counted_as(c)})["kinds"]
        shares = {c["id"]: kinds[counted_as(c)]["share"] / kinds[counted_as(c)]["count"]
                  for c in items if c["quarter"] == q and counted_as(c) in kinds}
    view = {"quarter": q, "closed": {k: closed[k] for k in ("at", "rule")} if closed else None, "before_fund": False,
            "total": total,
            "kinds": [{"type": k, "share": v["share"], "confirmed": v["count"],
                       "each": round(v["share"] / v["count"], 4) if v["count"] else None, "unspent": not v["count"]}
                      for k, v in kinds.items()],
            "unspent": round(sum(v["share"] for v in kinds.values() if not v["count"]), 4)}
    return view, {cid: round(s, 4) for cid, s in shares.items()}


def _states(items: list[dict], kind: str) -> dict:
    """How many contributions of ``kind`` (as recorded) are confirmed, wait for review, or were refused."""
    of = [c for c in items if (counted_as(c) or c["type"]) == kind]
    status = [(c.get("review") or {}).get("status") for c in of]
    return {"confirmed": status.count("confirmed"), "pending": status.count(None), "refused": status.count("refused")}


def org_view(community: dict, oid: str, now: str | None = None) -> dict:
    """What organization ``oid`` sees of the fund: its own contributions (each with its review, never who reviewed it,
    and its share of its quarter's fund once confirmed), this quarter's kinds with each one's confirmed count across
    the community and its own counts, its share of this quarter so far, and its rows of the closed quarters' ledger.
    Of the other organizations' contributions, only each kind's count."""
    items = collect(community)
    q = fund_rule.quarter(now or now_iso())
    view, shares = _quarter(community, q, items)
    mine = [c for c in items if c["org"] == oid]
    now_mine = [c for c in mine if c["quarter"] == q]
    view["kinds"] = [{**k, "yours": _states(now_mine, k["type"])} for k in view["kinds"]]
    view["your_share"] = round(sum(shares.get(c["id"], 0) for c in now_mine), 4)
    for earlier in {c["quarter"] for c in mine} - {q}:
        shares.update(_quarter(community, earlier, items)[1])
    return {**_fund(community), "quarter": view,
            "contributions": [{**own({k: v for k, v in c.items() if k not in ("org", "from")}),
                               "share": shares.get(c["id"])} for c in mine],
            "ledger": [x for x in community.get("ledger") or [] if x.get("to") == oid],
            "fund_rule": fund_rule.described()}


def _as_the_operator_sees(c: dict, readable) -> dict:
    """Contribution ``c`` as the operator sees it: without its organization's id (``org``, the ledger's); of a record
    ``readable`` says the operator is not an audience of, its kind, id, TLP and what it is, never its title, its
    targets or who made it (``restricted``)."""
    row = {k: v for k, v in c.items() if k != "org"}
    if readable(c["record"]):
        return row
    rec = {k: v for k, v in c["record"].items() if k not in ("title", "targets")}
    return {**{k: v for k, v in row.items() if k != "from"}, "record": {**rec, "restricted": True}}


def admin_view(community: dict, quarter: str | None = None, now: str | None = None, readable=None) -> dict:
    """The operator's view of quarter ``quarter`` (this one when None): each contribution with its kind, the record it
    is on and what the operator reviews it by, its contributor as the members see it (an anonymous asker stays
    anonymous), the obligation a required one names, its review and its share of the quarter's fund once confirmed;
    each kind's counts; whether the quarter is over, closed or before the fund, and how many contributions wait for
    review. ``readable(record)``: whether the operator may read a record (``Viewer.may_see`` for an account acting for
    no organization); by its TLP when None, a record shared on a need-to-know basis being no one's but its audience's."""
    readable = readable or (lambda rec: not TLP.need_to_know(rec.get("tlp")))
    current = fund_rule.quarter(now or now_iso())
    q = quarter or current
    if not QUARTER.match(q):
        raise ValueError("quarter: a quarter such as 2026-Q4")
    items = collect(community)
    view, shares = _quarter(community, q, items)
    these = [c for c in items if c["quarter"] == q]
    view["kinds"] = [{**k, **_states(these, k["type"])} for k in view["kinds"]]
    view.update(over=current > q, pending=sum(1 for c in these if not c.get("review")))
    quarters = {c["quarter"] for c in items} | {x["quarter"] for x in (community.get("fund") or {}).get("closed") or []}
    return {**_fund(community), "quarter": view, "quarters": sorted(quarters | {current, q}, reverse=True),
            "contributions": [{**_as_the_operator_sees(c, readable), "share": shares.get(c["id"])}
                              for c in sorted(these, key=lambda c: c["at"])],
            "fund_rule": fund_rule.described()}


# ------------------------------------------------------------------ the operator's review and the quarter's closing
def _find(d: dict, cid: str) -> dict:
    for c in ([s.get("contribution") for n in d.get("needs") or [] for s in n.get("requesters") or []]
              + [x.get("contribution") for many in ("findings", "reports") for x in d.get(many) or []]):
        if c and c.get("id") == cid:
            return c
    raise LookupError(f"unknown contribution {cid}")


def review(cid: str, status: str, type: str | None, why: str | None, by: dict, basis: str | None = None) -> dict:
    """The operator's review of contribution ``cid``: ``confirmed`` as the kind ``type`` (its recorded kind when None),
    or ``refused``; changing its kind or refusing it says why, and confirming it as required names the obligation or
    agreement that requires it (``basis``) when the contribution names none. Kept on the contribution and in the
    platform's history; the contribution of a closed quarter, or of one before the fund, is not changed
    (``registry.Conflict``). ValueError, with why, for a review that is not valid; LookupError for an unknown
    contribution."""
    from . import history
    from .registry import Conflict
    from .state import S

    if status not in ("confirmed", "refused"):
        raise ValueError("status: confirmed or refused")
    why = str(why or "").strip()
    if len(why) > WHY_MAX:
        raise ValueError(f"why: at most {WHY_MAX} characters")
    named = {}

    def upd(d):
        c = _find(d, cid)
        kind = str(type) if type else c["type"]
        if kind not in fund_rule.TYPES:
            raise ValueError(f"type: one of {', '.join(fund_rule.TYPES)}")
        if (status == "refused" or kind != c["type"]) and not why:
            raise ValueError("why: say why you change its kind or refuse it")
        if status == "confirmed" and kind == "required" and (basis or not c.get("basis")):
            named["basis"] = _basis(basis)
        q = fund_rule.quarter(c["at"])
        if _closed(d, q):
            raise Conflict(f"{q} is closed: its contributions and amounts stay as they were closed")
        if _before_fund(d, q):
            raise Conflict(f"{q} is before the fund's first quarter ({d['fund']['since']}): nothing of it is reviewed or "
                           "paid")
        c["review"] = {"status": status, "type": kind, **({"why": why} if why else {}), **named, "by": by,
                       "at": now_iso()}
        return dict(c, quarter=q)

    c = S.community.update(upd)
    history.platform("fund", cid, status, by, type=c["review"]["type"], quarter=c.pop("quarter"),
                     **({"why": why} if why else {}), **named)
    return c


def close(quarter: str, by: dict, now: str | None = None) -> dict:
    """Close ``quarter``, once it is over (at ``now``) and no contribution of it waits for review: the ledger gets each
    confirmed contribution's amount and share, with the rule's id, and the fund the quarter's parts and what was
    unspent. Closed once, never before the fund's first quarter; a later change of the rule rewrites none of it."""
    from . import history
    from .registry import Conflict
    from .state import S

    if not QUARTER.match(quarter or ""):
        raise ValueError("quarter: a quarter such as 2026-Q4")
    at = now or now_iso()

    def upd(d):
        f = d.setdefault("fund", {})
        if quarter < (f.get("since") or quarter):
            raise Conflict(f"the fund starts in {f['since']}: {quarter} is before it")
        if fund_rule.quarter(at) <= quarter:
            raise Conflict(f"{quarter} is not over yet: a quarter is closed once it is over")
        if _closed(d, quarter):
            raise Conflict(f"{quarter} is closed already")
        these = [c for c in collect(d) if c["quarter"] == quarter]
        waiting = [c["id"] for c in these if not c.get("review")]
        if waiting:
            raise Conflict(f"{len(waiting)} contribution(s) of {quarter} still wait for your review: confirm, change or "
                           "refuse each first")
        total = float(f.get("total_usdc_per_quarter") or 0)
        s = fund_rule.split(total, {c["id"]: counted_as(c) for c in these if counted_as(c)})
        rows = [{"quarter": quarter, "contribution": c["id"], "to": c["org"], "type": counted_as(c),
                 "share": round(s["kinds"][counted_as(c)]["share"] / s["kinds"][counted_as(c)]["count"], 4),
                 "amount": s["amounts"][c["id"]], "rule": fund_rule.RULE_ID} for c in these if counted_as(c)]
        d.setdefault("ledger", []).extend(rows)
        entry = {"quarter": quarter, "by": by, "at": at, "rule": fund_rule.RULE_ID, "total": total,
                 "parts": [{"type": k, **v} for k, v in s["kinds"].items()], "unspent": s["unspent"]}
        f.setdefault("closed", []).append(entry)
        return entry, len(rows)

    entry, n = S.community.update(upd)
    history.platform("fund", quarter, "closed", by, rule=entry["rule"], contributions=n, unspent=entry["unspent"])
    return entry
