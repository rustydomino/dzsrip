from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from playwright.sync_api import sync_playwright

from dzsrip.readers.config import ReaderConfig

from .engine import (
    CaptureEngine,
    CaptureError,
    EndOfDocument,
    CaptureStore,
    NoVisualChange,
    StabilityTimeout,
    UnconfirmedEnd,
    VerificationFailure,
)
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
    mode: str = "fast",
) -> bool:
    if count < 1:
        raise ValueError("count must be at least 1")

    if mode not in {"fast", "verified"}:
        raise ValueError(",mode must be 'fast' or 'verified'")

    target_url = url or config.default_url
    if not target_url:
        raise ValueError("no URL supplied and reader config has no default_url")

    print(f"Reader configuration: {config.name}")
    run_dir = make_run_dir(output_dir)
    print(f"Capture output: {run_dir}")
    store = CaptureStore(run_dir)
    store.write_run_status(
        run_id=str(uuid4()),
        run_status="running",
        stop_reason=None,
        requested_count=count,
        capture_mode=mode,
        reader=config.name,
        screens_saved=0,
        started_utc=datetime.now(timezone.utc).isoformat(),
    )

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
                store,
                timeout_ms=timeout_ms,
                sample_interval_ms=sample_interval_ms,
                stable_samples=stable_samples,
            )

            input(
                "Open the permitted book and choose a test position, "
                "then press Enter... "
            )
            first = engine.capture_current("initial manual position")
            screens_saved = 1
            print(f"Saved capture {first.index}: {first.content_image}")

            if count > 1:
                input(
                    f"Press Enter to capture {count - 1} more screen(s)... "
                )
                for number in range(2, count + 1):
                    if mode == "verified":
                        capture, _transition = engine.advance_verified_once()
                    else:
                        capture = engine.advance_once()
                    screens_saved += 1
                    print(
                        f"Saved capture {capture.index} "
                        f"({number}/{count}): {capture.content_image}"
                    )
                print(
                    f"PASS: captured {count} screen(s); "
                    f"verified {count - 1} advance(s)."
                )
                store.write_run_status(
                    run_status="completed",
                    stop_reason="requested_count_reached",
                    requested_count=count,
                    screens_saved=screens_saved,
                    finished_utc=datetime.now(timezone.utc).isoformat(),
                )
            else:
                print("PASS: captured 1 screen; no advance requested.")
                store.write_run_status(
                    run_status="completed",
                    stop_reason="requested_count_reached",
                    requested_count=count,
                    screens_saved=screens_saved,
                    finished_utc=datetime.now(timezone.utc).isoformat(),
                )
            input("Press Enter to close the browser... ")
        except CaptureError as error:
            if isinstance(error, VerificationFailure):
                saved = locals().get("screens_saved",0)

                store.write_run_status(
                    run_status="stopped",
                    stop_reason="round_trip_mismatch",
                    requested_count=count,
                    screens_saved=saved,
                    last_verified_capture=saved,
                    failed_transition={
                        "from_capture": saved,
                        "reason": error.reason,
                        "phase": error.phase,
                    },
                    error=str(error),
                    finished_utc=datetime.now(timezone.utc).isoformat(),
                )

                print(
                    "CAPTURE STOPPED: round-trip verification failed: "
                    f"{error.reason} during {error.phase}"
                )
                return False

            if isinstance(error, EndOfDocument):
                store.write_run_status(
                    run_status="completed",
                    stop_reason="end_of_document",
                    requested_count=count,
                    screens_saved=locals().get("screens_saved", 0),
                    finished_utc=datetime.now(timezone.utc).isoformat(),
                )
                print("COMPLETED: reader reports end of document.")
                return True
            print(f"CAPTURE FAILED: {error}")
            if isinstance(error, UnconfirmedEnd):
                reason = "unconfirmed_end"
            elif isinstance(error, NoVisualChange):
                reason = "no_visual_change"
            elif isinstance(error, StabilityTimeout):
                reason = "unstable_screen"
            else:
                reason = "capture_error"
            store.write_run_status(
                run_status="stopped",
                stop_reason=reason,
                requested_count=count,
                screens_saved=locals().get("screens_saved", 0),
                error=str(error),
                finished_utc=datetime.now(timezone.utc).isoformat(),
            )
            return False
        except KeyboardInterrupt:
            store.write_run_status(
                run_status="interrupted",
                stop_reason="user_interrupt",
                requested_count=count,
                screens_saved=locals().get("screens_saved", 0),
                finished_utc=datetime.now(timezone.utc).isoformat(),
            )
            print("CAPTURE INTERRUPTED")
            return False
        except Exception as error:
            store.write_run_status(
                run_status="failed",
                stop_reason="unexpected_error",
                requested_count=count,
                screens_saved=locals().get("screens_saved", 0),
                error=str(error),
                finished_utc=datetime.now(timezone.utc).isoformat(),
            )
            raise
        finally:
            browser.close()
    return True
