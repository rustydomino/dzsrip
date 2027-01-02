import hashlib
import json
import shutil
from pathlib import Path

import pytest
from PIL import Image

from dzsrip.analysis import (
    AnalysisSourceError,
    load_analysis_source,
)


STARTED_UTC = "2026-01-01T00:00:00+00:00"
CAPTURE_UTC = "2026-01-01T00:00:30+00:00"
FINISHED_UTC = "2026-01-01T00:01:00+00:00"
RUN_ID = "550e8400-e29b-41d4-a716-446655440000"


def _write_capture(
    tmp_path: Path,
    *,
    count=3,
    stop_reason="requested_count_reached",
    status="completed",
    duplicate_hashes=False,
    warning=False,
    run_id=RUN_ID,
):
    (tmp_path / "raw").mkdir()
    (tmp_path / "content").mkdir()
    records = []

    for index in range(1, count + 1):
        color = "white" if duplicate_hashes or index % 2 else "black"
        for directory in ("raw", "content"):
            Image.new("RGB", (20, 30), color).save(
                tmp_path / directory / f"{index:06d}.png"
            )

        content_path = tmp_path / "content" / f"{index:06d}.png"
        metadata = None
        if warning:
            metadata = {"progress_percent": 50 - index}

        record = {
            "index": index,
            "timestamp_utc": CAPTURE_UTC,
            "raw_viewport": f"raw/{index:06d}.png",
            "content_image": f"content/{index:06d}.png",
            "content_sha256": hashlib.sha256(
                content_path.read_bytes()
            ).hexdigest(),
        }
        if metadata is not None:
            record["metadata"] = metadata
        records.append(record)

    (tmp_path / "manifest.jsonl").write_text(
        "".join(json.dumps(record) + "\n" for record in records),
        encoding="utf-8",
    )

    requested_count = count
    if stop_reason == "end_of_document":
        requested_count = count + 1
    if status != "completed":
        requested_count = count + 1

    (tmp_path / "run.json").write_text(
        json.dumps({
            "run_id": run_id,
            "run_status": status,
            "stop_reason": stop_reason,
            "screens_saved": count,
            "requested_count": requested_count,
            "capture_mode": "fast",
            "reader": "kindle",
            "started_utc": STARTED_UTC,
            "finished_utc": FINISHED_UTC,
        }),
        encoding="utf-8",
    )


def _artifact_snapshot(run_dir):
    return {
        path.relative_to(run_dir): path.read_bytes()
        for path in run_dir.rglob("*")
        if path.is_file()
    }


@pytest.mark.parametrize(
    "stop_reason, expected_end",
    [
        ("requested_count_reached", False),
        ("end_of_document", True),
    ],
)
def test_load_valid_completed_capture(tmp_path, stop_reason, expected_end):
    _write_capture(tmp_path, stop_reason=stop_reason)

    source = load_analysis_source(tmp_path)

    assert source.session_completed is True
    assert source.run_id == RUN_ID
    assert source.end_of_document_reached is expected_end
    assert source.stop_reason == stop_reason
    assert source.requested_count == (3 if not expected_end else 4)
    assert source.reader == "kindle"
    assert source.capture_mode == "fast"
    assert [screen.capture_index for screen in source.screens] == [1, 2, 3]


def test_rejects_invalid_capture(tmp_path):
    _write_capture(tmp_path)
    (tmp_path / "manifest.jsonl").write_text("not json\n", encoding="utf-8")

    with pytest.raises(AnalysisSourceError, match="capture run is invalid"):
        load_analysis_source(tmp_path)


def test_rejects_incomplete_capture_session(tmp_path):
    _write_capture(
        tmp_path,
        status="stopped",
        stop_reason="capture_error",
    )

    with pytest.raises(
        AnalysisSourceError,
        match="capture run is not a completed analysis session",
    ):
        load_analysis_source(tmp_path)


@pytest.mark.parametrize("scenario", ["missing", "corrupt", "hash_mismatch"])
def test_rejects_missing_corrupt_or_mismatched_content(tmp_path, scenario):
    _write_capture(tmp_path)
    content_path = tmp_path / "content" / "000002.png"

    if scenario == "missing":
        content_path.unlink()
    elif scenario == "corrupt":
        content_path.write_bytes(b"not a PNG")
    else:
        Image.new("RGB", (20, 30), "blue").save(content_path)

    with pytest.raises(AnalysisSourceError, match="capture run is invalid"):
        load_analysis_source(tmp_path)


def test_preserves_manifest_order_and_dimensions(tmp_path):
    _write_capture(tmp_path)
    source = load_analysis_source(tmp_path)

    assert [screen.capture_index for screen in source.screens] == [1, 2, 3]
    assert all(screen.width == 20 for screen in source.screens)
    assert all(screen.height == 30 for screen in source.screens)
    assert all(screen.content_path.is_absolute() for screen in source.screens)


def test_preserves_duplicate_content_hashes_as_distinct_screens(tmp_path):
    _write_capture(tmp_path, duplicate_hashes=True)

    source = load_analysis_source(tmp_path)

    assert len(source.screens) == 3
    assert len({screen.content_sha256 for screen in source.screens}) == 1
    assert [screen.capture_index for screen in source.screens] == [1, 2, 3]


def test_preserves_validation_warnings(tmp_path):
    _write_capture(tmp_path, count=2, warning=True)

    source = load_analysis_source(tmp_path)

    assert source.warnings == (
        "capture 2: progress_percent decreased from 49.0 to 48.0",
    )


def test_does_not_modify_capture_artifacts(tmp_path):
    _write_capture(tmp_path, warning=True)
    before = _artifact_snapshot(tmp_path)

    load_analysis_source(tmp_path)

    assert _artifact_snapshot(tmp_path) == before


@pytest.mark.parametrize("scenario", ["missing", "malformed", "non-v4"])
def test_rejects_unusable_run_identity_without_repair(tmp_path, scenario):
    _write_capture(tmp_path)
    run_path = tmp_path / "run.json"
    run = json.loads(run_path.read_text())
    if scenario == "missing":
        del run["run_id"]
    else:
        run["run_id"] = (
            "invalid" if scenario == "malformed"
            else "550e8400-e29b-11d4-a716-446655440000"
        )
    run_path.write_text(json.dumps(run))
    before = _artifact_snapshot(tmp_path)

    with pytest.raises(AnalysisSourceError, match="run_id"):
        load_analysis_source(tmp_path)

    assert _artifact_snapshot(tmp_path) == before


def test_independent_runs_have_distinct_screen_identities(tmp_path):
    first_dir = tmp_path / "first"
    second_dir = tmp_path / "second"
    first_dir.mkdir()
    second_dir.mkdir()
    _write_capture(first_dir)
    _write_capture(second_dir, run_id="90d72304-0756-49f7-ab40-26f750498dba")

    first = load_analysis_source(first_dir)
    second = load_analysis_source(second_dir)

    assert first.run_id != second.run_id
    assert [screen.capture_index for screen in first.screens] == [
        screen.capture_index for screen in second.screens
    ]
    assert [screen.content_sha256 for screen in first.screens] == [
        screen.content_sha256 for screen in second.screens
    ]


@pytest.mark.parametrize("operation", ["copy", "move"])
def test_relocation_preserves_identity_and_capture_evidence(tmp_path, operation):
    original = tmp_path / "original"
    original.mkdir()
    _write_capture(original)
    source = load_analysis_source(original)
    before = _artifact_snapshot(original)
    relocated = tmp_path / "relocated"
    if operation == "copy":
        shutil.copytree(original, relocated)
    else:
        shutil.move(original, relocated)

    loaded = load_analysis_source(relocated)

    assert loaded.run_id == source.run_id == RUN_ID
    assert loaded.run_dir == relocated.resolve()
    assert all(
        screen.content_path.is_relative_to(relocated)
        for screen in loaded.screens
    )
    assert [screen.content_sha256 for screen in loaded.screens] == [
        screen.content_sha256 for screen in source.screens
    ]
    assert _artifact_snapshot(relocated) == before
