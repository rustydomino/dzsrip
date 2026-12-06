from pathlib import Path

import pytest
from playwright.sync_api import Page, sync_playwright

from dzsrip.capture.engine import (
    CaptureEngine,
    CaptureStore,
    NoVisualChange,
)
from dzsrip.capture.reader import SelectorReaderAdapter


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


def make_engine(page: Page, tmp_path: Path, next_button: str = "Next"):
    reader = SelectorReaderAdapter(
        page,
        content_selector="#reader-content",
        next_button_name=next_button,
        footer_selector="#position",
    )

    return CaptureEngine(
        page,
        reader,
        CaptureStore(tmp_path / "capture"),
        timeout_ms=3000,
        sample_interval_ms=100,
        stable_samples=3,
    )


def test_engine_saves_initial_and_next_screen(page: Page, tmp_path: Path):
    engine = make_engine(page, tmp_path)

    first = engine.capture_current("initial")
    second = engine.advance_once()

    assert first.index == 1
    assert second.index == 2
    assert second.content_sha256 != first.content_sha256
    assert page.locator("#page-one").inner_text().startswith("Screen B")

    assert (tmp_path / "capture/raw/000001.png").exists()
    assert (tmp_path / "capture/content/000002.png").exists()


def test_engine_waits_for_delayed_render(page: Page, tmp_path: Path):
    engine = make_engine(page, tmp_path, next_button="Delayed next")

    engine.capture_current("initial")
    second = engine.advance_once()

    assert second.index == 2
    assert page.locator("#page-one").inner_text().startswith("Screen B")


def test_engine_rejects_no_visual_change(page: Page, tmp_path: Path):
    engine = make_engine(page, tmp_path, next_button="No-op next")

    engine.capture_current("initial")

    with pytest.raises(NoVisualChange):
        engine.advance_once()

    assert not (tmp_path / "capture/content/000002.png").exists()
