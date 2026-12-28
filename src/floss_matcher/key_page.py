# SPDX-License-Identifier: GPL-3.0-only
# Copyright (c) 2026 Hugh Evans
"""A copy of a chart with a page in front saying which thread to stitch each one of its key with.

The designer's pages are left as they are: their symbols still mean what they meant, and the new
page says what to use instead."""
import io
import re

from pypdf import PdfReader, PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from floss_matcher import i18n

WIDTH, HEIGHT, PER_PAGE = 595, 842, 24  # A4 in points
HEX = re.compile(r"#[0-9a-fA-F]{6}")


def clean_rows(rows) -> list[dict]:
    """The page's rows, cut down to short text and real colours."""
    out = []
    for row in (rows if isinstance(rows, list) else [])[:300]:
        if not isinstance(row, dict):
            continue
        colour = row.get("colour")
        out.append({**{k: str(row.get(k) or "")[:70] for k in ("key", "use", "name", "symbol")},
                    "colour": colour if isinstance(colour, str) and HEX.fullmatch(colour) else "#cccccc"})
    return out


def _text(x, y, size, words, font="F1"):
    safe = words.encode("cp1252", "replace").replace(b"\\", b"\\\\").replace(b"(", b"\\(").replace(b")", b"\\)")
    return b"BT /%s %d Tf %d %d Td (%s) Tj ET\n" % (font.encode(), size, x, y, safe)


def _page(writer, title, rows):
    page = writer.add_blank_page(WIDTH, HEIGHT)
    out = b"0 g\n" + _text(48, 790, 16, i18n.t("keypage.title", name=title[:50]), "F2")
    out += _text(48, 772, 10, i18n.t("keypage.intro"))
    out += b"".join(_text(x, 748, 10, words, "F2") for x, words in ((48, i18n.t("keypage.symbol")), (100, i18n.t("keypage.in_key")), (220, i18n.t("keypage.stitch_with"))))
    for n, row in enumerate(rows):
        y = 724 - n * 28
        swapped = row["key"] != row["use"]
        rgb = [int(row["colour"][i:i + 2], 16) / 255 for i in (1, 3, 5)]
        out += b"%.3f %.3f %.3f rg %d %d 26 18 re f 0 g 0.5 w %d %d 26 18 re S\n" % (*rgb, 186, y - 5, 186, y - 5)
        out += _text(56, y, 11, row["symbol"]) + _text(100, y, 11, row["key"])
        out += _text(220, y, 11, row["use"], "F2" if swapped else "F1") + _text(330, y, 9, row["name"][:44])
    stream = DecodedStreamObject()
    stream.set_data(out)
    fonts = DictionaryObject()
    for name, base in (("F1", "Helvetica"), ("F2", "Helvetica-Bold")):
        fonts[NameObject("/" + name)] = writer._add_object(DictionaryObject({
            NameObject("/Type"): NameObject("/Font"), NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/" + base), NameObject("/Encoding"): NameObject("/WinAnsiEncoding")}))
    page[NameObject("/Resources")] = DictionaryObject({NameObject("/Font"): fonts})
    page[NameObject("/Contents")] = writer._add_object(stream)


def with_key_page(pdf, title: str, rows) -> bytes:
    """`pdf` is a path or a file object."""
    rows = clean_rows(rows)
    writer = PdfWriter()
    for start in range(0, max(1, len(rows)), PER_PAGE):
        _page(writer, title, rows[start:start + PER_PAGE])
    reader = PdfReader(pdf)
    if reader.is_encrypted:
        reader.decrypt("")
    for page in reader.pages:
        writer.add_page(page)
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()
