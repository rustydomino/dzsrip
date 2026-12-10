import json

from dzsrip.capture.engine import CaptureStore


def test_run_status_is_written_and_replaced_atomically(tmp_path):
    store = CaptureStore(tmp_path / "run")

    store.write_run_status(
        run_status="running",
        stop_reason=None,
        screens_saved=0,
        started_utc="start-time",
        capture_mode="verified",
        reader="kindle",
    )
    store.write_run_status(
        run_status="completed",
        stop_reason="requested_count_reached",
        screens_saved=3,
    )

    status = json.loads((tmp_path / "run" / "run.json").read_text())
    assert status["run_status"] == "completed"
    assert status["screens_saved"] == 3
    assert status["started_utc"] == "start-time"
    assert status["capture_mode"] == "verified"
    assert status["reader"] == "kindle"
    assert not (tmp_path / "run" / "run.json.tmp").exists()
