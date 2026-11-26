"""What a request may send, and how long it may take, is enforced while it is received (``orrery.body_limits``),
through Orrery's real ASGI application and its guard, with a ``receive`` that counts what was read: the GitHub webhook
refuses a body over its limit before reading past it, from an anonymous sender, with or without a Content-Length; an
upload is refused past its limit the same way; what one upload brings into memory once received is bounded
(``store.UploadBudget``), its zips sized from their directories before any member is read and each member read no
further than its directory says; senders that stall hold no one back and are refused at their deadline; and what such
requests hold is held only while they are received, an organization's uploads per organization."""
from __future__ import annotations

import asyncio
import io
import json
import struct
import tracemalloc
import zipfile
from contextlib import closing, contextmanager

import pytest

from ports_support import ports
from test_trial_files import local  # noqa: F401 - real trial services and workspace storage

CHUNK = 64 * 1024


async def _call(app, method, path, chunks, headers, local=None):
    """``method path`` through ``app`` with the body sent in ``chunks`` (an iterator): (status, bytes read, body).
    ``local`` (``_local(A)``) is the loopback ``host:port`` the request comes from and is addressed to."""
    read = {"bytes": 0}
    out = {"body": b""}
    it = iter(chunks)
    pending = next(it, None)

    async def receive():
        nonlocal pending
        if pending is None:
            return {"type": "http.disconnect"}
        c, pending = pending, next(it, None)
        read["bytes"] += len(c)
        return {"type": "http.request", "body": c, "more_body": pending is not None}

    async def send(m):
        if m["type"] == "http.response.start":
            out["status"], out["headers"] = m["status"], dict(m.get("headers") or [])
        elif m["type"] == "http.response.body":
            out["body"] += m.get("body", b"")

    await app(_scope(method, path, headers, local), receive, send)
    return out["status"], read["bytes"], out["body"], out["headers"]


def _local(A):
    """Use a loopback request origin for the local trial."""
    return f"127.0.0.1:{ports()[0]}" if A.S.trial else None


def _scope(method, path, headers, local=None):
    headers = {**headers, **({"host": local} if local else {})}
    client, server = (("127.0.0.1", 50000), ("127.0.0.1", int(local.rpartition(":")[2]))) if local else (
        ("203.0.113.9", 4000), ("orrery", 443))
    return {"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": method, "path": path,
            "raw_path": path.encode(), "query_string": b"", "root_path": "", "scheme": "http",
            "headers": [(k.lower().encode(), v.encode()) for k, v in headers.items()],
            "client": client, "server": server}


def _pieces(total):
    left = total
    while left > 0:
        n = min(CHUNK, left)
        yield b"x" * n
        left -= n


def _split(b):
    return (b[i:i + CHUNK] for i in range(0, len(b), CHUNK))


@pytest.mark.parametrize("says", [None, 6 * 2**20])
def test_the_github_webhook_refuses_a_body_over_its_limit_before_reading_past_it(A, monkeypatch, says):
    from orrery import body_limits, feeds

    monkeypatch.setenv("ORRERY_GITHUB_WEBHOOK_SECRET", "s3cret-for-this-test")
    assert feeds.of_format("github-advisory")  # on as shipped: only the secret turns it on
    headers = {"content-type": "application/json", "x-github-event": "security_advisory",
               **({"content-length": str(says)} if says else {})}
    status, read, body, _ = asyncio.run(_call(A.app, "POST", "/api/hooks/github", _pieces(6 * 2**20), headers,
                                              _local(A)))
    assert read <= (0 if says else body_limits.MAX_HOOK + CHUNK)  # read the whole 6 MB, then refused, before
    assert status == 413 and "at most 2,097,152 bytes" in json.loads(body)["error"]


@contextmanager
def _signed_in(A, monkeypatch):
    """The headers of a grant-free session for the workspace of acme-limits (``test_backend_start.grant_free_browser``:
    in the local trial, its one-time local link, workspace choice and CSRF token), for requests built by hand."""
    from fastapi.testclient import TestClient

    from orrery import access
    from test_backend_start import grant_free_browser

    A.S.orgs.ensure("acme-limits", "Acme Limits")
    local = _local(A)
    browser = (TestClient(A.app, base_url=f"http://{local}", client=("127.0.0.1", 50000)) if local
               else TestClient(A.app))
    with closing(browser), grant_free_browser(A, browser, "acme-limits", monkeypatch) as signed:
        cookie = A.S.cookies.name(access.COOKIE)
        yield {"cookie": f"{cookie}={signed.cookies.get(cookie)}", "x-orrery-csrf": signed.headers["x-orrery-csrf"]}


def _multipart(parts, paths=None):
    boundary = "----limitsboundary"
    out = b""
    for name, data in parts:
        out += (f"--{boundary}\r\nContent-Disposition: form-data; name=\"files\"; filename=\"{name}\"\r\n"
                "Content-Type: application/octet-stream\r\n\r\n").encode() + data + b"\r\n"
    if paths is not None:
        out += (f"--{boundary}\r\nContent-Disposition: form-data; name=\"paths\"\r\n\r\n{paths}\r\n").encode()
    out += f"--{boundary}--\r\n".encode()
    return out, f"multipart/form-data; boundary={boundary}"


@pytest.mark.parametrize("says_length", [True, False])
def test_an_upload_over_its_limit_is_refused_before_it_is_read_past_it(A, local, monkeypatch, says_length):
    from orrery.store import MAX_UPLOAD

    over = MAX_UPLOAD + 2 * CHUNK

    def part():  # one file part whose content goes on past the limit
        yield (b'------limitsboundary\r\nContent-Disposition: form-data; name="files"; filename="huge.txt"\r\n'
               b"Content-Type: application/octet-stream\r\n\r\n")
        yield from _pieces(over)
        yield b"\r\n------limitsboundary--\r\n"

    with _signed_in(A, monkeypatch) as auth:
        headers = {**auth, "content-type": "multipart/form-data; boundary=----limitsboundary",
                   **({"content-length": str(over)} if says_length else {})}
        status, read, body, _ = asyncio.run(_call(A.app, "POST", "/api/orgs/acme-limits/files", part(), headers,
                                                  _local(A)))
    assert status == 413 and f"at most {MAX_UPLOAD:,} bytes" in body.decode(), body.decode()
    assert read <= (0 if says_length else MAX_UPLOAD + CHUNK)


def _zip(members):
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in members:
            z.writestr(name, data)
    return b.getvalue()


def test_zips_that_would_expand_past_what_one_upload_may_hold_are_refused_before_any_member_is_read(A, local, monkeypatch):
    reads = []
    real = zipfile.ZipFile.read
    monkeypatch.setattr(zipfile.ZipFile, "read", lambda self, name, pwd=None: reads.append(name) or real(self, name, pwd))
    z = _zip([(f"pkg/f{i}.txt", b"\0" * 2_000_000) for i in range(20)])  # 40 MB each, 80 MB in all, in a few KB
    body, ctype = _multipart([("a.zip", z), ("b.zip", z)])
    with _signed_in(A, monkeypatch) as auth:
        status, read, resp, _ = asyncio.run(_call(A.app, "POST", "/api/orgs/acme-limits/files", _split(body),
                                                  {**auth, "content-type": ctype}, _local(A)))
    assert status == 413 and "come to more than 67,108,864 bytes" in resp.decode() and reads == [], resp.decode()
    assert "a.zip" not in json.dumps(A.S.orgs.meta("acme-limits").read())


def test_what_an_upload_does_not_keep_is_said_with_why_and_a_large_file_is_not_read(A, local, monkeypatch):
    from orrery.store import MAX_FILE

    z = _zip([("repo/src/app.ts", b"export const x = 1\n"), ("repo/node_modules/x/index.js", b"x"),
              ("repo/.git/HEAD", b"ref"), ("repo/big.bin", b"\0" * (MAX_FILE + 1))])
    body, ctype = _multipart([("big.log", b"a" * (MAX_FILE + 1)), ("repo.zip", z), ("notes.md", b"# notes\n")])
    with _signed_in(A, monkeypatch) as auth:
        status, _, resp, _ = asyncio.run(_call(A.app, "POST", "/api/orgs/acme-limits/files", _split(body),
                                               {**auth, "content-type": ctype}, _local(A)))
    out = json.loads(resp)
    assert status == 200 and sorted(out["added"]) == ["notes.md", "src/app.ts"], out
    why = {s["path"]: s["why"] for s in out["skipped"]}
    assert f"{MAX_FILE:,}-byte limit" in why["big.log"] and f"{MAX_FILE:,}-byte limit" in why["repo.zip: big.bin"]
    assert why["repo.zip"].startswith("2 of its files are") and "node_modules" in why["repo.zip"]
    with _signed_in(A, monkeypatch) as auth:
        status, _, resp, _ = asyncio.run(_call(A.app, "POST", "/api/orgs/acme-limits/files", _split(_multipart(
            [("a.txt", b"a")], paths="not json")[0]), {**auth, "content-type": ctype}, _local(A)))
    assert status == 400 and "paths" in resp.decode()


def test_one_file_a_zip_does_not_keep_is_said_in_the_singular():
    from orrery.store import UploadBudget, size_upload

    z = _zip([("repo/src/app.ts", b"export const x = 1"), ("repo/node_modules/x/index.js", b"x")])
    _, skipped = size_upload("repo.zip", io.BytesIO(z), UploadBudget())
    assert [s["why"] for s in skipped] == [
        "1 of its files is in a dependency, build or version-control folder (node_modules, .git, dist, build...) or "
        "with an unsafe path: not kept"]


def test_a_large_file_is_never_read():
    from orrery.store import MAX_FILE, UploadBudget, size_upload

    class Counting(io.BytesIO):
        handed = 0

        def read(self, n=-1):
            data = super().read(n)
            Counting.handed += len(data)
            return data

    read, skipped = size_upload("big.log", Counting(b"a" * (MAX_FILE + 1)), UploadBudget())
    assert read() == [] and "not read" in skipped[0]["why"] and Counting.handed == 0


def _reading(after: asyncio.Event | None = None):
    """An application that reads the whole body as Orrery's routes do and answers 200; with ``after``, it goes on until
    that is set once the body is in (as an upload route continues to store the files)."""
    async def app(scope, receive, send):
        while True:
            m = await receive()
            if m["type"] == "http.disconnect":
                return  # the sender is gone (or was refused): nothing to answer
            if not m.get("more_body"):
                break
        if after is not None:
            await after.wait()
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"{}"})

    return app


async def _stalled(app, path, stop: asyncio.Event, first: bytes = b"{"):
    """A sender that sends ``first`` of its body, then nothing until ``stop`` (as long as it likes): the status it was
    answered with, if any."""
    out, sent = {}, []

    async def receive():
        if not sent:
            sent.append(first)
            return {"type": "http.request", "body": first, "more_body": True}
        await stop.wait()
        return {"type": "http.disconnect"}

    async def send(m):
        if m["type"] == "http.response.start":
            out["status"] = m["status"]

    await app(_scope("POST", path, {}), receive, send)
    return out.get("status")


def test_senders_that_stall_hold_back_no_delivery_and_no_other_organization(caplog):
    """Twenty anonymous senders to the webhook that send one byte and stop, and two stalled uploads of one organization
    (scratchpad rev-r3 probe_slow_senders.py): a whole delivery is taken, and so is another organization's upload; only
    that organization's next upload waits, told so, and the refusal is logged. What deliveries hold is bounded in
    bytes: eight that sent nearly 2 MiB each and stalled (with the twenty) turn the next one away, told why."""
    from orrery.body_limits import MAX_HOOK, BodyLimit

    async def run():
        app = BodyLimit(_reading())
        stop = asyncio.Event()
        held = [asyncio.create_task(_stalled(app, "/api/hooks/github", stop)) for _ in range(20)]
        held += [asyncio.create_task(_stalled(app, "/api/orgs/mallory-org/files", stop)) for _ in range(2)]
        await asyncio.sleep(0.05)
        assert (await _call(app, "POST", "/api/hooks/github", iter([b"{}"]), {}))[0] == 200
        assert (await _call(app, "POST", "/api/orgs/victim-org/files", iter([b"x"]), {}))[0] == 200
        status, _, body, headers = await _call(app, "POST", "/api/orgs/mallory-org/files", iter([b"x"]), {})
        assert status == 503 and headers[b"retry-after"] == b"5"
        assert ("2 uploads of this organization's files are being received now, as many as Orrery takes at once for "
                "one organization") in body.decode()
        big = [asyncio.create_task(_stalled(app, "/api/hooks/github", stop, b"x" * (MAX_HOOK - 4))) for _ in range(8)]
        await asyncio.sleep(0.05)
        status, _, body, _ = await _call(app, "POST", "/api/hooks/github", iter([b"{}" * 8]), {})
        assert status == 503 and "hold 16,777,216 bytes, as much as Orrery holds for them at once" in body.decode()
        stop.set()
        await asyncio.gather(*held, *big)
        assert app.places["an upload of an organization's files"].now == {}  # all given back
        assert app.bytes["a delivery to the GitHub webhook"].now == {}

    with caplog.at_level("WARNING", logger="orrery.body_limits"):
        asyncio.run(run())
    turned = [r.getMessage() for r in caplog.records if "turned away with 503" in r.getMessage()]
    assert len(turned) == 2 and "POST /api/orgs/mallory-org/files from 203.0.113.9" in turned[0]


def test_a_body_that_stops_arriving_is_refused_at_its_deadline_and_gives_back_what_it_held(monkeypatch, caplog):
    """Nothing else ends a sender that stops: its deadline does (here half a second, for the test), with 408, and its
    place is given back; a body that keeps arriving is given a second more for each 256 KiB it has sent, but a
    delivery to the webhook is not (GitHub waits 10 seconds for its answer)."""
    from dataclasses import replace

    from orrery import body_limits

    monkeypatch.setattr(body_limits, "RULES", tuple(replace(r, within=0.5) for r in body_limits.RULES))

    async def run():
        app = body_limits.BodyLimit(_reading())
        stop = asyncio.Event()
        held = [_stalled(app, "/api/hooks/github", stop), _stalled(app, "/api/orgs/o1/files", stop),
                _stalled(app, "/api/orgs/o1/files", stop)]
        assert await asyncio.wait_for(asyncio.gather(*held), 5) == [408, 408, 408]  # stop is never set
        assert (await _call(app, "POST", "/api/orgs/o1/files", iter([b"x"]), {}))[0] == 200  # their places are back
        assert app.places["an upload of an organization's files"].now == {}

    with caplog.at_level("WARNING", logger="orrery.body_limits"):
        asyncio.run(run())
    refused = sorted(r.getMessage() for r in caplog.records if "turned away with 408" in r.getMessage())
    assert len(refused) == 3 and all("has to arrive within 0.5 seconds" in m for m in refused)
    assert "a second more for each 262,144 bytes it has sent" in refused[-1]
    assert "a second more" not in refused[0] and "/api/hooks/github" in refused[0]


def test_a_place_is_given_back_once_the_body_is_in_and_one_organization_holds_back_only_its_own():
    """Two uploads of one organization that are still being received hold its two places: its third waits, told so,
    while another organization's goes on. Once a body is in, its place is given back while the route stores
    the files, so three uploads whose bodies are in run at once."""
    from orrery.body_limits import BodyLimit

    async def run():
        release = asyncio.Event()
        entered = []

        async def unread(scope, receive, send):  # holds an upload without reading its body, until released
            if scope["path"].endswith("/files"):
                entered.append(scope["path"])
                await release.wait()
            await send({"type": "http.response.start", "status": 200, "headers": []})
            await send({"type": "http.response.body", "body": b"{}"})

        app = BodyLimit(unread)
        first = [asyncio.create_task(_call(app, "POST", "/api/orgs/o1/files", iter([b"x"]), {})) for _ in range(2)]
        while len(entered) < 2:
            await asyncio.sleep(0)
        status, read, body, headers = await _call(app, "POST", "/api/orgs/o1/files", iter([b"x"]), {})
        assert status == 503 and read == 0 and headers[b"retry-after"] == b"5"
        other = asyncio.create_task(_call(app, "POST", "/api/orgs/o2/files", iter([b"x"]), {}))
        assert (await _call(app, "POST", "/api/chat", iter([b"{}"]), {}))[0] == 200  # another kind: not held back
        release.set()
        assert [(await t)[0] for t in [*first, other]] == [200, 200, 200]

        storing = asyncio.Event()
        app = BodyLimit(_reading(after=storing))
        working = [asyncio.create_task(_call(app, "POST", "/api/orgs/o1/files", iter([b"x"]), {})) for _ in range(3)]
        await asyncio.sleep(0.05)
        assert not any(t.done() for t in working)  # all three in, and their route goes on
        storing.set()
        assert [(await t)[0] for t in working] == [200, 200, 200]

    asyncio.run(run())


def test_the_limits_need_no_server_state():
    """``body_limits`` imports nothing that builds the server's state (``orrery.state`` makes it on import, on the data
    directory then set): a test of it alone never reads or makes a data directory."""
    import os
    import subprocess
    import sys
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    code = "import sys, orrery.body_limits; print('orrery.state' in sys.modules)"
    env = {**os.environ, "ORRERY_DATA_DIR": os.devnull,
           "PYTHONPATH": os.pathsep.join([str(root / "app" / "server"), str(root / "app" / "core"),
                                           str(root / "vendor" / "agent_backend_switch"),
                                          os.environ.get("PYTHONPATH", "")])}
    r = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env, timeout=60)
    assert r.returncode == 0 and r.stdout.strip() == "False", r.stderr[-2000:]


def test_a_zip_whose_files_are_not_what_its_directory_says_is_said_not_kept():
    from orrery.store import UploadBudget, size_upload

    b = io.BytesIO()
    with zipfile.ZipFile(b, "w", zipfile.ZIP_STORED) as z:
        z.writestr("a.txt", b"hello world")
    data = b.getvalue().replace(b"hello world", b"HELLO world")  # its checksum no longer matches
    read, skipped = size_upload("broken.zip", io.BytesIO(data), UploadBudget())
    assert read() == [] and "a.txt is not what its directory says (BadZipFile: Bad CRC-32" in skipped[0]["why"]
    read, skipped = size_upload("not.zip", io.BytesIO(b"no zip"), UploadBudget())
    assert read() == [] and "not a zip file that can be read" in skipped[0]["why"]


def _patched(z: bytes, name: bytes, offset: int, fmt: str, value) -> bytes:
    """``z`` with a field of ``name``'s central directory entry (at ``offset`` from its signature) set to ``value``."""
    raw = bytearray(z)
    at = raw.rfind(b"PK\x01\x02", 0, raw.rfind(name))  # the directory comes after the members
    struct.pack_into(fmt, raw, at + offset, value)
    return bytes(raw)


def test_a_zip_member_is_expanded_no_further_than_its_directory_says():
    """A member whose directory says it holds 10 bytes, and whose data expands to 32 MiB (the directory is the sender's
    to write): it is read no further than 10 bytes and a byte more, so what reading it takes stays small, and it is
    said not to be what its directory says (scratchpad rev-r3 probe_zip_lie.py: 557.6 MiB at its peak for 256 MiB)."""
    from orrery.store import UploadBudget, size_upload

    b = io.BytesIO()
    with zipfile.ZipFile(b, "w", zipfile.ZIP_DEFLATED) as z, z.open("a.txt", "w") as m:
        for _ in range(32 * 2**20 // CHUNK):
            m.write(b"\0" * CHUNK)
    budget = UploadBudget()
    read, skipped = size_upload("lie.zip", io.BytesIO(_patched(b.getvalue(), b"a.txt", 24, "<I", 10)), budget)
    assert budget.bytes == 10 and skipped == []
    tracemalloc.start()
    try:
        out = read()
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    assert out == [] and peak < 2**20, f"reading it took {peak:,} bytes"
    assert skipped[0]["path"] == "lie.zip" and "a.txt is not what its directory says" in skipped[0]["why"]


def test_encrypted_members_and_ones_compressed_other_than_deflate_are_not_read_and_said_so(monkeypatch):
    """Python expands bzip2 and LZMA members in one step, however large, and an encrypted member cannot be read: each
    is named with why, never read, and the rest of the zip is kept."""
    from orrery.store import UploadBudget, size_upload

    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.writestr("ok.txt", b"fine", zipfile.ZIP_DEFLATED)
        z.writestr("b.txt", b"x" * 1000, zipfile.ZIP_BZIP2)
        z.writestr("l.txt", b"x" * 1000, zipfile.ZIP_LZMA)
        z.writestr("secret.txt", b"s", zipfile.ZIP_STORED)
    data = _patched(b.getvalue(), b"secret.txt", 8, "<H", 0x1)  # its general-purpose flag: encrypted
    opened = []
    real = zipfile.ZipFile.open
    monkeypatch.setattr(zipfile.ZipFile, "open",
                        lambda self, i, *a, **k: opened.append(i.filename) or real(self, i, *a, **k))
    budget = UploadBudget()
    read, skipped = size_upload("x.zip", io.BytesIO(data), budget)
    assert read() == [("ok.txt", b"fine")] and opened == ["ok.txt"] and budget.files == 1
    why = {s["path"]: s["why"] for s in skipped}
    assert why["x.zip: secret.txt"] == "encrypted: not read"
    assert "method 12" in why["x.zip: b.txt"] and "not read" in why["x.zip: b.txt"]
    assert "method 14" in why["x.zip: l.txt"]


def test_a_zip_whose_directory_lists_more_than_one_may_is_refused_before_any_member_is_read(monkeypatch):
    """Entries count whether they are kept or not (node_modules too), and the directory is bounded before it is read
    whole: by what its end record says, and again by what it holds, when the end record says fewer."""
    from orrery import store

    many = _zip([(f"repo/node_modules/p{i}/i.js", b"") for i in range(store.MAX_ZIP_ENTRIES + 1)])
    with pytest.raises(store.UploadTooLarge, match="lists more than 10,000 entries.*it says 10,001 entries"):
        store.size_upload("many.zip", io.BytesIO(many), store.UploadBudget())
    end = many.rfind(b"PK\x05\x06")
    lying = bytearray(many)
    struct.pack_into("<HH", lying, end + 8, 1, 1)  # the end record says one entry
    with pytest.raises(store.UploadTooLarge, match="it holds 10,001 entries; its end record says 1"):
        store.size_upload("many.zip", io.BytesIO(bytes(lying)), store.UploadBudget())
    monkeypatch.setattr(store, "MAX_ZIP_DIRECTORY", 1000)
    read = []
    monkeypatch.setattr(zipfile.ZipFile, "_RealGetContents", lambda self: read.append(1))
    with pytest.raises(store.UploadTooLarge, match=r"takes more than 1,000 bytes.*it says 30 entries in [\d,]+ bytes"):
        wide = _zip([(f"f{i:03}.txt", b"x") for i in range(30)])
        store.size_upload("wide.zip", io.BytesIO(wide), store.UploadBudget())
    assert read == []  # its directory was never read
