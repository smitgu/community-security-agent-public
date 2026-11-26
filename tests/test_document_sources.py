"""Text extraction and document retrieval contracts."""
import sys
from pathlib import Path

import httpx
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app" / "server"))

from orrery import document_sources as D  # noqa: E402


@pytest.fixture
def fetch(monkeypatch):
    client = httpx.Client
    calls = []
    replies = []

    def dns(host, *args, **kwargs):
        ip = "10.0.0.1" if host == "internal.test" else "93.184.216.34"
        return [(2, 1, 6, "", (ip, 443))]

    def handle(request):
        calls.append(request)
        reply = replies.pop(0) if replies else httpx.Response(200, text="<p>Public document</p>", headers={"content-type": "text/html"})
        # As the network sends it: its body as sent (compressed, when it is), still to be read (a Response made with
        # content= is read, and inflated, already).
        return httpx.Response(reply.status_code, headers=reply.headers, stream=reply.stream)

    monkeypatch.setattr(D.socket, "getaddrinfo", dns)
    monkeypatch.setattr(D.httpx, "Client", lambda **kwargs: client(transport=httpx.MockTransport(handle), **kwargs))
    return calls, replies


def test_html_is_text_not_scripts_or_navigation():
    data = b"<header>menu</header><h1>Plan &amp; scope</h1><script>evil()</script><p>Back up daily.</p><table><tr><td>A</td><td>B</td></tr></table>"
    text = D.extract_text("page.html", data)
    assert "menu" not in text and "evil" not in text and "<" not in text
    assert "Plan & scope" in text and "Back up daily." in text and "A B" in text


def test_declared_charset_and_unknown_charset():
    assert D.extract_text("page.html", b"<p>caf\xe9</p>", "text/html; charset=iso-8859-1") == "caf\u00e9"
    assert D.extract_text("a.txt", b"hello", "text/plain; charset=unknown") == "hello"


def test_metadata_hash_is_of_original_bytes():
    data = b"<p>Original bytes</p>"
    meta = D.source_metadata(data, url="https://docs.test", kind="url")
    import hashlib
    assert meta["sha256"] == hashlib.sha256(data).hexdigest()
    assert meta["kind"] == "url" and meta["fetched_at"].endswith("+00:00")


def test_fetch_pins_checked_ip_and_keeps_tls_hostname_and_source(fetch):
    calls, _ = fetch
    name, data, source = D.fetch_document(" https://docs.test/architecture?q=one ")
    assert calls[0].url.host == "93.184.216.34"
    assert calls[0].headers["host"] == "docs.test"
    assert calls[0].extensions["sni_hostname"] == "docs.test"
    assert name.endswith(".html") and b"Public document" in data
    assert source["source_url"] == source["final_url"] == "https://docs.test/architecture?q=one"


def test_url_names_do_not_collide_on_queries(fetch):
    a = D.fetch_document("https://docs.test/wiki?title=A")[0]
    b = D.fetch_document("https://docs.test/wiki?title=B")[0]
    assert a != b


@pytest.mark.parametrize("url", ["file:///tmp/private", "ftp://docs.test/x", "https://user:secret@docs.test/x"])
def test_invalid_schemes_and_embedded_credentials_do_not_connect(fetch, url):
    with pytest.raises(ValueError):
        D.fetch_document(url)
    assert fetch[0] == []


def test_redirect_cannot_reach_internal_network(fetch):
    calls, replies = fetch
    replies.append(httpx.Response(302, headers={"location": "http://internal.test/private"}))
    with pytest.raises(ValueError, match="not a public address"):
        D.fetch_document("https://docs.test")
    assert len(calls) == 1


def test_relative_redirect_tracks_final_url(fetch):
    calls, replies = fetch
    replies.append(httpx.Response(302, headers={"location": "/final"}))
    _, _, meta = D.fetch_document("https://docs.test/start")
    assert len(calls) == 2 and meta["final_url"] == "https://docs.test/final"


@pytest.mark.parametrize("status", [401, 403, 429])
def test_access_refusal_is_not_bypassed(fetch, status):
    calls, replies = fetch
    replies.append(httpx.Response(status))
    with pytest.raises(ValueError, match="refused automated access"):
        D.fetch_document("https://docs.test")
    assert len(calls) == 1


def test_streamed_size_limit(fetch):
    _, replies = fetch
    replies.append(httpx.Response(200, content=b"123456"))
    with pytest.raises(ValueError, match="document over"):
        D.fetch_document("https://docs.test", max_bytes=5)


def test_declared_size_limit(fetch):
    _, replies = fetch
    replies.append(httpx.Response(200, headers={"content-length": "99"}, content=b"small"))
    with pytest.raises(ValueError, match="document over"):
        D.fetch_document("https://docs.test", max_bytes=5)


def test_too_many_redirects(fetch):
    calls, replies = fetch
    replies.extend(httpx.Response(302, headers={"location": "/again"}) for _ in range(6))
    with pytest.raises(ValueError, match="too many redirects"):
        D.fetch_document("https://docs.test")
    assert len(calls) == 6


def test_mixed_public_and_private_dns_is_rejected(fetch, monkeypatch):
    monkeypatch.setattr(D.socket, "getaddrinfo", lambda *a, **k: [
        (2, 1, 6, "", ("93.184.216.34", 443)), (2, 1, 6, "", ("127.0.0.1", 443))])
    with pytest.raises(ValueError, match="not a public address"):
        D.fetch_document("https://docs.test")
    assert not fetch[0]

def test_non_document_url_is_rejected(fetch):
    _, replies = fetch
    replies.append(httpx.Response(200, content=b"image", headers={"content-type": "image/png"}))
    with pytest.raises(ValueError, match="supported text or PDF"):
        D.fetch_document("https://docs.test")


def test_binary_unknown_content_is_rejected(fetch):
    _, replies = fetch
    replies.append(httpx.Response(200, content=b"binary\x00data"))
    with pytest.raises(ValueError, match="binary data"):
        D.fetch_document("https://docs.test")


@pytest.mark.parametrize("url,allowed", [
    ("https://docs.test/guide", True), ("https://docs.test/guide/a/b", True),
    ("https://docs.test/guide-other/a", False), ("https://outside.test/guide/a", False),
    ("http://docs.test/guide/a", False), ("https://docs.test:444/guide/a", False),
    ("https://docs.test/guide/%2e%2e/private", False),
    ("https://docs.test/guide/%252e%252e/private", False),
    ("https://user:secret@docs.test/guide/a", False),
])
def test_scope_uses_origin_and_path_segments(url, allowed):
    assert D.within_scope(url, "https://docs.test/guide/") is allowed


def test_scoped_redirect_does_not_fetch_sibling_or_external_page(fetch):
    calls, replies = fetch
    replies.append(httpx.Response(302, headers={"location": "/private"}))
    with pytest.raises(ValueError, match="scope"):
        D.fetch_document("https://docs.test/guide/a", scope_url="https://docs.test/guide/")
    assert len(calls) == 1


def test_fragments_are_one_document(fetch):
    a = D.fetch_document("https://docs.test/guide/#first")
    b = D.fetch_document("https://docs.test/guide/#second")
    assert a[0] == b[0] and a[2]["source_url"] == "https://docs.test/guide/"


@pytest.fixture
def pages(monkeypatch):
    calls, replies = [], {}

    def get(url, **kwargs):
        calls.append(url)
        value = replies.get(url, ValueError("page unavailable"))
        if isinstance(value, Exception):
            raise value
        if kwargs.get("scope_url"):
            assert D.within_scope(url, kwargs["scope_url"])
        ctype = "application/xml" if url.endswith(".xml") else "text/html"
        data = value.encode()
        assert len(data) <= kwargs["max_bytes"]
        if kwargs.get("_budget") is not None:
            kwargs["_budget"][0] -= len(data)
        return "page-" + str(len(calls)) + ".html", data, D.source_metadata(
            data, url=url, final_url=url, content_type=ctype, kind="url")

    monkeypatch.setattr(D, "fetch_document", get)
    return calls, replies


def test_subtree_combines_sitemap_and_navigation_without_external_links(pages):
    calls, replies = pages
    root = "https://docs.test/guide/"
    replies[root] = '<a href="a#one">A</a><a href="a#two">A2</a><a href="/guide-other/x">No</a><a href="https://outside.test/guide/">No</a>'
    replies[root + "a"] = '<a href="b">B</a><a href="./">Home</a>'
    replies[root + "b"] = "<p>Nested page</p>"
    replies[root + "unlinked"] = "<p>Found in sitemap only</p>"
    replies["https://docs.test/sitemap.xml"] = f'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"><url><loc>{root}unlinked</loc></url><url><loc>https://outside.test/guide/</loc></url></urlset>'
    result = D.fetch_documents(root, include_subpages=True)
    assert len(result["documents"]) == 4
    assert len(calls) == 5 and len(set(calls)) == len(calls)
    assert result["errors"] == [] and not result["limited"]
    assert all(meta["scope_url"] == root for _, _, meta in result["documents"])


def test_single_page_default_never_discovers(pages):
    calls, replies = pages
    replies["https://docs.test/"] = '<a href="a">Child</a>'
    result = D.fetch_documents("https://docs.test/")
    assert len(calls) == len(result["documents"]) == 1


def test_limit_includes_root_and_reports_unfetched_pages(pages):
    calls, replies = pages
    replies["https://docs.test/"] = '<a href="a">A</a><a href="b">B</a>'
    replies["https://docs.test/a"] = "<p>A</p>"
    result = D.fetch_documents("https://docs.test/", include_subpages=True, max_pages=2)
    assert len(result["documents"]) == 2 and result["limited"]
    assert "https://docs.test/b" not in calls


def test_child_failure_keeps_successful_documents(pages):
    _, replies = pages
    replies["https://docs.test/"] = '<a href="bad">Bad</a><a href="good">Good</a>'
    replies["https://docs.test/good"] = "<p>Good</p>"
    result = D.fetch_documents("https://docs.test/", include_subpages=True)
    assert len(result["documents"]) == 2 and len(result["errors"]) == 1
    assert result["errors"][0]["url"] == "https://docs.test/bad"


def test_sitemap_index_is_bounded_and_excludes_other_origins(pages):
    calls, replies = pages
    replies["https://docs.test/guide/"] = "<p>Root</p>"
    replies["https://docs.test/sitemap.xml"] = '<sitemapindex><sitemap><loc>https://docs.test/nested.xml</loc></sitemap><sitemap><loc>http://internal.test/private.xml</loc></sitemap></sitemapindex>'
    replies["https://docs.test/nested.xml"] = '<urlset><url><loc>https://docs.test/guide/child</loc></url></urlset>'
    replies["https://docs.test/guide/child"] = "<p>Child</p>"
    result = D.fetch_documents("https://docs.test/guide/", include_subpages=True)
    assert len(result["documents"]) == 2
    assert not any("internal.test" in url for url in calls)


@pytest.mark.parametrize("value", [0, 51, True, "10"])
def test_bad_page_limit_never_fetches(pages, value):
    with pytest.raises(ValueError, match="max_pages"):
        D.fetch_documents("https://docs.test/", include_subpages=True, max_pages=value)
    assert not pages[0]


def test_failed_download_still_consumes_batch_byte_budget(fetch):
    _, replies = fetch
    replies.append(httpx.Response(200, content=b"<a href='/a'>A</a>", headers={"content-type": "text/html"}))
    replies.append(httpx.Response(404))  # optional sitemap
    response = httpx.Response(200, content=b"x" * 100, headers={"content-type": "text/html"})
    del response.headers["content-length"]
    replies.append(response)
    result = D.fetch_documents("https://docs.test/", include_subpages=True, max_total_bytes=50)
    assert len(result["documents"]) == 1 and result["errors"]
    assert "byte limit" in result["errors"][0]["error"]


# Bounded whatever a document does: decoding only in the encodings of the web, HTML through lxml, a fetch that ends
# by its timeout in all and inflates at most what it may keep.

@pytest.mark.parametrize("ctype,data,text", [
    ("text/plain; charset=iso-8859-1", b"\x93quoted\x94", "“quoted”"),  # read as windows-1252
    ("text/plain; charset=US-ASCII", b"caf\xe9", "café"),
    ("text/plain; charset=shift_jis", "日本".encode("cp932"), "日本"),
    ("text/plain; charset=utf-16", "hi".encode("utf-16-le"), "hi"),
    ("text/plain", b"\xff\xfeh\x00i\x00", "hi"),  # a byte order mark decides
    ("text/plain; charset=x-user-defined", b"a\x80", "a"),
])
def test_text_is_decoded_as_a_browser_decodes_it(ctype, data, text):
    assert D.extract_text("a.txt", data, ctype) == text


def test_a_charset_that_is_no_web_encoding_is_read_as_utf8_and_never_chooses_a_codec():
    # punycode decodes in quadratic pure Python (this body took about 8 seconds, and a 2 MB one about a minute, when
    # the charset a document named chose the codec): named by a document, it is never asked for. The text is the
    # body read as UTF-8 (decoded as punycode, it would be "é" again and again).
    data = ("é" * 700_000).encode("punycode")
    assert D.extract_text("a.txt", data, "text/plain; charset=punycode") == data.decode("ascii")
    assert D.text_encoding(data, "text/plain; charset=punycode") == ("utf-8", 0, "punycode")
    assert D.text_encoding(b"<meta charset='rot13'><p>x</p>", "text/html", html=True)[2] == "rot13"


def test_html_names_its_own_charset_in_a_meta():
    data = '<meta charset="shift_jis"><p>資料</p>'.encode("cp932")
    assert D.extract_text("page.html", data, "text/html") == "資料"


@pytest.mark.parametrize("label", ["iso-2022-kr", "hz-gb-2312", "iso-2022-cn"])
def test_charsets_browsers_refuse_are_refused(label):
    with pytest.raises(ValueError, match="browsers do not decode"):
        D.extract_text("page.html", b"<p>x</p>", f"text/html; charset={label}")


@pytest.mark.parametrize("unit,count", [("<!--", 100_000), ("<a ", 100_000), ("<p>x", 100_000), ("<", 500_000),
                                        ("<![CDATA[", 100_000)])
def test_html_takes_time_linear_in_its_length_whatever_its_markup(unit, count):
    # Timed beside plain markup of the same length, each the best of three runs, never against a number of seconds,
    # which a loaded machine stretches: quadratic reading of such markup takes thousands of times as long.
    import time

    def best(data):
        runs = []
        for _ in range(3):
            started = time.perf_counter()
            D.extract_text("page.html", data, "text/html")
            runs.append(time.perf_counter() - started)
        return min(runs)

    data = (unit * count).encode()
    plain = b"<p>x</p>" * (len(data) // 8)
    ratio = best(data) / max(best(plain), 1e-6)
    assert ratio < 20, f"{unit!r}: {ratio:.1f} times as long as plain markup of its length"


def test_html_keeps_its_structure_and_drops_what_is_not_shown():
    data = (b"<nav>links</nav><h2>Steps</h2><ul><li>One</li><li>Two<br>still two</li></ul><template>t</template>"
            b"<noscript>n</noscript><style>p{}</style><!-- note --><footer>f</footer>tail &eacute;")
    assert D.extract_text("page.html", data, "text/html") == "Steps\n\nOne\n\nTwo\nstill two\ntail é"


def test_markup_too_deep_to_read_whole_is_refused_never_cut_short():
    deep = "<p>before</p>" + "<div>" * 300 + "inner" + "</div>" * 300 + "<p>after</p>"
    with pytest.raises(ValueError, match="cannot be read whole"):
        D.extract_text("page.html", deep.encode(), "text/html")


def test_a_fetched_document_records_a_charset_it_names_that_is_no_web_encoding(fetch):
    _, replies = fetch
    replies.append(httpx.Response(200, content=b"<p>x</p>", headers={"content-type": "text/html; charset=punycode"}))
    meta = D.fetch_document("https://docs.test/")[2]
    assert meta["charset_ignored"] == "punycode"
    replies.append(httpx.Response(200, content=b"<p>x</p>", headers={"content-type": "text/html; charset=utf-8"}))
    assert "charset_ignored" not in D.fetch_document("https://docs.test/")[2]


@pytest.mark.parametrize("coding", ["gzip", "deflate"])
def test_a_compressed_body_is_inflated_only_as_far_as_the_limit(fetch, coding):
    import gzip
    import zlib

    _, replies = fetch
    bomb = gzip.compress(b"\0" * 50_000_000) if coding == "gzip" else zlib.compress(b"\0" * 50_000_000)
    assert len(bomb) < 100_000
    replies.append(httpx.Response(200, content=bomb, headers={"content-type": "text/plain", "content-encoding": coding}))
    with pytest.raises(ValueError, match="document over 1000 bytes"):
        D.fetch_document("https://docs.test/", max_bytes=1000)
    replies.append(httpx.Response(200, content=gzip.compress(b"<p>small</p>") if coding == "gzip"
                                  else zlib.compress(b"<p>small</p>"),
                                  headers={"content-type": "text/html", "content-encoding": coding}))
    assert D.fetch_document("https://docs.test/")[1] == b"<p>small</p>"


def test_a_content_coding_that_is_not_read_is_refused(fetch):
    _, replies = fetch
    replies.append(httpx.Response(200, content=b"x", headers={"content-type": "text/plain", "content-encoding": "br"}))
    with pytest.raises(ValueError, match="content coding 'br'"):
        D.fetch_document("https://docs.test/")


def test_a_fetch_ends_by_its_timeout_in_all_however_slowly_the_server_sends(monkeypatch):
    import threading
    import time
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    stop, cut, started = threading.Event(), threading.Event(), threading.Event()
    client = httpx.Client
    monkeypatch.setattr(D.httpx, "Client", lambda **kwargs: client(verify=False, **kwargs))

    class Drip(BaseHTTPRequestHandler):
        def do_GET(self):
            started.set()
            self.send_response(200)
            self.send_header("Content-Type", "text/plain")
            self.end_headers()
            while not stop.is_set():  # one byte now and then, each well within any wait's own timeout
                try:
                    self.wfile.write(b"x")
                    self.wfile.flush()
                except OSError:
                    cut.set()  # the fetch closed its connection
                    return
                time.sleep(0.05)

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Drip)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setattr(D, "_address", lambda url: "127.0.0.1")  # the checked address: this test's server
    try:
        # The server never stops sending: only the fetch's time limit ends the fetch, and its connection with it.
        with pytest.raises(ValueError, match="time limit"):
            D.fetch_document(f"http://docs.test:{server.server_address[1]}/slow", timeout=1.5)
        assert started.is_set()
        assert cut.wait(10)
    finally:
        stop.set()
        server.shutdown()
        server.server_close()
