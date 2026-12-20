"""The built site, in a browser, under the headers it ships."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from argus_cortex.moderation.nudenet import exposed_score, to_result
from playwright.sync_api import sync_playwright

from tests.serve import start

ROOT = Path(__file__).parent.parent
TAPE = json.loads((ROOT / "tape" / "tape.json").read_text())


@pytest.fixture(scope="module")
def base():
    server = start(0)
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()


@pytest.fixture(scope="module")
def browser():
    with sync_playwright() as p:
        browser = p.chromium.launch()
        yield browser
        browser.close()


def open_page(browser, base, path="/", width=1280):
    page = browser.new_page(viewport={"width": width, "height": 900})
    problems: list[str] = []
    page.on("console", lambda m: problems.append(m.text) if m.type in ("error", "warning") else None)
    page.on("pageerror", lambda e: problems.append(str(e)))
    page.goto(base + path)
    page.wait_for_selector("#rules tbody tr")
    return page, problems


def test_every_image_and_detector_shows_its_recorded_response(browser, base):
    page, problems = open_page(browser, base)
    assert page.locator("#thumbs button").count() == len(TAPE["images"])
    assert page.locator("#tabs [role=tab]").count() == len(TAPE["servers"])
    for image in TAPE["images"]:
        for name in TAPE["servers"]:
            page.goto(f"{base}/#{image['id']}/{name}")
            page.reload()
            page.wait_for_selector("#rules tbody tr")
            page.locator("#open-call").click()
            page.wait_for_selector("#call-dialog[open]")
            page.check("#full") if page.locator("#full").is_visible() else None
            shown = json.loads(page.locator("#response").text_content())
            assert shown == image["calls"][name]["response"], (image["id"], name)
            page.keyboard.press("Escape")
    assert problems == []  # the CSP let everything through, and nothing threw


def test_the_table_agrees_with_cortex(browser, base):
    """The page works the callers' columns out itself; the shared reading must match argus-cortex's."""
    page, _ = open_page(browser, base)
    rows = page.locator("#rules tbody tr")
    for i, image in enumerate(TAPE["images"]):
        labels = to_result(image["calls"]["nudenet"]["response"]["prediction"][0]).labels
        cells = rows.nth(i).locator("td")
        assert float(cells.nth(0).text_content()) == round(exposed_score(labels), 2)
        assert float(cells.nth(2).text_content()) == round(1 - exposed_score(labels), 2)
    ratings = [rows.nth(i).locator("td").nth(1).text_content().strip() for i in range(rows.count())]
    assert ratings == ["safe", "suggestive", "safe", "safe", "safe", "safe"]


def test_a_cutoff_changes_the_callers_columns_only(browser, base):
    page, _ = open_page(browser, base, "/#poster/watermark")
    cell = page.locator("#rules tbody tr").nth(4).locator("td").nth(3)
    assert cell.text_content().startswith("2 of 3")  # curator's 0.4: two of the poster's three hits
    before = page.locator("#response").text_content()
    page.locator("#wm-cut").fill("0.6")
    assert cell.text_content().startswith("0 of 3")
    assert page.locator("#response").text_content() == before


def test_tabs_work_from_the_keyboard(browser, base):
    page, _ = open_page(browser, base)
    page.locator("#tab-nudenet").focus()
    page.keyboard.press("ArrowRight")
    assert page.locator("#tab-erax").get_attribute("aria-selected") == "true"
    assert page.evaluate("document.activeElement.id") == "tab-erax"
    page.keyboard.press("End")
    assert page.locator("#tab-singguard").get_attribute("aria-selected") == "true"
    assert page.locator("#panel").get_attribute("aria-labelledby") == "tab-singguard"


def test_the_call_opens_in_a_dialog(browser, base):
    page, _ = open_page(browser, base, "/#portrait/faces")
    assert page.locator("#call-dialog").get_attribute("open") is None
    page.locator("#open-call").click()
    assert page.locator("#call-dialog").get_attribute("open") is not None
    assert "512" in page.locator("#response").text_content() or "numbers" in page.locator("#response").text_content()
    page.locator("#call-dialog button[value=close]").click()
    assert page.locator("#call-dialog").get_attribute("open") is None


def test_how_callers_read_this_opens_in_a_dialog(browser, base):
    page, _ = open_page(browser, base)
    page.locator("#open-rules").click()
    assert page.locator("#rules-dialog").get_attribute("open") is not None
    assert page.locator("#policies li").count() >= 2
    page.keyboard.press("Escape")
    assert page.locator("#rules-dialog").get_attribute("open") is None


@pytest.mark.parametrize("width", [320, 390, 1280])
def test_the_page_does_not_scroll_sideways(browser, base, width):
    page, _ = open_page(browser, base, "/#beach/nudenet", width)
    assert page.evaluate("document.documentElement.scrollWidth - document.documentElement.clientWidth") == 0
