from pathlib import Path

import pytest
from playwright.sync_api import Page, sync_playwright

from dzsrip.capture.engine import CaptureEngine, CaptureStore, EndOfDocument
from dzsrip.capture.reader import SelectorReaderAdapter
from dzsrip.readers.config import load_reader_config


FIXTURES = Path(__file__).parent / "fixtures" / "synthetic_reader"
READER_URL = (FIXTURES / "index.html").as_uri()


@pytest.fixture
def page():
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 1200, "height": 800})
        page.goto(READER_URL)
        yield page
        browser.close()


def test_end_strategy_detects_absent_next_control(page: Page, tmp_path: Path):
    config = load_reader_config(FIXTURES / "synthetic.toml")
    config = config.__class__(
        name=config.name,
        content_selector=config.content_selector,
        next_button_name=config.next_button_name,
        footer_selector=config.footer_selector,
        end_strategy="next_control_absent",
    )
    reader = SelectorReaderAdapter(page, config)
    engine = CaptureEngine(page, reader, CaptureStore(tmp_path / "capture"))

    page.evaluate("window.syntheticReader.setIndex(5)")
    assert reader.at_end() is False

    page.locator("#next").evaluate("element => element.remove()")
    assert reader.at_end() is True

    with pytest.raises(EndOfDocument):
        engine.advance_once()
