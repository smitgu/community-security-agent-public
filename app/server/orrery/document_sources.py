"""Portable helpers for reading document sources.

This module fetches and parses documents using httpx, lxml for HTML and pypdf for PDF.
It handles source data independently of application state, labels and model calls.

Bounded whatever a document does. A fetch takes at most ``timeout`` seconds in all (each wait
limited to the time left, the connection shut down at the deadline, redirects included) and
reads at most ``max_bytes`` after decompression (gzip and deflate inflated piece by piece,
never more than what is left of that limit). Text is decoded only in an encoding of the web
(the WHATWG Encoding Standard, as browsers decode pages), each by a codec that takes time
linear in the document: the charset a document names never chooses a codec by itself
(``punycode`` decodes in quadratic time). A label that is no web encoding is read as UTF-8
and recorded in the fetched document's metadata (``charset_ignored``); the labels browsers
refuse (ISO-2022-KR, HZ-GB-2312, ISO-2022-CN) are refused. HTML becomes text through lxml's
parser, in time linear in the document whatever its markup (Python's html.parser takes
quadratic time on unclosed comments and tags); markup it cannot read whole (nested more than
256 elements deep) is refused, never cut short unsaid.
"""
from __future__ import annotations

import codecs
import hashlib
import io
import ipaddress
import re
import socket
import threading
import time
import posixpath
import zlib
from collections import deque
from urllib.parse import unquote
from xml.etree import ElementTree
from datetime import datetime, timezone

import httpx

from risk_triage import __version__

MAX_FETCH = 2_000_000
_HIDDEN = ("script", "style", "nav", "footer", "header", "template", "noscript")
_BLOCKS = frozenset({"p", "div", "li", "tr", "h1", "h2", "h3", "h4", "section"})
_CELLS = frozenset({"td", "th"})

# The text encodings of the web (the WHATWG Encoding Standard): each encoding's name, the
# Python codec that decodes it (in C, in time linear in the text) and its labels. A document
# names its charset, so the name it gives is only ever looked up here, never in
# codecs.lookup. The replacement encoding (no codec) is how browsers refuse ISO-2022-KR, HZ
# and ISO-2022-CN; x-user-defined is _decode's.
_WEB_ENCODINGS = {
    "utf-8": ("utf-8", "unicode-1-1-utf-8 unicode11utf8 unicode20utf8 utf-8 utf8 x-unicode20utf8"),
    "ibm866": ("cp866", "866 cp866 csibm866 ibm866"),
    "iso-8859-2": ("iso8859_2", "csisolatin2 iso-8859-2 iso-ir-101 iso8859-2 iso88592 iso_8859-2 "
                                "iso_8859-2:1987 l2 latin2"),
    "iso-8859-3": ("iso8859_3", "csisolatin3 iso-8859-3 iso-ir-109 iso8859-3 iso88593 iso_8859-3 "
                                "iso_8859-3:1988 l3 latin3"),
    "iso-8859-4": ("iso8859_4", "csisolatin4 iso-8859-4 iso-ir-110 iso8859-4 iso88594 iso_8859-4 "
                                "iso_8859-4:1988 l4 latin4"),
    "iso-8859-5": ("iso8859_5", "csisolatincyrillic cyrillic iso-8859-5 iso-ir-144 iso8859-5 iso88595 "
                                "iso_8859-5 iso_8859-5:1988"),
    "iso-8859-6": ("iso8859_6", "arabic asmo-708 csiso88596e csiso88596i csisolatinarabic ecma-114 "
                                "iso-8859-6 iso-8859-6-e iso-8859-6-i iso-ir-127 iso8859-6 iso88596 "
                                "iso_8859-6 iso_8859-6:1987"),
    "iso-8859-7": ("iso8859_7", "csisolatingreek ecma-118 elot_928 greek greek8 iso-8859-7 iso-ir-126 "
                                "iso8859-7 iso88597 iso_8859-7 iso_8859-7:1987 sun_eu_greek"),
    "iso-8859-8": ("iso8859_8", "csiso88598e csisolatinhebrew hebrew iso-8859-8 iso-8859-8-e iso-ir-138 "
                                "iso8859-8 iso88598 iso_8859-8 iso_8859-8:1988 visual"),
    "iso-8859-8-i": ("iso8859_8", "csiso88598i iso-8859-8-i logical"),
    "iso-8859-10": ("iso8859_10", "csisolatin6 iso-8859-10 iso-ir-157 iso8859-10 iso885910 l6 latin6"),
    "iso-8859-13": ("iso8859_13", "iso-8859-13 iso8859-13 iso885913"),
    "iso-8859-14": ("iso8859_14", "iso-8859-14 iso8859-14 iso885914"),
    "iso-8859-15": ("iso8859_15", "csisolatin9 iso-8859-15 iso8859-15 iso885915 iso_8859-15 l9"),
    "iso-8859-16": ("iso8859_16", "iso-8859-16"),
    "koi8-r": ("koi8_r", "cskoi8r koi koi8 koi8-r koi8_r"),
    "koi8-u": ("koi8_u", "koi8-ru koi8-u"),
    "macintosh": ("mac_roman", "csmacintosh mac macintosh x-mac-roman"),
    "windows-874": ("cp874", "dos-874 iso-8859-11 iso8859-11 iso885911 tis-620 windows-874"),
    "windows-1250": ("cp1250", "cp1250 windows-1250 x-cp1250"),
    "windows-1251": ("cp1251", "cp1251 windows-1251 x-cp1251"),
    "windows-1252": ("cp1252", "ansi_x3.4-1968 ascii cp1252 cp819 csisolatin1 ibm819 iso-8859-1 "
                               "iso-ir-100 iso8859-1 iso88591 iso_8859-1 iso_8859-1:1987 l1 latin1 "
                               "us-ascii windows-1252 x-cp1252"),
    "windows-1253": ("cp1253", "cp1253 windows-1253 x-cp1253"),
    "windows-1254": ("cp1254", "cp1254 csisolatin5 iso-8859-9 iso-ir-148 iso8859-9 iso88599 iso_8859-9 "
                               "iso_8859-9:1989 l5 latin5 windows-1254 x-cp1254"),
    "windows-1255": ("cp1255", "cp1255 windows-1255 x-cp1255"),
    "windows-1256": ("cp1256", "cp1256 windows-1256 x-cp1256"),
    "windows-1257": ("cp1257", "cp1257 windows-1257 x-cp1257"),
    "windows-1258": ("cp1258", "cp1258 windows-1258 x-cp1258"),
    "x-mac-cyrillic": ("mac_cyrillic", "x-mac-cyrillic x-mac-ukrainian"),
    # The Encoding Standard decodes GBK with the gb18030 decoder, Big5 with HKSCS, Shift_JIS
    # as Windows-31J and EUC-KR as windows-949.
    "gbk": ("gb18030", "chinese csgb2312 csiso58gb231280 gb2312 gb_2312 gb_2312-80 gbk iso-ir-58 x-gbk"),
    "gb18030": ("gb18030", "gb18030"),
    "big5": ("big5hkscs", "big5 big5-hkscs cn-big5 csbig5 x-x-big5"),
    "euc-jp": ("euc_jp", "cseucpkdfmtjapanese euc-jp x-euc-jp"),
    "iso-2022-jp": ("iso2022_jp", "csiso2022jp iso-2022-jp"),
    "shift_jis": ("cp932", "csshiftjis ms932 ms_kanji shift-jis shift_jis sjis windows-31j x-sjis"),
    "euc-kr": ("cp949", "cseuckr csksc56011987 euc-kr iso-ir-149 korean ks_c_5601-1987 ks_c_5601-1989 "
                        "ksc5601 ksc_5601 windows-949"),
    "replacement": (None, "csiso2022kr hz-gb-2312 iso-2022-cn iso-2022-cn-ext iso-2022-kr replacement"),
    "utf-16be": ("utf-16-be", "unicodefffe utf-16be"),
    "utf-16le": ("utf-16-le", "csunicode iso-10646-ucs-2 ucs-2 unicode unicodefeff utf-16 utf-16le"),
    "x-user-defined": ("latin-1", "x-user-defined"),
}
_LABELS = {label: name for name, (_codec, labels) in _WEB_ENCODINGS.items() for label in labels.split()}
_BOMS = ((codecs.BOM_UTF8, "utf-8"), (codecs.BOM_UTF16_BE, "utf-16be"), (codecs.BOM_UTF16_LE, "utf-16le"))
# What a meta charset names is read as this instead (HTML: the meta was itself read as ASCII).
_META_INSTEAD = {"utf-16be": "utf-8", "utf-16le": "utf-8", "x-user-defined": "windows-1252"}
# x-user-defined: bytes 0x80-0xFF are U+F780-U+F7FF.
_X_USER_DEFINED = {byte: 0xF700 + byte for byte in range(0x80, 0x100)}


def _known(label: str) -> str:
    name = _LABELS[label]
    if _WEB_ENCODINGS[name][0] is None:
        raise ValueError(f"the document names its charset '{label}', which browsers do not decode "
                         "(the Encoding Standard reads it as its replacement encoding); add a text "
                         "version instead")
    return name


def text_encoding(data: bytes, ctype: str = "", *, html: bool = False) -> tuple[str, int, str | None]:
    """(the web encoding ``data`` is read in, the length of its byte order mark, the charset it
    named that is no web encoding or None), as browsers decide: a byte order mark; else the
    Content-Type's charset; else, for HTML, its own meta charset (in its first 4 KiB); else
    UTF-8. ValueError for a label of the replacement encoding, which browsers do not read."""
    for bom, name in _BOMS:
        if data.startswith(bom):
            return name, len(bom), None
    ignored = None
    found = re.search(r"charset\s*=\s*[\"']?([\w.:-]+)", ctype or "", re.I)
    if found is not None:
        label = found.group(1).strip().lower()
        if label in _LABELS:
            return _known(label), 0, None
        ignored = label
    if html:
        found = re.search(rb"<meta[^>]{0,512}?charset\s*=\s*[\"']?([\w.:-]+)", data[:4096], re.I)
        if found is not None:
            label = found.group(1).decode("ascii", "replace").strip().lower()
            if label in _LABELS:
                return _META_INSTEAD.get(_known(label), _known(label)), 0, ignored
            ignored = ignored or label
    return "utf-8", 0, ignored


def _decode(data: bytes, ctype: str, html: bool) -> str:
    encoding, bom, _ignored = text_encoding(data, ctype, html=html)
    text = data[bom:].decode(str(_WEB_ENCODINGS[encoding][0]), errors="replace")
    return text.translate(_X_USER_DEFINED) if encoding == "x-user-defined" else text


def _html_root(text: str):
    """The parsed document (None when it is empty), in time linear in its length whatever its
    markup (lxml's HTML parser recovers from unclosed tags and comments). ValueError for markup
    it cannot read whole: it stops there, and the text after that point would be lost."""
    from lxml import etree

    parser = etree.HTMLParser(encoding="utf-8", remove_comments=True, remove_pis=True,
                              no_network=True, recover=True)
    root = etree.fromstring(text.encode("utf-8", "replace"), parser)
    fatal = next((entry for entry in parser.error_log if entry.level_name == "FATAL"), None)
    if fatal is not None:
        raise ValueError(f"the HTML cannot be read whole ({fatal.message.strip()}); add a text "
                         "version instead")
    return root


def _html_text(text: str) -> str:
    from lxml import etree

    root = _html_root(text)
    if root is None:
        return ""
    etree.strip_elements(root, *_HIDDEN, with_tail=False)
    parts = []
    for event, element in etree.iterwalk(root, events=("start", "end")):
        tag = element.tag if isinstance(element.tag, str) else ""
        if event == "start":
            if tag in _BLOCKS or tag == "br":
                parts.append("\n")
            elif tag in _CELLS:
                parts.append(" ")
            if element.text:
                parts.append(element.text)
        else:
            if tag in _BLOCKS:
                parts.append("\n")
            if element.tail:
                parts.append(element.tail)
    text = re.sub(r"[ \t]+", " ", "".join(parts))
    return re.sub(r"\n\s*\n+", "\n\n", text).strip()


def _html_links(text: str) -> list[str]:
    root = _html_root(text)
    links = []
    for element in (root.iter("a") if root is not None else ()):
        href = element.get("href")
        if href:
            links.append(href)
            if len(links) >= 5000:
                break
    return links


def extract_text(name: str, data: bytes, ctype: str = "") -> str:
    low, kind = name.lower(), (ctype or "").lower()
    if low.endswith(".pdf") or "pdf" in kind:
        from pypdf import PdfReader
        try:
            return "\n".join(page.extract_text() or "" for page in PdfReader(io.BytesIO(data)).pages)
        except Exception as e:
            raise ValueError("PDF could not be read; add a text version instead") from e
    html = low.endswith((".html", ".htm")) or "html" in kind
    text = _decode(data, ctype or "", html)
    return _html_text(text) if html else text


def source_metadata(data: bytes, *, url: str | None = None, final_url: str | None = None,
                    content_type: str = "text/plain", kind: str = "file") -> dict:
    return {"kind": kind, "source_url": url, "final_url": final_url,
            "fetched_at": datetime.now(timezone.utc).isoformat(),
            "sha256": hashlib.sha256(data).hexdigest(), "content_type": content_type}


def _address(url: httpx.URL) -> str:
    if url.scheme not in {"http", "https"} or not url.host:
        raise ValueError("only http(s) URLs")
    if url.username or url.password:
        raise ValueError("URLs with credentials are not allowed")
    try:
        addresses = [entry[4][0] for entry in socket.getaddrinfo(
            url.host, url.port or (443 if url.scheme == "https" else 80), type=socket.SOCK_STREAM)]
    except (socket.gaierror, UnicodeError) as e:
        raise ValueError(f"{url.host} is not a public address. Add the document as a file instead.") from e
    if not addresses or not all(ipaddress.ip_address(ip).is_global for ip in addresses):
        raise ValueError(f"{url.host} is not a public address. Add the document as a file instead.")
    return addresses[0]


class _Deadline:
    """A fetch's deadline: each wait is limited to the time left, and at the deadline the
    connection in use is shut down, whatever it is waiting for."""

    def __init__(self, at: float):
        self.at, self.cut, self._stream = at, False, None
        self._lock = threading.Lock()
        self._timer = threading.Timer(max(0.0, at - time.monotonic()), self._shut)
        self._timer.daemon = True
        self._timer.start()

    def left(self) -> float:
        left = self.at - time.monotonic()
        if left <= 0 or self.cut:
            raise ValueError("URL acquisition time limit reached")
        return left

    def trace(self, event: str, info: dict) -> None:
        """httpcore's trace extension: the connection a request has just made (or wrapped in TLS)."""
        stream = info.get("return_value")
        if event.endswith(".complete") and hasattr(stream, "get_extra_info"):
            with self._lock:
                self._stream = stream
            if self.cut:
                self._shut()

    def _shut(self) -> None:
        self.cut = True
        with self._lock:
            stream = self._stream
        try:
            sock = stream.get_extra_info("socket") if stream is not None else None
            if sock is not None:
                sock.shutdown(socket.SHUT_RDWR)
        except (OSError, AttributeError, ValueError):
            pass

    def close(self) -> None:
        self._timer.cancel()


class _Inflate:
    """A body's content coding undone piece by piece, never more than ``room`` bytes at a time,
    so a small body that inflates to gigabytes holds no more than the document's limit."""

    def __init__(self, coding: str):
        self.kind = (coding or "").strip().lower()
        if self.kind in ("", "identity"):
            self.kind = "identity"
        elif self.kind not in ("gzip", "x-gzip", "deflate"):
            raise ValueError(f"the document is sent with the content coding '{self.kind}', which is not read")
        self._zlib, self._first = self._new(), True

    def _new(self):
        if self.kind == "identity":
            return None
        return zlib.decompressobj(16 + zlib.MAX_WBITS if self.kind in ("gzip", "x-gzip") else zlib.MAX_WBITS)

    def feed(self, data: bytes, room: int) -> bytes:
        """At most ``room`` + 1 bytes of what ``data`` holds (one past means the limit is passed)."""
        if self._zlib is None:
            return data[:room + 1]
        out = bytearray()
        try:
            while data and len(out) <= room:
                try:
                    out += self._zlib.decompress(data, room + 1 - len(out))
                except zlib.error:
                    if not (self.kind == "deflate" and self._first):
                        raise
                    self._zlib, self._first = zlib.decompressobj(-zlib.MAX_WBITS), False  # raw deflate
                    continue
                self._first = False
                if self._zlib.unconsumed_tail:
                    data = self._zlib.unconsumed_tail
                elif self._zlib.eof and self._zlib.unused_data:  # another gzip member follows
                    data, self._zlib = self._zlib.unused_data, self._new()
                else:
                    data = b""
        except zlib.error as e:
            raise ValueError(f"the document's {self.kind} content could not be inflated: {e}") from None
        return bytes(out)


def fetch_document(url: str, *, max_bytes: int = MAX_FETCH, scope_url: str | None = None,
                   timeout: float = 60, deadline: float | None = None,
                   _budget: list[int] | None = None) -> tuple[str, bytes, dict]:
    """Read a public document within ``timeout`` seconds in all (and by ``deadline``, a
    time.monotonic() value, when given). Pin DNS and check scope before every redirect hop."""
    try:
        original = httpx.URL(url.strip()).copy_with(fragment=None)
    except httpx.InvalidURL as e:
        raise ValueError("invalid document URL") from e
    at = original
    stop = _Deadline(min(time.monotonic() + timeout, deadline if deadline is not None else float("inf")))
    try:
        # Proxies and ambient credentials must not turn a public URL into internal access.
        with httpx.Client(timeout=timeout, trust_env=False, follow_redirects=False,
                          limits=httpx.Limits(max_keepalive_connections=0),
                          headers={"User-Agent": f"Community Security Agent (Orrery)/{__version__}",
                                   "Accept-Encoding": "gzip, deflate"}) as client:
            for _ in range(6):
                stop.left()
                if scope_url and not within_scope(str(at), scope_url):
                    raise ValueError("redirect leaves the selected URL scope")
                ip = _address(at)
                target = at.copy_with(host=ip)
                host = at.netloc.decode("ascii")
                client.cookies.clear()
                # Connect to the checked IP; TLS still verifies the original hostname.
                with client.stream("GET", target, headers={"Host": host}, timeout=httpx.Timeout(stop.left()),
                                   extensions={"sni_hostname": at.host, "trace": stop.trace}) as response:
                    if response.is_redirect and response.headers.get("location"):
                        at = at.join(response.headers["location"])
                        continue
                    if response.status_code in {401, 403, 429}:
                        raise ValueError(f"{at.host} refused automated access ({response.status_code}). "
                                         "Add a file you are permitted to read instead.")
                    response.raise_for_status()
                    ctype = response.headers.get("content-type", "application/octet-stream").lower()
                    if not (ctype.startswith("text/") or any(t in ctype for t in ("pdf", "json", "xml", "yaml", "octet-stream"))):
                        raise ValueError("URL does not contain a supported text or PDF document")
                    if "content-length" in response.headers:
                        try:
                            if int(response.headers["content-length"]) > max_bytes:
                                raise ValueError(f"document over {max_bytes} bytes")
                        except ValueError as e:
                            if "document over" in str(e):
                                raise
                    inflate = _Inflate(response.headers.get("content-encoding", ""))
                    data = bytearray()
                    for raw in response.iter_raw():
                        stop.left()
                        chunk = inflate.feed(raw, max_bytes - len(data))
                        if _budget is not None:
                            _budget[0] -= len(chunk)
                            if _budget[0] < 0:
                                raise ValueError("total URL acquisition byte limit reached")
                        data.extend(chunk)
                        if len(data) > max_bytes:
                            raise ValueError(f"document over {max_bytes} bytes")
                    # On Linux the deadline's shutdown reads as the end of a body without a length: cut, not complete.
                    stop.left()
                    break
            else:
                raise ValueError("too many redirects")
    except httpx.TransportError as e:
        if stop.cut:
            raise ValueError("URL acquisition time limit reached") from e
        raise
    finally:
        stop.close()
    data = bytes(data)
    if "octet-stream" in ctype:
        try:
            data.decode("utf-8")
            if b"\0" in data:
                raise ValueError("binary data")
        except (UnicodeDecodeError, ValueError) as e:
            raise ValueError("URL contains binary data; add a text or PDF document instead") from e
    suffix = ".pdf" if "pdf" in ctype else ".html" if "html" in ctype else ".txt"
    stem = re.sub(r"[^A-Za-z0-9._-]+", "_", original.host + original.path)[:80].strip("_") or "document"
    name = f"{stem}-{hashlib.sha256(str(original).encode()).hexdigest()[:16]}{suffix}"
    meta = source_metadata(data, url=str(original), final_url=str(at), content_type=ctype, kind="url")
    if suffix != ".pdf":
        try:
            ignored = text_encoding(data, ctype, html=suffix == ".html")[2]
        except ValueError:
            ignored = None  # a charset browsers refuse: extract_text refuses the document and says why
        if ignored:
            meta["charset_ignored"] = ignored  # read as UTF-8, as a browser reads it
    return name, data, meta


def fetch_url(url: str) -> tuple[str, bytes, str]:
    name, data, meta = fetch_document(url)
    return name, data, meta["content_type"]


def _path(url: httpx.URL) -> str:
    # Compare decoded, normalized path segments, not a textual '/guide' prefix.
    path = url.path
    for _ in range(3):
        decoded = unquote(path)
        if decoded == path:
            break
        path = decoded
    return posixpath.normpath(path.replace("\\", "/"))


def within_scope(url: str, root: str) -> bool:
    try:
        candidate, base = httpx.URL(url), httpx.URL(root)
        prefix = _path(base).rstrip("/")
        path = _path(candidate)
        return (candidate.scheme, candidate.host, candidate.port) == (base.scheme, base.host, base.port) \
            and not (candidate.username or candidate.password) \
            and (not prefix or path == prefix or path.startswith(prefix + "/"))
    except (httpx.InvalidURL, ValueError):
        return False


def fetch_documents(url: str, *, include_subpages: bool = False, max_pages: int = 10,
                    max_bytes: int = MAX_FETCH, max_total_bytes: int = 10_000_000) -> dict:
    """Acquire a bounded URL subtree using sitemap entries and in-scope page links.

    Discovery never expands the selected origin/path. Missing sitemap entries and
    pages with no incoming links cannot be enumerated; this is not a completeness claim.
    """
    if not isinstance(include_subpages, bool):
        raise ValueError("include_subpages must be a boolean")
    if isinstance(max_pages, bool) or not isinstance(max_pages, int) or not 1 <= max_pages <= 50:
        raise ValueError("max_pages must be between 1 and 50")
    deadline = time.monotonic() + 120
    budget = [max_total_bytes]
    first = fetch_document(url, max_bytes=min(max_bytes, max_total_bytes),
                           timeout=30, deadline=deadline, _budget=budget)
    scope = first[2]["final_url"]
    documents = [first]
    errors = []
    limited = False
    used = max_total_bytes - budget[0]
    if not include_subpages:
        return {"documents": documents, "errors": errors, "limited": False, "scope_url": scope}
    queue = deque()
    seen = {str(httpx.URL(url.strip()).copy_with(fragment=None)), scope}

    def add(link, base):
        nonlocal limited
        try:
            target = str(httpx.URL(base).join(link).copy_with(fragment=None))
        except (httpx.InvalidURL, ValueError):
            return
        if within_scope(target, scope) and target not in seen:
            if len(seen) >= 5000:
                limited = True
                return
            seen.add(target)
            queue.append(target)

    def links(document):
        name, data, meta = document
        if "html" in meta["content_type"]:
            try:
                hrefs = _html_links(_decode(data, meta["content_type"], True))
            except ValueError:
                return  # a page that cannot be read: extract_text refuses it and says why
            for href in hrefs:
                add(href, meta["final_url"])

    links(first)
    # Standard sitemap discovery supplements the page's navigation. Parse XML
    # using the standard parser, with byte/count bounds on sitemap indexes too.
    origin = str(httpx.URL(scope).copy_with(path="/", query=None, fragment=None))
    maps = deque([str(httpx.URL(origin).join("sitemap.xml"))])
    mapped = set()
    while maps and len(mapped) < 5 and time.monotonic() < deadline and used < max_total_bytes:
        target = maps.popleft()
        if target in mapped or not within_scope(target, origin):
            continue
        mapped.add(target)
        try:
            _, data, meta = fetch_document(target, max_bytes=min(max_bytes, max_total_bytes - used),
                                          scope_url=origin, timeout=30, deadline=deadline, _budget=budget)
            used = max_total_bytes - budget[0]
            tree = ElementTree.fromstring(data)
            kind = tree.tag.rsplit("}", 1)[-1]
            if kind not in {"urlset", "sitemapindex"}:
                continue
            for entry in list(tree)[:5000]:
                loc = next((child.text for child in entry if child.tag.rsplit("}", 1)[-1] == "loc"), None)
                if not loc:
                    continue
                if kind == "sitemapindex":
                    if len(maps) < 100:
                        maps.append(str(httpx.URL(meta["final_url"]).join(loc.strip())))
                else:
                    add(loc.strip(), meta["final_url"])
        except (ValueError, httpx.HTTPError, httpx.InvalidURL, ElementTree.ParseError):
            used = max_total_bytes - budget[0]
            # Many sites have no sitemap; navigation still works.
            continue
    attempts = 0
    while queue and len(documents) < max_pages:
        if used >= max_total_bytes or time.monotonic() >= deadline or attempts >= 2 * max_pages:
            limited = True
            break
        target = queue.popleft()
        attempts += 1
        try:
            doc = fetch_document(target, max_bytes=min(max_bytes, max_total_bytes - used),
                                 scope_url=scope, timeout=30, deadline=deadline, _budget=budget)
            used = max_total_bytes - budget[0]
            final = doc[2]["final_url"]
            if any(item[2]["final_url"] == final for item in documents):
                continue
            seen.add(final)
            documents.append(doc)
            links(doc)
        except (ValueError, httpx.HTTPError) as e:
            used = max_total_bytes - budget[0]
            errors.append({"url": target, "error": str(e)})
    limited = limited or bool(queue) or bool(maps) or budget[0] <= 0
    for _, _, meta in documents:
        meta["scope_url"] = scope
    return {"documents": documents, "errors": errors, "limited": limited, "scope_url": scope}
