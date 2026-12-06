from __future__ import annotations

import hashlib
import json
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from playwright.sync_api import Page

from .reader import ReaderAdapter


class CaptureError(RuntimeError):
    """Base class for capture failures."""


class NoVisualChange(CaptureError):
    """Navigation did not produce a changed stable screen."""


class StabilityTimeout(CaptureError):
    """The screen changed but did not settle before the deadline."""


class EndOfDocument(CaptureError):
    """The reader reports that no further screen is available."""


@dataclass(frozen=True)
class Capture:
    index: int
    reason: str
    timestamp_utc: str
    raw_viewport: str
    content_image: str
    content_sha256: str
    footer: str | None


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def wait_for_change_and_stability(
    page: Page,
    content,
    before: bytes,
    *,
    timeout_ms: int = 5000,
    sample_interval_ms: int = 200,
    stable_samples: int = 3,
) -> bytes:
    """Wait for a changed image followed by repeated identical samples."""
    deadline = time.monotonic() + timeout_ms / 1000
    before_hash = digest(before)
    changed = False
    previous_hash: str | None = None
    stable_count = 0
    latest = before

    while time.monotonic() < deadline:
        latest = content.screenshot()
        current_hash = digest(latest)

        if not changed:
            if current_hash == before_hash:
                page.wait_for_timeout(sample_interval_ms)
                continue
            changed = True

        if current_hash == previous_hash:
            stable_count += 1
        else:
            previous_hash = current_hash
            stable_count = 1

        if stable_count >= stable_samples:
            return latest
        page.wait_for_timeout(sample_interval_ms)

    if not changed:
        raise NoVisualChange(f"content did not change within {timeout_ms} ms")
    raise StabilityTimeout(
        f"content changed but did not stabilize within {timeout_ms} ms"
    )


class CaptureStore:
    """Persist captures with independent monotonic indices."""

    def __init__(self, output_dir: str | Path):
        self.output_dir = Path(output_dir)
        self.raw_dir = self.output_dir / "raw"
        self.content_dir = self.output_dir / "content"
        self.manifest_path = self.output_dir / "manifest.jsonl"
        self.raw_dir.mkdir(parents=True, exist_ok=True)
        self.content_dir.mkdir(parents=True, exist_ok=True)
        self.next_index = self._find_next_index()

    def write_run_status(self, **values) -> None:
        """Merge and atomically replace the run status record."""
        status_path = self.output_dir / "run.json"
        temporary_path = self.output_dir / "run.json.tmp"
        existing = {}
        if status_path.exists():
            existing = json.loads(status_path.read_text(encoding="utf-8"))
        existing.update(values)
        temporary_path.write_text(
            json.dumps(existing, indent=2) + "\n",
            encoding="utf-8",
        )
        temporary_path.replace(status_path)

    def _find_next_index(self) -> int:
        indices = []
        for path in self.content_dir.glob("*.png"):
            try:
                indices.append(int(path.stem))
            except ValueError:
                pass
        return max(indices, default=0) + 1

    def save(
        self,
        *,
        raw_viewport: bytes,
        content_image: bytes,
        reason: str,
        footer: str | None,
    ) -> Capture:
        index = self.next_index
        filename = f"{index:06d}.png"
        raw_path = self.raw_dir / filename
        content_path = self.content_dir / filename

        with raw_path.open("xb") as stream:
            stream.write(raw_viewport)
        try:
            with content_path.open("xb") as stream:
                stream.write(content_image)
        except Exception:
            raw_path.unlink(missing_ok=True)
            raise

        capture = Capture(
            index=index,
            reason=reason,
            timestamp_utc=datetime.now(timezone.utc).isoformat(),
            raw_viewport=str(Path("raw") / filename),
            content_image=str(Path("content") / filename),
            content_sha256=digest(content_image),
            footer=footer,
        )
        with self.manifest_path.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(capture.__dict__) + "\n")
        self.next_index += 1
        return capture


class CaptureEngine:
    def __init__(
        self,
        page: Page,
        reader: ReaderAdapter,
        store: CaptureStore,
        *,
        timeout_ms: int = 5000,
        sample_interval_ms: int = 200,
        stable_samples: int = 3,
    ):
        self.page = page
        self.reader = reader
        self.store = store
        self.timeout_ms = timeout_ms
        self.sample_interval_ms = sample_interval_ms
        self.stable_samples = stable_samples

    def capture_current(self, reason: str) -> Capture:
        raw = self.page.screenshot()
        content = self.reader.content_locator().screenshot()
        return self.store.save(
            raw_viewport=raw,
            content_image=content,
            reason=reason,
            footer=self.reader.footer_text(),
        )

    def advance_once(self) -> Capture:
        if self.reader.at_end():
            raise EndOfDocument("reader reports end of document")

        content_locator = self.reader.content_locator()
        before = content_locator.screenshot()
        self.reader.request_next()
        after = wait_for_change_and_stability(
            self.page,
            content_locator,
            before,
            timeout_ms=self.timeout_ms,
            sample_interval_ms=self.sample_interval_ms,
            stable_samples=self.stable_samples,
        )
        raw = self.page.screenshot()
        return self.store.save(
            raw_viewport=raw,
            content_image=after,
            reason="after verified advance",
            footer=self.reader.footer_text(),
        )
