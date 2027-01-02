import json

import pytest

from dzsrip.capture.engine import CaptureStore

RUN_ID = "550e8400-e29b-41d4-a716-446655440000"


def test_run_status_is_written_and_replaced_atomically(tmp_path):
    store = CaptureStore(tmp_path / "run")

    store.write_run_status(
        run_id=RUN_ID,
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
    assert status["run_id"] == RUN_ID
    assert status["screens_saved"] == 3
    assert status["started_utc"] == "start-time"
    assert status["capture_mode"] == "verified"
    assert status["reader"] == "kindle"
    assert not (tmp_path / "run" / "run.json.tmp").exists()


@pytest.mark.parametrize("existing_id", [RUN_ID, "invalid", None])
def test_run_status_refuses_to_replace_existing_identity(tmp_path, existing_id):
    store = CaptureStore(tmp_path)
    store.write_run_status(run_id=existing_id, run_status="running")
    before = (tmp_path / "run.json").read_bytes()

    with pytest.raises(ValueError, match="cannot replace an existing run_id"):
        store.write_run_status(
            run_id="90d72304-0756-49f7-ab40-26f750498dba",
            run_status="completed",
        )

    assert (tmp_path / "run.json").read_bytes() == before
    assert not (tmp_path / "run.json.tmp").exists()


def test_run_status_accepts_unchanged_identity(tmp_path):
    store = CaptureStore(tmp_path)
    store.write_run_status(run_id=RUN_ID, run_status="running")
    store.write_run_status(run_id=RUN_ID, run_status="completed")

    assert json.loads((tmp_path / "run.json").read_text())["run_id"] == RUN_ID
