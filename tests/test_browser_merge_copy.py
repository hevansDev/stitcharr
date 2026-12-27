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
