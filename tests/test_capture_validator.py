import json

import pytest

from dzsrip.capture.validator import validate_manifest


@pytest.mark.parametrize(
    "manifest, saved, status, expected_error",
    [
        ('{"index": 1}\n{"index": 2}\n', 2, "completed", None),
        ('{"index": 1}\n', 1, "interrupted", None),
        ('{"index": 1}\n{"index": 3}\n', 2, "completed", "expected index 2"),
        ('{"index": true}\n', 1, "completed", "expected index 1"),
        ('not json\n', 1, "completed", "invalid JSON"),
        ('{"index": 1}\n', 2, "completed", "screens_saved is 2"),
        (None, 1, "completed", "cannot read manifest"),
    ],
)
def test_validate_manifest(tmp_path, manifest, saved, status, expected_error):
    if manifest is not None:
        (tmp_path / "manifest.jsonl").write_text(
            manifest, encoding="utf-8"
        )

    (tmp_path / "run.json").write_text(
        json.dumps({"run_status": status, "screens_saved": saved}),
        encoding="utf-8",
    )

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

    (tmp_path / "run.json").write_text(
        json.dumps({
            "run_status": "completed",
            "screens_saved": 1,
        }),
        encoding="utf-8",
    )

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

    (tmp_path / "run.json").write_text(
        json.dumps({
            "run_status": "completed",
            "screens_saved": 2,
        }),
        encoding="utf-8",
    )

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
        "reason": "round_trip_verified",
        "content_sha256": "b" * 64,
        "verification": verification,
    }

    (tmp_path / "manifest.jsonl").write_text(
        json.dumps(first) + "\n" + json.dumps(second) + "\n",
        encoding="utf-8",
    )

    (tmp_path / "run.json").write_text(
        json.dumps({
            "run_status": "completed",
            "screens_saved": 2,
        }),
        encoding="utf-8",
    )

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

    (tmp_path / "run.json").write_text(
        json.dumps({
            "run_status": "completed",
            "screens_saved": 1,
        }),
        encoding="utf-8",
    )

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

    (tmp_path / "run.json").write_text(
        json.dumps({
            "run_status": "stopped",
            "screens_saved": 0,
        }),
        encoding="utf-8",
    )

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

    (tmp_path / "run.json").write_text(
        json.dumps({
            "run_status": "stopped",
            "screens_saved": 0,
        }),
        encoding="utf-8",
    )

    report = validate_manifest(tmp_path, check_images=True)

    assert report["valid"] is False
    assert report["errors"] == [
        "manifest line 1: invalid JSON"
    ]
