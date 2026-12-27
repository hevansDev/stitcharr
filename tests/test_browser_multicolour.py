"""Striped Anchor threads."""
import json

import pytest

pytest.importorskip("playwright")

from conftest import stash  # noqa: E402


def test_a_striped_thread_can_be_added_and_is_drawn_striped(open_page):
    page = open_page(stash())
    page.click("[data-tab=threads]")
    page.fill("#tin", "anchor 1209")
    page.press("#tin", "Enter")
    assert "Lilac Mist ombré: lavenders (colours approximate)" in page.inner_text("#tres")
    style = page.locator("#tres .sw").first.get_attribute("style")
    assert "data:image/svg+xml" in style
    assert all(tone in style for tone in ("%23ddd0ee", "%23b196d4", "%237f5fa8")), "drawn in its own colours"
    assert page.locator("#tres .sw").first.evaluate("e => getComputedStyle(e).backgroundImage").startswith("url(")
    assert not page.errors


def test_striped_threads_are_never_offered_as_a_match(open_page):
    page = open_page(stash("anchor|1209"))
    assert page.evaluate("T.filter(t => t.multi).length") == 20
    for brand in ("anchor", "mine"):
        page.evaluate("b => { const s = document.getElementById('show'); s.value = b; renderMatch() }", brand)
        assert "ombré" not in page.inner_text("#p-match")
