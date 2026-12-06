from pathlib import Path

import pytest
from playwright.sync_api import Page, expect, sync_playwright


READER_URL = (
    Path(__file__).parent
    / "fixtures"
    / "synthetic_reader"
    / "index.html"
).as_uri()


@pytest.fixture
def page():
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 1200, "height": 800})
        page.goto(READER_URL)
        yield page
        browser.close()


def test_initial_screen(page: Page):
    assert page.locator("#position").inner_text() == "Page 7 of 10"
    assert page.locator("#page-one").inner_text().startswith("Screen A")


def test_normal_next_advances_one_screen(page: Page):
    page.locator("#next").click()

    expect(page.locator("#page-one")).to_contain_text("Screen B")
    # Same displayed page number is intentional.
    assert page.locator("#position").inner_text() == "Page 7 of 10"


def test_no_op_does_not_advance(page: Page):
    before = page.locator("#page-one").inner_text()

    page.locator("#no-op").click()
    page.wait_for_timeout(100)

    assert page.locator("#page-one").inner_text() == before


def test_double_next_advances_two_screens(page: Page):
    page.locator("#double-next").click()

    expect(page.locator("#page-one")).to_contain_text("Screen C")


def test_delayed_next_eventually_advances(page: Page):
    page.locator("#delayed-next").click()

    page.wait_for_timeout(500)
    assert page.locator("#page-one").inner_text().startswith("Screen A")

    page.wait_for_timeout(1200)
    assert page.locator("#page-one").inner_text().startswith("Screen B")


def test_blank_then_next(page: Page):
    page.locator("#blank-next").click()

    page.wait_for_timeout(200)
    assert page.locator("#page-one").inner_text() == ""

    page.wait_for_timeout(800)
    assert page.locator("#page-one").inner_text().startswith("Screen B")


def test_layout_toggle(page: Page):
    shell = page.locator("#reader-shell")

    assert shell.get_attribute("data-mode") == "two-column"

    page.locator("#toggle-mode").click()

    assert shell.get_attribute("data-mode") == "single-column"
    assert page.locator("#page-two").is_hidden()
