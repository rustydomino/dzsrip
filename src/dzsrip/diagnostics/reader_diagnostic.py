from __future__ import annotations

import argparse
import hashlib
import json
import re
import struct
import time
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from playwright.sync_api import Page, TimeoutError as PlaywrightTimeoutError
from playwright.sync_api import sync_playwright

from dzsrip.capture.reader import ReaderAdapter, SelectorReaderAdapter
from dzsrip.readers.config import ReaderConfig


def png_dimensions(data: bytes) -> tuple[int, int] | None:
    if len(data) >= 24 and data[:8] == b"\x89PNG\r\n\x1a\n":
        return struct.unpack(">II", data[16:24])
    return None


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def parse_footer(text: str | None) -> dict[str, Any]:
    result: dict[str, Any] = {"raw": text, "kind": None, "current": None, "last": None}
    if not text:
        return result
    match = re.search(
        r"(?P<kind>Location|Loc\.?|Page)\s+(?P<current>\d+)\s+of\s+(?P<last>\d+)",
        text,
        re.IGNORECASE,
    )
    if match:
        result.update(
            {
                "kind": match.group("kind"),
                "current": int(match.group("current")),
                "last": int(match.group("last")),
            }
        )
    return result


def locator_state(locator: Any, description: str) -> dict[str, Any]:
    count = locator.count()
    state: dict[str, Any] = {"selector": description, "count": count}
    if count:
        first = locator.first
        try:
            state["visible"] = first.is_visible()
            state["enabled"] = first.is_enabled()
            state["text"] = first.inner_text(timeout=1000).strip()
        except Exception as error:
            state["error"] = str(error)
    return state


@dataclass
class Observation:
    index: int
    reason: str
    timestamp_utc: str
    elapsed_ms: int
    url: str
    title: str
    reader: dict[str, Any]
    footer: dict[str, Any]
    next_button: dict[str, Any]
    screenshot: dict[str, Any] | None
    viewport_screenshot: dict[str, Any] | None


class DiagnosticRun:
    def __init__(self, page: Page, reader: ReaderAdapter, run_dir: Path):
        self.page = page
        self.reader = reader
        self.run_dir = run_dir
        self.screenshots_dir = run_dir / "screenshots"
        self.viewport_dir = run_dir / "viewport"
        self.screenshots_dir.mkdir(parents=True, exist_ok=False)
        self.viewport_dir.mkdir(parents=True, exist_ok=False)
        self.observations_path = run_dir / "observations.jsonl"
        self.index = 0

    def observe(self, reason: str) -> Observation:
        self.index += 1
        started = time.monotonic()
        content = self.reader.content_locator()
        reader_state = locator_state(content, "configured content selector")
        footer_text = self.reader.footer_text()
        screenshot_info: dict[str, Any] | None = None
        viewport_screenshot_info: dict[str, Any] | None = None

        try:
            viewport_image = self.page.screenshot()
            viewport_filename = f"observation-{self.index:04d}.png"
            (self.viewport_dir / viewport_filename).write_bytes(viewport_image)
            viewport_dimensions = png_dimensions(viewport_image)
            viewport_screenshot_info = {
                "path": str(Path("viewport") / viewport_filename),
                "bytes": len(viewport_image),
                "sha256": sha256(viewport_image),
                "width": viewport_dimensions[0] if viewport_dimensions else None,
                "height": viewport_dimensions[1] if viewport_dimensions else None,
            }
        except Exception as error:
            viewport_screenshot_info = {"error": str(error)}

        if reader_state.get("visible"):
            try:
                image = content.screenshot()
                filename = f"observation-{self.index:04d}.png"
                (self.screenshots_dir / filename).write_bytes(image)
                dimensions = png_dimensions(image)
                screenshot_info = {
                    "path": str(Path("screenshots") / filename),
                    "bytes": len(image),
                    "sha256": sha256(image),
                    "width": dimensions[0] if dimensions else None,
                    "height": dimensions[1] if dimensions else None,
                }
            except Exception as error:
                screenshot_info = {"error": str(error)}

        observation = Observation(
            index=self.index,
            reason=reason,
            timestamp_utc=datetime.now(timezone.utc).isoformat(),
            elapsed_ms=round((time.monotonic() - started) * 1000),
            url=self.page.url,
            title=self.page.title(),
            reader=reader_state,
            footer=parse_footer(footer_text),
            next_button=locator_state(
                self.reader.next_button_locator(),
                "configured next-page control",
            ),
            screenshot=screenshot_info,
            viewport_screenshot=viewport_screenshot_info,
        )
        with self.observations_path.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(asdict(observation), ensure_ascii=False) + "\n")
        self.print_observation(observation)
        return observation

    @staticmethod
    def print_observation(observation: Observation) -> None:
        footer = observation.footer["raw"] or "<unavailable>"
        image = observation.screenshot or {}
        size = ""
        if image.get("width") and image.get("height"):
            size = f"; image={image['width']}x{image['height']}"
        print(
            f"[{observation.index:04d}] {observation.reason}: "
            f"footer={footer!r}; reader_count={observation.reader['count']} "
            f"reader_visible={observation.reader.get('visible', False)}{size}"
        )

    def test_next_button(self, settle_ms: int, click_timeout_ms: int) -> None:
        before = self.observe("before next-button test")
        try:
            self.reader.next_button_locator().click(timeout=click_timeout_ms)
        except PlaywrightTimeoutError as error:
            print(f"Next-button click timed out: {error}")
            self.observe("after failed next-button click")
            return
        except Exception as error:
            print(f"Next-button click failed: {error}")
            self.observe("after failed next-button click")
            return

        print("Click accepted; waiting for the reader to settle...")
        self.page.wait_for_timeout(settle_ms)
        after = self.observe("after next-button test")
        before_hash = (before.screenshot or {}).get("sha256")
        after_hash = (after.screenshot or {}).get("sha256")
        print(
            "Diagnostic comparison: "
            f"footer_changed={before.footer['raw'] != after.footer['raw']}; "
            f"image_changed={before_hash != after_hash}; "
            "this is evidence of change, not proof of a correct single-screen advance."
        )


def make_run_dir(output_dir: Path) -> Path:
    output_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    run_dir = output_dir / stamp
    suffix = 2
    while run_dir.exists():
        run_dir = output_dir / f"{stamp}-{suffix}"
        suffix += 1
    run_dir.mkdir()
    return run_dir


def run_diagnostic(
    config: ReaderConfig,
    *,
    url: str | None = None,
    user_data_dir: str = "user-data",
    output_dir: Path = Path("diagnostics"),
    settle_ms: int = 1000,
    click_timeout_ms: int = 3000,
) -> None:
    target_url = url or config.default_url
    if not target_url:
        raise ValueError("no URL supplied and reader config has no default_url")

    run_dir = make_run_dir(output_dir)
    print(f"Diagnostic output: {run_dir}")
    print(f"Reader configuration: {config.name}")

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch_persistent_context(
            user_data_dir=user_data_dir,
            headless=False,
        )
        page = browser.new_page()
        page.goto(target_url)
        reader = SelectorReaderAdapter(page, config)
        diagnostic = DiagnosticRun(page, reader, run_dir)

        input("Open the permitted book and choose a test position, then press Enter... ")
        diagnostic.observe("initial manual position")
        print(
            "Commands: Enter=record current screen, m=manually turn then record, "
            "t=test next button, q=quit."
        )
        while True:
            command = input("diagnostic> ").strip().lower()
            if command == "q":
                break
            if command == "t":
                diagnostic.test_next_button(settle_ms, click_timeout_ms)
            elif command == "m":
                input("Turn the page manually, then press Enter... ")
                diagnostic.observe("after manual page turn")
            else:
                diagnostic.observe("manual observation")

        browser.close()
    print(f"Saved observations to {run_dir}")
