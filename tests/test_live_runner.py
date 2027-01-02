import json
from unittest.mock import MagicMock, Mock
from uuid import UUID, uuid4

import pytest

from dzsrip.capture import live_test
from dzsrip.capture.engine import (
    EndOfDocument,
    UnconfirmedEnd,
    VerificationFailure,
)
from dzsrip.readers.config import ReaderConfig


@pytest.fixture
def config():
    return ReaderConfig(
        name="test",
        content_selector="#content",
        next_button_name="Next",
        default_url="https://example.invalid",
    )


def test_runner_rejects_invalid_mode(config, tmp_path):
    with pytest.raises(ValueError, match="mode must be"):
        live_test.run_capture_test(
            config, mode="invalid", output_dir=tmp_path
        )
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize(
    "error, status, reason, success",
    [
        (
            EndOfDocument("confirmed end"),
            "completed", "end_of_document", True,
        ),
        (
            UnconfirmedEnd("progress below threshold"),
            "stopped", "unconfirmed_end", False,
        ),
        (
            VerificationFailure("back_mismatch", "back"),
            "stopped", "round_trip_mismatch", False,
        ),
    ],
)
def test_runner_stop_reason(
    config, tmp_path, monkeypatch, capsys,
    error, status, reason, success,
):
    playwright_context = MagicMock()
    browser = (
        playwright_context.__enter__.return_value
        .chromium.launch_persistent_context.return_value
    )
    monkeypatch.setattr(
        live_test, "sync_playwright", lambda: playwright_context
    )
    monkeypatch.setattr("builtins.input", lambda prompt: "")

    engine = Mock()
    engine.capture_current.return_value = Mock(
        index=1, content_image="content/000001.png"
    )
    engine.advance_verified_once.side_effect = error
    monkeypatch.setattr(
        live_test, "CaptureEngine", lambda *args, **kwargs: engine
    )

    result = live_test.run_capture_test(
        config, count=2, mode="verified", output_dir=tmp_path
    )

    assert result is success
    run_file, = tmp_path.glob("*/run.json")
    record = json.loads(run_file.read_text())

    assert record["run_status"] == status
    assert record["stop_reason"] == reason
    assert record["requested_count"] == 2
    assert record["screens_saved"] == 1
    assert record["started_utc"]
    assert record["finished_utc"]

    if isinstance(error, VerificationFailure):
        assert record["last_verified_capture"] == 1
        assert record["failed_transition"] == {
            "from_capture": 1,
            "reason": error.reason,
            "phase": error.phase,
        }
        assert (
            f"{error.reason} during {error.phase}"
            in capsys.readouterr().out
        )

    if not success:
        assert record["error"] == str(error)

    engine.advance_verified_once.assert_called_once_with()
    engine.advance_once.assert_not_called()
    browser.close.assert_called_once_with()


@pytest.mark.parametrize(
    "error, expected_status",
    [
        (None, "completed"),
        (EndOfDocument("end"), "completed"),
        (UnconfirmedEnd("uncertain"), "stopped"),
        (KeyboardInterrupt(), "interrupted"),
        (RuntimeError("unexpected"), "failed"),
    ],
)
def test_runner_persists_identity_before_browser_and_retains_it(
    config, tmp_path, monkeypatch, error, expected_status,
):
    playwright_context = MagicMock()
    launcher = (
        playwright_context.__enter__.return_value
        .chromium.launch_persistent_context
    )
    initial = {}

    def launch(**kwargs):
        run_file, = tmp_path.glob("*/run.json")
        initial.update(json.loads(run_file.read_text()))
        assert initial["run_status"] == "running"
        assert UUID(initial["run_id"]).version == 4
        assert str(UUID(initial["run_id"])) == initial["run_id"]
        return MagicMock()

    launcher.side_effect = launch
    generate_id = Mock(wraps=uuid4)
    monkeypatch.setattr(live_test, "uuid4", generate_id)
    monkeypatch.setattr(live_test, "sync_playwright", lambda: playwright_context)
    monkeypatch.setattr("builtins.input", lambda prompt: "")
    engine = Mock()
    engine.capture_current.return_value = Mock(
        index=1, content_image="content/000001.png"
    )
    engine.advance_verified_once.return_value = (
        Mock(index=2, content_image="content/000002.png"), Mock(),
    )
    engine.advance_verified_once.side_effect = error
    monkeypatch.setattr(live_test, "CaptureEngine", lambda *args, **kwargs: engine)

    if expected_status == "failed":
        with pytest.raises(RuntimeError, match="unexpected"):
            live_test.run_capture_test(
                config, count=2, mode="verified", output_dir=tmp_path
            )
    else:
        live_test.run_capture_test(
            config, count=2, mode="verified", output_dir=tmp_path
        )

    run_file, = tmp_path.glob("*/run.json")
    final = json.loads(run_file.read_text())
    assert final["run_status"] == expected_status
    assert final["run_id"] == initial["run_id"]
    generate_id.assert_called_once_with()


def test_independent_capture_attempts_generate_different_ids(
    config, tmp_path, monkeypatch,
):
    # Stop at browser startup: the initial status must already identify each attempt.
    playwright_context = MagicMock()
    launcher = (
        playwright_context.__enter__.return_value
        .chromium.launch_persistent_context
    )
    launcher.side_effect = RuntimeError("browser unavailable")
    monkeypatch.setattr(live_test, "sync_playwright", lambda: playwright_context)

    for _ in range(2):
        with pytest.raises(RuntimeError, match="browser unavailable"):
            live_test.run_capture_test(config, output_dir=tmp_path)

    ids = [
        json.loads(path.read_text())["run_id"]
        for path in tmp_path.glob("*/run.json")
    ]
    assert len(ids) == len(set(ids)) == 2
    assert all(UUID(value).version == 4 for value in ids)
