from pathlib import Path

import pytest
from playwright.sync_api import Page, expect, sync_playwright

from dzsrip.capture.engine import CaptureEngine, CaptureStore, digest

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

def test_selector_reader_adapter_can_request_previous(page):
    from dzsrip.capture.reader import SelectorReaderAdapter
    from dzsrip.readers.config import load_reader_config

    config = load_reader_config(
        Path(__file__).parent / "fixtures" / "synthetic_reader" / "synthetic.toml"
    )
    reader = SelectorReaderAdapter(page, config)

    page.evaluate("window.syntheticReader.setIndex(2)")

    reader.request_previous()

    assert page.evaluate("window.syntheticReader.getState().index") == 1

def test_selector_reader_adapter_rejects_missing_previous(page):
    from dataclasses import replace

    from dzsrip.capture.reader import (
        ReaderOperationUnavailable,
        SelectorReaderAdapter,
    )
    from dzsrip.readers.config import load_reader_config

    config = load_reader_config(
        Path(__file__).parent
        / "fixtures"
        / "synthetic_reader"
        / "synthetic.toml"
    )
    config = replace(config, previous_button_name=None)

    reader = SelectorReaderAdapter(page, config)

    with pytest.raises(
        ReaderOperationUnavailable,
        match="does not define a Previous control",
    ):
        reader.request_previous()

def test_verified_leg_classifies_no_change(page, tmp_path):
    from dzsrip.capture.engine import (
        CaptureEngine,
        CaptureStore,
        VerificationFailure,
    )
    from dzsrip.capture.reader import SelectorReaderAdapter
    from dzsrip.readers.config import load_reader_config

    config = load_reader_config(
        Path(__file__).parent
        / "fixtures"
        / "synthetic_reader"
        / "synthetic.toml"
    )
    reader = SelectorReaderAdapter(page, config)
    engine = CaptureEngine(
        page,
        reader,
        CaptureStore(tmp_path),
        timeout_ms=200,
        sample_interval_ms=50,
        stable_samples=2,
    )

    content = reader.content_locator()
    before = content.screenshot()

    with pytest.raises(VerificationFailure) as exc_info:
        engine._verified_leg(
            content_locator=content,
            before=before,
            action=lambda: None,
            phase="backward",
            no_change_reason="backward_no_change",
            unstable_reason="backward_unstable",
        )

    assert exc_info.value.reason == "backward_no_change"
    assert exc_info.value.phase == "backward"

def test_verify_round_trip_succeeds(page, tmp_path):
    from dzsrip.capture.engine import CaptureEngine, CaptureStore
    from dzsrip.capture.reader import SelectorReaderAdapter
    from dzsrip.readers.config import load_reader_config

    config = load_reader_config(
        Path(__file__).parent
        / "fixtures"
        / "synthetic_reader"
        / "synthetic.toml"
    )
    reader = SelectorReaderAdapter(page, config)
    engine = CaptureEngine(
        page,
        reader,
        CaptureStore(tmp_path),
        timeout_ms=1000,
        sample_interval_ms=50,
        stable_samples=2,
    )

    page.evaluate("window.syntheticReader.setIndex(0)")

    content_image, transition = engine.verify_round_trip()


    assert page.evaluate("window.syntheticReader.getState().index") == 1
    assert transition.back_match is True
    assert transition.forward_repeat_match is True
    assert digest(content_image) == transition.repeated_sha256

def test_same_screen_screenshot_is_identical(page):
    from dzsrip.capture.reader import SelectorReaderAdapter
    from dzsrip.readers.config import load_reader_config

    config = load_reader_config(
        Path(__file__).parent
        / "fixtures"
        / "synthetic_reader"
        / "synthetic.toml"
    )
    reader = SelectorReaderAdapter(page, config)

    page.evaluate("window.syntheticReader.setIndex(1)")

    content = reader.content_locator()
    first = content.screenshot()
    second = content.screenshot()

    assert first == second

def test_verify_round_trip_detects_backward_no_change(page, tmp_path):
    from dzsrip.capture.engine import (
        CaptureEngine,
        CaptureStore,
        VerificationFailure,
    )
    from dzsrip.capture.reader import SelectorReaderAdapter
    from dzsrip.readers.config import load_reader_config

    config = load_reader_config(
        Path(__file__).parent
        / "fixtures"
        / "synthetic_reader"
        / "synthetic.toml"
    )
    reader = SelectorReaderAdapter(page, config)
    engine = CaptureEngine(
        page,
        reader,
        CaptureStore(tmp_path),
        timeout_ms=200,
        sample_interval_ms=50,
        stable_samples=2,
    )

    page.evaluate("window.syntheticReader.setIndex(0)")
    page.evaluate("window.syntheticReader.setPreviousNoOp(true)")

    with pytest.raises(VerificationFailure) as exc_info:
        engine.verify_round_trip()

    assert exc_info.value.reason == "backward_no_change"
    assert exc_info.value.phase == "backward"

    # Forward succeeded, but Previous silently failed.
    assert page.evaluate("window.syntheticReader.getState().index") == 1


def test_verify_round_trip_detects_backward_content_mismatch(page, tmp_path):
    from dzsrip.capture.engine import (
        CaptureEngine,
        CaptureStore,
        VerificationFailure,
    )
    from dzsrip.capture.reader import SelectorReaderAdapter
    from dzsrip.readers.config import load_reader_config

    config = load_reader_config(
        Path(__file__).parent
        / "fixtures"
        / "synthetic_reader"
        / "synthetic.toml"
    )
    reader = SelectorReaderAdapter(page, config)
    engine = CaptureEngine(
        page,
        reader,
        CaptureStore(tmp_path),
        timeout_ms=1000,
        sample_interval_ms=50,
        stable_samples=2,
    )

    page.evaluate("window.syntheticReader.setIndex(0)")
    page.evaluate("window.syntheticReader.setPreviousWrongTarget(true)")

    with pytest.raises(VerificationFailure) as exc_info:
        engine.verify_round_trip()

    assert exc_info.value.reason == "backward_content_mismatch"
    assert exc_info.value.phase == "backward"
    assert set(exc_info.value.images) == {
        "before",
        "candidate",
        "returned",
}

    # Previous changed the screen, but landed on C instead of returning to A.
    assert page.evaluate("window.syntheticReader.getState().index") == 2

def test_verify_round_trip_detects_forward_repeat_mismatch(page, tmp_path):
    from dzsrip.capture.engine import (
        CaptureEngine,
        CaptureStore,
        VerificationFailure,
    )
    from dzsrip.capture.reader import SelectorReaderAdapter
    from dzsrip.readers.config import load_reader_config

    config = load_reader_config(
        Path(__file__).parent
        / "fixtures"
        / "synthetic_reader"
        / "synthetic.toml"
    )
    reader = SelectorReaderAdapter(page, config)
    engine = CaptureEngine(
        page,
        reader,
        CaptureStore(tmp_path),
        timeout_ms=1000,
        sample_interval_ms=50,
        stable_samples=2,
    )

    page.evaluate("window.syntheticReader.setIndex(0)")
    page.evaluate(
        "window.syntheticReader.setSecondForwardWrongTarget(true)"
    )

    with pytest.raises(VerificationFailure) as exc_info:
        engine.verify_round_trip()

    assert exc_info.value.reason == "forward_repeat_mismatch"
    assert exc_info.value.phase == "forward_repeat"
    assert set(exc_info.value.images) == {
        "before",
        "candidate",
        "returned",
        "repeated",
    }

def test_verify_round_trip_accepts_delayed_previous(page, tmp_path):
    from dzsrip.capture.engine import CaptureEngine, CaptureStore
    from dzsrip.capture.reader import SelectorReaderAdapter
    from dzsrip.readers.config import load_reader_config

    config = load_reader_config(
        Path(__file__).parent
        / "fixtures"
        / "synthetic_reader"
        / "synthetic.toml"
    )
    reader = SelectorReaderAdapter(page, config)
    engine = CaptureEngine(
        page,
        reader,
        CaptureStore(tmp_path),
        timeout_ms=1000,
        sample_interval_ms=25,
        stable_samples=2,
    )

    page.evaluate("window.syntheticReader.setIndex(0)")
    page.evaluate("window.syntheticReader.setPreviousDelay(150)")

    content_image, transition = engine.verify_round_trip()

    assert page.evaluate("window.syntheticReader.getState().index") == 1
    assert transition.back_match is True
    assert transition.forward_repeat_match is True

def test_advance_verified_once_saves_verified_capture(page, tmp_path):
    from dzsrip.capture.engine import CaptureEngine, CaptureStore
    from dzsrip.capture.reader import SelectorReaderAdapter
    from dzsrip.readers.config import load_reader_config

    config = load_reader_config(
        Path(__file__).parent
        / "fixtures"
        / "synthetic_reader"
        / "synthetic.toml"
    )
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

    page.evaluate("window.syntheticReader.setIndex(0)")

    capture, transition = engine.advance_verified_once()

    assert capture.index == 1
    assert capture.reason == "round_trip_verified"
    assert transition.back_match is True
    assert transition.forward_repeat_match is True

    assert (tmp_path / "raw" / "000001.png").exists()
    assert (tmp_path / "content" / "000001.png").exists()

    import json

    manifest_record = json.loads(
        (tmp_path / "manifest.jsonl").read_text(encoding="utf-8")
    )

    assert manifest_record["verification"]["back_match"] is True
    assert manifest_record["verification"]["forward_repeat_match"] is True

    assert (
        manifest_record["verification"]["before_sha256"]
        == transition.before_sha256
    )
    assert (
        manifest_record["verification"]["candidate_sha256"]
        == transition.candidate_sha256
    )
    assert (
        manifest_record["verification"]["returned_sha256"]
        == transition.returned_sha256
    )
    assert (
        manifest_record["verification"]["repeated_sha256"]
        == transition.repeated_sha256
    )

    from dataclasses import asdict

    verification = manifest_record["verification"]

    assert verification["back_difference"] == asdict(
        transition.back_difference
    )
    assert verification["forward_repeat_difference"] == asdict(
        transition.forward_repeat_difference
    )

    for difference in (
        verification["back_difference"],
        verification["forward_repeat_difference"],
    ):
        assert difference["total_pixels"] > 0
        assert 0 <= difference["different_pixels"] <= 10
        assert 0 <= difference["max_channel_delta"] <= 64


def test_advance_verified_once_does_not_save_failed_capture(page, tmp_path):
    from dzsrip.capture.engine import (
        CaptureEngine,
        CaptureStore,
        VerificationFailure,
    )
    from dzsrip.capture.reader import SelectorReaderAdapter
    from dzsrip.readers.config import load_reader_config

    config = load_reader_config(
        Path(__file__).parent
        / "fixtures"
        / "synthetic_reader"
        / "synthetic.toml"
    )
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

    page.evaluate("window.syntheticReader.setIndex(0)")
    page.evaluate(
        "window.syntheticReader.setPreviousWrongTarget(true)"
    )

    with pytest.raises(VerificationFailure):
        engine.advance_verified_once()

    assert list((tmp_path / "raw").glob("*.png")) == []
    assert list((tmp_path / "content").glob("*.png")) == []
    assert not (tmp_path / "manifest.jsonl").exists()
    
    failure_dir = (
        tmp_path
        / "diagnostics"
        / "verification-failure-000001"
    )

    assert failure_dir.exists()
    assert (failure_dir / "before.png").exists()
    assert (failure_dir / "candidate.png").exists()
    assert (failure_dir / "returned.png").exists()
    assert (failure_dir / "failure.json").exists()

    import json

    failure_record = json.loads(
        (failure_dir / "failure.json").read_text(encoding="utf-8")
    )

    assert failure_record["capture_index"] == 1
    assert failure_record["reason"] == "backward_content_mismatch"
    assert failure_record["phase"] == "backward"
    assert failure_record["images"] == [
        "before",
        "candidate",
        "returned",
    ]

def test_reader_metadata_without_percentage(page: Page):
    from dzsrip.capture.reader import SelectorReaderAdapter
    from dzsrip.readers.config import load_reader_config

    config = load_reader_config(
        Path(__file__).parent
        / "fixtures"
        / "synthetic_reader"
        / "synthetic.toml"
    )
    reader = SelectorReaderAdapter(page, config)

    metadata = reader.read_metadata()

    assert metadata.raw == {"footer": "Page 7 of 10"}
    assert metadata.progress_percent is None

def test_reader_metadata_with_percentage(page: Page):
    from dataclasses import replace

    from dzsrip.capture.reader import SelectorReaderAdapter
    from dzsrip.readers.config import load_reader_config

    config = load_reader_config(
        Path(__file__).parent
        / "fixtures"
        / "synthetic_reader"
        / "synthetic.toml"
    )
    config = replace(config, footer_selector="#progress")
    reader = SelectorReaderAdapter(page, config)

    metadata = reader.read_metadata()

    assert metadata.progress_percent == 0.0

    page.evaluate("window.syntheticReader.setIndex(4)")

    metadata = reader.read_metadata()

    assert metadata.progress_percent == 80.0
    assert metadata.raw == {"footer": "80%"}

    page.evaluate("window.syntheticReader.setIndex(5)")

    metadata = reader.read_metadata()

    assert metadata.progress_percent == 100.0
