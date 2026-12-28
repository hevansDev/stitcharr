# SPDX-License-Identifier: GPL-3.0-only
# Copyright (c) 2026 Hugh Evans
"""Words come from resources/locales/<language>.json; anything a language lacks is shown in English."""
import json
import os
import re
import sys
from contextvars import ContextVar
from pathlib import Path

LOCALES = Path(__file__).parent / "resources" / "locales"
DEFAULT = "en"


def available() -> list[str]:
    return sorted(p.stem for p in LOCALES.glob("*.json"))


def choose(wanted) -> str:
    """The first of ``wanted`` (tags such as "fr-CA", or an Accept-Language header) there is a file for."""
    if isinstance(wanted, str):
        wanted = [part.split(";")[0] for part in wanted.split(",")]
    have = available()
    for tag in wanted or []:
        language = re.split("[-_]", tag.strip())[0].lower()
        if language in have:
            return language
    return DEFAULT


def catalogue(language=DEFAULT) -> dict:
    words = json.loads((LOCALES / f"{DEFAULT}.json").read_text(encoding="utf-8"))
    if language != DEFAULT and language in available():
        words.update(json.loads((LOCALES / f"{language}.json").read_text(encoding="utf-8")))
    return words


def t(key, language=None, **values) -> str:
    """One line of text. A plural entry picks "one" when n is 1, otherwise "other"."""
    text = catalogue(language or asked.get() or current).get(key, key)
    if isinstance(text, dict):
        text = text.get("one" if values.get("n") == 1 else "other") or text["other"]
    return re.sub(r"\{(\w+)\}", lambda m: str(values.get(m[1], m[0])), text)


def system_language() -> str:
    """The device's own language, for the apps."""
    if os.environ.get("STITCHARR_LANG"):
        return choose([os.environ["STITCHARR_LANG"]])
    try:
        if hasattr(sys, "getandroidapilevel"):
            from java.util import Locale

            return choose([Locale.getDefault().toLanguageTag()])
        if sys.platform in ("darwin", "ios"):
            from rubicon.objc import ObjCClass

            return choose([str(ObjCClass("NSLocale").preferredLanguages.objectAtIndex(0))])
        import locale

        return choose([locale.getlocale()[0] or DEFAULT])
    except Exception:  # never stop the app opening over a language
        return DEFAULT


current = DEFAULT  # set once by whoever is showing the page
asked = ContextVar("language", default=None)  # the website sets this for each request
