"""Minimal dependency-free PDF writer for KAREN reports (stdlib only).

Content is a list of (kind, text) tuples; kind is one of
"title", "h1", "p", "b" (bullet), "code", "pagebreak" or "image"
(text = "path/to/file.jpg|caption"; baseline JPEG embedded with DCTDecode).
"""

from __future__ import annotations

import struct
import textwrap
from pathlib import Path

PAGE_W, PAGE_H, MARGIN = 595, 842, 56
STYLES = {  # font, size, leading, wrap width (chars)
    "title": ("F2", 18, 26, 55),
    "h1": ("F2", 13, 20, 75),
    "p": ("F1", 10, 14, 100),
    "b": ("F1", 10, 14, 96),
    "code": ("F3", 8, 11, 110),
}


def _ascii(text: str) -> str:
    table = {"—": "-", "–": "-", "→": "->", "≤": "<=", "≥": ">=", "’": "'",
             "‘": "'", "“": '"', "”": '"', "…": "...", "•": "-", "×": "x"}
    return "".join(table.get(c, c) for c in text).encode("latin-1", "replace").decode("latin-1")


def _esc(text: str) -> str:
    return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def jpeg_size(data: bytes) -> tuple[int, int]:
    """Return (width, height) from a JPEG's SOF marker."""
    i = 2
    while i < len(data):
        if data[i] != 0xFF:
            i += 1
            continue
        marker = data[i + 1]
        if marker in (0xC0, 0xC1, 0xC2):
            h, w = struct.unpack(">HH", data[i + 5:i + 9])
            return w, h
        seg_len = struct.unpack(">H", data[i + 2:i + 4])[0]
        i += 2 + seg_len
    raise ValueError("Not a JPEG (no SOF marker)")


def _layout(content):
    pages: list[list[str]] = [[]]
    images: list[tuple[str, bytes, int, int]] = []
    y = PAGE_H - MARGIN

    def new_page() -> None:
        nonlocal y
        pages.append([])
        y = PAGE_H - MARGIN

    def line(font: str, size: int, x: float, text: str, leading: int) -> None:
        nonlocal y
        if y - leading < MARGIN:
            new_page()
        y -= leading
        pages[-1].append(f"BT /{font} {size} Tf {x:.1f} {y:.1f} Td ({_esc(text)}) Tj ET")

    for kind, raw in content:
        if kind == "pagebreak":
            if pages[-1]:
                new_page()
            continue
        if kind == "image":
            path, _, caption = raw.partition("|")
            data = Path(path).read_bytes()
            w, h = jpeg_size(data)
            max_w, max_h = PAGE_W - 2 * MARGIN, PAGE_H - 2 * MARGIN - 40
            scale = min(max_w / w, max_h / h)
            dw, dh = w * scale, h * scale
            if y - dh - 24 < MARGIN:
                new_page()
            name = f"Im{len(images) + 1}"
            images.append((name, data, w, h))
            y -= dh
            pages[-1].append(f"q {dw:.1f} 0 0 {dh:.1f} {MARGIN:.1f} {y:.1f} cm /{name} Do Q")
            if caption:
                y -= 14
                pages[-1].append(f"BT /F1 9 Tf {MARGIN:.1f} {y:.1f} Td ({_esc(_ascii(caption))}) Tj ET")
            y -= 10
            continue
        font, size, leading, width = STYLES[kind]
        text = _ascii(raw)
        if kind == "h1":
            y -= 8
            if y - 60 < MARGIN:  # keep headings with their first lines
                new_page()
        if kind == "code":
            for src in text.split("\n"):
                for chunk in textwrap.wrap(src, width, drop_whitespace=False) or [""]:
                    line(font, size, MARGIN + 8, chunk, leading)
            y -= 4
            continue
        wrapped = textwrap.wrap(text, width)
        for i, chunk in enumerate(wrapped):
            if kind == "b":
                line(font, size, MARGIN + 12, ("- " if i == 0 else "  ") + chunk, leading)
            else:
                line(font, size, MARGIN, chunk, leading)
        y -= 3
    if not pages[-1]:
        pages.pop()
    return pages, images


def build_pdf(content: list[tuple[str, str]], path: Path, title: str) -> int:
    """Write ``content`` as a paginated A4 PDF; returns the page count."""
    pages, images = _layout(content)
    objects: list[bytes] = []

    def add(body: str | bytes) -> int:
        objects.append(body.encode("latin-1") if isinstance(body, str) else body)
        return len(objects)

    catalog = add("")
    pages_obj = add("")
    f1 = add("<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>")
    f2 = add("<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold /Encoding /WinAnsiEncoding >>")
    f3 = add("<< /Type /Font /Subtype /Type1 /BaseFont /Courier /Encoding /WinAnsiEncoding >>")
    xobjects = []
    for name, data, w, h in images:
        obj = add(f"<< /Type /XObject /Subtype /Image /Width {w} /Height {h} /ColorSpace /DeviceRGB "
                  f"/BitsPerComponent 8 /Filter /DCTDecode /Length {len(data)} >>\nstream\n".encode() + data
                  + b"\nendstream")
        xobjects.append(f"/{name} {obj} 0 R")
    xobj_dict = f" /XObject << {' '.join(xobjects)} >>" if xobjects else ""
    kids = []
    total = len(pages)
    for n, ops in enumerate(pages, 1):
        footer = f"BT /F1 8 Tf {MARGIN} 30 Td ({_esc(_ascii(title))} - page {n} of {total}) Tj ET"
        stream = "\n".join(ops + [footer]).encode("latin-1")
        content_obj = add(b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream")
        kids.append(add(
            f"<< /Type /Page /Parent {pages_obj} 0 R /MediaBox [0 0 {PAGE_W} {PAGE_H}] "
            f"/Resources << /Font << /F1 {f1} 0 R /F2 {f2} 0 R /F3 {f3} 0 R >>{xobj_dict} >> "
            f"/Contents {content_obj} 0 R >>"))
    objects[catalog - 1] = f"<< /Type /Catalog /Pages {pages_obj} 0 R >>".encode()
    objects[pages_obj - 1] = f"<< /Type /Pages /Kids [{' '.join(f'{k} 0 R' for k in kids)}] /Count {len(kids)} >>".encode()
    info = add(f"<< /Title ({_esc(_ascii(title))}) /Producer (tools/report_pdf.py) >>")

    out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = []
    for i, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n".encode() + body + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    out += "".join(f"{o:010d} 00000 n \n" for o in offsets).encode()
    out += (f"trailer\n<< /Size {len(objects) + 1} /Root {catalog} 0 R /Info {info} 0 R >>\n"
            f"startxref\n{xref}\n%%EOF\n").encode()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(bytes(out))
    return total
