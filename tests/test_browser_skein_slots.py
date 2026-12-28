"""Every skein gets its own slot, not just every thread."""
import json

from floss_matcher.store import merge, normalise

from conftest import stash


def saved(page):
    return {x["k"]: x for x in json.loads(page.evaluate("window.__collJSON"))["items"]}


def all_slots(items):
    return [(x["b"], x["s"]) for i in items.values() if i["l"] for x in [i["l"], *i["l"].get("more", [])]]


def apply_layout(page):
    page.click("[data-tab=threads]")
    page.click("#tres >> xpath=preceding::summary[contains(., 'Box locations')]")
    page.click("#bplan")
    page.click("[data-bact=ask]")
    page.click("[data-bact=yes]")


def test_applying_a_layout_gives_each_skein_a_slot_and_counts_follow(open_page):
    state = stash("dmc|310", "dmc|666")
    state["items"][0]["q"] = 3
    page = open_page(normalise(state))
    apply_layout(page)
    items = saved(page)
    assert len(all_slots(items)) == len(set(all_slots(items))) == 4
    assert len(items["dmc|310"]["l"]["more"]) == 2 and "more" not in items["dmc|666"]["l"]
    assert "#1, 2, 3" in page.inner_text('[data-row="dmc|310"]') or "#2, 3, 4" in page.inner_text('[data-row="dmc|310"]')

    page.click('[data-q="dmc|310|-1"]')
    assert len(all_slots(saved(page))) == 3
    page.click('[data-q="dmc|666|1"]')
    items = saved(page)
    assert len(items["dmc|666"]["l"]["more"]) == 1 and len(set(all_slots(items))) == 4
    assert normalise(json.loads(page.evaluate("window.__collJSON")))["items"][0]["l"], "Python keeps the extra slots"


def test_a_slot_two_devices_both_filled_is_kept_once():
    base = normalise(stash())
    one = normalise({**base, "items": [{"k": "dmc|310", "q": 2, "l": {"b": 1, "s": 1, "more": [{"b": 1, "s": 2}]}}]})
    two = normalise({**base, "items": [{"k": "dmc|666", "q": 2, "l": {"b": 1, "s": 2, "more": [{"b": 1, "s": 3}]}}]})
    items = {i["k"]: i for i in merge(base, one, two)["items"]}
    assert sorted(all_slots(items)) == [(1, 1), (1, 2), (1, 3)]


def test_a_merged_compartment_holds_one_extra_skein_for_each_compartment_in_it(open_page):
    state = stash("dmc|310")
    state["items"][0]["q"] = 13
    state["boxes"] = [{"cols": 2, "rows": 1, "per": 5, "merges": [[0, 0, 1, 2]]}, {"cols": 2, "rows": 1, "per": 5}]
    page = open_page(normalise(state))
    apply_layout(page)
    first = [s for b, s in all_slots(saved(page)) if b == 1]
    assert len(first) == len(set(first)) == 12
    assert "#1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12" in page.inner_text('[data-row="dmc|310"]')

    page.click("#mapmenu summary")
    page.click("#mapout [data-merge='start|1']")
    page.click("#mapout [data-cell='1|0']")
    page.click("#mapout [data-merge='split|1']")
    after = all_slots(saved(page))
    assert len(after) == len(set(after)) == 13 and all(s <= 10 for _, s in after)
    assert not page.errors
