"""The brand used for thread numbers typed without one."""
import json

import pytest

pytest.importorskip("playwright")

from floss_matcher.store import normalise  # noqa: E402

from conftest import stash  # noqa: E402


def saved(page):
    return json.loads(page.evaluate("window.__collJSON"))


def add(page, text):
    page.fill("#tin", text)
    page.press("#tin", "Enter")


def test_a_bare_number_uses_the_chosen_brand(open_page):
    page = open_page(stash())
    page.click("[data-tab=threads]")
    add(page, "310")
    assert "several brands" in page.inner_text("#terr"), "without a default it still asks"
    page.select_option("#tbrand", "dmc")
    add(page, "310, anchor 403")
    assert [i["k"] for i in saved(page)["items"]] == ["dmc|310", "anchor|403"]
    assert saved(page)["addbrand"] == "dmc"
    assert not page.errors


def test_the_choice_is_kept_between_launches(open_page):
    page = open_page(dict(stash(), addbrand="anchor"))
    assert page.input_value("#tbrand") == "anchor"
    assert normalise({"items": [], "addbrand": "anchor"})["addbrand"] == "anchor"
    assert normalise({"items": [], "addbrand": "nonsense"})["addbrand"] == ""


def test_a_shared_number_offers_each_brand_as_a_colour(open_page):
    page = open_page(stash())
    page.click("[data-tab=threads]")
    add(page, "310 x3, anchor 403")
    assert [i["k"] for i in saved(page)["items"]] == ["anchor|403"]
    choices = page.locator("#tpick [data-pick]")
    assert choices.count() > 1
    assert page.locator("#tpick .sw").count() == choices.count()
    page.locator("#tpick [data-pick]", has_text="DMC 310").click()
    assert {i["k"]: i.get("q", 1) for i in saved(page)["items"]} == {"anchor|403": 1, "dmc|310": 3}
    assert page.locator("#tpick [data-pick]").count() == 0
    assert not page.is_visible("#terr")
    assert not page.errors
