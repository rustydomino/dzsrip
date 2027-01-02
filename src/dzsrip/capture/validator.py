import json
import re
import statistics
from datetime import datetime, timedelta
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from uuid import UUID

from PIL import Image
from .pixels import PixelDifference, pixel_difference_is_equivalent

def _check_capture_images(
    run_dir: Path,
    record: dict,
    index: int,
    errors: list[str],
) -> dict[str, tuple[int, int]]:
    dimensions: dict[str, tuple[int, int]] = {}
    for field, directory in (
        ("raw_viewport", "raw"),
        ("content_image", "content"),
    ):
        relative = f"{directory}/{index:06d}.png"

        if record.get(field) != relative:
            errors.append(f"capture {index}: invalid {field} path")
            continue

        try:
            data = (run_dir / relative).read_bytes()
        except OSError as error:
            errors.append(f"{relative}: cannot read image: {error}")
            continue

        if field == "content_image":
            if sha256(data).hexdigest() != record.get("content_sha256"):
                errors.append(f"{relative}: SHA-256 mismatch")

        try:
            with Image.open(BytesIO(data)) as image:
                if image.format != "PNG":
                    raise ValueError("expected PNG format")
                image.verify()

            with Image.open(BytesIO(data)) as image:
                image.load()
                dimensions[directory] = image.size

        except (
            OSError,
            ValueError,
            SyntaxError,
            Image.DecompressionBombError,
        ) as error:
            errors.append(f"{relative}: invalid PNG: {error}")

    return dimensions

def _check_orphaned_images(
    run_dir: Path,
    record_count: int,
    errors: list[str],
) -> None:
    expected = {
        f"{index:06d}.png"
        for index in range(1, record_count + 1)
    }

    for directory in ("raw", "content"):
        try:
            actual = {
                path.name
                for path in (run_dir / directory).iterdir()
                if path.suffix.lower() == ".png"
            }
        except OSError as error:
            errors.append(f"{directory}/: cannot list images: {error}")
            continue

        for name in sorted(actual - expected):
            errors.append(f"{directory}/{name}: orphaned image")

def _check_pixel_difference(
    verification: dict,
    field: str,
    index: int,
    errors: list[str],
    expected_total: int | None = None,
) -> PixelDifference | None:
    prefix = f"capture {index}: {field}"
    metrics = verification.get(field)

    if not isinstance(metrics, dict):
        errors.append(f"{prefix}: missing or invalid metrics")
        return None

    different = metrics.get("different_pixels")
    total = metrics.get("total_pixels")
    delta = metrics.get("max_channel_delta")

    if any(type(value) is not int for value in (different, total, delta)):
        errors.append(f"{prefix}: metrics must be integers")
        return None

    if not (total > 0 and 0 <= different <= total and 0 <= delta <= 255):
        errors.append(f"{prefix}: metrics out of range")
        return None

    if (different == 0) != (delta == 0):
        errors.append(f"{prefix}: inconsistent pixel count and channel delta")
        return None

    hash_fields = {
        "back_difference": ("before_sha256", "returned_sha256"),
        "forward_repeat_difference": (
            "candidate_sha256",
            "repeated_sha256",
        ),
    }

    first_field, second_field = hash_fields[field]
    first_hash = verification.get(first_field)
    second_hash = verification.get(second_field)

    if (
        isinstance(first_hash, str)
        and re.fullmatch(r"[0-9a-f]{64}", first_hash) is not None
        and first_hash == second_hash
        and different != 0
    ):
        errors.append(f"{prefix}: identical hashes but different pixels")

    difference = PixelDifference(
        different_pixels=different,
        total_pixels=total,
        max_channel_delta=delta,
    )

    if not pixel_difference_is_equivalent(difference):
        errors.append(f"{prefix}: exceeds visual-equivalence tolerance")

    if expected_total is not None and total != expected_total:
        errors.append(
            f"{prefix}: total_pixels is {total}, "
            f"expected {expected_total} from image dimensions"
        )

    return difference

def _check_verification(
    record: dict,
    index: int,
    previous_hash: str | None,
    errors: list[str],
    expected_total: int | None = None,
) -> list[PixelDifference]:
    content_hash = record.get("content_sha256")

    if not isinstance(content_hash, str) or re.fullmatch(
        r"[0-9a-f]{64}", content_hash
    ) is None:
        errors.append(f"capture {index}: invalid content_sha256")

    if index == 1:
        return []

    verification = record.get("verification")

    if (
        record.get("reason") != "round_trip_verified"
        or not isinstance(verification, dict)
    ):
        errors.append(f"capture {index}: missing round-trip verification")
        return []

    for field in (
        "before_sha256",
        "candidate_sha256",
        "returned_sha256",
        "repeated_sha256",
    ):
        value = verification.get(field)
        if not isinstance(value, str) or re.fullmatch(
            r"[0-9a-f]{64}", value
        ) is None:
            errors.append(f"capture {index}: invalid {field}")

    if verification.get("before_sha256") != previous_hash:
        errors.append(f"capture {index}: broken preceding hash link")

    if verification.get("repeated_sha256") != content_hash:
        errors.append(
            f"capture {index}: saved content hash differs from repeated hash"
        )

    for field in ("back_match", "forward_repeat_match"):
        if verification.get(field) is not True:
            errors.append(f"capture {index}: {field} is not true")

    differences: list[PixelDifference] = []

    for field in ("back_difference", "forward_repeat_difference"):
        difference = _check_pixel_difference(
            verification, field, index, errors, expected_total
        )
        if difference is not None:
            differences.append(difference)

    return differences

def _session_outcome(
    run: dict,
) -> tuple[bool | None, bool | None]:
    if "stop_reason" not in run:
        return None, None

    status = run.get("run_status")
    reason = run["stop_reason"]

    valid_outcomes = (
        ("running", None),
        ("completed", "requested_count_reached"),
        ("completed", "end_of_document"),
        ("stopped", "round_trip_mismatch"),
        ("stopped", "unconfirmed_end"),
        ("stopped", "no_visual_change"),
        ("stopped", "unstable_screen"),
        ("stopped", "capture_error"),
        ("interrupted", "user_interrupt"),
        ("failed", "unexpected_error"),
    )

    if not any(
        status == valid_status and reason == valid_reason
        for valid_status, valid_reason in valid_outcomes
    ):
        return None, None

    return (
        status == "completed",
        status == "completed" and reason == "end_of_document",
    )

def _check_run_status(
    run: dict,
    errors: list[str],
) -> None:
    allowed_reasons = {
        "running": (None,),
        "completed": (
            "requested_count_reached",
            "end_of_document",
        ),
        "stopped": (
            "round_trip_mismatch",
            "unconfirmed_end",
            "no_visual_change",
            "unstable_screen",
            "capture_error",
        ),
        "interrupted": ("user_interrupt",),
        "failed": ("unexpected_error",),
    }

    status = run.get("run_status")

    if not isinstance(status, str) or status not in allowed_reasons:
        errors.append("run.json: invalid run_status")
        return

    if "stop_reason" not in run:
        errors.append("run.json: missing stop_reason")
        return

    if run["stop_reason"] not in allowed_reasons[status]:
        errors.append(
            f"run.json: invalid stop_reason for run_status {status!r}"
        )

def _parse_utc_timestamp(
    run: dict,
    field: str,
    errors: list[str],
    *,
    required: bool,
) -> datetime | None:
    if field not in run:
        if required:
            errors.append(f"run.json: missing {field}")
        return None

    value = run[field]
    if not isinstance(value, str):
        errors.append(f"run.json: invalid {field}")
        return None

    try:
        timestamp = datetime.fromisoformat(value)
    except ValueError:
        errors.append(f"run.json: invalid {field}")
        return None

    if timestamp.tzinfo is None or timestamp.utcoffset() != timedelta(0):
        errors.append(f"run.json: {field} must be UTC")
        return None

    return timestamp


def _check_run_timestamps(
    run: dict,
    errors: list[str],
) -> tuple[datetime | None, datetime | None]:
    started = _parse_utc_timestamp(
        run, "started_utc", errors, required=True
    )

    status = run.get("run_status")

    if status == "running":
        if "finished_utc" in run:
            errors.append(
                "run.json: running run must not have finished_utc"
            )
        return started, None

    if status not in ("completed", "stopped", "interrupted", "failed"):
        return started, None

    finished = _parse_utc_timestamp(
        run, "finished_utc", errors, required=True
    )

    if started is not None and finished is not None and finished < started:
        errors.append("run.json: finished_utc precedes started_utc")
        return None, None

    return started, finished

def _parse_manifest_timestamp(
    record: dict,
    line_number: int,
    errors: list[str],
) -> datetime | None:
    if "timestamp_utc" not in record:
        errors.append(
            f"manifest line {line_number}: missing timestamp_utc"
        )
        return None

    value = record["timestamp_utc"]

    if not isinstance(value, str):
        errors.append(
            f"manifest line {line_number}: invalid timestamp_utc"
        )
        return None

    try:
        timestamp = datetime.fromisoformat(value)
    except ValueError:
        errors.append(
            f"manifest line {line_number}: invalid timestamp_utc"
        )
        return None

    if timestamp.tzinfo is None or timestamp.utcoffset() != timedelta(0):
        errors.append(
            f"manifest line {line_number}: timestamp_utc must be UTC"
        )
        return None

    return timestamp

def _check_requested_count(
    run: dict,
    errors: list[str],
) -> None:
    requested = run.get("requested_count")
    saved = run.get("screens_saved")

    if type(requested) is not int or requested < 1:
        errors.append("run.json: invalid requested_count")
        return

    if type(saved) is not int or saved < 0:
        return

    if saved > requested:
        errors.append(
            "run.json: screens_saved exceeds requested_count"
        )
        return

    if run.get("run_status") == "completed":
        reason = run.get("stop_reason")

        if reason == "requested_count_reached":
            if saved != requested:
                errors.append(
                    "run.json: requested count not reached"
                )

        elif reason == "end_of_document":
            if not (0 < saved < requested):
                errors.append(
                    "run.json: inconsistent end-of-document count"
                )

def _check_run_id(run: dict, errors: list[str]) -> str | None:
    if "run_id" not in run:
        errors.append("run.json: missing run_id")
        return None

    value = run["run_id"]
    if isinstance(value, str):
        try:
            parsed = UUID(value)
        except ValueError:
            pass
        else:
            if parsed.version == 4 and str(parsed) == value:
                return value

    errors.append("run.json: invalid run_id (expected canonical UUIDv4)")
    return None


def _check_capture_provenance(
    run: dict,
    errors: list[str],
) -> None:
    if "capture_mode" in run:
        mode = run["capture_mode"]

        if mode not in ("fast", "verified"):
            errors.append("run.json: invalid capture_mode")

    if "reader" in run:
        reader = run["reader"]

        if not isinstance(reader, str) or not reader.strip():
            errors.append("run.json: invalid reader")

def _reader_progress_percent(
    record: dict,
    index: int,
    warnings: list[str],
) -> float | None:
    metadata = record.get("metadata")

    if not isinstance(metadata, dict):
        return None

    if "progress_percent" not in metadata:
        return None

    progress = metadata["progress_percent"]

    if progress is None:
        return None

    if type(progress) not in (int, float):
        warnings.append(
            f"capture {index}: invalid progress_percent {progress!r}"
        )
        return None

    if not 0 <= progress <= 100:
        warnings.append(
            f"capture {index}: invalid progress_percent {progress!r}"
        )
        return None

    return float(progress)

def _verification_summary(
    differences: list[PixelDifference],
) -> dict:
    exact_count = 0
    within_tolerance_count = 0
    outside_tolerance_count = 0

    for difference in differences:
        if difference.different_pixels == 0:
            exact_count += 1
        elif pixel_difference_is_equivalent(difference):
            within_tolerance_count += 1
        else:
            outside_tolerance_count += 1

    return {
        "comparison_count": len(differences),
        "exact_count": exact_count,
        "within_tolerance_count": within_tolerance_count,
        "outside_tolerance_count": outside_tolerance_count,
        "max_different_pixels": max(
            (d.different_pixels for d in differences),
            default=None,
        ),
        "max_channel_delta": max(
            (d.max_channel_delta for d in differences),
            default=None,
        ),
    }

def validate_manifest(
    run_dir: str | Path,
    *,
    check_images: bool = False,
    check_verification: bool | None = None,
) -> dict[str, object]:
    run_dir = Path(run_dir)
    errors: list[str] = []
    warnings: list[str] = []
    record_count = 0
    screens_saved = None
    run_id = None
    run_status = None
    stop_reason = None
    requested_count = None
    capture_mode = None
    reader = None
    session_completed = None
    end_of_document_reached = None
    run_duration_seconds = None
    capture_span_seconds = None
    inter_capture_count = 0
    inter_capture_min_seconds = None
    inter_capture_max_seconds = None
    inter_capture_mean_seconds = None
    inter_capture_median_seconds = None
    previous_hash = None
    previous_capture_timestamp: datetime | None = None
    first_content_hash_index: dict[str, int] = {}
    previous_progress_percent: float | None = None
    capture_timestamps: list[tuple[int, datetime]] = []
    baseline_dimensions: dict[str, tuple[int, int]] = {}
    verification_differences: list[PixelDifference] = []

    run = None

    try:
        loaded_run = json.loads(
            (run_dir / "run.json").read_text(encoding="utf-8")
        )
    except (OSError, ValueError) as error:
        errors.append(f"cannot read run status: {error}")
    else:
        if not isinstance(loaded_run, dict):
            errors.append("run.json: expected an object")
        else:
            run = loaded_run

    if check_verification is None:
        check_verification = False

        if run is not None:
            if "capture_mode" not in run:
                warnings.append(
                    "run.json: capture_mode missing; "
                    "automatic verification checks disabled"
                )
            else:
                check_verification = (
                    run["capture_mode"] == "verified"
                )

    try:
        text = (run_dir / "manifest.jsonl").read_text(encoding="utf-8")
    except (OSError, UnicodeError) as error:
        errors.append(f"cannot read manifest: {error}")
    else:
        manifest_structure_valid = True
        for line_number, line in enumerate(text.splitlines(), start=1):
            try:
                record = json.loads(line)
            except ValueError:
                manifest_structure_valid = False
                errors.append(f"manifest line {line_number}: invalid JSON")
                continue

            if not isinstance(record, dict):
                manifest_structure_valid = False
                errors.append(
                    f"manifest line {line_number}: expected an object"
                )
                continue

            capture_timestamp = _parse_manifest_timestamp(
                record,
                line_number,
                errors,
            )

            if capture_timestamp is not None:
                if (
                    previous_capture_timestamp is not None
                    and capture_timestamp < previous_capture_timestamp
                ):
                    errors.append(
                        f"manifest line {line_number}: "
                        "timestamp_utc precedes previous capture"
                    )

                previous_capture_timestamp = capture_timestamp
                capture_timestamps.append(
                    (line_number, capture_timestamp)
                )


            record_count += 1
            index = record.get("index")
            if type(index) is not int or index != line_number:
                manifest_structure_valid = False
                errors.append(
                    f"manifest line {line_number}: expected index "
                    f"{line_number}, got {index!r}"
                )
            else:
                progress = _reader_progress_percent(
                    record,
                    index,
                    warnings,
                )

                if progress is not None:
                    if (
                        previous_progress_percent is not None
                        and progress < previous_progress_percent
                    ):
                        warnings.append(
                            f"capture {index}: progress_percent decreased "
                            f"from {previous_progress_percent} to {progress}"
                        )

                    previous_progress_percent = progress

                content_hash = record.get("content_sha256")

                if isinstance(content_hash, str):
                    first_index = first_content_hash_index.get(content_hash)

                    if first_index is not None:
                        warnings.append(
                            f"capture {index}: content_sha256 duplicates "
                            f"capture {first_index}"
                        )
                    else:
                        first_content_hash_index[content_hash] = index

                if check_images:
                    dimensions = _check_capture_images(
                        run_dir, record, index, errors
                    )

                    for directory, size in dimensions.items():
                        baseline = baseline_dimensions.setdefault(
                            directory, size
                        )

                        if size != baseline:
                            errors.append(
                                f"{directory}/{index:06d}.png: "
                                f"dimensions changed from "
                                f"{baseline} to {size}"
                            )

                if check_verification:
                    expected_total = None
                    content_size = baseline_dimensions.get("content")

                    if content_size is not None:
                        width, height = content_size
                        expected_total = width * height

                    verification_differences.extend(
                        _check_verification(
                            record, index, previous_hash, errors,
                            expected_total=expected_total,
                        )
                    )

            previous_hash = record.get("content_sha256")

        if check_images and manifest_structure_valid:
            _check_orphaned_images(run_dir, record_count, errors)

    if capture_timestamps and len(capture_timestamps) == record_count:
        timestamps = [
            timestamp
            for _, timestamp in capture_timestamps
        ]

        if all(
            current >= previous
            for previous, current in zip(
                timestamps,
                timestamps[1:],
            )
        ):
            capture_span_seconds = (
                timestamps[-1] - timestamps[0]
            ).total_seconds()

            gaps = [
                (current - previous).total_seconds()
                for previous, current in zip(
                    timestamps,
                    timestamps[1:],
                )
            ]

            inter_capture_count = len(gaps)

            if gaps:
                inter_capture_min_seconds = min(gaps)
                inter_capture_max_seconds = max(gaps)
                inter_capture_mean_seconds = statistics.fmean(gaps)
                inter_capture_median_seconds = statistics.median(gaps)

    if run is not None:
        run_id = _check_run_id(run, errors)
        screens_saved = run.get("screens_saved")
        run_status = run.get("run_status")
        stop_reason = run.get("stop_reason")
        requested_count = run.get("requested_count")
        capture_mode = run.get("capture_mode")
        reader = run.get("reader")
        session_completed, end_of_document_reached = _session_outcome(run)

        _check_run_status(run, errors)
        _check_requested_count(run, errors)
        _check_capture_provenance(run, errors)
        run_started, run_finished = _check_run_timestamps(
            run,
            errors,
        )

        if run_started is not None and run_finished is not None:
            run_duration_seconds = (
                run_finished - run_started
            ).total_seconds()

        for line_number, capture_timestamp in capture_timestamps:
            if (
                run_started is not None
                and capture_timestamp < run_started
            ):
                errors.append(
                    f"manifest line {line_number}: "
                    "timestamp_utc precedes run start"
                )

            if (
                run_finished is not None
                and capture_timestamp > run_finished
            ):
                errors.append(
                    f"manifest line {line_number}: "
                    "timestamp_utc follows run finish"
                )

        if type(screens_saved) is not int or screens_saved < 0:
            errors.append("run.json: invalid screens_saved")
        elif screens_saved != record_count:
            errors.append(
                f"run.json: screens_saved is {screens_saved}, "
                f"but manifest contains {record_count} records"
            )

    return {
        "valid": not errors,
        "run_id": run_id,
        "run_status": run_status,
        "stop_reason": stop_reason,
        "requested_count": requested_count,
        "capture_mode": capture_mode,
        "reader": reader,
        "session_completed": session_completed,
        "end_of_document_reached": end_of_document_reached,
        "screens_saved": screens_saved,
        "manifest_records": record_count,
        "image_checks_enabled": check_images,
        "verification_checks_enabled": check_verification,
        "timing": {
            "run_duration_seconds": run_duration_seconds,
            "capture_span_seconds": capture_span_seconds,
            "inter_capture_count": inter_capture_count,
            "inter_capture_min_seconds": inter_capture_min_seconds,
            "inter_capture_max_seconds": inter_capture_max_seconds,
            "inter_capture_mean_seconds": inter_capture_mean_seconds,
            "inter_capture_median_seconds": inter_capture_median_seconds,
        },
        "verification": (
            _verification_summary(verification_differences)
            if check_verification
            else None
        ),
        "warnings": warnings,
        "errors": errors,
    }
