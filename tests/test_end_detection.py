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

    page.evaluate("window.syntheticReader.setIndex(4)")
    assert reader.at_end() is False

    page.locator("#next").evaluate("element => element.remove()")
    assert reader.at_end() is True

    engine.capture_current("initial")

    with pytest.raises(EndOfDocument):
        engine.advance_once()

def test_verified_capture_reaches_end_of_document(
    page: Page, tmp_path: Path
):
    config = load_reader_config(FIXTURES / "synthetic.toml")
    reader = SelectorReaderAdapter(page, config)
    store = CaptureStore(tmp_path)
    engine = CaptureEngine(
        page,
        reader,
        store,
        timeout_ms=1000,
        sample_interval_ms=50,
        stable_samples=2,
    )

    # Start on the penultimate screen.
    page.evaluate("window.syntheticReader.setIndex(4)")
    assert reader.at_end() is False

    initial = engine.capture_current(reason="initial manual position")
    assert initial.index == 1

    # Verify the transition to the final screen.
    capture, transition = engine.advance_verified_once()

    assert capture.index == 2
    assert capture.reason == "round_trip_verified"
    assert transition.back_match is True
    assert transition.forward_repeat_match is True

    assert page.evaluate(
        "window.syntheticReader.getState().index"
    ) == 5
    assert reader.at_end() is True

    # Another advance must terminate cleanly.
    with pytest.raises(EndOfDocument):
        engine.advance_verified_once()

    # No additional capture should have been saved.
    assert store.next_index == 3
    assert len(list((tmp_path / "raw").glob("*.png"))) == 2
    assert len(list((tmp_path / "content").glob("*.png"))) == 2

    manifest_lines = (
        tmp_path / "manifest.jsonl"
    ).read_text(encoding="utf-8").splitlines()

    assert len(manifest_lines) == 2
