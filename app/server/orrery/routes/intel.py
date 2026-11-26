"""Intelligence: the items on the globe (each account sees what it may), one item with its relations in
the connected platform's graph, and threat reports uploaded and structured by the model (who uploaded each is kept
in the platform's history)."""
from __future__ import annotations

import asyncio
import re

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile

from agent_backend_switch.ports import NotAvailable, Principal
from risk_triage.model import Item, Provenance, sha256_text, to_dict
from risk_triage.sources import now_iso

from .. import access, formats, history
from .. import tlp as TLP
from ..backend import TrialActor
from ..identity import CURRENT
from ..member_view import MemberView
from ..state import S
from ..store import read_text
from ..viewer import Viewer, item_view
from ..watch import list_ioc

router = APIRouter()


@router.get("/api/intel")
def intel_view(request: Request):
    v = Viewer(S, access.who(request))
    items = [item_view(b) for b in S.intel.globe_items() if v.may_see(b["id"], b["provenance"].get("tlp"))]
    classes = [S.intel.brief(i) for i in S.intel.all() if i.kind == "incident-class"]
    classes.sort(key=lambda c: -(c["stats"].get("recentLoss") or 0))
    techniques = [{"id": i.id, "title": i.title, "tactics": i.techniques} for i in S.intel.all() if i.kind == "technique"]
    from .. import freshness

    return {"items": items, "classes": classes, "techniques": techniques, "sources": freshness.source_list(),
            "errors": S.intel.errors}


@router.get("/api/items/{item_id:path}")
def item_detail(item_id: str, request: Request):
    it = S.intel.items.get(item_id)
    w = access.who(request) or {}
    if not it or not Viewer(S, w).may_see(it.id, it.provenance.tlp):
        raise HTTPException(404, "unknown item")
    mine = S.own_advisories(f"organization:{w['org']}") if w.get("org") else []
    if it.provenance.source_kind == "advisory-db" and it.id not in {i.id for i in mine}:
        raise HTTPException(404, "unknown item")  # about what another organization runs: not shared
    d = item_view(to_dict(it))
    d["addresses"] = d["addresses"][:40]
    if S.trial:
        try:
            actor = CURRENT.get()  # verified by the trial middleware for organization sessions
            who = actor if actor is not None else TrialActor(Principal(
                "cli" if w["sub"] == access.CLI_SUBJECT else "person", w["sub"], None, w.get("name") or w["sub"]))
            d["graph"] = MemberView(S.sys, who, S.provisioner.commons).related(item_id)
        except NotAvailable as e:
            d["graph"] = {"error": e.reason}
        return d
    try:
        # relations as the connected platform holds them (provenance graph of the shared records)
        d["graph"] = (MemberView(S.sys, S.provisioner.commons, S.provisioner.commons).related(item_id)
                      if S.sys.health().get("ok") else None)
    except Exception as e:  # noqa: BLE001
        d["graph"] = {"error": str(e)[:200]}
    return d


@router.post("/api/intel/reports")
async def upload_report(file: UploadFile = File(...), publisher: str = Form("uploaded report"), tlp: str = Form("GREEN"),
                        by: dict = Depends(access.signer)):
    """A threat report a platform administrator publishes for the members its TLP allows, recorded in the platform's
    history under that person (``history.platform``)."""
    tlp = TLP.require(tlp, "GREEN")  # refused before the model reads it
    by = access.recorded(by)
    data = await file.read()
    try:  # a document already in a standard format is read as that format: no model needed
        fmt, items = formats.parse_document(file.filename or "report.json", data)
    except ValueError:
        items = []
    if items:
        for x in items:
            x.provenance.tlp = TLP.strictest([x.provenance.tlp, tlp])  # the stricter of its own TLP and the one chosen
            x.provenance.publisher = x.provenance.publisher if x.provenance.publisher != "unknown publisher" else publisher
            S.intel.add(x)
            S.save_report(x)
            list_ioc(x)
        history.platform("report", items[0].id, "published", by, items=[x.id for x in items], format=fmt, tlp=tlp,
                         file=file.filename)
        await S.bus.publish({"type": "intel", "item": S.intel.brief(items[0])})
        for x in items:
            asyncio.create_task(asyncio.to_thread(reassess_after_report, x))
        return S.intel.brief(items[0]) | {"format": fmt, "items": len(items)}
    name = file.filename or "report.txt"
    text, why = read_text(name, data, "text/html" if name.lower().endswith((".html", ".htm")) else "")
    if why:  # the reader's reason, which says what to upload instead
        raise HTTPException(400, f"{name} could not be read: {why}")
    if not (text or "").strip():
        raise HTTPException(400, "could not read text from the file")
    from ..identity import CURRENT

    person = CURRENT.get()  # read with the uploader's own model, as the uploader
    if person is None:
        raise HTTPException(409, "a report is read by the model as the person who uploads it: upload it signed in")
    llm = S.llm_for(person)
    if llm is None:
        raise HTTPException(503, "the agent did not answer. Reports need a model for structured analysis.")
    result = await asyncio.to_thread(llm.run, "orrery.read-report", text[:60000],
                                     data={"filename": name, "publisher": publisher, "tlp": tlp})
    res = result.answer_json
    addrs = sorted({a.lower() for a in re.findall(r"0x[0-9a-fA-F]{40}", text)})  # only addresses present in the text
    targets = []
    for t in res.get("targets") or []:
        targets += S.resolver().text(str(t))
    h = sha256_text(text)
    it = Item(
        id=f"RPT:{h[:10]}", kind="report", title=str(res.get("title") or file.filename), summary=str(res.get("summary") or ""),
        provenance=Provenance("upload", publisher, None, now_iso(), h, published_at=res.get("date"), tlp=tlp,
                              extraction={"method": "llm", "model": llm.name, "at": now_iso(), "file": file.filename}),
        severity=res.get("severity"), targets=sorted(set(targets)), addresses=addrs,
        conditions=[str(x) for x in res.get("conditions") or []], impact=str(res.get("impact") or ""),
        remedy=str(res.get("remedy") or ""), techniques=[str(x) for x in res.get("techniques") or []],
        actors=[str(x) for x in res.get("actors") or []], date=res.get("date"), loss_usd=res.get("loss_usd"),
    )
    # the standard it fits and how, every indicator it names (not only addresses), and what no standard carries
    c = formats.classified(res, text)
    it.stats = {"standard": c["standard"], "indicators": c["indicators"], "vulnerabilities": c["vulnerabilities"]}
    it.related = c["vulnerabilities"]
    S.intel.add(it)
    S.save_report(it)
    list_ioc(it)  # by its TLP: the addresses of a need-to-know report alert only its audience
    history.platform("report", it.id, "published", by, items=[it.id], format="read by the model", tlp=tlp,
                     file=file.filename, model=llm.name)
    await S.bus.publish({"type": "intel", "item": S.intel.brief(it)})
    asyncio.create_task(asyncio.to_thread(reassess_after_report, it))
    return S.intel.brief(it)


def reassess_after_report(it: Item) -> list[str]:
    """After a report is added: first the fast path, at once and without a model: the report is matched against every
    organization that may read it (the addresses, packages and dependencies in its files), and a match raises the
    alert and opens the incident (``fast_path``). Then it is published (the agents read it from the platform), and the
    agent of each analysed organization it concerns triages this one report (``targeted``), not a full re-analysis.
    Returns the organizations whose triage started (or waits)."""
    from .. import fast_path

    concerned = report_concerns(it)
    matched = {d["org"] for d in fast_path.on_items([it], "upload", triage=False)}
    S.request_sync()
    S._sync_done.wait(timeout=1800)
    note = (f"A threat report was added: {it.title} (about {', '.join(it.targets) or 'no named target'}). "
            "Check whether it applies to this organization.")
    touched = [oid for oid in sorted(set(concerned) | matched)
               if S.triage_item(oid, it.id, note)]
    if touched:
        S.emit({"type": "intel", "item": S.intel.brief(it), "reassessed": touched})
    return touched


def report_concerns(it: Item) -> list[str]:
    """The analysed organizations a report concerns: those that may read it (by its TLP) and that depend on what it
    names or hold an address it lists; a report that names nothing known concerns every organization that may read it."""
    out = []
    for m in S.orgs.list():
        org = S.orgs.doc(m["id"], "org").read()
        if not org or not Viewer(S, {"org": m["id"]}).may_see(it.id, it.provenance.tlp, check_share=False):
            continue
        deps = {t for c in org.get("components", []) for t in c.get("depends_on", [])}
        own = {a.lower() for c in org.get("components", []) for a in c.get("addresses", [])}
        if not it.targets and not it.addresses or deps & set(it.targets) or own & set(it.addresses):
            out.append(m["id"])
    return out
