from __future__ import annotations

import hashlib
import json
import time
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable
from io import BytesIO
from PIL import Image, ImageChops

from playwright.sync_api import Page

from .reader import (
    ReaderAdapter, 
    ReaderMetadata,
    ReaderOperationUnavailable,
)


class CaptureError(RuntimeError):
    """Base class for capture failures."""


class NoVisualChange(CaptureError):
    """Navigation did not produce a changed stable screen."""


class StabilityTimeout(CaptureError):
    """The screen changed but did not settle before the deadline."""


class EndOfDocument(CaptureError):
    """The reader reports that no further screen is available."""

class UnconfirmedEnd(CaptureError):
    """The reader appeared to end, but completion could not be confirmed."""

class VerificationFailure(CaptureError):
    """A round-trip verification step could not be trusted."""

    def __init__(
        self,
        reason: str,
        phase: str,
        *,
        images: dict[str, bytes] | None = None,
    ):
        super().__init__(f"{reason} during {phase}")
        self.reason = reason
        self.phase = phase
        self.images = images or {}

@dataclass(frozen=True)
class VerifiedTransition:
    before_sha256: str
    candidate_sha256: str
    returned_sha256: str
    repeated_sha256: str
    back_match: bool
    forward_repeat_match: bool
    back_difference: PixelDifference
    forward_repeat_difference: PixelDifference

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

@dataclass(frozen=True)
class PixelDifference:
    different_pixels: int
    total_pixels: int
    max_channel_delta: int

def compare_png_pixels(first: bytes, second: bytes) -> PixelDifference:
    with Image.open(BytesIO(first)) as image:
        first_rgb = image.convert("RGB")

    with Image.open(BytesIO(second)) as image:
        second_rgb = image.convert("RGB")

    if first_rgb.size != second_rgb.size:
        raise ValueError(
            f"image sizes differ: {first_rgb.size} != {second_rgb.size}"
        )

    difference = ImageChops.difference(first_rgb, second_rgb)
    raw = difference.tobytes()

    different_pixels = 0

    for offset in range(0, len(raw), 3):
        if raw[offset] or raw[offset + 1] or raw[offset + 2]:
            different_pixels += 1

    return PixelDifference(
        different_pixels=different_pixels,
        total_pixels=first_rgb.width * first_rgb.height,
        max_channel_delta=max(raw, default=0),
    )

def pixel_difference_is_equivalent(difference: PixelDifference) -> bool:
    return (
        difference.different_pixels <= 10
        and difference.max_channel_delta <= 64
    )

def pngs_visually_equivalent(first: bytes, second: bytes) -> bool:
    # Fast path: most comparisons need no image decoding at all.
    if first == second:
        return True

    difference = compare_png_pixels(first, second)
    return pixel_difference_is_equivalent(difference)

def wait_for_change_and_stability(
    page: Page,
    content,
    before: bytes,
    *,
    timeout_ms: int = 5000,
    sample_interval_ms: int = 200,
    stable_samples: int = 3,
    equivalent: Callable[[bytes,bytes], bool] | None = None,
) -> bytes:
    """Wait for a changed image followed by repeated identical samples."""
    deadline = time.monotonic() + timeout_ms / 1000

    if equivalent is None:
        equivalent = lambda first, second: digest(first) == digest(second)

    changed = False
    previous_hash: str | None = None
    stable_count = 0
    latest = before

    while time.monotonic() < deadline:
        latest = content.screenshot()
        current_hash = digest(latest)

        if not changed:
            if equivalent(latest, before):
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

    def save_verification_failure(
        self,
        *,
        capture_index: int,
        reason: str,
        phase: str,
        images: dict[str, bytes],
    ) -> Path:
        failure_dir = (
            self.output_dir
            / "diagnostics"
            / f"verification-failure-{capture_index:06d}"
        )
        failure_dir.mkdir(parents=True, exist_ok=False)

        for name, image in images.items():
            (failure_dir / f"{name}.png").write_bytes(image)

        failure_record = {
            "capture_index": capture_index,
            "reason": reason,
            "phase": phase,
            "images": sorted(images),
        }

        (failure_dir / "failure.json").write_text(
            json.dumps(failure_record, indent=2) + "\n",
            encoding="utf-8",
        )

        return failure_dir

    def save_end_confirmation_failure(
        self,
        *,
        last_index: int,
        reason: str,
        images: dict[str, bytes],
        observations: list[dict[str, object]],
        threshold: int | None,
        metadata: ReaderMetadata | None,
    ) -> Path:
        failure_dir = (
            self.output_dir
            / "diagnostics"
            / f"end-confirmation-failure-{last_index:06d}"
        )
        failure_dir.mkdir(parents=True, exist_ok=False)

        for name, image in images.items():
            (failure_dir / f"{name}.png").write_bytes(image)

        record = {
            "last_capture_index": last_index,
            "reason": reason,
            "images": sorted(images),
            "observations": observations,
            "end_min_progress_percent": threshold,
            "metadata": asdict(metadata) if metadata is not None else None,
        }

        (failure_dir / "failure.json").write_text(
            json.dumps(record, indent=2) + "\n",
            encoding="utf-8",
        )

        return failure_dir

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
        footer: str | None = None,
        verification: dict[str, object] | None = None,
        metadata: ReaderMetadata | None = None,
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
        record = capture.__dict__.copy()

        if verification is not None:
            record["verification"] = verification

        if metadata is not None:
            record["metadata"] = asdict(metadata)

        with self.manifest_path.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(record) + "\n")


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
        metadata = self.reader.read_metadata()

        return self.store.save(
            raw_viewport=raw,
            content_image=content,
            reason=reason,
            footer=metadata.raw.get("footer"),
            metadata=metadata,
        )

    def _verified_leg(
        self,
        *,
        content_locator,
        before: bytes,
        action: Callable[[], None],
        phase: str,
        no_change_reason: str,
        unstable_reason: str,
    ) -> bytes:
        try:
            action()
        except ReaderOperationUnavailable as exc:
            raise VerificationFailure(
                "reader_unavailable",
                phase,
            ) from exc

        try:
            return wait_for_change_and_stability(
                self.page,
                content_locator,
                before,
                timeout_ms=self.timeout_ms,
                sample_interval_ms=self.sample_interval_ms,
                stable_samples=self.stable_samples,
                equivalent=pngs_visually_equivalent,
            )
        except NoVisualChange as exc:
            raise VerificationFailure(
                no_change_reason,
                phase,
            ) from exc
        except StabilityTimeout as exc:
            raise VerificationFailure(
                unstable_reason,
                phase,
            ) from exc

    def _check_for_end(self) -> None:
        if not self.reader.at_end():
            return

        started = time.monotonic()
        last_index = self.store.next_index - 1
        images: dict[str, bytes] = {}
        observations: list[dict[str, object]] = [
            {"phase": "initial", "elapsed_ms": 0, "at_end": True}
        ]
        threshold = None
        metadata = None

        def failure(reason: str) -> UnconfirmedEnd:
            self.store.save_end_confirmation_failure(
                last_index=last_index,
                reason=reason,
                images=images,
                observations=observations,
                threshold=threshold,
                metadata=metadata,
            )
            return UnconfirmedEnd(reason)

        last_path = self.store.content_dir / f"{last_index:06d}.png"
        if last_index < 1 or not last_path.is_file():
            raise failure("no saved content to confirm end against")

        reference = last_path.read_bytes()
        images["reference"] = reference
        content = self.reader.content_locator()

        def observe(phase: str) -> bool:
            latest = content.screenshot()
            images["latest"] = latest
            observation = {
                "phase": phase,
                "elapsed_ms": round((time.monotonic() - started) * 1000),
                "content_sha256": digest(latest),
                "content_match": False,
                "at_end": None,
            }
            observations.append(observation)

            try:
                matches = pngs_visually_equivalent(reference, latest)
            except ValueError as exc:
                raise failure(f"content size changed during {phase}") from exc

            observation["content_match"] = matches
            if not matches:
                raise failure(f"content changed during {phase}")

            at_end = self.reader.at_end()
            observation["at_end"] = at_end
            return at_end

        for sample in range(6):
            if sample:
                self.page.wait_for_timeout(200)
            if not observe("end check"):
                return

        threshold = self.reader.end_min_progress_percent()
        if threshold is not None:
            metadata = self.reader.read_metadata()
            progress = metadata.progress_percent

            if not observe("metadata check"):
                return

            if progress is None or not threshold <= progress <= 100:
                raise failure(
                    f"end progress {progress!r} does not meet required {threshold}%"
                )

        raise EndOfDocument("reader reports persistent end of document")

    def verify_round_trip(self) -> tuple[bytes, VerifiedTransition]:
        self._check_for_end()

        content = self.reader.content_locator()

        # A
        before = content.screenshot()

        # A -> B1
        candidate = self._verified_leg(
            content_locator=content,
            before=before,
            action=self.reader.request_next,
            phase="forward",
            no_change_reason="forward_no_change",
            unstable_reason="forward_unstable",
        )

        # B1 -> A'
        returned = self._verified_leg(
            content_locator=content,
            before=candidate,
            action=self.reader.request_previous,
            phase="backward",
            no_change_reason="backward_no_change",
            unstable_reason="backward_unstable",
        )

        back_difference = compare_png_pixels(returned, before)
        back_match = pixel_difference_is_equivalent(back_difference)

        if not back_match:
            raise VerificationFailure(
                "backward_content_mismatch",
                "backward",
                images={
                    "before": before,
                    "candidate": candidate,
                    "returned": returned,
                },
            )


        # A' -> B2
        repeated = self._verified_leg(
            content_locator=content,
            before=returned,
            action=self.reader.request_next,
            phase="forward_repeat",
            no_change_reason="forward_no_change",
            unstable_reason="forward_unstable",
        )

        forward_repeat_difference = compare_png_pixels(repeated, candidate)
        forward_repeat_match = pixel_difference_is_equivalent(
            forward_repeat_difference
        )

        if not forward_repeat_match:

            raise VerificationFailure(
                "forward_repeat_mismatch",
                "forward_repeat",
                images={
                    "before": before,
                    "candidate": candidate,
                    "returned": returned,
                    "repeated": repeated,
                },
            )


        transition = VerifiedTransition(
            before_sha256=digest(before),
            candidate_sha256=digest(candidate),
            returned_sha256=digest(returned),
            repeated_sha256=digest(repeated),
            back_match=back_match,
            forward_repeat_match=forward_repeat_match,
            back_difference=back_difference,
            forward_repeat_difference=forward_repeat_difference,
        )

        return repeated, transition

    def advance_verified_once(self) -> tuple[Capture, VerifiedTransition]:
        try:
            content_image, transition = self.verify_round_trip()
        except VerificationFailure as exc:
            if exc.images:
                self.store.save_verification_failure(
                    capture_index=self.store.next_index,
                    reason=exc.reason,
                    phase=exc.phase,
                    images=exc.images,
                )
            raise

        raw = self.page.screenshot()

        metadata = self.reader.read_metadata()
        capture = self.store.save(
            raw_viewport=raw,
            content_image=content_image,
            reason="round_trip_verified",
            footer=metadata.raw.get("footer"),
            metadata=metadata,
            verification={
                "before_sha256": transition.before_sha256,
                "candidate_sha256": transition.candidate_sha256,
                "returned_sha256": transition.returned_sha256,
                "repeated_sha256": transition.repeated_sha256,
                "back_match": transition.back_match,
                "forward_repeat_match": transition.forward_repeat_match,
                "back_difference": asdict(transition.back_difference),
                "forward_repeat_difference": asdict(
                    transition.forward_repeat_difference
                ),
            },
        )

        return capture, transition

    def advance_once(self) -> Capture:

        self._check_for_end()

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
        metadata = self.reader.read_metadata()

        return self.store.save(
            raw_viewport=raw,
            content_image=after,
            reason="changed_and_stable; sequence_unverified",
            footer=metadata.raw.get("footer"),
            metadata=metadata,
        )
