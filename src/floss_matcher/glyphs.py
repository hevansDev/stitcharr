# SPDX-License-Identifier: GPL-3.0-only
# Copyright (c) 2026 Hugh Evans
"""Where each character sits on a PDF page, worked out with pypdf.

Used on iOS: Apple's PDFKit draws chart pages well but leaves symbol characters out of a page's text.
"""

import re

_BLOCK = re.compile(rb"begin(bfchar|bfrange)(.*?)end\1", re.S)
_TOKEN = re.compile(rb"<([0-9A-Fa-f\s]*)>|(\[)|(\])")
_IDENTITY = (1, 0, 0, 1, 0, 0)


def _times(a, b):
    """Matrix a followed by matrix b."""
    return (a[0] * b[0] + a[1] * b[2], a[0] * b[1] + a[1] * b[3],
            a[2] * b[0] + a[3] * b[2], a[2] * b[1] + a[3] * b[3],
            a[4] * b[0] + a[5] * b[2] + b[4], a[4] * b[1] + a[5] * b[3] + b[5])


def _text(hex_digits):
    raw = bytes.fromhex(re.sub(rb"\s", b"", hex_digits).decode())
    return raw.decode("utf-16-be", "replace") if len(raw) > 1 else raw.decode("latin-1")


def to_unicode(data):
    """{character code: text} from a ToUnicode character map."""
    out = {}
    for kind, body in _BLOCK.findall(data):
        items, group = [], None
        for hex_digits, opening, closing in _TOKEN.findall(body):
            if opening:
                group = []
            elif closing:
                items.append(group)
                group = None
            else:
                (items if group is None else group).append(hex_digits)
        if kind == b"bfchar":
            for code, value in zip(items[::2], items[1::2]):
                out[int(code, 16)] = _text(value)
            continue
        for low, high, value in zip(items[::3], items[1::3], items[2::3]):
            low, high = int(low, 16), min(int(high, 16), int(low, 16) + 0xFFFF)
            for n, code in enumerate(range(low, high + 1)):
                if isinstance(value, list):
                    if n < len(value):
                        out[code] = _text(value[n])
                else:
                    first = _text(value)
                    if first:
                        out[code] = first[:-1] + chr(min(ord(first[-1]) + n, 0x10FFFF))
    return out


class _Font:
    def __init__(self, font):
        self.wide = font.get("/Subtype") == "/Type0"  # two bytes a character
        self.unicode = to_unicode(font["/ToUnicode"].get_object().get_data()) if "/ToUnicode" in font else {}
        # Built-in fonts may give no widths; Courier's are all 600.
        self.widths, self.default = {}, 600 if "Courier" in str(font.get("/BaseFont", "")) else 500
        described = font
        if self.wide:
            described = font["/DescendantFonts"][0].get_object()
            self.default = float(described.get("/DW", 1000))
            table = list(described["/W"].get_object()) if "/W" in described else []
            i = 0
            while i + 1 < len(table):
                first, then = int(table[i]), table[i + 1].get_object()
                if isinstance(then, list):
                    self.widths.update({first + n: float(w) for n, w in enumerate(then)})
                    i += 2
                else:
                    self.widths.update({c: float(table[i + 2]) for c in range(first, min(int(then), first + 0xFFFF) + 1)})
                    i += 3
        elif "/Widths" in font:
            first = int(font.get("/FirstChar", 0))
            self.widths = {first + n: float(w) for n, w in enumerate(font["/Widths"].get_object())}
        descriptor = described.get("/FontDescriptor")
        descriptor = descriptor.get_object() if descriptor else {}
        # The font's bounding box is what pypdfium2 goes by for symbol fonts, so the grid lines up the same way.
        box = [float(v) for v in descriptor.get("/FontBBox", [])]
        self.descent, self.ascent = (box[1] / 1000, box[3] / 1000) if len(box) == 4 else (-0.2, 0.8)
        if self.ascent <= self.descent:
            self.ascent, self.descent = 0.8, -0.2

    def codes(self, data):
        if self.wide:
            return [data[i] << 8 | data[i + 1] for i in range(0, len(data) - 1, 2)]
        return list(data)


def _bytes(value):
    return value.original_bytes if hasattr(value, "original_bytes") else bytes(value)


def _walk(reader, content, resources, ctm, out, depth):
    from pypdf.generic import ContentStream

    fonts = {}
    stack = []
    # size, character spacing, word spacing, horizontal scale, leading, rise
    state = {"font": None, "size": 0, "tc": 0, "tw": 0, "th": 1, "tl": 0, "rise": 0}
    text = line = _IDENTITY

    def font_named(name):
        if name not in fonts:
            fonts[name] = _Font(resources["/Font"][name].get_object())
        return fonts[name]

    def move(x, y):
        nonlocal text, line
        text = line = _times((1, 0, 0, 1, x, y), line)

    def show(data):
        nonlocal text
        font, size = state["font"], state["size"]
        if font is None:
            return
        for code in font.codes(data):
            width = font.widths.get(code, font.default) / 1000
            m = _times(text, ctm)
            character = font.unicode.get(code, chr(code) if not font.wide else "")
            if character and ord(character[0]) > 0x20 and character[0] != "\xa0":
                x, y = width * size * state["th"] / 2, state["rise"] + (font.ascent + font.descent) / 2 * size
                out.append((character[0], x * m[0] + y * m[2] + m[4], x * m[1] + y * m[3] + m[5],
                            (font.ascent - font.descent) * size * abs(m[3] or m[1]),
                            width * size * state["th"] * abs(m[0] or m[2])))
            space = state["tw"] if code == 32 and not font.wide else 0
            text = _times((1, 0, 0, 1, (width * size + state["tc"] + space) * state["th"], 0), text)

    for operands, operator in ContentStream(content, reader).operations:
        if operator == b"q":
            stack.append((ctm, dict(state)))
        elif operator == b"Q" and stack:
            ctm, state = stack.pop()
        elif operator == b"cm":
            ctm = _times(tuple(float(v) for v in operands), ctm)
        elif operator == b"BT":
            text = line = _IDENTITY
        elif operator == b"Tf":
            state["font"], state["size"] = font_named(operands[0]), float(operands[1])
        elif operator in (b"Tc", b"Tw", b"TL", b"Ts"):
            state[{b"Tc": "tc", b"Tw": "tw", b"TL": "tl", b"Ts": "rise"}[operator]] = float(operands[0])
        elif operator == b"Tz":
            state["th"] = float(operands[0]) / 100
        elif operator in (b"Td", b"TD"):
            if operator == b"TD":
                state["tl"] = -float(operands[1])
            move(float(operands[0]), float(operands[1]))
        elif operator == b"Tm":
            text = line = tuple(float(v) for v in operands)
        elif operator == b"T*":
            move(0, -state["tl"])
        elif operator == b"Tj":
            show(_bytes(operands[0]))
        elif operator in (b"'", b'"'):
            if operator == b'"':
                state["tw"], state["tc"] = float(operands[0]), float(operands[1])
            move(0, -state["tl"])
            show(_bytes(operands[-1]))
        elif operator == b"TJ":
            for item in operands[0]:
                if isinstance(item, (int, float)):
                    text = _times((1, 0, 0, 1, -float(item) / 1000 * state["size"] * state["th"], 0), text)
                else:
                    show(_bytes(item))
        elif operator == b"Do" and depth < 4:
            form = resources.get("/XObject", {}).get(operands[0])
            form = form.get_object() if form else None
            if form is not None and form.get("/Subtype") == "/Form":
                matrix = tuple(float(v) for v in form.get("/Matrix", _IDENTITY))
                inner = form.get("/Resources")
                _walk(reader, form, inner.get_object() if inner else resources, _times(matrix, ctm), out, depth + 1)


def page_glyphs(reader, page):
    """[(character, centre x, centre y, height, width)] in PDF points from the page's crop box, y upwards."""
    out = []
    content, resources = page.get_contents(), page.get("/Resources")
    if content is not None and resources is not None:
        _walk(reader, content, resources.get_object(), _IDENTITY, out, 0)
    left, bottom = float(page.cropbox.left), float(page.cropbox.bottom)
    return [(c, x - left, y - bottom, h, w) for c, x, y, h, w in out]
