import json

import pytest

from dzsrip.cli import main


def test_readers_list(capsys):
    assert main(["readers", "list"]) == 0
    assert capsys.readouterr().out.strip() == "kindle"


def test_readers_show(capsys):
    assert main(["readers", "show", "kindle"]) == 0
    output = capsys.readouterr().out
    assert "name: kindle" in output
    assert "content_selector: #kr-renderer" in output
    assert "next_button_name: Next page" in output


def test_readers_show_unknown_reader(capsys):
    assert main(["readers", "show", "missing"]) == 2
    assert "error:" in capsys.readouterr().err

def test_capture_test_verified_mode(monkeypatch, tmp_path):
    captured = {}

    def fake_run_capture_test(config, **kwargs):
        captured.update(kwargs)
        return True

    monkeypatch.setattr(
        "dzsrip.cli.run_capture_test",
        fake_run_capture_test,
    )

    result = main([
        "capture-test",
        "--reader",
        "kindle",
        "--mode",
        "verified",
        "--output-dir",
        str(tmp_path),
    ])

    assert result == 0
    assert captured["mode"] == "verified"

@pytest.mark.parametrize(
    "options, expected_verification",
    [
        ([], None),
        (["--check-verification"], True),
        (["--no-check-verification"], False),
    ],
)
def test_validate_cli_options(
    monkeypatch,
    tmp_path,
    capsys,
    options,
    expected_verification,
):
    captured = {}

    def fake_validate_manifest(run_dir, **kwargs):
        captured["run_dir"] = run_dir
        captured.update(kwargs)
        return {"valid": True}

    monkeypatch.setattr(
        "dzsrip.cli.validate_manifest",
        fake_validate_manifest,
    )

    result = main([
        "validate",
        str(tmp_path),
        "--json",
        *options,
    ])

    assert result == 0
    assert captured["run_dir"] == tmp_path
    assert captured["check_images"] is True
    assert captured["check_verification"] is expected_verification
    assert json.loads(capsys.readouterr().out) == {"valid": True}

def test_validate_cli_missing_directory(tmp_path, capsys):
    result = main([
        "validate",
        str(tmp_path / "missing"),
    ])

    output = capsys.readouterr().out

    assert result == 1
    assert "Validation: FAIL" in output
    assert "Image checks: enabled" in output
    assert "cannot read manifest" in output
    assert "cannot read run status" in output

def test_validate_cli_json_failure(tmp_path, capsys):
    result = main([
        "validate",
        str(tmp_path / "missing"),
        "--json",
    ])

    report = json.loads(capsys.readouterr().out)

    assert result == 1
    assert report["valid"] is False
    assert report["image_checks_enabled"] is True
    assert report["verification_checks_enabled"] is False
    assert report["verification"] is None
    assert len(report["errors"]) == 2

@pytest.mark.parametrize("warnings", [
    [],
    ["Example validation warning"],
])
def test_validate_cli_human_readable_success(
    monkeypatch,
    tmp_path,
    capsys,
    warnings,
):
    report = {
        "valid": True,
        "run_status": "completed",
        "stop_reason": "requested_count_reached",
        "reader": "kindle",
        "capture_mode": "verified",
        "requested_count": 3,
        "screens_saved": 3,
        "manifest_records": 3,
        "session_completed": True,
        "end_of_document_reached": False,
        "image_checks_enabled": True,
        "verification_checks_enabled": True,
        "timing": {
            "run_duration_seconds": 30.123,
            "capture_span_seconds": 20.04,
            "inter_capture_count": 2,
            "inter_capture_min_seconds": 8.04,
            "inter_capture_max_seconds": 12.36,
            "inter_capture_mean_seconds": 10.15,
            "inter_capture_median_seconds": 10.0,
        },
        "verification": {
            "comparison_count": 4,
            "exact_count": 3,
            "within_tolerance_count": 1,
            "outside_tolerance_count": 0,
            "max_different_pixels": 2,
            "max_channel_delta": 16,
        },
        "warnings": warnings,
        "errors": [],
    }

    monkeypatch.setattr(
        "dzsrip.cli.validate_manifest",
        lambda *args, **kwargs: report,
    )

    result = main([
        "validate",
        str(tmp_path),
    ])

    output = capsys.readouterr().out

    assert result == 0
    assert "Validation: PASS" in output
    assert "Reader: kindle" in output
    assert "Capture mode: verified" in output
    assert "Screens saved: 3" in output
    assert "Session completed: True" in output
    assert "End of document reached: False" in output
    assert "Image checks: enabled" in output
    assert "Verification checks: enabled" in output
    assert "Run duration seconds: 30.1" in output
    assert "Capture span seconds: 20.0" in output
    assert "Inter-capture count: 2" in output
    assert "Inter-capture min seconds: 8.0" in output
    assert "Inter-capture max seconds: 12.4" in output
    assert "Inter-capture mean seconds: 10.2" in output
    assert "Inter-capture median seconds: 10.0" in output
    assert "Comparisons: 4" in output
    assert "Exact: 3" in output
    assert "Within tolerance: 1" in output
    assert "Outside tolerance: 0" in output
    assert "Max different pixels: 2" in output
    assert "Max channel delta: 16" in output
    assert f"Warnings: {len(warnings)}" in output
    assert "Errors: 0" in output

    for warning in warnings:
        assert warning in output
