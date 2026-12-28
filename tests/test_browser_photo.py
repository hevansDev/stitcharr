"""Finding a thread from a photo of it."""
import pytest

pytest.importorskip("playwright")

from conftest import stash  # noqa: E402

RED = """() => { const c = document.createElement('canvas'); c.width = c.height = 200;
  const g = c.getContext('2d'); g.fillStyle = find('dmc', '666').h; g.fillRect(0, 0, 200, 200); window.__photo(c.toDataURL()) }"""


def test_tapping_a_photo_offers_the_closest_threads_and_fills_the_box(open_page):
    page = open_page(stash())
    page.click("[data-tab=threads]")
    page.fill("#tin", "dmc 310")
    page.click("#tin + button.photo")
    assert page.evaluate("window.__photoReq") and not page.is_visible("#ph"), "straight to the system's dialog"
    page.evaluate(RED)
    page.wait_for_selector("#phcv:not([hidden])")
    page.select_option("#phbrand", "dmc")
    page.click("#phcv")
    assert page.locator("[data-ph]").count() == 8
    page.click("[data-ph='dmc|666']")
    assert page.input_value("#tin") == "dmc 310, dmc 666"
    for box in ("#ptxt", "#code", "#ownn"):
        assert page.locator(box + " + button.photo").count() == 1, box
    assert not page.errors
