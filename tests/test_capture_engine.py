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

@pytest.mark.parametrize("scenario", ["persistent", "recovers", "changed"])
def test_end_confirmation(tmp_path, scenario):
    from unittest.mock import Mock

    from dzsrip.capture.engine import EndOfDocument, UnconfirmedEnd

    reference = make_png([(255, 255, 255)] * 100, (10, 10))
    changed = make_png([(0, 0, 0)] * 100, (10, 10))

    store = CaptureStore(tmp_path)
    store.save(
        raw_viewport=reference,
        content_image=reference,
        reason="initial",
    )

    page = Mock()
    reader = Mock()
    reader.at_end.return_value = True
    reader.end_min_progress_percent.return_value = None
    reader.content_locator.return_value.screenshot.return_value = reference

    engine = CaptureEngine(page, reader, store)

    if scenario == "persistent":
        with pytest.raises(EndOfDocument):
            engine._check_for_end()
        assert page.wait_for_timeout.call_count == 5

    elif scenario == "recovers":
        reader.at_end.side_effect = [True, True, False]
        engine._check_for_end()
        assert page.wait_for_timeout.call_count == 1

    else:
        reader.content_locator.return_value.screenshot.side_effect = [
            reference, changed
        ]
        with pytest.raises(UnconfirmedEnd):
            engine._check_for_end()

    assert store.next_index == 2
    reader.request_next.assert_not_called()

@pytest.mark.parametrize(
    "threshold, progress, scenario, expected",
    [
        (100, 100.0, "absent", "completed"),
        (100, 99.0, "absent", "unconfirmed"),
        (100, None, "absent", "unconfirmed"),
        (100, 101.0, "absent", "unconfirmed"),
        (98, 98.0, "absent", "completed"),
        (100, 100.0, "present", "continue"),
        (100, 100.0, "returns", "continue"),
        (100, 100.0, "changed", "unconfirmed"),
    ],
)
def test_end_progress_policy(tmp_path, threshold, progress, scenario, expected):
    from unittest.mock import Mock

    from dzsrip.capture.engine import EndOfDocument, UnconfirmedEnd
    from dzsrip.capture.reader import ReaderMetadata

    reference = make_png([(255, 255, 255)] * 100, (10, 10))
    changed = make_png([(0, 0, 0)] * 100, (10, 10))

    store = CaptureStore(tmp_path)
    store.save(
        raw_viewport=reference,
        content_image=reference,
        reason="initial",
    )

    reader = Mock()
    reader.at_end.return_value = scenario != "present"
    reader.end_min_progress_percent.return_value = threshold
    reader.content_locator.return_value.screenshot.return_value = reference

    def read_metadata():
        if scenario == "returns":
            reader.at_end.return_value = False
        elif scenario == "changed":
            reader.content_locator.return_value.screenshot.return_value = changed
        return ReaderMetadata(progress_percent=progress)

    reader.read_metadata.side_effect = read_metadata
    engine = CaptureEngine(Mock(), reader, store)

    if expected == "completed":
        with pytest.raises(EndOfDocument):
            engine._check_for_end()
    elif expected == "unconfirmed":
        with pytest.raises(UnconfirmedEnd):
            engine._check_for_end()
    else:
        engine._check_for_end()

    if scenario == "present":
        reader.read_metadata.assert_not_called()
    else:
        reader.read_metadata.assert_called_once_with()

    assert store.next_index == 2
    reader.request_next.assert_not_called()

@pytest.mark.parametrize(
    "scenario", ["low_progress", "changed_content", "confirmed"]
)
def test_end_confirmation_diagnostics(tmp_path, scenario):
    import json
    from hashlib import sha256
    from unittest.mock import Mock

    from dzsrip.capture.engine import EndOfDocument, UnconfirmedEnd
    from dzsrip.capture.reader import ReaderMetadata

    reference = make_png([(255, 255, 255)] * 100, (10, 10))
    changed = make_png([(0, 0, 0)] * 100, (10, 10))

    store = CaptureStore(tmp_path)
    store.save(
        raw_viewport=reference,
        content_image=reference,
        reason="initial",
    )

    manifest = tmp_path / "manifest.jsonl"
    original_manifest = manifest.read_bytes()

    reader = Mock()
    reader.at_end.return_value = True
    reader.end_min_progress_percent.return_value = 100
    reader.read_metadata.return_value = ReaderMetadata(
        progress_percent=42.0 if scenario == "low_progress" else 100.0,
        raw={"footer": "42%" if scenario == "low_progress" else "100%"},
    )

    screenshot = reader.content_locator.return_value.screenshot
    screenshot.return_value = reference

    if scenario == "changed_content":
        screenshot.side_effect = [reference, changed]

    engine = CaptureEngine(Mock(), reader, store)

    failure_dir = (
        tmp_path / "diagnostics" / "end-confirmation-failure-000001"
    )

    if scenario == "confirmed":
        with pytest.raises(EndOfDocument):
            engine._check_for_end()
        assert not failure_dir.exists()

    else:
        with pytest.raises(UnconfirmedEnd) as exc:
            engine._check_for_end()

        record = json.loads(
            (failure_dir / "failure.json").read_text()
        )

        assert record["reason"] == str(exc.value)
        assert record["last_capture_index"] == 1
        assert record["images"] == ["latest", "reference"]
        assert (failure_dir / "reference.png").read_bytes() == reference

        latest = changed if scenario == "changed_content" else reference
        assert (failure_dir / "latest.png").read_bytes() == latest

        observations = record["observations"]
        assert observations[0]["at_end"] is True
        assert observations[-1]["content_sha256"] == sha256(latest).hexdigest()

        elapsed = [item["elapsed_ms"] for item in observations]
        assert elapsed == sorted(elapsed)

        if scenario == "low_progress":
            assert len(observations) == 8
            assert observations[-1]["phase"] == "metadata check"
            assert observations[-1]["content_match"] is True
            assert observations[-1]["at_end"] is True
            assert record["end_min_progress_percent"] == 100
            assert record["metadata"] == {
                "progress_percent": 42.0,
                "raw": {"footer": "42%"},
            }
        else:
            assert len(observations) == 3
            assert observations[-1]["content_match"] is False
            assert observations[-1]["at_end"] is None
            assert record["metadata"] is None

    assert manifest.read_bytes() == original_manifest
    assert store.next_index == 2
    assert len(list(store.content_dir.glob("*.png"))) == 1
    assert len(list((tmp_path / "raw").glob("*.png"))) == 1
