import json
import math
import os
import signal
import sys
import time
from dataclasses import FrozenInstanceError, replace
from hashlib import sha256
from pathlib import Path

import pytest
from PIL import Image

from dzsrip.analysis import (
    AnalysisSource, SourceScreen, SuryaBatchResult, SuryaExecutionError,
    load_ocr_page, run_surya_batch, save_ocr_page,
)


@pytest.fixture
def setup_batch(tmp_path, monkeypatch):
    capture = tmp_path / "book capture ; $literal"
    content = capture / "content"
    content.mkdir(parents=True)
    screens = []
    for index in range(1, 5):
        image_path = content / f"page {index} ;$name.png"
        Image.new("RGB", (20 + index, 30 + index), (index, 2, 3)).save(image_path)
        screens.append(SourceScreen(
            index, image_path, sha256(image_path.read_bytes()).hexdigest(),
            20 + index, 30 + index,
        ))
    (capture / "run.json").write_text('{"synthetic": true}')
    (capture / "manifest.jsonl").write_text("synthetic evidence\n")
    source = AnalysisSource(
        run_dir=capture, run_id="550e8400-e29b-41d4-a716-446655440000",
        screens=tuple(screens), run_status="completed",
        stop_reason="requested_count_reached", requested_count=4,
        capture_mode="verified", reader="synthetic", warnings=(),
        end_of_document_reached=False,
    )
    executable = tmp_path / "fake surya ;$literal"
    fixture = Path(__file__).parent / "fixtures" / "fake_surya.py"
    executable.write_text(f"#!{sys.executable}\n" + fixture.read_text(), encoding="utf-8")
    executable.chmod(0o755)
    report = tmp_path / "invocations.jsonl"
    monkeypatch.setenv("FAKE_SURYA_REPORT", str(report))
    work = tmp_path / "workspaces"
    work.mkdir()
    from dzsrip.analysis import surya_execution
    monkeypatch.setattr(surya_execution.tempfile, "gettempdir", lambda: str(work))
    return source, executable, report, work


def _run(setup_batch, **changes):
    source, executable, _, _ = setup_batch
    return run_surya_batch(**{
        "source": source, "screens": (source.screens[2], source.screens[0], source.screens[3]),
        "executable": executable, "timeout_seconds": 10, **changes,
    })


def _snapshot(capture):
    return {str(item.relative_to(capture)): item.read_bytes()
            for item in capture.rglob("*") if item.is_file()}


@pytest.mark.parametrize("single", [False, True])
def test_one_process_exact_matching_order_raw_evidence_and_cleanup(setup_batch, single, tmp_path):
    source, _, report, work = setup_batch
    before = _snapshot(source.run_dir)
    selected = source.screens[1:2] if single else (source.screens[2], source.screens[0], source.screens[3])
    result = _run(setup_batch, screens=selected)

    assert isinstance(result, SuryaBatchResult)
    assert tuple(page.capture_index for page in result.pages) == tuple(s.capture_index for s in selected)
    assert result.screens_processed == len(selected)
    assert result.returncode == 0
    assert math.isfinite(result.elapsed_seconds) and result.elapsed_seconds > 0
    assert "fake Surya startup" in result.stdout
    assert "synthetic diagnostic" in result.stderr
    assert result.raw_json == report.with_suffix(".raw").read_bytes()
    assert result.raw_json.startswith(b" \n") and result.raw_json.endswith(b" \n\n")
    raw = json.loads(result.raw_json)
    refs = dict(result.raw_references)
    for screen, page in zip(selected, result.pages):
        assert (page.run_id, page.content_sha256, page.width, page.height) == (
            source.run_id, screen.content_sha256, screen.width, screen.height,
        )
        assert page.lines[0].text == f"  圖 {screen.capture_index} <b>e\u0301</b>\r\n "
        assert page.lines[1].text == "" and page.lines[2].text == "   "
        assert tuple(line.source_index for line in page.lines) == (0, 1, 2)
        assert page.lines[0].confidence == 0.01
        assert page.lines[0].bbox[1] > page.lines[1].bbox[1]
        assert raw[refs[page.raw_evidence_ref]][0]["text_lines"][0]["text"] == page.lines[0].text
    invocations = [json.loads(line) for line in report.read_text().splitlines()]
    assert len(invocations) == 1
    invocation = invocations[0]
    assert set(invocation["names"]) == {f"{s.capture_index:06d}.png" for s in selected}
    assert set(invocation["targets"]) == {str(s.content_path) for s in selected}
    assert invocation["argv"][1] == "--output_dir"
    assert not Path(invocation["workspace"]).exists()
    assert list(work.iterdir()) == []
    assert _snapshot(source.run_dir) == before
    with pytest.raises(FrozenInstanceError):
        result.raw_json = b"changed"
    # Both raw evidence and normalized pages remain usable after workspace deletion.
    saved = tmp_path / "normalized.json"
    save_ocr_page(result.pages[0], saved)
    assert load_ocr_page(saved) == result.pages[0]


def test_zero_detected_lines_are_valid(setup_batch, monkeypatch):
    monkeypatch.setenv("FAKE_SURYA_MODE", "empty_lines")
    result = _run(setup_batch)
    assert result.screens_processed == 3
    assert all(page.lines == () for page in result.pages)


@pytest.mark.parametrize("mode, message", [
    ("missing", "results.json is missing or unreadable"),
    ("directory_result", "results.json is missing or unreadable"),
    ("missing_key", "result key mismatch"), ("extra_key", "result key mismatch"),
    ("filename_key", "result key mismatch"),
    ("zero_pages", "exactly one result page"), ("multiple_pages", "exactly one result page"),
    ("bad_entry", "result pages"), ("bad_geometry", "bbox exceeds image bounds"),
    ("bad_dimensions", "image_bbox"), ("root_array", "results must be an object"),
    ("duplicate_root", "duplicate JSON key"), ("duplicate_nested", "duplicate JSON key"),
    ("nan", "non-finite JSON number"), ("infinity", "non-finite JSON number"),
    ("overflow", "non-finite JSON number"),
    ("malformed", "invalid Surya results"), ("invalid_utf8", "invalid Surya results"),
    ("utf16", "invalid Surya results"),
])
def test_invalid_output_rejects_entire_batch_and_cleans_workspace(setup_batch, monkeypatch, mode, message):
    source, _, report, work = setup_batch
    before = _snapshot(source.run_dir)
    monkeypatch.setenv("FAKE_SURYA_MODE", mode)
    with pytest.raises(SuryaExecutionError, match=message) as caught:
        _run(setup_batch)
    assert caught.value.capture_indices == (3, 1, 4)
    assert caught.value.returncode == 0
    assert caught.value.elapsed_seconds > 0
    assert "synthetic diagnostic" in caught.value.stderr
    assert list(work.iterdir()) == []
    assert _snapshot(source.run_dir) == before
    assert len(report.read_text().splitlines()) == 1


def test_nonzero_exit_wins_even_when_results_are_valid(setup_batch, monkeypatch):
    monkeypatch.setenv("FAKE_SURYA_MODE", "nonzero")
    with pytest.raises(SuryaExecutionError, match="exited unsuccessfully") as caught:
        _run(setup_batch)
    assert caught.value.returncode == 7
    assert "synthetic GPU failure" in caught.value.stderr
    assert caught.value.elapsed_seconds > 0
    assert list(setup_batch[3].iterdir()) == []


@pytest.mark.parametrize("timeout", [True, False, None, "10", 0, -1, float("nan"), float("inf"), 10**400])
def test_timeout_must_be_positive_finite_number(setup_batch, timeout):
    with pytest.raises(SuryaExecutionError, match="timeout_seconds"):
        _run(setup_batch, timeout_seconds=timeout)
    assert not setup_batch[2].exists()
    assert list(setup_batch[3].iterdir()) == []


@pytest.mark.parametrize("batch", [[], (), "1", {1, 2}, [None]])
def test_explicit_nonempty_screen_sequence_is_required(setup_batch, batch):
    with pytest.raises(SuryaExecutionError, match="screens"):
        _run(setup_batch, screens=batch)
    assert not setup_batch[2].exists()


def test_duplicate_and_foreign_screens_are_rejected(setup_batch):
    source, _, report, _ = setup_batch
    with pytest.raises(SuryaExecutionError, match="duplicate"):
        _run(setup_batch, screens=(source.screens[0], source.screens[0]))
    foreign = replace(source.screens[0], content_path=Path("/not-a-source-screen.png"))
    with pytest.raises(SuryaExecutionError, match="source-owned"):
        _run(setup_batch, screens=(foreign,))
    ambiguous = replace(source, screens=(source.screens[0], source.screens[0]))
    with pytest.raises(SuryaExecutionError, match="source-owned"):
        _run(setup_batch, source=ambiguous, screens=source.screens[:1])
    with pytest.raises(SuryaExecutionError, match="source-owned"):
        _run(setup_batch, screens=(replace(source.screens[0], capture_index=99),))
    assert not report.exists()


def test_wrong_source_type_is_rejected(setup_batch):
    with pytest.raises(SuryaExecutionError, match="AnalysisSource"):
        _run(setup_batch, source=None)
    assert not setup_batch[2].exists()


def test_missing_input_fails_before_launch(setup_batch):
    source, _, report, _ = setup_batch
    source.screens[0].content_path.unlink()
    with pytest.raises(SuryaExecutionError, match="capture 1: unreadable input"):
        _run(setup_batch)
    assert not report.exists()


@pytest.mark.parametrize("executable", [None, "", " \t", b"surya", "invalid\0path"])
def test_executable_must_be_specified(setup_batch, executable):
    with pytest.raises(SuryaExecutionError, match="executable"):
        _run(setup_batch, executable=executable)


@pytest.mark.parametrize("kind", ["missing", "permission"])
def test_launch_failures_clean_workspace(setup_batch, kind):
    _, executable, report, work = setup_batch
    if kind == "missing":
        executable = executable.with_name("does not exist")
    else:
        executable.chmod(0o644)
    with pytest.raises(SuryaExecutionError, match="launch/workspace I/O failed"):
        _run(setup_batch, executable=executable)
    assert list(work.iterdir()) == []
    assert not report.exists()


@pytest.mark.parametrize("kind", ["relative_path", "relative_string", "path_lookup"])
def test_executable_paths_are_resolved_before_changing_working_directory(
    setup_batch, monkeypatch, kind,
):
    _, executable, _, _ = setup_batch
    monkeypatch.chdir(executable.parent)
    if kind == "relative_path":
        configured = Path(executable.name)
    elif kind == "relative_string":
        configured = "./" + executable.name
    else:
        monkeypatch.setenv("PATH", str(executable.parent) + os.pathsep + os.environ["PATH"])
        configured = executable.name
    assert _run(setup_batch, executable=configured).screens_processed == 3


def test_unreadable_input_reports_capture_before_launch(setup_batch, monkeypatch):
    source, _, report, _ = setup_batch
    denied = source.screens[0].content_path
    original_open = Path.open

    def guarded_open(self, *args, **kwargs):
        if self == denied:
            raise PermissionError("synthetic read denial")
        return original_open(self, *args, **kwargs)

    monkeypatch.setattr(Path, "open", guarded_open)
    with pytest.raises(SuryaExecutionError, match="capture 1: unreadable input"):
        _run(setup_batch)
    assert not report.exists()


def test_staging_failure_cleans_workspace_without_launch(setup_batch, monkeypatch):
    def no_symlink(*args, **kwargs):
        raise OSError("synthetic symlink denial")

    monkeypatch.setattr(Path, "symlink_to", no_symlink)
    with pytest.raises(SuryaExecutionError, match="symlink denial"):
        _run(setup_batch)
    assert not setup_batch[2].exists()
    assert list(setup_batch[3].iterdir()) == []


def test_temp_root_inside_capture_is_rejected_before_creating_files(setup_batch, monkeypatch):
    from dzsrip.analysis import surya_execution

    source, _, report, _ = setup_batch
    before = _snapshot(source.run_dir)
    monkeypatch.setattr(surya_execution.tempfile, "gettempdir", lambda: str(source.run_dir))
    with pytest.raises(SuryaExecutionError, match="outside the capture"):
        _run(setup_batch)
    assert _snapshot(source.run_dir) == before
    assert not report.exists()


def test_process_logs_are_bounded(setup_batch, monkeypatch):
    monkeypatch.setenv("FAKE_SURYA_MODE", "log_flood")
    result = _run(setup_batch)
    assert len(result.stdout) == len(result.stderr) == 4096
    assert result.stdout.endswith("stdout-end") and result.stderr.endswith("stderr-end")


@pytest.mark.skipif(os.name != "posix", reason="POSIX process group semantics")
@pytest.mark.parametrize("mode", ["timeout", "child_timeout", "orphan_success"])
def test_timeout_and_descendant_cleanup(setup_batch, monkeypatch, mode):
    monkeypatch.setenv("FAKE_SURYA_MODE", mode)
    if mode == "orphan_success":
        _run(setup_batch)
    else:
        with pytest.raises(SuryaExecutionError, match="timed out after 0.5 seconds") as caught:
            _run(setup_batch, timeout_seconds=0.5)
        assert caught.value.elapsed_seconds >= 0.5
        assert caught.value.returncode is not None
        assert "synthetic diagnostic" in caught.value.stderr
    report = json.loads(setup_batch[2].read_text().splitlines()[0])
    for key in ("pid", "child_pid"):
        if key in report:
            status = Path(f"/proc/{report[key]}/stat")
            if status.exists():
                # A killed orphan can briefly remain a zombie until PID 1 reaps it.
                assert status.read_text().split(") ", 1)[1].split()[0] == "Z"
    assert list(setup_batch[3].iterdir()) == []


@pytest.mark.skipif(os.name != "posix", reason="POSIX process group semantics")
def test_keyboard_interrupt_during_wait_gracefully_then_forcibly_removes_workers(setup_batch, monkeypatch):
    from dzsrip.analysis import surya_execution as execution

    monkeypatch.setenv("FAKE_SURYA_MODE", "child_ignores_term")
    original_popen, original_killpg = execution.subprocess.Popen, execution.os.killpg
    signals = []

    def killpg(pid, sig):
        signals.append(sig)
        return original_killpg(pid, sig)

    def launch(*args, **kwargs):
        process = original_popen(*args, **kwargs)
        original_wait = process.wait
        first = True
        def wait(*args, **kwargs):
            nonlocal first
            if first:
                first = False
                deadline = time.monotonic() + 3
                while time.monotonic() < deadline:
                    if setup_batch[2].exists() and setup_batch[2].read_text().endswith("\n"):
                        break
                    time.sleep(0.01)
                else:
                    pytest.fail("fake parent/worker did not become ready")
                raise KeyboardInterrupt()
            return original_wait(*args, **kwargs)
        process.wait = wait
        return process

    monkeypatch.setattr(execution.subprocess, "Popen", launch)
    monkeypatch.setattr(execution.os, "killpg", killpg)
    with pytest.raises(KeyboardInterrupt):
        _run(setup_batch)
    assert signals.index(signal.SIGTERM) < signals.index(signal.SIGKILL)
    record = json.loads(setup_batch[2].read_text())
    for key in ("pid", "child_pid"):
        status = Path(f"/proc/{record[key]}/stat")
        deadline = time.monotonic() + 1
        while status.exists() and time.monotonic() < deadline:
            if status.read_text().split(") ", 1)[1].split()[0] == "Z":
                break
            time.sleep(0.01)  # SIGKILL delivery to an orphan is asynchronous.
        if status.exists():
            assert status.read_text().split(") ", 1)[1].split()[0] == "Z"
    assert list(setup_batch[3].iterdir()) == []
