"""Validated, read-only capture sources for analysis."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from PIL import Image

from dzsrip.capture.validator import validate_manifest


class AnalysisSourceError(ValueError):
    """The capture run cannot be used as an analysis source."""


@dataclass(frozen=True, slots=True)
class SourceScreen:
    """One manifest screen exposed to downstream analysis."""

    capture_index: int
    content_path: Path
    content_sha256: str
    width: int
    height: int


@dataclass(frozen=True, slots=True)
class AnalysisSource:
    """An immutable view of a completed, validated capture run."""

    run_dir: Path
    run_id: str
    screens: tuple[SourceScreen, ...]
    run_status: str
    stop_reason: str
    requested_count: int
    capture_mode: str | None
    reader: str | None
    warnings: tuple[str, ...]
    end_of_document_reached: bool

    @property
    def session_completed(self) -> bool:
        """The capture session completed, without implying whole-book capture."""

        return True


def _read_manifest_records(run_dir: Path) -> list[dict]:
    try:
        text = (run_dir / "manifest.jsonl").read_text(encoding="utf-8")
    except (OSError, UnicodeError) as error:
        raise AnalysisSourceError(
            f"validated run manifest could not be read: {error}"
        ) from error

    records: list[dict] = []
    for line_number, line in enumerate(text.splitlines(), start=1):
        try:
            record = json.loads(line)
        except ValueError as error:
            raise AnalysisSourceError(
                f"validated run manifest line {line_number} could not be parsed"
            ) from error

        if not isinstance(record, dict):
            raise AnalysisSourceError(
                f"validated run manifest line {line_number} is not an object"
            )

        records.append(record)

    return records


def _source_screens(run_dir: Path, records: list[dict]) -> tuple[SourceScreen, ...]:
    screens: list[SourceScreen] = []

    for record in records:
        index = record["index"]
        content_path = (run_dir / record["content_image"]).resolve()

        try:
            with Image.open(content_path) as image:
                width, height = image.size
        except (OSError, ValueError) as error:
            raise AnalysisSourceError(
                f"validated content image could not be read for capture {index}: "
                f"{error}"
            ) from error

        screens.append(
            SourceScreen(
                capture_index=index,
                content_path=content_path,
                content_sha256=record["content_sha256"],
                width=width,
                height=height,
            )
        )

    return tuple(screens)


def load_analysis_source(run_dir: str | Path) -> AnalysisSource:
    """Load a completed capture run without changing its evidence.

    Full image checks are always enabled. Verification checks follow the
    capture provenance recorded in ``run.json`` unless the validator reports
    an invalid run before that selection can be made.
    """

    resolved_run_dir = Path(run_dir).resolve()
    report = validate_manifest(
        resolved_run_dir,
        check_images=True,
        check_verification=None,
    )

    if not report["valid"]:
        errors = report["errors"]
        raise AnalysisSourceError(
            "capture run is invalid: " + "; ".join(errors)
        )

    if (
        report["run_status"] != "completed"
        or report["stop_reason"]
        not in ("requested_count_reached", "end_of_document")
        or report["session_completed"] is not True
    ):
        raise AnalysisSourceError(
            "capture run is not a completed analysis session"
        )

    requested_count = report["requested_count"]
    if type(requested_count) is not int:
        raise AnalysisSourceError(
            "validated capture run has no usable requested_count"
        )

    run_status = report["run_status"]
    stop_reason = report["stop_reason"]
    if not isinstance(run_status, str) or not isinstance(stop_reason, str):
        raise AnalysisSourceError(
            "validated capture run has incomplete outcome provenance"
        )

    run_id = report["run_id"]
    if not isinstance(run_id, str):
        raise AnalysisSourceError("validated capture run has no usable run_id")

    records = _read_manifest_records(resolved_run_dir)
    return AnalysisSource(
        run_dir=resolved_run_dir,
        run_id=run_id,
        screens=_source_screens(resolved_run_dir, records),
        run_status=run_status,
        stop_reason=stop_reason,
        requested_count=requested_count,
        capture_mode=(
            report["capture_mode"]
            if isinstance(report["capture_mode"], str)
            else None
        ),
        reader=(
            report["reader"]
            if isinstance(report["reader"], str)
            else None
        ),
        warnings=tuple(report["warnings"]),
        end_of_document_reached=report["end_of_document_reached"] is True,
    )
