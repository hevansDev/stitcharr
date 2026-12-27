"""The account panel the apps and the website share, and taking in a synced stash."""
import json

import pytest

pytest.importorskip("playwright")

from conftest import stash  # noqa: E402


def command(page):
    return json.loads(page.evaluate("window.__accountCmd || 'null'"))


def test_the_panel_waits_to_be_told_and_then_offers_sign_in(open_page):
    page = open_page(stash("dmc|310"))
    page.click("[data-tab=settings]")
    assert not page.is_visible("#acct")
    page.evaluate("window.__account({username: null})")
    assert "No account needed" in page.inner_text("#acct")
    page.click("[data-acct=signin]")
    assert command(page)["op"] == "signin"
    page.evaluate("window.__account({username: null, code: 'BCDF2345'})")
    assert "BCDF2345" in page.inner_text("#acct")
    page.evaluate("window.__account({username: '<b>ann</b>', status: 'Synced.'})")
    assert "<b>ann</b>" in page.inner_text("#acct") and "Synced." in page.inner_text("#acct")
    assert not page.errors


def test_a_synced_stash_goes_in_only_if_nothing_changed_meanwhile(open_page):
    page = open_page(stash("dmc|310"))
    before = page.evaluate("window.__collJSON")
    merged = stash("dmc|666", "dmc|321")
    assert page.evaluate("([s, e]) => window.__applyState(s, e)", [merged, "something else"]) is False
    assert page.evaluate("window.__collJSON") == before
    assert page.evaluate("([s, e]) => window.__applyState(s, e)", [merged, before]) is True
    assert [i["k"] for i in json.loads(page.evaluate("window.__collJSON"))["items"]] == ["dmc|666", "dmc|321"]
    page.click("[data-tab=threads]")
    assert "666" in page.inner_text("#tres") and "310" not in page.inner_text("#tres")
    assert not page.errors
