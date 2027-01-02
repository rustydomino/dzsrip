"""Real CLI SIGINT qualification using synthetic metadata and a fake worker."""

import json
import os
import signal
import subprocess
import sys
import time
import venv
from hashlib import sha256
from pathlib import Path

import pytest
from PIL import Image


@pytest.mark.skipif(os.name != "posix", reason="POSIX SIGINT/process-group semantics")
def test_real_cli_interrupt_returns_json_130_and_kills_stubborn_worker(tmp_path):
    root = tmp_path / "capture"
    (root / "raw").mkdir(parents=True)
    (root / "content").mkdir()
    for folder in ("raw", "content"):
        Image.new("RGB", (20, 20), "white").save(root / folder / "000001.png")
    (root / "manifest.jsonl").write_text(json.dumps({
        "index": 1, "timestamp_utc": "2027-01-01T00:00:30Z",
        "raw_viewport": "raw/000001.png", "content_image": "content/000001.png",
        "content_sha256": sha256((root / "content" / "000001.png").read_bytes()).hexdigest(),
    }) + "\n")
    (root / "run.json").write_text(json.dumps({
        "run_id": "550e8400-e29b-41d4-a716-446655440000", "run_status": "completed",
        "stop_reason": "requested_count_reached", "requested_count": 1, "screens_saved": 1,
        "capture_mode": "fast", "reader": "synthetic",
        "started_utc": "2027-01-01T00:00:00Z", "finished_utc": "2027-01-01T00:01:00Z",
    }))
    environment = tmp_path / "python-env"
    venv.EnvBuilder(with_pip=False).create(environment)
    interpreter = environment / "bin" / "python"
    purelib = Path(subprocess.check_output(
        [str(interpreter), "-c", "import sysconfig; print(sysconfig.get_path('purelib'))"], text=True,
    ).strip())
    metadata = purelib / "surya_ocr-9.8.7.dist-info"
    metadata.mkdir()
    (metadata / "METADATA").write_text("Metadata-Version: 2.1\nName: surya-ocr\nVersion: 9.8.7\n")
    ready = tmp_path / "ready.json"
    fake = tmp_path / "surya_ocr"
    fake.write_text(f"#!{interpreter}\n" + '''import json,os,subprocess,sys,time
from pathlib import Path
workspace=Path(sys.argv[1]).parent
marker=workspace/'worker.ready'
child=subprocess.Popen([sys.executable,'-c',
    "import signal,sys,time; from pathlib import Path; signal.signal(signal.SIGTERM,signal.SIG_IGN); Path(sys.argv[1]).write_text('ready'); time.sleep(120)", str(marker)])
while not marker.exists(): time.sleep(0.005)
''' + f"Path({str(ready)!r}).write_text(json.dumps({{'parent':os.getpid(),'worker':child.pid,'workspace':str(workspace)}})+'\\n')\n"
        + "time.sleep(120)\n")
    fake.chmod(0o755)
    process = subprocess.Popen(
        [sys.executable, "-m", "dzsrip.cli", "ocr", str(root), "--surya-executable", str(fake), "--json"],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, start_new_session=True,
    )
    record = None
    try:
        deadline = time.monotonic() + 8
        while time.monotonic() < deadline:
            if ready.exists() and ready.read_text().endswith("\n"):
                record = json.loads(ready.read_text())
                break
            if process.poll() is not None:
                stdout, stderr = process.communicate()
                pytest.fail(f"CLI exited before fake worker started: {stdout} {stderr}")
            time.sleep(0.01)
        assert record is not None, "fake worker startup timed out"
        os.kill(process.pid, signal.SIGINT)
        stdout, stderr = process.communicate(timeout=5)
        assert process.returncode == 130
        report = json.loads(stdout)
        assert report["outcome"] == "interrupted" and report["counts"]["newly_saved"] == 0
        assert report["failures"][0]["capture_indices"] == [1]
        assert "Batch 1 starting" in stderr
        assert not Path(record["workspace"]).exists()
        assert not (root / "analysis").exists()
        for key in ("parent", "worker"):
            status = Path(f"/proc/{record[key]}/stat")
            deadline = time.monotonic() + 1
            while status.exists() and time.monotonic() < deadline:
                if status.read_text().split(") ", 1)[1].split()[0] == "Z":
                    break
                time.sleep(0.01)
            if status.exists():
                assert status.read_text().split(") ", 1)[1].split()[0] == "Z"
    finally:
        if process.poll() is None:
            os.killpg(process.pid, signal.SIGKILL)
            process.communicate(timeout=5)
        if record:
            try:
                os.killpg(record["parent"], signal.SIGKILL)
            except ProcessLookupError:
                pass
