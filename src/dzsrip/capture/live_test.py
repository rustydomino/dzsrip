from __future__ import annotations

from pathlib import Path

from playwright.sync_api import sync_playwright

from dzsrip.readers.config import ReaderConfig

from .engine import CaptureEngine, CaptureError, CaptureStore
from .reader import SelectorReaderAdapter


def run_capture_test(
    config: ReaderConfig,
    *,
    url: str | None = None,
    user_data_dir: str = "user-data",
    output_dir: Path = Path("capture-test"),
    timeout_ms: int = 5000,
    sample_interval_ms: int = 200,
    stable_samples: int = 3,
) -> None:
    target_url = url or config.default_url
    if not target_url:
        raise ValueError("no URL supplied and reader config has no default_url")

    print(f"Reader configuration: {config.name}")
    print(f"Capture output: {output_dir}")

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch_persistent_context(
            user_data_dir=user_data_dir,
            headless=False,
        )
        try:
            page = browser.new_page()
            page.goto(target_url)
            reader = SelectorReaderAdapter(page, config)
            engine = CaptureEngine(
                page,
                reader,
                CaptureStore(output_dir),
                timeout_ms=timeout_ms,
                sample_interval_ms=sample_interval_ms,
                stable_samples=stable_samples,
            )

            input(
                "Open the permitted book and choose a test position, "
                "then press Enter... "
            )
            first = engine.capture_current("initial manual position")
            print(f"Saved capture {first.index}: {first.content_image}")

            input("Press Enter to request exactly one next-screen advance... ")
            second = engine.advance_once()
            print(f"Saved capture {second.index}: {second.content_image}")
            print("PASS: one advance produced a changed, stable screen.")
            input("Press Enter to close the browser... ")
        except CaptureError as error:
            print(f"CAPTURE FAILED: {error}")
        finally:
            browser.close()
