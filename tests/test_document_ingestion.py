"""Document ingestion preserves original files and applies workspace boundaries."""
from contextlib import closing

import pytest
from fastapi.testclient import TestClient

from conftest import client
from test_backend_start import grant_free_browser
from test_trial_files import ALPHA, BETA, SESSION, local  # noqa: F401


@pytest.fixture
def workspace(local, monkeypatch):
    from orrery.identity import CURRENT
    from orrery.routes import orgs

    state, browser = local
    store = state.sys.upload
    uploads = []

    def upload(who, path, data, content_type, metadata):
        uploads.append((who.principal, path, data, content_type, metadata))
        return store(who, path, data, content_type, metadata)

    def no_analysis(*args, **kwargs):
        raise AssertionError("adding a document must not start analysis")

    monkeypatch.setattr(state.sys, "upload", upload)
    monkeypatch.setattr(orgs, "queue_analysis", no_analysis)
    token = CURRENT.set(state.sys.person(SESSION))
    try:
        yield ALPHA, browser, uploads, orgs
    finally:
        CURRENT.reset(token)


def test_url_preserves_original_and_source_and_reads_html(A, workspace, monkeypatch):
    from orrery.document_sources import source_metadata

    oid, c, uploads, routes = workspace
    data = b"<nav>Navigation</nav><h1>Backup procedure</h1><p>Back up every day.</p>"
    source = source_metadata(data, url="https://docs.test/start", final_url="https://docs.test/final",
                             content_type="text/html", kind="url")
    monkeypatch.setattr(routes, "fetch_document", lambda *a, **k: ("runbook.html", data, source))
    r = c.post(f"/api/orgs/{oid}/documents/url", json={"url": "https://docs.test/start"})
    assert r.status_code == 200, r.text
    assert r.json()["added"] == ["runbook.html"]
    actor, _, original, _, _ = uploads[0]
    assert actor.subject == SESSION["sub"] and actor.organization == oid and original == data
    # Record the source without its retrieval time so a repeat preserves the record.
    assert uploads[0][3] == "text/html" and uploads[0][4]["orrery:source"] == {
        k: v for k, v in source.items() if k != "fetched_at"}
    assert "source" not in uploads[0][4]
    assert r.json()["meta"]["sources"]["runbook.html"] == source
    got = c.get(f"/api/orgs/{oid}/file", params={"path": "runbook.html"}).json()
    assert "Back up every day." in got["text"] and "Navigation" not in got["text"]
    assert got["source"] == source


def test_uploaded_code_keeps_its_markup_and_is_stored_as_text(workspace):
    oid, c, uploads, _ = workspace
    page = b'<html><script src="https://cdn.example.net/wallet.js"></script><p>Pay</p></html>'
    r = c.post(f"/api/orgs/{oid}/files", files=[("files", ("index.html", page)), ("files", ("app.ts", b"export const x = 1\n"))])
    assert r.status_code == 200, r.text
    assert {u[1]: u[3] for u in uploads} == {"index.html": "text/plain", "app.ts": "text/plain"}
    got = c.get(f"/api/orgs/{oid}/file", params={"path": "index.html"}).json()
    assert "https://cdn.example.net/wallet.js" in got["text"]  # the host a script loads is what the triage looks at


def test_pasted_text_is_stored_and_does_not_start_analysis(workspace):
    oid, c, uploads, _ = workspace
    text = "This system must retain backups for thirty days."
    r = c.post(f"/api/orgs/{oid}/documents/text", json={"name": "requirements.md", "text": text})
    assert r.status_code == 200, r.text
    assert uploads[0][2] == text.encode() and uploads[0][4]["orrery:source"]["kind"] == "text"


@pytest.mark.parametrize("suffix,body", [("url", {"url": "https://docs.test"}),
                                        ("text", {"name": "note.txt", "text": "Long enough to be a document."})])
def test_other_organizations_and_unsigned_users_cannot_add_documents(A, workspace, monkeypatch, suffix, body):
    oid, _, uploads, _ = workspace
    with (
        closing(TestClient(A.app, base_url="http://127.0.0.1", client=("127.0.0.1", 50000))) as other,
        grant_free_browser(A, other, BETA, monkeypatch),
    ):
        assert other.post(f"/api/orgs/{oid}/documents/{suffix}", json=body).status_code == 403
    with closing(client(A, None)) as unsigned:
        assert unsigned.post(f"/api/orgs/{oid}/documents/{suffix}", json=body).status_code == 401
    assert not uploads


def test_ingestion_needs_csrf(workspace):
    oid, c, uploads, _ = workspace
    c.headers.pop("x-orrery-csrf")
    assert c.post(f"/api/orgs/{oid}/documents/text", json={"text": "Long enough to be a document."}).status_code == 403
    assert not uploads


@pytest.mark.parametrize("body,status", [({"name": "../private.txt", "text": "Long enough to be a document."}, 400),
                                        ({"name": "note.txt", "text": "short"}, 422)])
def test_invalid_text_is_not_stored(workspace, body, status):
    oid, c, uploads, _ = workspace
    assert c.post(f"/api/orgs/{oid}/documents/text", json=body).status_code == status
    assert not uploads


def test_failed_fetch_is_reported_without_storing(workspace, monkeypatch):
    oid, c, uploads, routes = workspace

    def refuse(*a, **k):
        raise ValueError("refused automated access")

    monkeypatch.setattr(routes, "fetch_document", refuse)
    r = c.post(f"/api/orgs/{oid}/documents/url", json={"url": "https://docs.test"})
    assert r.status_code == 400 and "refused" in r.json()["detail"]
    assert not uploads


def test_full_workspace_reports_failure(workspace, monkeypatch):
    oid, c, _, routes = workspace
    monkeypatch.setattr(routes.S.orgs, "add_files", lambda *a, **k: [])
    r = c.post(f"/api/orgs/{oid}/documents/text", json={"text": "Long enough to be a document."})
    assert r.status_code == 400 and "limit" in r.json()["detail"]


def test_subpages_store_separate_originals_and_report_partial_acquisition(workspace, monkeypatch):
    from orrery.document_sources import source_metadata

    oid, c, uploads, routes = workspace
    docs = [(f"page-{i}.html", f"<p>Procedure {i}</p>".encode(),
             source_metadata(f"<p>Procedure {i}</p>".encode(), url=f"https://docs.test/guide/{i}",
                             content_type="text/html", kind="url")) for i in range(2)]
    seen = []

    def fetch(url, **kwargs):
        seen.append((url, kwargs))
        return {"documents": docs, "errors": [{"url": "https://docs.test/guide/bad", "error": "404"}], "limited": True}

    monkeypatch.setattr(routes, "fetch_documents", fetch)
    result = c.post(f"/api/orgs/{oid}/documents/url", json={
        "url": "https://docs.test/guide/", "include_subpages": True, "max_pages": 2})
    assert result.status_code == 200, result.text
    assert len(uploads) == len(result.json()["added"]) == 2
    assert result.json()["limited"] and result.json()["errors"][0]["error"] == "404"
    assert seen[0][1]["include_subpages"] and seen[0][1]["max_pages"] == 2
    assert all(u[0].subject == SESSION["sub"] and u[0].organization == oid for u in uploads)


def test_invalid_subpage_limit_is_rejected(workspace):
    oid, c, uploads, _ = workspace
    result = c.post(f"/api/orgs/{oid}/documents/url", json={
        "url": "https://docs.test/", "include_subpages": True, "max_pages": 51})
    assert result.status_code == 422 and not uploads


# web pages the HTML reader refuses: markup nested deeper than it reads whole, and a charset browsers refuse
DEEP = b"<html><body>" + b"<div>" * 300 + b"Back up every day." + b"</div>" * 300 + b"</body></html>"
KOREAN = b'<html><head><meta charset="iso-2022-kr"></head><body><p>Back up every day.</p></body></html>'


@pytest.mark.parametrize("page,why", [(DEEP, "cannot be read whole"), (KOREAN, "iso-2022-kr")],
                         ids=["nested too deep", "charset browsers refuse"])
def test_a_stored_page_that_cannot_be_read_is_left_out_and_said_which_and_why(A, workspace, page, why):
    """A web page stored before Orrery read HTML as it does now (lxml, web encodings only), which it now refuses, is
    left out of what the agents read, and said: which one and why, on the organization's screen and in the file
    viewer. The organization's other files are read as before, so its analysis and chat still run."""
    from orrery.document_sources import source_metadata

    oid, c, _, _ = workspace
    source = source_metadata(page, url="https://docs.test/runbook", content_type="text/html", kind="url")
    A.S.orgs.add_files(oid, [("runbook.html", page), ("notes.txt", b"Back up weekly.\n")],
                       sources={"runbook.html": source})
    files = A.S.orgs.read_files(oid)
    assert files.get("notes.txt") == "Back up weekly.\n" and "runbook.html" not in files
    [left] = A.S.orgs.not_read(oid)
    assert left["path"] == "runbook.html" and why in left["why"] and "add a text version instead" in left["why"]
    assert c.get(f"/api/orgs/{oid}").json()["filesNotRead"] == [left]
    got = c.get(f"/api/orgs/{oid}/file", params={"path": "runbook.html"})
    assert got.status_code == 200 and got.json()["text"] == "" and got.json()["notRead"] == left["why"]
    # read again once it can be: nothing is said any more
    A.S.orgs.add_files(oid, [("runbook.html", b"<p>Back up every day.</p>")], sources={"runbook.html": source_metadata(
        b"<p>Back up every day.</p>", url="https://docs.test/runbook", content_type="text/html", kind="url")})
    assert "Back up every day." in A.S.orgs.read_files(oid)["runbook.html"] and A.S.orgs.not_read(oid) == []
    assert "notRead" not in c.get(f"/api/orgs/{oid}/file", params={"path": "runbook.html"}).json()


def test_a_pdf_without_a_text_layer_is_left_out_and_said(A, workspace):
    """A scanned PDF (no text layer: there is no OCR) is not read as an empty document unsaid: it is listed with why."""
    import io

    from pypdf import PdfWriter

    oid, _, _, _ = workspace
    w, buf = PdfWriter(), io.BytesIO()
    w.add_blank_page(width=200, height=200)
    w.write(buf)
    A.S.orgs.add_files(oid, [("scan.pdf", buf.getvalue()), ("broken.pdf", b"%PDF-1.4 not a pdf")])
    assert A.S.orgs.read_files(oid) == {}
    assert {x["path"]: x["why"] for x in A.S.orgs.not_read(oid)} == {
        "broken.pdf": "PDF could not be read; add a text version instead",
        "scan.pdf": "the PDF holds no text layer (there is no OCR); add a text version instead"}
