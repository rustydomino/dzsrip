from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

from playwright.sync_api import sync_playwright

from dzsrip.readers.config import ReaderConfig

from .engine import CaptureEngine, CaptureError, CaptureStore
from .reader import SelectorReaderAdapter


def make_run_dir(output_root: Path) -> Path:
    output_root.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    run_dir = output_root / stamp
    suffix = 2
    while run_dir.exists():
        run_dir = output_root / f"{stamp}-{suffix}"
        suffix += 1
    run_dir.mkdir()
    return run_dir


def run_capture_test(
    config: ReaderConfig,
    *,
    count: int = 2,
    url: str | None = None,
    user_data_dir: str = "user-data",
    output_dir: Path = Path("capture-test"),
    timeout_ms: int = 5000,
    sample_interval_ms: int = 200,
    stable_samples: int = 3,
) -> bool:
    if count < 1:
        raise ValueError("count must be at least 1")

    target_url = url or config.default_url
    if not target_url:
        raise ValueError("no URL supplied and reader config has no default_url")

    print(f"Reader configuration: {config.name}")
    run_dir = make_run_dir(output_dir)
    print(f"Capture output: {run_dir}")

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
                CaptureStore(run_dir),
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

            if count > 1:
                input(
                    f"Press Enter to capture {count - 1} more screen(s)... "
                )
                for number in range(2, count + 1):
                    capture = engine.advance_once()
                    print(
                        f"Saved capture {capture.index} "
                        f"({number}/{count}): {capture.content_image}"
                    )
                print(
                    f"PASS: captured {count} screen(s); "
                    f"verified {count - 1} advance(s)."
                )
            else:
                print("PASS: captured 1 screen; no advance requested.")
            input("Press Enter to close the browser... ")
        except CaptureError as error:
            print(f"CAPTURE FAILED: {error}")
            return False
        finally:
            browser.close()
    return True
