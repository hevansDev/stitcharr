# SPDX-License-Identifier: GPL-3.0-only
# Copyright (c) 2026 Hugh Evans
"""Assembles the single HTML page shown in the app's WebView."""
import base64
import json
import re
from pathlib import Path
from urllib.parse import quote

from floss_matcher import i18n

RES = Path(__file__).parent / "resources"


def icon_css(folder=RES / "icons") -> str:
    """One class per icon file, so artwork can be swapped without touching the code."""
    css = ".ico{display:inline-block;width:1em;height:1em;vertical-align:-.125em}\n.bar-tab .ico{font-size:24px;display:block;margin:0 auto}\n"
    for path in sorted(folder.glob("*")):
        if path.suffix == ".svg":
            url = 'url("data:image/svg+xml,' + quote(path.read_text(encoding="utf-8").strip()) + '")'
            css += f".ico-{path.stem}{{background-color:currentColor;-webkit-mask:{url} center/contain no-repeat;mask:{url} center/contain no-repeat}}\n"
        elif path.suffix == ".png":
            url = base64.b64encode(path.read_bytes()).decode()
            css += f'.ico-{path.stem}{{background:url("data:image/png;base64,{url}") center/contain no-repeat}}\n'
    return css


def i18n_script(language=i18n.DEFAULT) -> str:
    """The words for a page's scripts, and t() to fetch them."""
    return (f"<script>window.__LANG={_js_json(language)};window.__T={_js_json(i18n.catalogue(language), compact=True)};\n"
            + (RES / "i18n.js").read_text(encoding="utf-8") + "</script>")


def build_page(state=None, language=i18n.DEFAULT) -> str:
    ratchet = RES / "ratchet"
    css = (ratchet / "ratchet.css").read_text(encoding="utf-8")
    # Use only the woff icon font, inlined, so no file:// font loading is needed.
    font = base64.b64encode((ratchet / "ratchicons.woff").read_bytes()).decode()
    start = css.index('src: url("../fonts/ratchicons.eot");')
    end = css.index("}", start)
    css = css[:start] + f'src: url("data:font/woff;base64,{font}") format("woff");' + css[end:]
    css += (ratchet / "ratchet-theme-ios.css").read_text(encoding="utf-8")
    css += (RES / "app.css").read_text(encoding="utf-8")
    css += icon_css()
    words = i18n.catalogue(language)

    data = json.loads((RES / "data.json").read_text(encoding="utf-8"))
    html = (RES / "ui.html").read_text(encoding="utf-8")
    state = state or {"v": 2, "sort": "date-new", "items": [], "patterns": [], "cols": 6, "rows": 3, "per": 6, "spare": 0, "nbox": 1, "showde": False}
    values = {"CHART": (RES / "chart.js").read_text(encoding="utf-8"), "STATE": _js_json(state), "CSS": css, "DATA": _js_json(data, compact=True),
              "SOCIAL": (RES / "social.js").read_text(encoding="utf-8")}
    values["I18N"] = i18n_script(language)
    # Words in the markup itself, filled before the scripts and the saved state go in.
    html = re.sub(r"\{\{t:([\w.-]+)\}\}", lambda m: words.get(m[1], m[1]), html)
    html = html.replace('<html lang="en"', f'<html lang="{language}"')
    # One pass, so text inside the saved state (a pattern name, say) is never mistaken for a placeholder.
    return re.sub(r"\{\{(STATE|CSS|DATA|CHART|SOCIAL|I18N)\}\}", lambda m: values[m.group(1)], html)


def _js_json(obj, compact=False) -> str:
    """JSON that is safe to put inside a <script> element: nothing the user typed can close it."""
    text = json.dumps(obj, separators=(",", ":") if compact else None)
    for char, escaped in (("<", "\\u003c"), (">", "\\u003e"), ("&", "\\u0026"), ("\u2028", "\\u2028"), ("\u2029", "\\u2029")):
        text = text.replace(char, escaped)
    return text
