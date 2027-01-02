import json

import pytest

from dzsrip.capture.validator import validate_manifest

STARTED_UTC = "2026-01-01T00:00:00+00:00"
CAPTURE_UTC = "2026-01-01T00:00:30+00:00"
FINISHED_UTC = "2026-01-01T00:01:00+00:00"
RUN_ID = "550e8400-e29b-41d4-a716-446655440000"

def _manifest_line(index, timestamp=CAPTURE_UTC):
    return json.dumps({
        "index": index,
        "timestamp_utc": timestamp,
    }) + "\n"

def _write_run_fixture(tmp_path, saved, status="completed"):
    reasons = {
        "completed": "requested_count_reached",
        "interrupted": "user_interrupt",
        "stopped": "capture_error",
    }

    (tmp_path / "run.json").write_text(
        json.dumps({
            "run_id": RUN_ID,
            "run_status": status,
            "stop_reason": reasons[status],
            "screens_saved": saved,
            "requested_count": (
                saved if status == "completed" else saved + 1
            ),
            "started_utc": STARTED_UTC,
            "finished_utc": FINISHED_UTC,
        }),
        encoding="utf-8",
    )


@pytest.mark.parametrize(
    "manifest, saved, status, expected_error",
    [
        (_manifest_line(1) + _manifest_line(2), 2, "completed", None),
        (_manifest_line(1), 1, "interrupted", None),
        (_manifest_line(1) + _manifest_line(3), 2, "completed", "expected index 2"),
        (_manifest_line(True), 1, "completed", "expected index 1"),
        ("not json\n", 1, "completed", "invalid JSON"),
        (_manifest_line(1), 2, "completed", "screens_saved is 2"),
        (None, 1, "completed", "cannot read manifest"),
    ],
)
def test_validate_manifest(tmp_path, manifest, saved, status, expected_error):
    if manifest is not None:
        (tmp_path / "manifest.jsonl").write_text(
            manifest, encoding="utf-8"
        )

    _write_run_fixture(tmp_path, saved, status=status)

    report = validate_manifest(tmp_path)

    assert report["valid"] is (expected_error is None)
    assert report["run_status"] == status

    if expected_error is None:
        assert report["manifest_records"] == saved
        assert report["errors"] == []
    else:
        assert any(
            expected_error in error for error in report["errors"]
        )

@pytest.mark.parametrize(
    "scenario, expected_error",
    [
        ("valid", None),
        ("missing_raw", "raw/000001.png: cannot read image"),
        ("missing_content", "content/000001.png: cannot read image"),
        ("changed_content", "content/000001.png: SHA-256 mismatch"),
        ("corrupt_raw", "raw/000001.png: invalid PNG"),
        ("corrupt_content", "content/000001.png: invalid PNG"),
        ("wrong_format", "raw/000001.png: invalid PNG"),
        ("wrong_path", "invalid content_image path"),
    ],
)
def test_validate_capture_images(tmp_path, scenario, expected_error):
    from hashlib import sha256

    from PIL import Image

    raw = tmp_path / "raw" / "000001.png"
    content = tmp_path / "content" / "000001.png"

    for path in (raw, content):
        path.parent.mkdir()
        Image.new("RGB", (10, 10), "white").save(path)

    if scenario == "corrupt_content":
        content.write_bytes(b"not a PNG")

    record = {
        "index": 1,
        "timestamp_utc": CAPTURE_UTC,
        "raw_viewport": "raw/000001.png",
        "content_image": "content/000001.png",
        "content_sha256": sha256(content.read_bytes()).hexdigest(),
    }

    if scenario == "missing_raw":
        raw.unlink()
    elif scenario == "missing_content":
        content.unlink()
    elif scenario == "changed_content":
        Image.new("RGB", (10, 10), "black").save(content)
    elif scenario == "corrupt_raw":
        raw.write_bytes(b"not a PNG")
    elif scenario == "wrong_format":
        Image.new("RGB", (10, 10), "white").save(raw, format="JPEG")
    elif scenario == "wrong_path":
        record["content_image"] = "../unrelated.png"

    (tmp_path / "manifest.jsonl").write_text(
        json.dumps(record) + "\n",
        encoding="utf-8",
    )

    _write_run_fixture(tmp_path, 1)

    report = validate_manifest(tmp_path, check_images=True)

    assert report["valid"] is (expected_error is None)
    assert report["image_checks_enabled"] is True

    if expected_error is not None:
        assert any(
            expected_error in error for error in report["errors"]
        )
    else:
        assert report["errors"] == []

    assert validate_manifest(tmp_path)["valid"] is True

@pytest.mark.parametrize(
    "scenario, expected_error",
    [
        ("valid", None),
        ("tolerated_difference", None),
        ("different_hashes_same_pixels", None),
        ("contradictory_back_hashes", "identical hashes but different pixels"),
        ("contradictory_forward_hashes", "identical hashes but different pixels"),
        ("missing_verification", "missing round-trip verification"),
        ("wrong_reason", "missing round-trip verification"),
        ("broken_link", "broken preceding hash link"),
        ("saved_mismatch", "saved content hash differs"),
        ("invalid_candidate", "invalid candidate_sha256"),
        ("back_failure", "back_match is not true"),
        ("forward_failure", "forward_repeat_match is not true"),
        ("invalid_initial_hash", "invalid content_sha256"),
    ],
)
def test_validate_verification_chain(tmp_path, scenario, expected_error):
    first = {
        "index": 1,
        "timestamp_utc": CAPTURE_UTC,
        "reason": "initial manual position",
        "content_sha256": "a" * 64,
    }

    verification = {
        "before_sha256": "a" * 64,
        "candidate_sha256": "b" * 64,
        "returned_sha256": "a" * 64,
        "repeated_sha256": "b" * 64,
        "back_match": True,
        "forward_repeat_match": True,
        "back_difference": {
            "different_pixels": 0,
            "total_pixels": 100,
            "max_channel_delta": 0,
        },
        "forward_repeat_difference": {
            "different_pixels": 0,
            "total_pixels": 100,
            "max_channel_delta": 0,
        },
    }

    second = {
        "index": 2,
        "timestamp_utc": CAPTURE_UTC,
        "reason": "round_trip_verified",
        "content_sha256": "b" * 64,
        "verification": verification,
    }

    if scenario == "tolerated_difference":
        verification["returned_sha256"] = "c" * 64
        verification["candidate_sha256"] = "d" * 64
        for field in ("back_difference", "forward_repeat_difference"):
            verification[field]["different_pixels"] = 10
            verification[field]["max_channel_delta"] = 64
    elif scenario == "different_hashes_same_pixels":
        verification["returned_sha256"] = "c" * 64
        verification["candidate_sha256"] = "d" * 64

    elif scenario == "contradictory_back_hashes":
        verification["back_difference"]["different_pixels"] = 1
        verification["back_difference"]["max_channel_delta"] = 1

    elif scenario == "contradictory_forward_hashes":
        verification["forward_repeat_difference"]["different_pixels"] = 1
        verification["forward_repeat_difference"]["max_channel_delta"] = 1
    elif scenario == "missing_verification":
        del second["verification"]
    elif scenario == "wrong_reason":
        second["reason"] = "page_advanced"
    elif scenario == "broken_link":
        verification["before_sha256"] = "c" * 64
    elif scenario == "saved_mismatch":
        second["content_sha256"] = "c" * 64
    elif scenario == "invalid_candidate":
        verification["candidate_sha256"] = "invalid"
    elif scenario == "back_failure":
        verification["back_match"] = False
    elif scenario == "forward_failure":
        verification["forward_repeat_match"] = False
    elif scenario == "invalid_initial_hash":
        first["content_sha256"] = "invalid"

    (tmp_path / "manifest.jsonl").write_text(
        json.dumps(first) + "\n" + json.dumps(second) + "\n",
        encoding="utf-8",
    )

    _write_run_fixture(tmp_path, 2)

    report = validate_manifest(tmp_path, check_verification=True)

    assert report["valid"] is (expected_error is None)
    assert report["verification_checks_enabled"] is True

    if expected_error is None:
        assert report["errors"] == []
    else:
        assert any(
            expected_error in error for error in report["errors"]
        )

    assert validate_manifest(tmp_path)["valid"] is True

@pytest.mark.parametrize(
    "field",
    ["back_difference", "forward_repeat_difference"],
)
@pytest.mark.parametrize(
    "metrics, expected_error",
    [
        (None, "missing or invalid metrics"),
        ([], "missing or invalid metrics"),
        ({}, "metrics must be integers"),
        (
            {"different_pixels": True},
            "metrics must be integers",
        ),
        (
            {"different_pixels": 1.5},
            "metrics must be integers",
        ),
        (
            {"total_pixels": 0},
            "metrics out of range",
        ),
        (
            {"different_pixels": -1},
            "metrics out of range",
        ),
        (
            {"different_pixels": 101},
            "metrics out of range",
        ),
        (
            {"max_channel_delta": -1},
            "metrics out of range",
        ),
        (
            {"max_channel_delta": 256},
            "metrics out of range",
        ),
        (
            {"different_pixels": 0, "max_channel_delta": 1},
            "inconsistent pixel count and channel delta",
        ),
        (
            {"different_pixels": 1, "max_channel_delta": 0},
            "inconsistent pixel count and channel delta",
        ),
        (
            {"different_pixels": 11},
            "exceeds visual-equivalence tolerance",
        ),
        (
            {"max_channel_delta": 65},
            "exceeds visual-equivalence tolerance",
        ),
    ],
)
def test_validate_pixel_metrics(
    tmp_path, field, metrics, expected_error
):
    valid_metrics = {
        "different_pixels": 1,
        "total_pixels": 100,
        "max_channel_delta": 1,
    }

    first = {
        "index": 1,
        "timestamp_utc": CAPTURE_UTC,
        "reason": "initial manual position",
        "content_sha256": "a" * 64,
    }

    verification = {
        "before_sha256": "a" * 64,
        "candidate_sha256": "d" * 64,
        "returned_sha256": "c" * 64,
        "repeated_sha256": "b" * 64,
        "back_match": True,
        "forward_repeat_match": True,
        "back_difference": valid_metrics.copy(),
        "forward_repeat_difference": valid_metrics.copy(),
    }

    if metrics is None:
        del verification[field]
    elif isinstance(metrics, dict) and metrics:
        verification[field].update(metrics)
    else:
        verification[field] = metrics

    second = {
        "index": 2,
        "timestamp_utc": CAPTURE_UTC,
        "reason": "round_trip_verified",
        "content_sha256": "b" * 64,
        "verification": verification,
    }

    (tmp_path / "manifest.jsonl").write_text(
        json.dumps(first) + "\n" + json.dumps(second) + "\n",
        encoding="utf-8",
    )

    _write_run_fixture(tmp_path, 2)

    report = validate_manifest(
        tmp_path, check_verification=True
    )

    assert report["valid"] is False
    assert report["errors"] == [
        f"capture 2: {field}: {expected_error}"
    ]

    assert validate_manifest(tmp_path)["valid"] is True

@pytest.mark.parametrize(
    "extra_paths, expected_orphans",
    [
        (["raw/000002.png"], ["raw/000002.png"]),
        (["content/000002.png"], ["content/000002.png"]),
        (
            ["raw/000002.png", "content/000002.png"],
            ["raw/000002.png", "content/000002.png"],
        ),
        (["content/stray.PNG"], ["content/stray.PNG"]),
        (["diagnostics/failure/latest.png"], []),
        (["raw/notes.txt"], []),
    ],
)
def test_validate_orphaned_images(
    tmp_path, extra_paths, expected_orphans
):
    from hashlib import sha256
    from PIL import Image

    for directory in ("raw", "content"):
        folder = tmp_path / directory
        folder.mkdir()
        Image.new("RGB", (10, 10), "white").save(
            folder / "000001.png"
        )

    record = {
        "index": 1,
        "timestamp_utc": CAPTURE_UTC,
        "raw_viewport": "raw/000001.png",
        "content_image": "content/000001.png",
        "content_sha256": sha256(
            (tmp_path / "content/000001.png").read_bytes()
        ).hexdigest(),
    }

    (tmp_path / "manifest.jsonl").write_text(
        json.dumps(record) + "\n",
        encoding="utf-8",
    )

    _write_run_fixture(tmp_path, 1)

    for name in extra_paths:
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"extra file")

    report = validate_manifest(tmp_path, check_images=True)

    assert report["valid"] is (not expected_orphans)
    assert report["errors"] == [
        f"{name}: orphaned image"
        for name in expected_orphans
    ]

    assert validate_manifest(tmp_path)["valid"] is True

    for name in extra_paths:
        assert (tmp_path / name).read_bytes() == b"extra file"

def test_validate_missing_image_directory(tmp_path):
    (tmp_path / "raw").mkdir()

    (tmp_path / "manifest.jsonl").write_text(
        "",
        encoding="utf-8",
    )

    _write_run_fixture(tmp_path, 0, status="stopped")

    report = validate_manifest(tmp_path, check_images=True)

    assert report["valid"] is False
    assert len(report["errors"]) == 1
    assert report["errors"][0].startswith(
        "content/: cannot list images:"
    )

def test_skip_orphan_check_for_corrupt_manifest(tmp_path):
    for directory in ("raw", "content"):
        folder = tmp_path / directory
        folder.mkdir()
        (folder / "000001.png").write_bytes(b"image data")

    (tmp_path / "manifest.jsonl").write_text(
        "invalid json\n",
        encoding="utf-8",
    )

    _write_run_fixture(tmp_path, 0, status="stopped")

    report = validate_manifest(tmp_path, check_images=True)

    assert report["valid"] is False
    assert report["errors"] == [
        "manifest line 1: invalid JSON"
    ]

@pytest.mark.parametrize(
    "raw_size, content_size, changed_directories",
    [
        ((20, 30), (10, 15), []),
        ((21, 30), (10, 15), ["raw"]),
        ((20, 30), (11, 15), ["content"]),
        ((20, 30), (15, 10), ["content"]),
        ((21, 30), (11, 15), ["raw", "content"]),
    ],
)
def test_validate_image_dimensions(
    tmp_path, raw_size, content_size, changed_directories
):
    from hashlib import sha256
    from PIL import Image

    for directory in ("raw", "content"):
        (tmp_path / directory).mkdir()

    records = []

    for index in (1, 2, 3):
        sizes = {
            "raw": (20, 30),
            "content": (10, 15),
        }

        if index == 2:
            sizes = {
                "raw": raw_size,
                "content": content_size,
            }

        for directory, size in sizes.items():
            Image.new("RGB", size, "white").save(
                tmp_path / directory / f"{index:06d}.png"
            )

        content_path = f"content/{index:06d}.png"

        records.append({
            "index": index,
            "timestamp_utc": CAPTURE_UTC,
            "raw_viewport": f"raw/{index:06d}.png",
            "content_image": content_path,
            "content_sha256": sha256(
                (tmp_path / content_path).read_bytes()
            ).hexdigest(),
        })

    (tmp_path / "manifest.jsonl").write_text(
        "".join(json.dumps(record) + "\n" for record in records),
        encoding="utf-8",
    )

    _write_run_fixture(tmp_path, 3)

    report = validate_manifest(tmp_path, check_images=True)

    assert report["valid"] is (not changed_directories)
    assert len(report["errors"]) == len(changed_directories)

    for directory in changed_directories:
        assert any(
            error.startswith(
                f"{directory}/000002.png: dimensions changed"
            )
            for error in report["errors"]
        )

    assert validate_manifest(tmp_path)["valid"] is True

@pytest.mark.parametrize(
    "back_total, forward_total, invalid_fields",
    [
        (150, 150, []),
        (151, 150, ["back_difference"]),
        (150, 149, ["forward_repeat_difference"]),
        (
            151,
            149,
            ["back_difference", "forward_repeat_difference"],
        ),
    ],
)
def test_validate_pixel_totals_against_images(
    tmp_path, back_total, forward_total, invalid_fields
):
    from hashlib import sha256
    from PIL import Image

    for directory in ("raw", "content"):
        (tmp_path / directory).mkdir()

    records = []

    for index, color in ((1, "white"), (2, "black")):
        Image.new("RGB", (20, 30), color).save(
            tmp_path / "raw" / f"{index:06d}.png"
        )

        content_path = f"content/{index:06d}.png"

        Image.new("RGB", (10, 15), color).save(
            tmp_path / content_path
        )

        records.append({
            "index": index,
            "timestamp_utc": CAPTURE_UTC,
            "reason": (
                "initial manual position"
                if index == 1
                else "round_trip_verified"
            ),
            "raw_viewport": f"raw/{index:06d}.png",
            "content_image": content_path,
            "content_sha256": sha256(
                (tmp_path / content_path).read_bytes()
            ).hexdigest(),
        })

    first_hash = records[0]["content_sha256"]
    second_hash = records[1]["content_sha256"]

    records[1]["verification"] = {
        "before_sha256": first_hash,
        "returned_sha256": first_hash,
        "candidate_sha256": second_hash,
        "repeated_sha256": second_hash,
        "back_match": True,
        "forward_repeat_match": True,
        "back_difference": {
            "different_pixels": 0,
            "total_pixels": back_total,
            "max_channel_delta": 0,
        },
        "forward_repeat_difference": {
            "different_pixels": 0,
            "total_pixels": forward_total,
            "max_channel_delta": 0,
        },
    }

    (tmp_path / "manifest.jsonl").write_text(
        "".join(json.dumps(record) + "\n" for record in records),
        encoding="utf-8",
    )

    _write_run_fixture(tmp_path, 2)

    report = validate_manifest(
        tmp_path,
        check_images=True,
        check_verification=True,
    )

    assert report["valid"] is (not invalid_fields)
    assert len(report["errors"]) == len(invalid_fields)

    for field in invalid_fields:
        assert any(
            error.startswith(f"capture 2: {field}: total_pixels")
            for error in report["errors"]
        )

    assert validate_manifest(
        tmp_path, check_images=True
    )["valid"] is True

    assert validate_manifest(
        tmp_path, check_verification=True
    )["valid"] is True


@pytest.mark.parametrize(
    "status_fields, expected_error",
    [
        (
            {"run_status": "running", "stop_reason": None},
            None,
        ),
        (
            {
                "run_status": "completed",
                "stop_reason": "requested_count_reached",
            },
            None,
        ),
        (
            {
                "run_status": "completed",
                "stop_reason": "end_of_document",
            },
            None,
        ),
        *[
            (
                {"run_status": "stopped", "stop_reason": reason},
                None,
            )
            for reason in (
                "round_trip_mismatch",
                "unconfirmed_end",
                "no_visual_change",
                "unstable_screen",
                "capture_error",
            )
        ],
        (
            {
                "run_status": "interrupted",
                "stop_reason": "user_interrupt",
            },
            None,
        ),
        (
            {
                "run_status": "failed",
                "stop_reason": "unexpected_error",
            },
            None,
        ),
        (
            {"run_status": "unknown", "stop_reason": None},
            "invalid run_status",
        ),
        (
            {"run_status": None, "stop_reason": None},
            "invalid run_status",
        ),
        (
            {"run_status": [], "stop_reason": None},
            "invalid run_status",
        ),
        (
            {"stop_reason": None},
            "invalid run_status",
        ),
        (
            {
                "run_status": "completed",
                "stop_reason": "round_trip_mismatch",
            },
            "invalid stop_reason",
        ),
        (
            {"run_status": "stopped", "stop_reason": None},
            "invalid stop_reason",
        ),
        (
            {
                "run_status": "running",
                "stop_reason": "end_of_document",
            },
            "invalid stop_reason",
        ),
        (
            {"run_status": "running"},
            "missing stop_reason",
        ),
        (
            {"run_status": "completed", "stop_reason": []},
            "invalid stop_reason",
        ),
    ],
)
def test_validate_run_status(
    tmp_path, status_fields, expected_error
):
    saved = 0 if status_fields.get("run_status") == "running" else 1

    (tmp_path / "manifest.jsonl").write_text(
        _manifest_line(1) if saved else "",
        encoding="utf-8",
    )

    requested = (
        1 if status_fields.get("stop_reason")
        == "requested_count_reached" else 2
    )

    run = {
        "run_id": RUN_ID,
        "screens_saved": saved,
        "requested_count": requested,
        "started_utc": STARTED_UTC,
        **status_fields,
    }

    if status_fields.get("run_status") != "running":
        run["finished_utc"] = FINISHED_UTC

    (tmp_path / "run.json").write_text(
        json.dumps(run),
        encoding="utf-8",
    )

    report = validate_manifest(tmp_path)

    assert report["valid"] is (expected_error is None)

    if expected_error is None:
        assert report["errors"] == []
    else:
        assert len(report["errors"]) == 1
        assert expected_error in report["errors"][0]

@pytest.mark.parametrize(
    "requested, saved, status, reason, expected_error",
    [
        (10, 10, "completed", "requested_count_reached", None),
        (10, 5, "completed", "end_of_document", None),
        (10, 0, "stopped", "capture_error", None),
        (10, 5, "interrupted", "user_interrupt", None),
        (10, 10, "interrupted", "user_interrupt", None),
        (10, 0, "failed", "unexpected_error", None),
        (10, 0, "running", None, None),
        (None, 1, "completed", "requested_count_reached",
         "invalid requested_count"),
        (True, 1, "completed", "requested_count_reached",
         "invalid requested_count"),
        (0, 0, "stopped", "capture_error",
         "invalid requested_count"),
        (-1, 0, "stopped", "capture_error",
         "invalid requested_count"),
        (1.5, 1, "stopped", "capture_error",
         "invalid requested_count"),
        ("10", 1, "stopped", "capture_error",
         "invalid requested_count"),
        (5, 6, "stopped", "capture_error",
         "screens_saved exceeds requested_count"),
        (10, 5, "completed", "requested_count_reached",
         "requested count not reached"),
        (10, 0, "completed", "end_of_document",
         "inconsistent end-of-document count"),
        (10, 10, "completed", "end_of_document",
         "inconsistent end-of-document count"),
    ],
)

def test_validate_requested_count(
    tmp_path, requested, saved, status, reason, expected_error
):
    (tmp_path / "manifest.jsonl").write_text(
        "".join(
            _manifest_line(index)
            for index in range(1, saved + 1)
        ),
        encoding="utf-8",
    )

    run = {
        "run_id": RUN_ID,
        "run_status": status,
        "stop_reason": reason,
        "screens_saved": saved,
        "started_utc": STARTED_UTC,
    }

    if status != "running":
        run["finished_utc"] = FINISHED_UTC

    if requested is not None:
        run["requested_count"] = requested

    (tmp_path / "run.json").write_text(
        json.dumps(run),
        encoding="utf-8",
    )

    report = validate_manifest(tmp_path)

    assert report["valid"] is (expected_error is None)

    if expected_error is None:
        assert report["errors"] == []
    else:
        assert report["errors"] == [
            f"run.json: {expected_error}"
        ]

@pytest.mark.parametrize(
    "status, reason, started, finished, expected_error",
    [
        (
            "running",
            None,
            STARTED_UTC,
            None,
            None,
        ),
        (
            "completed",
            "requested_count_reached",
            STARTED_UTC,
            FINISHED_UTC,
            None,
        ),
        (
            "completed",
            "requested_count_reached",
            STARTED_UTC,
            STARTED_UTC,
            None,
        ),
        (
            "completed",
            "requested_count_reached",
            "2026-01-01T00:01:00+00:00",
            "2026-01-01T00:00:00+00:00",
            "finished_utc precedes started_utc",
        ),
    ],
)
def test_validate_run_timestamp_order(
    tmp_path,
    status,
    reason,
    started,
    finished,
    expected_error,
):
    saved = 0 if status == "running" else 1

    (tmp_path / "manifest.jsonl").write_text(
        _manifest_line(1, started) if saved else "",
        encoding="utf-8",
    )

    run = {
        "run_id": RUN_ID,
        "run_status": status,
        "stop_reason": reason,
        "screens_saved": saved,
        "requested_count": 1,
        "started_utc": started,
    }

    if finished is not None:
        run["finished_utc"] = finished

    (tmp_path / "run.json").write_text(
        json.dumps(run),
        encoding="utf-8",
    )

    report = validate_manifest(tmp_path)

    assert report["valid"] is (expected_error is None)

    if expected_error is None:
        assert report["errors"] == []
    else:
        assert report["errors"] == [
            f"run.json: {expected_error}"
        ]

@pytest.mark.parametrize(
    "run_changes, expected_error",
    [
        (
            {"started_utc": None},
            "run.json: invalid started_utc",
        ),
        (
            {"started_utc": "not-a-timestamp"},
            "run.json: invalid started_utc",
        ),
        (
            {"started_utc": "2026-01-01T00:00:00"},
            "run.json: started_utc must be UTC",
        ),
        (
            {"started_utc": "2025-12-31T16:00:00-08:00"},
            "run.json: started_utc must be UTC",
        ),
        (
            {"finished_utc": None},
            "run.json: invalid finished_utc",
        ),
        (
            {"finished_utc": "not-a-timestamp"},
            "run.json: invalid finished_utc",
        ),
        (
            {"finished_utc": "2026-01-01T00:01:00"},
            "run.json: finished_utc must be UTC",
        ),
        (
            {"finished_utc": "2025-12-31T16:01:00-08:00"},
            "run.json: finished_utc must be UTC",
        ),
    ],
)
def test_validate_run_timestamp_values(
    tmp_path,
    run_changes,
    expected_error,
):
    (tmp_path / "manifest.jsonl").write_text(
        _manifest_line(1),
        encoding="utf-8",
    )

    run = {
        "run_id": RUN_ID,
        "run_status": "completed",
        "stop_reason": "requested_count_reached",
        "screens_saved": 1,
        "requested_count": 1,
        "started_utc": STARTED_UTC,
        "finished_utc": FINISHED_UTC,
    }

    run.update(run_changes)

    (tmp_path / "run.json").write_text(
        json.dumps(run),
        encoding="utf-8",
    )

    report = validate_manifest(tmp_path)

    assert report["valid"] is False
    assert report["errors"] == [expected_error]

@pytest.mark.parametrize(
    "field, expected_error",
    [
        (
            "started_utc",
            "run.json: missing started_utc",
        ),
        (
            "finished_utc",
            "run.json: missing finished_utc",
        ),
    ],
)
def test_validate_missing_run_timestamps(
    tmp_path,
    field,
    expected_error,
):
    (tmp_path / "manifest.jsonl").write_text(
        _manifest_line(1),
        encoding="utf-8",
    )

    run = {
        "run_id": RUN_ID,
        "run_status": "completed",
        "stop_reason": "requested_count_reached",
        "screens_saved": 1,
        "requested_count": 1,
        "started_utc": STARTED_UTC,
        "finished_utc": FINISHED_UTC,
    }

    del run[field]

    (tmp_path / "run.json").write_text(
        json.dumps(run),
        encoding="utf-8",
    )

    report = validate_manifest(tmp_path)

    assert report["valid"] is False
    assert report["errors"] == [expected_error]


def test_validate_running_run_rejects_finished_timestamp(tmp_path):
    (tmp_path / "manifest.jsonl").write_text("", encoding="utf-8")

    run = {
        "run_id": RUN_ID,
        "run_status": "running",
        "stop_reason": None,
        "screens_saved": 0,
        "requested_count": 1,
        "started_utc": STARTED_UTC,
        "finished_utc": FINISHED_UTC,
    }

    (tmp_path / "run.json").write_text(
        json.dumps(run),
        encoding="utf-8",
    )

    report = validate_manifest(tmp_path)

    assert report["valid"] is False
    assert report["errors"] == [
        "run.json: running run must not have finished_utc"
    ]

def test_validate_run_timestamps_accept_z_suffix(tmp_path):
    (tmp_path / "manifest.jsonl").write_text(
        _manifest_line(1),
        encoding="utf-8",
    )

    run = {
        "run_id": RUN_ID,
        "run_status": "completed",
        "stop_reason": "requested_count_reached",
        "screens_saved": 1,
        "requested_count": 1,
        "started_utc": "2026-01-01T00:00:00Z",
        "finished_utc": "2026-01-01T00:01:00Z",
    }

    (tmp_path / "run.json").write_text(
        json.dumps(run),
        encoding="utf-8",
    )

    report = validate_manifest(tmp_path)

    assert report["valid"] is True
    assert report["errors"] == []

@pytest.mark.parametrize(
    "status, reason",
    [
        ("stopped", "capture_error"),
        ("interrupted", "user_interrupt"),
        ("failed", "unexpected_error"),
    ],
)
def test_validate_terminal_status_timestamps(
    tmp_path,
    status,
    reason,
):
    (tmp_path / "manifest.jsonl").write_text("", encoding="utf-8")

    run = {
        "run_id": RUN_ID,
        "run_status": status,
        "stop_reason": reason,
        "screens_saved": 0,
        "requested_count": 1,
        "started_utc": STARTED_UTC,
        "finished_utc": FINISHED_UTC,
    }

    (tmp_path / "run.json").write_text(
        json.dumps(run),
        encoding="utf-8",
    )

    report = validate_manifest(tmp_path)

    assert report["valid"] is True
    assert report["errors"] == []

@pytest.mark.parametrize(
    "record_changes, expected_error",
    [
        (
            {},
            "manifest line 1: missing timestamp_utc",
        ),
        (
            {"timestamp_utc": None},
            "manifest line 1: invalid timestamp_utc",
        ),
        (
            {"timestamp_utc": "not-a-timestamp"},
            "manifest line 1: invalid timestamp_utc",
        ),
        (
            {"timestamp_utc": "2026-01-01T00:00:30"},
            "manifest line 1: timestamp_utc must be UTC",
        ),
        (
            {"timestamp_utc": "2025-12-31T16:00:30-08:00"},
            "manifest line 1: timestamp_utc must be UTC",
        ),
    ],
)
def test_validate_manifest_timestamp_values(
    tmp_path,
    record_changes,
    expected_error,
):
    record = {"index": 1}
    record.update(record_changes)

    (tmp_path / "manifest.jsonl").write_text(
        json.dumps(record) + "\n",
        encoding="utf-8",
    )

    _write_run_fixture(tmp_path, 1)

    report = validate_manifest(tmp_path)

    assert report["valid"] is False
    assert report["errors"] == [expected_error]

def test_validate_manifest_timestamps_must_not_go_backward(tmp_path):
    records = [
        {
            "index": 1,
            "timestamp_utc": "2026-01-01T00:00:30+00:00",
        },
        {
            "index": 2,
            "timestamp_utc": "2026-01-01T00:00:29+00:00",
        },
    ]

    (tmp_path / "manifest.jsonl").write_text(
        "".join(json.dumps(record) + "\n" for record in records),
        encoding="utf-8",
    )

    _write_run_fixture(tmp_path, 2)

    report = validate_manifest(tmp_path)

    assert report["valid"] is False
    assert report["errors"] == [
        "manifest line 2: timestamp_utc precedes previous capture"
    ]

def test_validate_manifest_timestamps_may_be_equal(tmp_path):
    records = [
        {
            "index": 1,
            "timestamp_utc": CAPTURE_UTC,
        },
        {
            "index": 2,
            "timestamp_utc": CAPTURE_UTC,
        },
    ]

    (tmp_path / "manifest.jsonl").write_text(
        "".join(json.dumps(record) + "\n" for record in records),
        encoding="utf-8",
    )

    _write_run_fixture(tmp_path, 2)

    report = validate_manifest(tmp_path)

    assert report["valid"] is True
    assert report["errors"] == []

@pytest.mark.parametrize(
    "capture_timestamp, expected_error",
    [
        (
            "2025-12-31T23:59:59+00:00",
            "manifest line 1: timestamp_utc precedes run start",
        ),
        (
            "2026-01-01T00:01:01+00:00",
            "manifest line 1: timestamp_utc follows run finish",
        ),
    ],
)
def test_validate_manifest_timestamp_run_bounds(
    tmp_path,
    capture_timestamp,
    expected_error,
):
    (tmp_path / "manifest.jsonl").write_text(
        _manifest_line(1, capture_timestamp),
        encoding="utf-8",
    )

    _write_run_fixture(tmp_path, 1)

    report = validate_manifest(tmp_path)

    assert report["valid"] is False
    assert report["errors"] == [expected_error]

@pytest.mark.parametrize(
    "capture_timestamp",
    [
        STARTED_UTC,
        FINISHED_UTC,
    ],
)
def test_validate_manifest_timestamp_run_boundaries(
    tmp_path,
    capture_timestamp,
):
    (tmp_path / "manifest.jsonl").write_text(
        _manifest_line(1, capture_timestamp),
        encoding="utf-8",
    )

    _write_run_fixture(tmp_path, 1)

    report = validate_manifest(tmp_path)

    assert report["valid"] is True
    assert report["errors"] == []

def test_validate_running_manifest_timestamp_has_no_finish_bound(tmp_path):
    (tmp_path / "manifest.jsonl").write_text(
        _manifest_line(
            1,
            "2026-01-01T01:00:00+00:00",
        ),
        encoding="utf-8",
    )

    run = {
        "run_id": RUN_ID,
        "run_status": "running",
        "stop_reason": None,
        "screens_saved": 1,
        "requested_count": 2,
        "started_utc": STARTED_UTC,
    }

    (tmp_path / "run.json").write_text(
        json.dumps(run),
        encoding="utf-8",
    )

    report = validate_manifest(tmp_path)

    assert report["valid"] is True
    assert report["errors"] == []

@pytest.mark.parametrize(
    "status, reason, expected_completed, expected_eod",
    [
        ("completed", "requested_count_reached", True, False),
        ("completed", "end_of_document", True, True),
        ("running", None, False, False),
        ("stopped", "capture_error", False, False),
        ("interrupted", "user_interrupt", False, False),
        ("failed", "unexpected_error", False, False),
    ],
)
def test_validate_session_outcome_fields(
    tmp_path,
    status,
    reason,
    expected_completed,
    expected_eod,
):
    saved = 1 if status == "completed" else 0

    (tmp_path / "manifest.jsonl").write_text(
        _manifest_line(1) if saved else "",
        encoding="utf-8",
    )

    run = {
        "run_id": RUN_ID,
        "run_status": status,
        "stop_reason": reason,
        "screens_saved": saved,
        "requested_count": 1,
        "started_utc": STARTED_UTC,
    }

    if status != "running":
        run["finished_utc"] = FINISHED_UTC

    (tmp_path / "run.json").write_text(
        json.dumps(run),
        encoding="utf-8",
    )

    report = validate_manifest(tmp_path)

    assert report["session_completed"] is expected_completed
    assert report["end_of_document_reached"] is expected_eod

@pytest.mark.parametrize(
    "run_changes",
    [
        {"run_status": "bogus"},
        {"stop_reason": "bogus"},
        {"run_status": ["completed"]},
    ],
)
def test_validate_invalid_session_outcome_is_unknown(
    tmp_path,
    run_changes,
):
    (tmp_path / "manifest.jsonl").write_text(
        _manifest_line(1),
        encoding="utf-8",
    )

    run = {
        "run_id": RUN_ID,
        "run_status": "completed",
        "stop_reason": "requested_count_reached",
        "screens_saved": 1,
        "requested_count": 1,
        "started_utc": STARTED_UTC,
        "finished_utc": FINISHED_UTC,
    }

    run.update(run_changes)

    (tmp_path / "run.json").write_text(
        json.dumps(run),
        encoding="utf-8",
    )

    report = validate_manifest(tmp_path)

    assert report["session_completed"] is None
    assert report["end_of_document_reached"] is None

@pytest.mark.parametrize(
    "progress_values, expected_warnings",
    [
        ([10, 11, 12], []),
        ([10, 10, 11], []),
        (
            [10, 9, 11],
            [
                "capture 2: progress_percent decreased from 10.0 to 9.0",
            ],
        ),
        (
            [10, None, 9],
            [
                "capture 3: progress_percent decreased from 10.0 to 9.0",
            ],
        ),
    ],
)
def test_validate_reader_progress_warnings(
    tmp_path,
    progress_values,
    expected_warnings,
):
    records = []

    for index, progress in enumerate(progress_values, start=1):
        record = {
            "index": index,
            "timestamp_utc": CAPTURE_UTC,
        }

        if progress is not None:
            record["metadata"] = {
                "progress_percent": progress,
            }

        records.append(record)

    (tmp_path / "manifest.jsonl").write_text(
        "".join(json.dumps(record) + "\n" for record in records),
        encoding="utf-8",
    )

    _write_run_fixture(tmp_path, len(records))

    report = validate_manifest(
        tmp_path,
        check_verification=False,
    )

    assert report["valid"] is True
    assert report["errors"] == []
    assert report["warnings"] == expected_warnings

@pytest.mark.parametrize(
    "hashes, expected_warnings",
    [
        (
            ["a" * 64, "b" * 64, "c" * 64],
            [],
        ),
        (
            ["a" * 64, "a" * 64],
            [
                "capture 2: content_sha256 duplicates capture 1",
            ],
        ),
        (
            ["a" * 64, "b" * 64, "a" * 64],
            [
                "capture 3: content_sha256 duplicates capture 1",
            ],
        ),
        (
            ["a" * 64, "a" * 64, "a" * 64],
            [
                "capture 2: content_sha256 duplicates capture 1",
                "capture 3: content_sha256 duplicates capture 1",
            ],
        ),
    ],
)
def test_validate_duplicate_content_hash_warnings(
    tmp_path,
    hashes,
    expected_warnings,
):
    records = []

    for index, content_hash in enumerate(hashes, start=1):
        records.append({
            "index": index,
            "timestamp_utc": CAPTURE_UTC,
            "content_sha256": content_hash,
        })

    (tmp_path / "manifest.jsonl").write_text(
        "".join(json.dumps(record) + "\n" for record in records),
        encoding="utf-8",
    )

    _write_run_fixture(tmp_path, len(records))

    report = validate_manifest(
        tmp_path,
        check_verification=False,
    )

    assert report["valid"] is True
    assert report["errors"] == []
    assert report["warnings"] == expected_warnings

@pytest.mark.parametrize(
    "metadata, expected_warnings",
    [
        (
            {"progress_percent": "42"},
            ["capture 1: invalid progress_percent '42'"],
        ),
        (
            {"progress_percent": True},
            ["capture 1: invalid progress_percent True"],
        ),
        (
            {"progress_percent": -1},
            ["capture 1: invalid progress_percent -1"],
        ),
        (
            {"progress_percent": 101},
            ["capture 1: invalid progress_percent 101"],
        ),
        (
            {},
            [],
        ),
        (
            {"progress_percent": None},
            [],
        ),
    ],
)
def test_validate_reader_progress_value_warnings(
    tmp_path,
    metadata,
    expected_warnings,
):
    record = {
        "index": 1,
        "timestamp_utc": CAPTURE_UTC,
        "metadata": metadata,
    }

    (tmp_path / "manifest.jsonl").write_text(
        json.dumps(record) + "\n",
        encoding="utf-8",
    )

    _write_run_fixture(tmp_path, 1)

    report = validate_manifest(
        tmp_path,
        check_verification=False,
    )

    assert report["valid"] is True
    assert report["errors"] == []
    assert report["warnings"] == expected_warnings

def test_validate_timing_statistics(tmp_path):
    records = [
        {
            "index": 1,
            "timestamp_utc": "2026-01-01T00:00:10+00:00",
        },
        {
            "index": 2,
            "timestamp_utc": "2026-01-01T00:00:40+00:00",
        },
    ]

    (tmp_path / "manifest.jsonl").write_text(
        "".join(json.dumps(record) + "\n" for record in records),
        encoding="utf-8",
    )

    run = {
        "run_id": RUN_ID,
        "run_status": "completed",
        "stop_reason": "requested_count_reached",
        "screens_saved": 2,
        "requested_count": 2,
        "started_utc": "2026-01-01T00:00:00+00:00",
        "finished_utc": "2026-01-01T00:01:00+00:00",
    }

    (tmp_path / "run.json").write_text(
        json.dumps(run),
        encoding="utf-8",
    )

    report = validate_manifest(tmp_path)

    assert report["valid"] is True
    assert report["errors"] == []
    assert report["timing"] == {
        "run_duration_seconds": 60.0,
        "capture_span_seconds": 30.0,
        "inter_capture_count": 1,
        "inter_capture_min_seconds": 30.0,
        "inter_capture_max_seconds": 30.0,
        "inter_capture_mean_seconds": 30.0,
        "inter_capture_median_seconds": 30.0,
    }

def test_validate_single_capture_span_is_zero(tmp_path):
    (tmp_path / "manifest.jsonl").write_text(
        _manifest_line(1),
        encoding="utf-8",
    )

    _write_run_fixture(tmp_path, 1)

    report = validate_manifest(tmp_path)

    assert report["valid"] is True
    assert report["timing"]["run_duration_seconds"] == 60.0
    assert report["timing"]["capture_span_seconds"] == 0.0

def test_validate_running_empty_timing(tmp_path):
    (tmp_path / "manifest.jsonl").write_text(
        "",
        encoding="utf-8",
    )

    run = {
        "run_id": RUN_ID,
        "run_status": "running",
        "stop_reason": None,
        "screens_saved": 0,
        "requested_count": 1,
        "started_utc": STARTED_UTC,
    }

    (tmp_path / "run.json").write_text(
        json.dumps(run),
        encoding="utf-8",
    )

    report = validate_manifest(tmp_path)

    assert report["valid"] is True
    assert report["timing"] == {
        "run_duration_seconds": None,
        "capture_span_seconds": None,
        "inter_capture_count": 0,
        "inter_capture_min_seconds": None,
        "inter_capture_max_seconds": None,
        "inter_capture_mean_seconds": None,
        "inter_capture_median_seconds": None,
    }

def test_validate_inter_capture_timing_statistics(tmp_path):
    records = [
        {
            "index": 1,
            "timestamp_utc": "2026-01-01T00:00:00+00:00",
        },
        {
            "index": 2,
            "timestamp_utc": "2026-01-01T00:00:10+00:00",
        },
        {
            "index": 3,
            "timestamp_utc": "2026-01-01T00:00:30+00:00",
        },
        {
            "index": 4,
            "timestamp_utc": "2026-01-01T00:01:00+00:00",
        },
    ]

    (tmp_path / "manifest.jsonl").write_text(
        "".join(json.dumps(record) + "\n" for record in records),
        encoding="utf-8",
    )

    run = {
        "run_id": RUN_ID,
        "run_status": "completed",
        "stop_reason": "requested_count_reached",
        "screens_saved": 4,
        "requested_count": 4,
        "started_utc": "2026-01-01T00:00:00+00:00",
        "finished_utc": "2026-01-01T00:01:00+00:00",
    }

    (tmp_path / "run.json").write_text(
        json.dumps(run),
        encoding="utf-8",
    )

    report = validate_manifest(tmp_path)

    assert report["valid"] is True
    assert report["timing"] == {
        "run_duration_seconds": 60.0,
        "capture_span_seconds": 60.0,
        "inter_capture_count": 3,
        "inter_capture_min_seconds": 10.0,
        "inter_capture_max_seconds": 30.0,
        "inter_capture_mean_seconds": 20.0,
        "inter_capture_median_seconds": 20.0,
    }

@pytest.mark.parametrize(
    "different_pixels, max_channel_delta, valid, expected",
    [
        (0, 0, True, (2, 2, 0, 0, 0, 0)),
        (1, 1, True, (2, 1, 1, 0, 1, 1)),
        (10, 64, True, (2, 1, 1, 0, 10, 64)),
        (11, 1, False, (2, 1, 0, 1, 11, 1)),
        (1, 65, False, (2, 1, 0, 1, 1, 65)),
        (-1, 1, False, (1, 1, 0, 0, 0, 0)),
        (0, 1, False, (1, 1, 0, 0, 0, 0)),
    ],
)

def test_validate_verification_summary(
    tmp_path,
    different_pixels,
    max_channel_delta,
    valid,
    expected,
):
    first = {
        "index": 1,
        "timestamp_utc": CAPTURE_UTC,
        "reason": "initial manual position",
        "content_sha256": "a" * 64,
    }

    second = {
        "index": 2,
        "timestamp_utc": CAPTURE_UTC,
        "reason": "round_trip_verified",
        "content_sha256": "b" * 64,
        "verification": {
            "before_sha256": "a" * 64,
            "candidate_sha256": "b" * 64,
            "returned_sha256": "c" * 64,
            "repeated_sha256": "b" * 64,
            "back_match": True,
            "forward_repeat_match": True,
            "back_difference": {
                "different_pixels": different_pixels,
                "total_pixels": 100,
                "max_channel_delta": max_channel_delta,
            },
            "forward_repeat_difference": {
                "different_pixels": 0,
                "total_pixels": 100,
                "max_channel_delta": 0,
            },
        },
    }

    (tmp_path / "manifest.jsonl").write_text(
        "".join(
            json.dumps(record) + "\n"
            for record in (first, second)
        ),
        encoding="utf-8",
    )

    _write_run_fixture(tmp_path, 2)

    report = validate_manifest(
        tmp_path,
        check_verification=True,
    )

    assert report["valid"] is valid

    assert report["verification"] == dict(zip(
        (
            "comparison_count",
            "exact_count",
            "within_tolerance_count",
            "outside_tolerance_count",
            "max_different_pixels",
            "max_channel_delta",
        ),
        expected,
    ))

def test_validate_empty_verification_summary(tmp_path):
    record = {
        "index": 1,
        "timestamp_utc": CAPTURE_UTC,
        "reason": "initial manual position",
        "content_sha256": "a" * 64,
    }

    (tmp_path / "manifest.jsonl").write_text(
        json.dumps(record) + "\n",
        encoding="utf-8",
    )

    _write_run_fixture(tmp_path, 1)

    report = validate_manifest(
        tmp_path,
        check_verification=True,
    )

    assert report["valid"] is True
    assert report["errors"] == []

    assert report["verification"] == {
        "comparison_count": 0,
        "exact_count": 0,
        "within_tolerance_count": 0,
        "outside_tolerance_count": 0,
        "max_different_pixels": None,
        "max_channel_delta": None,
    }

def test_validate_disabled_verification_summary(tmp_path):
    (tmp_path / "manifest.jsonl").write_text(
        _manifest_line(1),
        encoding="utf-8",
    )

    _write_run_fixture(tmp_path, 1)

    report = validate_manifest(
        tmp_path,
        check_verification=False,
    )

    assert report["valid"] is True
    assert report["verification_checks_enabled"] is False
    assert report["verification"] is None

@pytest.mark.parametrize(
    "mode, reader, expected_error",
    [
        ("fast", "kindle", None),
        ("verified", "kindle", None),
        ("verified", "kobo", None),
        ("verified", "future_reader", None),
        ("unknown", "kindle", "invalid capture_mode"),
        ("", "kindle", "invalid capture_mode"),
        (None, "kindle", "invalid capture_mode"),
        (True, "kindle", "invalid capture_mode"),
        ("verified", "", "invalid reader"),
        ("verified", "   ", "invalid reader"),
        ("verified", None, "invalid reader"),
        ("verified", 123, "invalid reader"),
    ],
)
def test_validate_capture_provenance(
    tmp_path,
    mode,
    reader,
    expected_error,
):
    (tmp_path / "manifest.jsonl").write_text(
        _manifest_line(1),
        encoding="utf-8",
    )

    _write_run_fixture(tmp_path, 1)

    run_path = tmp_path / "run.json"
    run = json.loads(run_path.read_text(encoding="utf-8"))

    run["capture_mode"] = mode
    run["reader"] = reader

    run_path.write_text(
        json.dumps(run),
        encoding="utf-8",
    )

    report = validate_manifest(
        tmp_path,
        check_verification=False,
    )

    assert report["capture_mode"] == mode
    assert report["reader"] == reader

    if expected_error is None:
        assert report["valid"] is True
        assert report["errors"] == []
    else:
        assert report["valid"] is False
        assert any(
            expected_error in error
            for error in report["errors"]
        )

def test_validate_legacy_capture_provenance(tmp_path):
    (tmp_path / "manifest.jsonl").write_text(
        _manifest_line(1),
        encoding="utf-8",
    )

    _write_run_fixture(tmp_path, 1)

    report = validate_manifest(
        tmp_path,
        check_verification=False,
    )

    assert report["valid"] is True
    assert report["capture_mode"] is None
    assert report["reader"] is None
    assert report["warnings"] == []
    assert report["errors"] == []

@pytest.mark.parametrize(
    "mode, override, enabled, expected_valid, expected_warning",
    [
        ("verified", None, True, False, False),
        ("fast", None, False, True, False),
        ("legacy", None, False, True, True),
        ("invalid", None, False, False, False),
        ("verified", True, True, False, False),
        ("verified", False, False, True, False),
        ("fast", True, True, False, False),
        ("fast", False, False, True, False),
        ("legacy", True, True, False, False),
        ("legacy", False, False, True, False),
        ("invalid", True, True, False, False),
        ("invalid", False, False, False, False),
    ],
)
def test_validate_automatic_verification_selection(
    tmp_path,
    mode,
    override,
    enabled,
    expected_valid,
    expected_warning,
):
    (tmp_path / "manifest.jsonl").write_text(
        _manifest_line(1) + _manifest_line(2),
        encoding="utf-8",
    )

    _write_run_fixture(tmp_path, 2)

    run_path = tmp_path / "run.json"
    run = json.loads(run_path.read_text(encoding="utf-8"))

    if mode != "legacy":
        run["capture_mode"] = mode

    run_path.write_text(
        json.dumps(run),
        encoding="utf-8",
    )

    if override is None:
        report = validate_manifest(tmp_path)
    else:
        report = validate_manifest(
            tmp_path,
            check_verification=override,
        )

    assert report["verification_checks_enabled"] is enabled
    assert report["valid"] is expected_valid

    if enabled:
        assert report["verification"] is not None
        assert any(
            "missing round-trip verification" in error
            for error in report["errors"]
        )
    else:
        assert report["verification"] is None

    if expected_warning:
        assert report["warnings"] == [
            "run.json: capture_mode missing; "
            "automatic verification checks disabled"
        ]
    else:
        assert report["warnings"] == []

    if mode == "invalid":
        assert "run.json: invalid capture_mode" in report["errors"]


@pytest.mark.parametrize(
    "fields, expected_id, expected_error",
    [
        ({"run_id": RUN_ID}, RUN_ID, None),
        ({}, None, "run.json: missing run_id"),
        *[
            (
                {"run_id": value},
                None,
                "run.json: invalid run_id (expected canonical UUIDv4)",
            )
            for value in (
                None, True, 123, 1.5, [], {}, "", "not-a-uuid",
                RUN_ID.upper(), RUN_ID.replace("-", ""),
                "{" + RUN_ID + "}", "urn:uuid:" + RUN_ID,
                " " + RUN_ID, RUN_ID + "\n",
                "00000000-0000-0000-0000-000000000000",
                "550e8400-e29b-11d4-a716-446655440000",
                "550e8400-e29b-31d4-a716-446655440000",
                "550e8400-e29b-51d4-a716-446655440000",
                "550e8400-e29b-41d4-0716-446655440000",
            )
        ],
    ],
)
def test_validate_run_identity_is_strict_and_read_only(
    tmp_path, fields, expected_id, expected_error,
):
    _write_run_fixture(tmp_path, 1)
    (tmp_path / "manifest.jsonl").write_text(_manifest_line(1))
    run_path = tmp_path / "run.json"
    run = json.loads(run_path.read_text())
    del run["run_id"]
    run.update(fields)
    run_path.write_text(json.dumps(run))
    before = {path.name: path.read_bytes() for path in tmp_path.iterdir()}

    report = validate_manifest(tmp_path)

    assert report["valid"] is (expected_error is None)
    assert report["run_id"] == expected_id
    assert report["errors"] == ([] if expected_error is None else [expected_error])
    assert {path.name: path.read_bytes() for path in tmp_path.iterdir()} == before
