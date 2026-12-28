"""Every word shown comes from resources/locales, and nothing there is left over or broken."""
import json
import re
from pathlib import Path

import pytest

from floss_matcher import i18n
from floss_matcher.page import RES, build_page, icon_css
from conftest import stash

ROOT = Path(__file__).parent.parent
SOURCES = [*RES.glob("*.html"), *RES.glob("*.js"), *(ROOT / "src/floss_matcher").glob("*.py"),
           *(ROOT / "server/stitcharr_server").glob("*.py"), *(ROOT / "server/stitcharr_server/static").glob("*.[jh]*")]
# t('a.key'), t("a.key") and {{t:a.key}}. Keys are lower case, dotted, and written out in full.
USE = re.compile(r"""(?:(?<![\w.])(?:i18n\.|window\.)?t\(\s*f?|\{\{t:)['"]?([a-z0-9_]+(?:\.[a-z0-9_-]+)+)['"]?\s*(?:\)|,|\}\})""")


def used():
    return {key for f in SOURCES for key in USE.findall(f.read_text(encoding="utf-8"))}


def holes(entry):
    return set(re.findall(r"\{(\w+)\}", json.dumps(entry)))


def test_every_key_used_has_words_and_every_word_is_used():
    words = i18n.catalogue()
    assert sorted(used() - set(words)) == [], "used in code, missing from en.json"
    assert sorted(set(words) - used()) == [], "in en.json, used nowhere"


@pytest.mark.parametrize("language", i18n.available())
def test_a_language_only_translates_known_keys_and_keeps_their_blanks(language):
    english = i18n.catalogue()
    theirs = json.loads((i18n.LOCALES / f"{language}.json").read_text(encoding="utf-8"))
    for key, value in theirs.items():
        assert key in english, key
        assert holes(value) <= holes(english[key]) | {"n"}, key


def test_a_language_falls_back_to_english_and_counts_pick_a_form(monkeypatch, tmp_path):
    (tmp_path / "en.json").write_text(json.dumps({"a.one": "One", "a.many": {"one": "{n} skein", "other": "{n} skeins"}}))
    (tmp_path / "fr.json").write_text(json.dumps({"a.one": "Un"}))
    monkeypatch.setattr(i18n, "LOCALES", tmp_path)
    assert i18n.choose("fr-CA,en;q=0.8") == "fr" and i18n.choose("de") == "en"
    assert i18n.t("a.one", "fr") == "Un"
    assert i18n.t("a.many", "fr", n=1) == "1 skein" and i18n.t("a.many", "fr", n=2) == "2 skeins"


def test_the_page_carries_the_chosen_language(monkeypatch, tmp_path):
    for name, word in (("en", "Search"), ("fr", "Chercher")):
        words = json.loads((i18n.LOCALES / "en.json").read_text(encoding="utf-8"))
        words["tab.search"] = word
        (tmp_path / f"{name}.json").write_text(json.dumps(words))
    monkeypatch.setattr(i18n, "LOCALES", tmp_path)
    page = build_page(language="fr")
    assert '<span class="tab-label">Chercher</span>' in page and '<html lang="fr"' in page
    assert "{{t:" not in page


def test_icons_are_files_that_can_be_swapped(tmp_path):
    (tmp_path / "search.png").write_bytes(b"\x89PNG")
    (tmp_path / "back.svg").write_text("<svg/>")
    css = icon_css(tmp_path)
    assert ".ico-search{background:url(\"data:image/png;base64," in css and ".ico-back{background-color:currentColor" in css


def test_every_icon_named_in_the_page_has_a_file():
    named = {n for f in SOURCES for n in re.findall(r"\bico-([a-z-]+)\b", f.read_text(encoding="utf-8"))}
    have = {p.stem for p in (RES / "icons").iterdir() if p.suffix in (".svg", ".png")}
    assert named <= have, named - have


# ---------- nothing left in English ----------
# A pretend language wraps every entry in ⟦ ⟧. Whatever a person can read outside those brackets was typed
# into the code, unless it is data: brands, thread names, numbers and what the person typed themselves.

def pretend(monkeypatch, tmp_path):
    wrap = lambda v: {k: wrap(x) for k, x in v.items()} if isinstance(v, dict) else f"⟦{v}⟧"
    words = json.loads((i18n.LOCALES / "en.json").read_text(encoding="utf-8"))
    folder = tmp_path / "locales"
    folder.mkdir()
    (folder / "en.json").write_text(json.dumps({k: wrap(v) for k, v in words.items()}), encoding="utf-8")
    monkeypatch.setattr(i18n, "LOCALES", folder)


def thread_data():
    data = json.loads((RES / "data.json").read_text(encoding="utf-8"))
    return {x for brand in ("dmc", "anchor", "cosmo", "madeira") for row in data[brand] for x in (row[0], *row[1:4])
            if isinstance(x, str) and re.search(r"[^\W\d_]", x)}


DATA_WORDS = ["Stitcharr", "DMC", "Anchor", "Cosmo", "Madeira", "dmc", "anchor", "cosmo", "madeira", "ΔE", "GitHub", "Google",
              "HoangEditor/embroidery-floss-matcher", "backend/colors.json", "github.com/HoangEditor/embroidery-floss-matcher",
              "ljcortesr/colorPalette", "Palette.js", "github.com/ljcortesr/colorPalette", "Embroiderly",
              "app/public/palettes/DMC.embpal", "app/public/palettes/Madeira.embpal", "app/public/palettes/Anchor.embpal",
              "github.com/embroidery-space/embroiderly", "tallcoleman/CosmoToRGB", "Cosmo_2020–500.csv",
              "github.com/tallcoleman/CosmoToRGB", "github.com/py-pdf/pypdf", "github.com/pypdfium2-team/pypdfium2",
              "Ink/Stitch", "palettes/InkStitch Anchor.gpl", "InkStitch DMC.gpl", "github.com/inkstitch/inkstitch",
              "github.com/hevansDev/stitcharr", "github.com/twbs/ratchet", "beeware.org"]

# What a person can see or have read to them: text, and the attributes that are spoken or hovered.
SEEN = """() => {
  const shown = e => e.checkVisibility({visibilityProperty: true});
  const text = [], spoken = [['document title', document.title]];
  const walk = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  for (let n; n = walk.nextNode();) {
    const e = n.parentElement;
    if (e.closest('script,style,datalist')) continue;
    if (shown(e.tagName === 'OPTION' ? e.closest('select') : e)) text.push(n.textContent);
  }
  document.querySelectorAll('[placeholder],[aria-label],[title],[alt]').forEach(e => {
    if (e.tagName !== 'OPTION' && shown(e)) for (const a of ['placeholder', 'aria-label', 'title', 'alt'])
      if (e.getAttribute(a)) spoken.push([a, e.getAttribute(a)]);
  });
  return [['text', text.join(' ')], ...spoken];
}"""


def untranslated(page, *typed):
    """What is on screen that no catalogue entry put there."""
    data = sorted({*DATA_WORDS, *thread_data(), *typed}, key=len, reverse=True)
    # as whole words, so that a thread called "Red" doesn't excuse part of "Remove"
    data = re.compile(r"(?<![^\W\d_])(?:" + "|".join(map(re.escape, data)) + r")(?![^\W\d_])")
    found = []
    for where, text in page.evaluate(SEEN):
        inner = 1
        while inner:
            text, inner = re.subn(r"⟦[^⟦⟧]*⟧", " ", text)
        text = re.sub(r"#[0-9a-fA-F]{6}\b", " ", text)  # before the data, which would split them
        text = data.sub(" ", text)
        text = re.sub(r"\b[A-Z]\d+\b|\b[x×]\d+\b", " ", text)  # compartments, counts
        found += [f"{where}: …{text[max(0, m.start() - 40):m.end() + 40].strip()}…" for m in re.finditer(r"[^\W\d_]+", text)]
    return found


# Stands in for the app's side of the friends and account pages.
FAKE_SERVER = """() => setInterval(() => {
  const asked = window.__apiTake && window.__apiTake();
  for (const q of asked ? JSON.parse(asked) : []) {
    const u = q.url;
    window.__apiDone(q.id, u.includes('/picture') ? 404 : 200,
      u === '/api/friends' ? {friends: ['bob'], incoming: ['cat'], sent: ['dee']}
      : u === '/api/requests' ? {incoming: [{id: 1, thread: 'dmc|310', qty: 1, note: 'ta', status: 'open', username: 'bob'}],
          outgoing: ['open', 'accepted', 'declined', 'cancelled'].map((status, id) => ({id, thread: 'dmc|321', qty: 1, note: '', status, username: 'bob'}))}
      : u === '/api/suggested' ? ['eve']
      : u.startsWith('/api/lookup') ? {'dmc|310': [{username: 'bob', qty: 2}, {username: 'cat', qty: 1}], 'dmc|321': []}
      : u.endsWith('/stash') ? {'dmc|310': 2, 'dmc|9999': 1}
      : u === '/api/me/privacy' ? {suggestable: true, share_stash: true} : {});
  }
}, 30)"""


def test_nothing_on_screen_is_left_in_english(monkeypatch, tmp_path, open_page):
    pretend(monkeypatch, tmp_path)
    state = stash("dmc|310", "dmc|321", "anchor|403", "cosmo|100", "dmc|9999", qty={"dmc|321": 2, "cosmo|100": 0})
    state["patterns"] = [{"id": 1, "name": "Robin", "text": "dmc 310, 321, 666, 3799, blah", "brand": "dmc"}]
    page = open_page(state)
    typed = ["Robin", "blah", "fox", "ann", "bob", "cat", "dee", "eve", "ta", "9999", "A", "B", "C", "E"]  # and their initials
    missed = []

    def look(stage):
        page.wait_for_timeout(120)
        missed.extend(f"{stage} | {x}" for x in untranslated(page, *typed))

    def tab(name):
        page.click(f"[data-tab={name}]")
        look(name)

    def open_details():
        page.evaluate("document.querySelectorAll('.page.on details').forEach(d => d.open = true)")

    def helps(stage):
        for n in range(page.locator(".page.on .helpq:visible").count()):
            page.locator(".page.on .helpq:visible").nth(n).click()
            look(stage + " help")
            page.keyboard.press("Escape")

    def dialog(opener, stage, closer):
        page.click(opener)
        look(stage)
        page.click(closer)

    page.evaluate(FAKE_SERVER)
    page.evaluate("window.__appSocial('ann')")
    look("start")
    tab("match")
    helps("match")
    page.fill("#code", "99999")
    look("unknown number")
    page.fill("#hexin", "#123456")
    look("hex")
    page.select_option("#show", "mine")
    look("mine only")

    tab("threads")
    helps("stash")
    page.fill("#tin", "310, dmc 666, nonsense")
    page.click("#tadd")
    look("added")
    open_details()
    helps("boxes")
    page.click("#ownmore")
    page.fill("#ownn", "1219")
    page.click("#ownform button.btn-primary")
    typed.append("1219")
    look("own thread")
    page.locator("[data-ledit]").first.click()
    look("editing a location")
    page.fill("#lc", "Z9")
    page.click("[data-lsave]")
    look("bad location")
    page.fill("#lc", "A1")
    page.click("[data-lsave]")
    look("saved location")
    page.click("#bplan")
    look("plan")
    page.click("#bplanout [data-bact=ask]")
    look("plan confirm")
    page.click("#bplanout [data-bact=yes]")
    open_details()
    look("plan applied")
    page.click("#mapout [data-merge^=start]")
    look("merging")
    page.locator("#mapout [data-cell]").nth(0).click()
    look("merging, one corner")
    page.locator("#mapout [data-cell]").nth(1).click()
    look("merging, two corners")
    page.click("#mapout [data-merge^=join]")
    page.click("#baddtype")
    look("two box types")
    page.fill("#tfind", "310")
    look("found")
    page.fill("#tfind", "zzz")
    typed.append("zzz")
    look("not found")
    page.fill("#tfind", "")
    page.click("#texp")
    look("export")
    page.evaluate("window.__importCSV('Brand,Number\\ndmc,700\\ndmc,310\\nnope,1')")
    typed.append("nope")
    look("import")
    page.click("#tclr")
    look("remove all?")
    page.click("#tclrno")
    page.click(".page.on .photo >> nth=0")  # straight to the system's dialog; ours follows the picture
    page.evaluate("window.__photo('data:image/png;base64,')")
    look("photo")
    page.click("#phclose")

    tab("palettes")
    helps("palettes")
    page.click("[data-load]")
    open_details()
    look("palette result")
    page.locator("[data-take-all]").click()
    page.click("#takeask")
    look("take out?")
    page.click("[data-prm=yes]")
    look("taken out")
    page.evaluate("window.__openPatternPalette(1, 'fox', ['dmc 310', 'dmc 666'])")
    look("substitutes")

    tab("pattern")
    page.evaluate("window.__library([])")
    look("no patterns")
    page.evaluate("""window.__library([{id: '1', name: 'fox', total: 4, done: 1, pages: 1}, {id: '2', name: 'fox', total: 0, pages: 2}])""")
    page.click("[data-del='1']")
    look("delete pattern?")
    page.evaluate("""window.__chart({id: '1', name: 'fox', threads: ['dmc 310', 'dmc 321'],
        pages: [{cells: [[0, 0, 0], [1, 0, 1]], grid: null}, {cells: []}]}, {subs: {'dmc|310': 'dmc|321'}})""")
    look("chart")
    page.evaluate("document.getElementById('cgrid').click()")
    look("grid")

    tab("friends")
    page.fill("#frq", "310")
    page.click("#frfind .btn")
    look("who has")
    page.click("#frmissing")
    look("missing")
    page.click("[data-act=stash]")
    look("friend's stash")
    page.click(".fr-shade >> nth=0")
    look("ask")
    page.click("dialog.ask [value=no]")
    page.click("[data-act=unfriend] >> nth=-1")
    look("unfriend?")
    page.click("dialog.ask [value=no]")
    page.click("#frinvite")
    look("invite")
    page.evaluate("document.getElementById('cask').click()")
    look("ask to pick")
    page.click("#pickclose")

    tab("account")
    for who in ("{}", "{username: 'ann', status: ''}", "{code: 'BCDF2345'}", "{web: true, providers: {github: 'GitHub'}}", "{web: true}"):
        page.evaluate(f"window.__account({who})")
        typed.append("BCDF2345")
        look("account " + who)
    page.click("#fbopen")
    page.evaluate("document.querySelector('#fb details').open = true")
    attached = page.inner_text("#fbdetails")  # the values are what gets sent, so they stay as the app has them
    typed += [line.split("⟧: ", 1)[1] for line in attached.splitlines() if "⟧: " in line]
    look("feedback")

    assert not missed, "\n".join(dict.fromkeys(missed))
    assert not page.errors
