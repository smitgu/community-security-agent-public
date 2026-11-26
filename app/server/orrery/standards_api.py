"""Standard documents in and out: ingest documents in a standard format (CSAF 2.0, CycloneDX, OpenVEX, STIX 2.1,
OSV, CACAO 2.0; ``formats.py``), and the standards view (where existing standards stop and the method takes over): the map with
its candidate standards, as JSON or Markdown for standards discussions, each row's links
to the organization's own records, and the ladder whose rungs open what they rest on."""
from __future__ import annotations

import asyncio
import time
from pathlib import Path

from fastapi import APIRouter, Depends, File, HTTPException, Request, Response, UploadFile

from risk_triage.model import org_from_dict
from risk_triage.model import Chokepoint, Assessment, Evidence

from . import access, exports, formats
from .ladder import ladder, ladder_for_chokepoint
from .standards_map import STANDARDS_MAP, map_document
from .standards_yours import yours
from .viewer import Viewer, community_view

router = APIRouter()


# a document in a standard format, read as that format (formats.py)
parse_document = formats.parse_document


def _assessment(d: dict) -> Assessment:
    d = dict(d)
    d["evidence"] = [Evidence(**e) for e in d.get("evidence", [])]
    return Assessment(**d)


def _chokepoint(d: dict) -> Chokepoint:
    return Chokepoint(**d)


def install(app, S, state_dir: Path) -> None:
    from .watch import list_ioc

    docs_dir = state_dir / "documents"
    docs_dir.mkdir(parents=True, exist_ok=True)

    def load_saved() -> int:
        n = 0
        for f in sorted(docs_dir.glob("*.json")):
            try:
                _, items = parse_document(f.name, f.read_bytes())
                for it in items:
                    S.intel.add(it)
                    list_ioc(it)  # by its TLP: a need-to-know record's addresses alert only its audience
                n += len(items)
            except Exception:
                continue
        return n

    S.load_saved_documents = load_saved

    @router.get("/api/standards")
    def standards_view(request: Request):
        viewer = Viewer(S, access.who(request))
        items = [item for item in S.intel.all()
                 if viewer.may_see(item.id, item.provenance.tlp, check_share=False)]
        count = lambda k: sum(1 for i in items if i.kind == k)
        cwe = sorted({c for i in items if i.kind == "advisory" for c in i.stats.get("cwe", [])})
        return {
            "map": STANDARDS_MAP,
            "counts": {
                "advisories (OSV: CVE/GHSA/MAL, and notices of the RSS and CSAF sources)": count("advisory"),
                "supplier VEX statements (CSAF / CycloneDX)": sum(len(i.stats.get("statements", [])) for i in items if i.kind == "vex"),
                "STIX bundles": sum(1 for i in items if i.kind == "report" and i.id.startswith("STIX:")),
                "techniques (MITRE AADAPT, and ATT&CK when its source is on)": count("technique"),
                "CWE ids referenced": len(cwe),
                "IoC addresses (OFAC, FBI, STIX)": sum(len(i.addresses) for i in items if i.addresses),
                "verification results (in-toto / STIX)": count("finding"),
            },
            "documents": [f.name for f in sorted(docs_dir.glob("*.json"))],
            # per row of the list, the documents and reports ingested in its format (what this viewer may see)
            "ingested": formats.ingested(items),
        }

    @router.get("/api/standards/export")
    def standards_export(format: str = "json"):
        """The map for standards discussions: ``format=json`` or ``format=md``, from the same rows."""
        try:
            text = map_document(format)
        except ValueError as e:
            raise HTTPException(400, str(e)) from e
        ext, media = ("json", "application/json") if format == "json" else ("md", "text/markdown; charset=utf-8")
        return Response(text, media_type=media,
                        headers={"content-disposition": f'attachment; filename="orrery-standards.{ext}"'})

    @router.get("/api/orgs/{oid}/standards")
    def standards_yours(oid: str, request: Request):
        """Per row of the map, links to this organization's own records (only the rows the screen cannot fill)."""
        if not S.orgs.exists(oid):
            raise HTTPException(404, "unknown organization")
        community = community_view(S.community.read(), Viewer(S, access.who(request)))
        return {"yours": yours(oid, S.orgs.doc(oid, "org").read() or None, S.orgs.doc(oid, "triage").read() or None,
                               S.intel.items, community, S.orgs.doc(oid, "profile").read() or None)}

    @router.post("/api/intel/documents")
    async def upload_document(file: UploadFile = File(...), by: dict = Depends(access.signer)):
        """A document in a standard format a platform administrator publishes for everyone, recorded in the platform's
        history under that person."""
        by = access.recorded(by)
        data = await file.read()
        try:
            fmt, items = parse_document(file.filename or "document.json", data)
        except ValueError as e:
            raise HTTPException(400, str(e)) from e
        (docs_dir / f"{int(time.time())}-{Path(file.filename or 'doc.json').name}").write_bytes(data)
        for it in items:
            S.intel.add(it)
            list_ioc(it)
        from . import history

        history.platform("document", items[0].id if items else file.filename or "document", "published", by,
                         items=[i.id for i in items], format=fmt, file=file.filename)
        # the fast path first: matched against every organization's files, an alert and an incident at once
        from . import fast_path

        await asyncio.to_thread(fast_path.on_items, items, "upload", triage=False)
        # Publish the documents before triage so agents find them in shared records.
        await asyncio.to_thread(lambda: (S.request_sync(), S._sync_done.wait(timeout=1800)))
        touched = []
        note = (f"New shared documents were added ({fmt}): " + ", ".join(i.title for i in items[:5])
                + ". Check whether they apply to this organization.")
        for m in S.orgs.list():  # each organization's agent triages these documents only (``targeted``)
            see = Viewer(S, {"org": m["id"]})
            mine = [i for i in items if see.may_see(i.id, i.provenance.tlp, check_share=False)]
            if [i for i in mine if S.triage_item(m["id"], i.id, note)]:
                touched.append(m["id"])
        await S.bus.publish({"type": "intel", "item": S.intel.brief(items[0]) if items else None, "reassessed": touched})
        return {"format": fmt, "items": [S.intel.brief(i) for i in items], "reassessed": touched}

    @router.get("/api/orgs/{oid}/ladder")
    def ladder_view(oid: str, kind: str, id: str):
        org_d = S.orgs.doc(oid, "org").read()
        tri = S.orgs.doc(oid, "triage").read()
        if not org_d or not tri:
            raise HTTPException(404, "analyze the organization first")
        org = org_from_dict(org_d)
        items = S.intel.items
        chokes = [_chokepoint(c) for c in tri.get("chokepoints", [])]
        if kind == "chokepoint":
            cp = next((c for c in chokes if c.id == id), None)
            if not cp:
                raise HTTPException(404, "unknown chokepoint")
            return {"rungs": ladder_for_chokepoint(cp, org, items)}
        a = next((x for x in tri.get("assessments", []) if x["id"] == id), None)
        if not a:
            raise HTTPException(404, "unknown assessment")
        return {"rungs": ladder(_assessment(a), items.get(a["item_id"]), org, items, chokes)}

    @router.get("/api/orgs/{oid}/export/vex")
    def export_vex(oid: str):
        meta = S.orgs.meta(oid).read()
        org = S.orgs.doc(oid, "org").read()
        tri = S.orgs.doc(oid, "triage").read()
        if not org or not tri:
            raise HTTPException(404, "analyze the organization first")
        return exports.org_vex(meta["name"], org, tri.get("assessments", []), S.intel.items)

    @router.get("/api/community/export/stix")
    def export_stix(request: Request):
        # what this account may see of the community (restricted results only for their audience)
        v = Viewer(S, access.who(request))
        return exports.community_stix(community_view(S.community.read(), v), S.resolver().name)

    @router.get("/api/community/findings/{fid:path}/attestation")
    def attestation(fid: str, request: Request):
        f = next((x for x in S.community.read().get("findings", []) if x["id"] == fid), None)
        if not f or not Viewer(S, access.who(request)).may_see(f["id"], f.get("tlp")):
            raise HTTPException(404, "unknown finding")
        return exports.intoto_statement(f)

    app.include_router(router)
