"""Threads and colours the person adds themselves."""
import json

import pytest

pytest.importorskip("playwright")

from conftest import stash  # noqa: E402


def saved(page):
    return json.loads(page.evaluate("window.__collJSON"))


def test_a_number_the_library_lacks_can_be_added_and_then_stashed(open_page):
    page = open_page(stash())
    page.click("[data-tab=threads]")
    page.click("#own summary")
    page.select_option("#ownb", "anchor")
    page.fill("#ownn", "9999")
    page.fill("#ownname", "Old <skein>")
    page.locator("#owncols input").first.fill("#112233")
    page.click("#ownmore")
    page.locator("#owncols input").nth(1).fill("#445566")
    page.click("#ownform button.btn-primary")
    assert saved(page)["custom"] == [{"k": "anchor|9999", "name": "Old skein", "colours": ["#112233", "#445566"]}]
    page.fill("#tin", "anchor 9999")
    page.press("#tin", "Enter")
    assert "Old skein (your colours)" in page.inner_text("#tres")
    assert "%23445566" in page.locator("#tres .sw").first.get_attribute("style")
    again = open_page(saved(page))
    again.click("[data-tab=threads]")
    assert "Old skein" in again.inner_text("#tres")
    assert not page.errors and not again.errors


def test_an_unknown_striped_shade_can_be_given_colours_and_taken_back(open_page):
    page = open_page(stash("anchor|1219"))
    page.click("[data-tab=threads]")
    page.click("[data-setcol='anchor|1219']")
    page.locator("#owncols input").first.fill("#aa0000")
    page.click("#ownform button.btn-primary")
    assert page.evaluate("find('anchor', '1219').h") == "#aa0000"
    page.click("[data-unown='anchor|1219']")
    assert page.evaluate("[find('anchor', '1219').h, find('anchor', '1219').multi]") == ["#9a9a9a", 1]
    assert "custom" not in saved(page)
    assert not page.errors
