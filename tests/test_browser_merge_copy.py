"""Adding more boxes laid out like one that's already set up."""
import json

import pytest

pytest.importorskip("playwright")

from conftest import stash  # noqa: E402


def test_a_copied_box_keeps_its_merged_compartments_and_moves_nothing(open_page):
    state = stash("dmc|310")
    state["boxes"] = [{"cols": 4, "rows": 2, "per": 3, "merges": [[0, 0, 1, 2]]}, {"cols": 6, "rows": 3, "per": 6}]
    state["items"][0]["l"] = {"b": 2, "s": 1}
    page = open_page(state)
    page.click("[data-tab=threads]")
    page.click("#mapmenu summary")
    for _ in range(2):
        page.click("[data-merge='copy|1']")
    saved = json.loads(page.evaluate("window.__collJSON"))
    assert saved["boxes"] == state["boxes"] + [state["boxes"][0]] * 2
    assert saved["items"][0]["l"] == {"b": 2, "s": 1}
    assert page.locator("[data-merge^='copy|']").count() == 4
    again = open_page(saved)
    assert json.loads(again.evaluate("window.__collJSON"))["boxes"] == saved["boxes"]
    assert not page.errors and not again.errors


def test_compartments_can_be_merged_on_the_layout_preview_before_applying_it(open_page):
    page = open_page(stash("dmc|310", "dmc|666"))
    page.click("[data-tab=threads]")
    page.click("#boxmenu > summary")
    page.click("#bplan")
    page.click("#bplanout [data-merge='start|1']")
    page.click("#bplanout [data-cell='1|0']")
    page.click("#bplanout [data-cell='1|1']")
    page.click("#bplanout [data-merge='join|1']")
    assert page.evaluate("st.boxes[0].merges") == [[0, 0, 1, 2]]
    assert page.locator("#bplanout .bx").first.locator(".bxc >> nth=0").get_attribute("style").endswith("span 2")
    assert not page.evaluate("Object.keys(st.loc).length"), "merging files nothing until the layout is applied"
    assert not page.errors
