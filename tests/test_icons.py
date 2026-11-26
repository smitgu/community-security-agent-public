"""One square mark for the browser tab, the app window's taskbar button and an installed app: the taskbar draws it at 16
to 64 px (100 % to 150 % scaling), so the ICO holds each of those sizes drawn for it, never one stretched or shrunk."""
from __future__ import annotations

import json
import struct
from pathlib import Path

WEB = Path(__file__).resolve().parents[1] / "app" / "web"
SIZES = [16, 20, 24, 32, 40, 48, 64, 256]


def ico_sizes(path: Path) -> list[tuple[int, int]]:
    data = path.read_bytes()
    reserved, kind, count = struct.unpack_from("<HHH", data)
    assert (reserved, kind) == (0, 1), "not an icon file"
    return [((w or 256), (h or 256)) for w, h in (struct.unpack_from("<BB", data, 6 + 16 * i) for i in range(count))]


def png_size(path: Path) -> tuple[int, int]:
    data = path.read_bytes()
    assert data[:8] == b"\x89PNG\r\n\x1a\n" and data[12:16] == b"IHDR"
    return struct.unpack(">II", data[16:24])


def test_the_icons_are_square_at_every_size_the_taskbar_draws():
    """Drawn by a browser from icons/mark-small.svg (up to 32 px: thicker lines, fewer details) and icons/mark.svg."""
    assert sorted(ico_sizes(WEB / "public" / "favicon.ico")) == [(s, s) for s in SIZES]
    for size in (180, 192, 512):
        assert png_size(WEB / "public" / f"icon-{size}.png") == (size, size)
    assert {p.name for p in (WEB / "icons").iterdir()} == {"mark.svg", "mark-small.svg"}


def test_the_page_links_the_icons_and_the_web_app_manifest():
    html = (WEB / "index.html").read_text(encoding="utf-8")
    linked = " ".join(f"{s}x{s}" for s in SIZES)
    assert f'<link rel="icon" href="/favicon.ico" sizes="{linked}" />' in html
    assert '<link rel="apple-touch-icon" href="/icon-180.png" />' in html
    assert '<link rel="manifest" href="/manifest.json" />' in html
    manifest = json.loads((WEB / "public" / "manifest.json").read_text(encoding="utf-8"))
    assert [(i["src"], i["sizes"]) for i in manifest["icons"]] == [("/icon-192.png", "192x192"), ("/icon-512.png", "512x512")]
