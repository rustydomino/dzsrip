from pathlib import Path

import pytest
from playwright.sync_api import Page, sync_playwright

from dzsrip.capture.engine import CaptureEngine, CaptureStore, NoVisualChange
from dzsrip.capture.reader import SelectorReaderAdapter
from dzsrip.readers.config import load_reader_config
from io import BytesIO
from PIL import Image
from dzsrip.capture.engine import compare_png_pixels, pngs_visually_equivalent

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


def make_engine(page: Page, tmp_path: Path, button_name: str = "Next"):
    config = load_reader_config(FIXTURES / "synthetic.toml")
    if button_name != config.next_button_name:
        config = config.__class__(
            name=config.name,
            content_selector=config.content_selector,
            next_button_name=button_name,
            footer_selector=config.footer_selector,
        )
    reader = SelectorReaderAdapter(page, config)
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
    engine = make_engine(page, tmp_path, button_name="Delayed next")

    engine.capture_current("initial")
    second = engine.advance_once()

    assert second.index == 2
    assert page.locator("#page-one").inner_text().startswith("Screen B")


def test_engine_rejects_no_visual_change(page: Page, tmp_path: Path):
    engine = make_engine(page, tmp_path, button_name="No-op next")

    engine.capture_current("initial")

    with pytest.raises(NoVisualChange):
        engine.advance_once()

    assert not (tmp_path / "capture/content/000002.png").exists()

def make_png(pixels, size):
    image = Image.new("RGB", size)
    image.putdata(pixels)

    output = BytesIO()
    image.save(output, format="PNG")
    return output.getvalue()

def test_pngs_visually_equivalent_accepts_tiny_difference():
    first = make_png(
        [(255, 255, 255)] * 100,
        (10, 10),
    )

    pixels = [(255, 255, 255)] * 100
    pixels[0] = (255, 255, 234)

    second = make_png(pixels, (10, 10))

    difference = compare_png_pixels(first, second)

    assert difference.different_pixels == 1
    assert difference.total_pixels == 100
    assert difference.max_channel_delta == 21
    assert pngs_visually_equivalent(first, second) is True

def test_pngs_visually_equivalent_rejects_larger_difference():
    first = make_png(
        [(255, 255, 255)] * 100,
        (10, 10),
    )

    pixels = [(255, 255, 255)] * 100

    for index in range(11):
        pixels[index] = (0, 0, 0)

    second = make_png(pixels, (10, 10))

    difference = compare_png_pixels(first, second)

    assert difference.different_pixels == 11
    assert pngs_visually_equivalent(first, second) is False

def test_save_verification_failure(tmp_path):
    import json

    from dzsrip.capture.engine import CaptureStore

    store = CaptureStore(tmp_path)

    failure_dir = store.save_verification_failure(
        capture_index=3,
        reason="backward_content_mismatch",
        phase="backward",
        images={
            "before": b"before-image",
            "candidate": b"candidate-image",
            "returned": b"returned-image",
        },
    )

    assert failure_dir == (
        tmp_path
        / "diagnostics"
        / "verification-failure-000003"
    )

    assert (failure_dir / "before.png").read_bytes() == b"before-image"
    assert (failure_dir / "candidate.png").read_bytes() == b"candidate-image"
    assert (failure_dir / "returned.png").read_bytes() == b"returned-image"

    record = json.loads(
        (failure_dir / "failure.json").read_text(encoding="utf-8")
    )

    assert record["capture_index"] == 3
    assert record["reason"] == "backward_content_mismatch"
    assert record["phase"] == "backward"
    assert record["images"] == [
        "before",
        "candidate",
        "returned",
    ]

def test_capture_store_writes_verification_metadata(tmp_path):
    import json

    from dzsrip.capture.engine import CaptureStore

    store = CaptureStore(tmp_path)

    store.save(
        raw_viewport=b"raw",
        content_image=b"content",
        reason="round_trip_verified",
        footer=None,
        verification={
            "back_match": True,
            "forward_repeat_match": True,
        },
    )

    record = json.loads(
        (tmp_path / "manifest.jsonl").read_text(encoding="utf-8")
    )

    assert record["reason"] == "round_trip_verified"
    assert record["verification"] == {
        "back_match": True,
        "forward_repeat_match": True,
    }

def test_capture_store_saves_reader_metadata(tmp_path):
    import json

    from dzsrip.capture.reader import ReaderMetadata

    store = CaptureStore(tmp_path)

    metadata = ReaderMetadata(
        progress_percent=42.0,
        raw={
            "header": "Chapter 7",
            "progress_bar": "0.42",
        },
    )

    image = make_png(
        [(255, 255, 255)] * 100,
        (10, 10),
    )

    store.save(
        raw_viewport=image,
        content_image=image,
        reason="test metadata",
        metadata=metadata,
    )

    record = json.loads(
        (tmp_path / "manifest.jsonl").read_text(
            encoding="utf-8"
        )
    )

    assert record["metadata"] == {
        "progress_percent": 42.0,
        "raw": {
            "header": "Chapter 7",
            "progress_bar": "0.42",
        },
    }
