"""Merging compartments for boxes with irregular layouts."""
import json

import pytest

pytest.importorskip("playwright")

from floss_matcher.store import normalise  # noqa: E402

from conftest import stash  # noqa: E402


def saved(page):
    return json.loads(page.evaluate("window.__collJSON"))


def filed():
    """Box 1 is 3 across by 2 down, two bobbins each; 310 is in A2 position 1 and 321 in B2 position 2."""
    state = dict(stash("dmc|310", "dmc|321"), boxes=[{"cols": 3, "rows": 2, "per": 2}], cols=3, rows=2, per=2)
    state["items"][0]["l"], state["items"][1]["l"] = {"b": 1, "s": 3}, {"b": 1, "s": 10}
    return state


def open_map(page):
    page.click("[data-tab=threads]")
    page.click("#mapmenu > summary")


def merge(page, first, second):
    page.click("#mapout [data-merge='start|1']")
    page.click(f"#mapout [data-cell='1|{first}']")
    page.click(f"#mapout [data-cell='1|{second}']")
    page.click("#mapout [data-merge='join|1']")


def test_merging_renames_the_compartment_without_moving_threads(open_page):
    page = open_page(filed())
    open_map(page)
    merge(page, 0, 4)  # A1 to B2
    assert saved(page)["boxes"][0]["merges"] == [[0, 0, 2, 2]]
    assert [i["l"] for i in saved(page)["items"]] == [{"b": 1, "s": 3}, {"b": 1, "s": 10}]
    assert page.locator("#mapout .bxc").count() == 3
    rows = page.inner_text("#tres")
    assert "Box 1 · A1 · #3" in rows and "Box 1 · A1 · #8" in rows
    page.click("#mapout [data-cell='1|0']")
    page.click("#mapout [data-merge='split|1']")
    assert "merges" not in saved(page)["boxes"][0]
    assert "Box 1 · B2 · #2" in page.inner_text("#tres")
    assert not page.errors


def test_a_selection_grows_to_take_in_a_merged_compartment(open_page):
    state = filed()
    state["boxes"][0]["merges"] = [[0, 0, 2, 1]]
    page = open_page(state)
    open_map(page)
    page.click("#mapout [data-merge='start|1']")
    page.click("#mapout [data-cell='1|1']")  # one compartment on its own can't be merged
    assert page.is_disabled("#mapout [data-merge='join|1']")
    page.click("#mapout [data-merge='done|1']")
    merge(page, 1, 0)  # A2 then the merged A1
    assert saved(page)["boxes"][0]["merges"] == [[0, 0, 2, 2]]


def test_positions_can_be_typed_and_merges_survive_box_changes(open_page):
    state = filed()
    state["boxes"][0]["merges"] = [[0, 0, 1, 2]]
    page = open_page(state)
    page.click("[data-tab=threads]")
    page.click("[data-ledit='dmc|310']")
    page.fill("#lc", "A1")
    page.fill("#ls", "4")
    page.click("[data-lsave]")
    assert saved(page)["items"][0]["l"] == {"b": 1, "s": 4}
    page.click("#bmenu > summary") if page.locator("#bmenu > summary").count() else None
    page.evaluate("(()=>{const e=document.getElementById('bnbox');e.value=2;e.dispatchEvent(new Event('change',{bubbles:true}))})()")
    assert saved(page)["boxes"] == [{"cols": 3, "rows": 2, "per": 2, "merges": [[0, 0, 1, 2]]}, {"cols": 3, "rows": 2, "per": 2}]
    assert not page.errors


def test_saved_merges_are_checked_when_loaded():
    box = {"cols": 3, "rows": 2, "per": 2, "merges": [[0, 0, 2, 2], [0, 1, 1, 2], [0, 0, 5, 5], "x", [0, 0, 1, 1]]}
    assert normalise({"items": [], "boxes": [box]})["boxes"][0]["merges"] == [[0, 0, 2, 2]]
