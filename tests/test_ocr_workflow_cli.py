import json
import sys
from dataclasses import replace
from hashlib import sha256
from pathlib import Path

import pytest
from PIL import Image

from dzsrip import cli
from dzsrip.analysis import (
    OCRArtifactError, OCRLine, OCRPage, SuryaBatchResult, SuryaExecutionError,
    compress_indices, inspect_ocr_artifacts, load_analysis_source, load_ocr_artifact,
    plan_ocr, run_ocr, save_ocr_artifact,
)
from dzsrip.analysis import ocr_workflow as workflow


@pytest.fixture
def capture_factory(tmp_path):
    def make(count=6):
        root = tmp_path / f"capture {count}"
        (root / "raw").mkdir(parents=True)
        (root / "content").mkdir()
        records = []
        for i in range(1, count + 1):
            for directory in ("raw", "content"):
                Image.new("RGB", (100, 60), (i % 255, 2, 3)).save(root / directory / f"{i:06d}.png")
            records.append({
                "index": i, "timestamp_utc": "2027-01-01T00:00:30Z",
                "raw_viewport": f"raw/{i:06d}.png", "content_image": f"content/{i:06d}.png",
                "content_sha256": sha256((root / "content" / f"{i:06d}.png").read_bytes()).hexdigest(),
            })
        (root / "manifest.jsonl").write_text("".join(json.dumps(r) + "\n" for r in records))
        (root / "run.json").write_text(json.dumps({
            "run_id": "550e8400-e29b-41d4-a716-446655440000", "run_status": "completed",
            "stop_reason": "requested_count_reached", "requested_count": count, "screens_saved": count,
            "capture_mode": "fast", "reader": "synthetic", "started_utc": "2027-01-01T00:00:00Z",
            "finished_utc": "2027-01-01T00:01:00Z",
        }))
        return load_analysis_source(root)
    return make


def _batch(source, screens):
    pages, raw, references = [], {}, []
    for screen in screens:
        key = f"{screen.capture_index:06d}"
        ref = f"opaque:{key}"
        page = OCRPage(
            source.run_id, screen.capture_index, screen.content_sha256, screen.width, screen.height,
            ref, (OCRLine(0, f"OCR_TEXT_PRIVATE {screen.capture_index} 火星\r\n", (0, 0, 100, 60), confidence=0),
                  OCRLine(1, "", (0, 0, 10, 10))),
        )
        pages.append(page)
        raw[key] = [{"text_lines": [{"text": line.text} for line in page.lines], "marker": screen.capture_index}]
        references.append((ref, key))
    raw = dict(reversed(tuple(raw.items())))
    return SuryaBatchResult(tuple(pages), json.dumps(raw).encode(), tuple(references), 0.5, "", "", 0)


def _seed(source, *indices):
    for i in indices:
        batch = _batch(source, source.screens[i - 1:i])
        save_ocr_artifact(source, batch.pages[0], raw_evidence=json.loads(batch.raw_json)[f"{i:06d}"],
                          engine="old-engine", engine_version="1", configuration={})


def _corrupt(source, index):
    directory = source.run_dir / "analysis" / "ocr"
    directory.mkdir(parents=True, exist_ok=True)
    (directory / f"{index:06d}.json").write_bytes(b"corrupt regular file")


def _snapshot(source):
    return {str(path.relative_to(source.run_dir)): path.read_bytes()
            for path in source.run_dir.rglob("*") if path.is_file() and "analysis" not in path.parts}


@pytest.fixture
def fake_execution(monkeypatch):
    calls = []
    def execute(**kwargs):
        calls.append(kwargs)
        return _batch(kwargs["source"], kwargs["screens"])
    monkeypatch.setattr(workflow, "run_surya_batch", execute)
    return calls


@pytest.mark.parametrize("ranges, expected", [
    (None, (1, 2, 3, 4, 5, 6)), ("1", (1,)), ("1-6", (1, 2, 3, 4, 5, 6)),
    ("6,2,1-3,2-4", (1, 2, 3, 4, 6)), (" 2 , 4-5 ", (2, 4, 5)),
])
def test_selection_is_inclusive_deduplicated_and_source_ordered(capture_factory, ranges, expected):
    source = capture_factory()
    plan = plan_ocr(source, inspect_ocr_artifacts(source), ranges=ranges)
    assert tuple(s.capture_index for s in plan.selected) == expected
    assert plan.batch_size == 10 and not plan.replace
    assert not (source.run_dir / "analysis").exists()


@pytest.mark.parametrize("ranges", ["", " ", ",", "1,", ",1", "1,,2", "0", "-1", "3-2", "1-", "-3", "1:3", "1-2-3", "+1", "1.0", "2-99", "999999999999999999999999", "1 2"])
def test_bad_ranges_fail_before_execution_or_write(capture_factory, ranges):
    source = capture_factory()
    with pytest.raises(ValueError):
        plan_ocr(source, inspect_ocr_artifacts(source), ranges=ranges)
    assert not (source.run_dir / "analysis").exists()


def test_gapped_source_rejects_nonexistent_middle_index(capture_factory):
    source = capture_factory()
    source = replace(source, screens=(source.screens[0], source.screens[2]))
    with pytest.raises(ValueError, match="nonexistent"):
        plan_ocr(source, inspect_ocr_artifacts(source), ranges="1-3")


@pytest.mark.parametrize("size", [0, -1, True, 1.0])
def test_batch_size_validation(capture_factory, size):
    source = capture_factory()
    with pytest.raises(ValueError, match="batch_size"):
        plan_ocr(source, inspect_ocr_artifacts(source), batch_size=size)


def test_batching_and_noncontiguous_pending_screens(capture_factory):
    source = capture_factory(23)
    inventory = inspect_ocr_artifacts(source)
    assert tuple(map(len, plan_ocr(source, inventory).batches)) == (10, 10, 3)
    assert tuple(map(len, plan_ocr(source, inventory, batch_size=100).batches)) == (23,)
    _seed(source, 2, 4, 6)
    plan = plan_ocr(source, inspect_ocr_artifacts(source), ranges="1-8", batch_size=3)
    assert [[s.capture_index for s in b] for b in plan.batches] == [[1, 3, 5], [7, 8]]


def test_mixed_inventory_raw_mapping_metadata_and_selection_scope(capture_factory, fake_execution):
    source = capture_factory()
    before = _snapshot(source)
    _seed(source, 1)
    _corrupt(source, 3)
    plan = plan_ocr(source, inspect_ocr_artifacts(source), ranges="1-2", batch_size=1)
    result = run_ocr(source, plan, executable="fake", engine_version="7.8.9")
    assert result.outcome == "complete" and result.exit_code == 0
    assert result.saved == (2,) and len(fake_execution) == 1
    artifact = load_ocr_artifact(source, 2)
    assert artifact.raw[0]["marker"] == 2
    assert artifact.engine == "surya" and artifact.engine_version == "7.8.9"
    assert artifact.configuration == {}
    assert artifact.page.lines[0].text == "OCR_TEXT_PRIVATE 2 火星\r\n"
    assert inspect_ocr_artifacts(source).invalid[0][0] == 3
    assert _snapshot(source) == before


def test_invalid_selected_is_left_untouched_while_missing_is_filled(capture_factory, fake_execution):
    source = capture_factory(3)
    _seed(source, 1)
    _corrupt(source, 2)
    path = source.run_dir / "analysis" / "ocr" / "000002.json"
    result = run_ocr(source, plan_ocr(source, inspect_ocr_artifacts(source)), executable="fake", engine_version="v")
    assert result.saved == (3,) and result.outcome == "incomplete" and result.exit_code == 1
    assert result.report()["unresolved_invalid_indices"] == [2]
    assert path.read_bytes() == b"corrupt regular file"
    assert [s.capture_index for s in fake_execution[0]["screens"]] == [3]


def test_replace_reprocesses_valid_missing_and_corrupt_without_predelete(capture_factory, monkeypatch):
    source = capture_factory(3)
    _seed(source, 1)
    _corrupt(source, 2)
    one = source.run_dir / "analysis" / "ocr" / "000001.json"
    original = one.read_bytes()
    def execute(**kwargs):
        assert one.read_bytes() == original
        return _batch(source, kwargs["screens"])
    monkeypatch.setattr(workflow, "run_surya_batch", execute)
    result = run_ocr(source, plan_ocr(source, inspect_ocr_artifacts(source), replace=True), executable="fake", engine_version="v2")
    assert result.saved == (1, 2, 3) and result.replaced == (1, 2)
    assert result.exit_code == 0 and inspect_ocr_artifacts(source).valid == (1, 2, 3)


def test_batch_failure_preserves_prior_batches_and_resume_skips_them(capture_factory, monkeypatch, fake_execution):
    source = capture_factory(5)
    calls = []
    def execute(**kwargs):
        indices = tuple(s.capture_index for s in kwargs["screens"])
        calls.append(indices)
        if len(calls) == 2:
            raise SuryaExecutionError("synthetic timeout", capture_indices=indices, returncode=-9, stderr="bounded GPU diagnostic")
        return _batch(source, kwargs["screens"])
    monkeypatch.setattr(workflow, "run_surya_batch", execute)
    result = run_ocr(source, plan_ocr(source, inspect_ocr_artifacts(source), batch_size=2), executable="fake", engine_version="v")
    assert result.exit_code == 1 and result.saved == (1, 2)
    assert result.batches_attempted == 2 and result.batches_completed == 1
    assert result.failures[0].capture_indices == (3, 4)
    assert calls == [(1, 2), (3, 4)]
    resumed = plan_ocr(source, inspect_ocr_artifacts(source))
    assert [s.capture_index for s in resumed.work] == [3, 4, 5]


@pytest.mark.parametrize("bad", ["extra_key", "duplicate_reference", "wrong_order", "wrong_hash", "raw_cardinality"])
def test_inconsistent_batch_rejected_before_any_save(capture_factory, monkeypatch, bad):
    source = capture_factory(3)
    def execute(**kwargs):
        result = _batch(source, kwargs["screens"])
        if bad == "extra_key":
            raw = json.loads(result.raw_json)
            raw["extra"] = []
            return replace(result, raw_json=json.dumps(raw).encode())
        if bad == "raw_cardinality":
            raw = json.loads(result.raw_json)
            raw[next(iter(raw))] *= 2
            return replace(result, raw_json=json.dumps(raw).encode())
        if bad == "duplicate_reference":
            return replace(result, raw_references=result.raw_references + result.raw_references[:1])
        if bad == "wrong_order":
            return replace(result, pages=result.pages[::-1])
        return replace(result, pages=(replace(result.pages[0], content_sha256="ff"*32), *result.pages[1:]))
    monkeypatch.setattr(workflow, "run_surya_batch", execute)
    result = run_ocr(source, plan_ocr(source, inspect_ocr_artifacts(source)), executable="fake", engine_version="v")
    assert result.exit_code == 1 and result.saved == () and result.failures[0].phase == "mapping"
    assert not (source.run_dir / "analysis").exists()


def test_save_failure_keeps_earlier_screens_in_same_batch(capture_factory, monkeypatch, fake_execution):
    source = capture_factory(5)
    original_save = workflow.save_ocr_artifact
    def save(source, page, **kwargs):
        if page.capture_index == 3:
            raise OCRArtifactError("synthetic disk failure")
        return original_save(source, page, **kwargs)
    monkeypatch.setattr(workflow, "save_ocr_artifact", save)
    result = run_ocr(source, plan_ocr(source, inspect_ocr_artifacts(source)), executable="fake", engine_version="v")
    assert result.saved == (1, 2) and result.failures[0].capture_indices == (3,)
    assert result.batches_completed == 0 and len(fake_execution) == 1
    assert inspect_ocr_artifacts(source).valid == (1, 2)
    assert [s.capture_index for s in plan_ocr(source, inspect_ocr_artifacts(source)).work] == [3, 4, 5]


@pytest.mark.parametrize("point", ["execution", "save", "between_batches"])
def test_interruptions_report_commits_and_stop(capture_factory, monkeypatch, fake_execution, point):
    source = capture_factory(4)
    progress = []
    def callback(event):
        progress.append(event)
        if point == "between_batches" and event["event"] == "batch_complete":
            raise KeyboardInterrupt()
    if point == "execution":
        monkeypatch.setattr(workflow, "run_surya_batch", lambda **kw: (_ for _ in ()).throw(KeyboardInterrupt()))
    if point == "save":
        original_save = workflow.save_ocr_artifact
        def save(source, page, **kwargs):
            if page.capture_index == 2:
                raise KeyboardInterrupt()
            return original_save(source, page, **kwargs)
        monkeypatch.setattr(workflow, "save_ocr_artifact", save)
    result = run_ocr(source, plan_ocr(source, inspect_ocr_artifacts(source), batch_size=2), executable="fake", engine_version="v", on_progress=callback)
    assert result.outcome == "interrupted" and result.exit_code == 130
    assert result.saved == {"execution": (), "save": (1,), "between_batches": (1, 2)}[point]
    assert inspect_ocr_artifacts(source).valid == result.saved


def test_progress_percent_eta_and_batch_timings(capture_factory, monkeypatch, fake_execution):
    source = capture_factory(3)
    ticks = iter(range(100))
    monkeypatch.setattr(workflow.time, "perf_counter", lambda: next(ticks))
    events = []
    result = run_ocr(source, plan_ocr(source, inspect_ocr_artifacts(source), batch_size=2), executable="fake", engine_version="v", on_progress=events.append)
    starts = [e for e in events if e["event"] == "batch_start"]
    saves = [e for e in events if e["event"] == "saved"]
    assert len(starts) == 2 and starts[0]["capture_indices"] == (1, 2)
    assert saves[0]["eta_seconds"] > 0 and saves[-1]["percent"] == 100
    assert saves[-1]["eta_seconds"] == 0
    assert all(e["seconds_per_screen"] > 0 for e in events if e["event"] == "batch_complete")
    assert result.exit_code == 0


@pytest.fixture
def cli_engine(monkeypatch, fake_execution, tmp_path):
    probes = []
    def resolve(explicit):
        probes.append(("resolve", explicit))
        return tmp_path / "fake surya"
    def version(executable):
        probes.append(("version", executable))
        return "7.8.9"
    monkeypatch.setattr(cli, "resolve_surya_executable", resolve)
    monkeypatch.setattr(cli, "detect_surya_version", version)
    return probes


def test_cli_json_progress_status_resume_and_actual_metadata(capture_factory, fake_execution, cli_engine, capsys):
    source = capture_factory(3)
    before = _snapshot(source)
    assert cli.main(["ocr", str(source.run_dir), "--range", "3,1-2", "--batch-size", "2", "--json"]) == 0
    out = capsys.readouterr()
    report = json.loads(out.out)
    assert report["outcome"] == "complete" and report["counts"]["newly_saved"] == 3
    assert report["settings"]["engine_version"] == "7.8.9"
    assert "Batch 1 starting" in out.err and "ETA" in out.err and "100.0%" in out.err
    assert "OCR_TEXT_PRIVATE" not in out.out + out.err
    assert load_ocr_artifact(source, 1).engine_version == "7.8.9"
    assert len(fake_execution) == 2 and fake_execution[0]["timeout_seconds"] == 120
    cli_engine.clear()
    assert cli.main(["ocr", str(source.run_dir), "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["counts"]["skipped_valid"] == 3
    assert cli_engine == [] and len(fake_execution) == 2
    assert cli.main(["ocr-status", str(source.run_dir), "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["outcome"] == "complete"
    assert cli_engine == []
    assert _snapshot(source) == before


def test_cli_dry_run_needs_no_engine_and_writes_nothing(capture_factory, cli_engine, fake_execution, capsys):
    source = capture_factory(4)
    _seed(source, 1)
    _corrupt(source, 2)
    before = {str(p): p.read_bytes() for p in source.run_dir.rglob("*") if p.is_file()}
    assert cli.main(["ocr", str(source.run_dir), "--replace", "--range", "1-3", "--surya-executable", "/does/not/exist", "--dry-run", "--json"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["outcome"] == "planned" and report["dry_run"] is True
    assert report["planned_batches"] == [[1, 2, 3]] and report["invalid_indices"] == [2]
    assert report["counts"]["newly_saved"] == 0
    assert report["planned_replacement_indices"] == [1, 2]
    assert cli_engine == [] and fake_execution == []
    assert {str(p): p.read_bytes() for p in source.run_dir.rglob("*") if p.is_file()} == before


def test_cli_dry_run_and_status_absent_directory_are_read_only(capture_factory, cli_engine, capsys):
    source = capture_factory(5)
    assert cli.main(["ocr", str(source.run_dir), "--dry-run", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["planned_batches"] == [[1, 2, 3, 4, 5]]
    assert cli.main(["ocr-status", str(source.run_dir)]) == 0
    output = capsys.readouterr().out
    assert "Missing ranges: 1-5" in output
    assert not (source.run_dir / "analysis").exists() and cli_engine == []


def test_cli_incomplete_invalid_only_does_not_resolve_engine(capture_factory, cli_engine, capsys):
    source = capture_factory(2)
    _seed(source, 1)
    _corrupt(source, 2)
    assert cli.main(["ocr", str(source.run_dir), "--json"]) == 1
    report = json.loads(capsys.readouterr().out)
    assert report["outcome"] == "incomplete" and report["unresolved_invalid_indices"] == [2]
    assert cli_engine == []
    assert cli.main(["ocr-status", str(source.run_dir), "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["counts"]["invalid"] == 1


@pytest.mark.parametrize("extra", [
    ["--range", "4-2"], ["--range", "999"], ["--batch-size", "0"],
    ["--timeout", "nan"], ["--timeout", "0"], ["--batch-size", "not-an-int"],
])
def test_cli_usage_failure_is_json_and_does_not_run_or_write(capture_factory, cli_engine, fake_execution, capsys, extra):
    source = capture_factory(3)
    assert cli.main(["ocr", str(source.run_dir), *extra, "--json"]) == 2
    report = json.loads(capsys.readouterr().out)
    assert report["outcome"] == "failed" and report["exit_code"] == 2
    assert not (source.run_dir / "analysis").exists() and not fake_execution and not cli_engine


@pytest.mark.parametrize("command", ["ocr", "ocr-status"])
def test_invalid_source_failure_is_single_json_document(tmp_path, command, capsys):
    assert cli.main([command, str(tmp_path / "missing"), "--json"]) == 2
    assert json.loads(capsys.readouterr().out)["exit_code"] == 2


def test_cli_executor_failure_and_keyboard_interrupt_have_json_summary(capture_factory, cli_engine, monkeypatch, capsys):
    source = capture_factory(2)
    def fail(**kwargs):
        raise SuryaExecutionError("GPU failed", capture_indices=(1, 2), returncode=7, stderr="small diagnostic")
    monkeypatch.setattr(workflow, "run_surya_batch", fail)
    assert cli.main(["ocr", str(source.run_dir), "--json"]) == 1
    report = json.loads(capsys.readouterr().out)
    assert report["failures"][0]["capture_indices"] == [1, 2]
    assert report["failures"][0]["returncode"] == 7
    monkeypatch.setattr(workflow, "run_surya_batch", lambda **kw: (_ for _ in ()).throw(KeyboardInterrupt()))
    assert cli.main(["ocr", str(source.run_dir), "--json"]) == 130
    assert json.loads(capsys.readouterr().out)["outcome"] == "interrupted"
    assert inspect_ocr_artifacts(source).valid == ()


def test_cli_setup_version_error_is_not_execution_failure(capture_factory, cli_engine, monkeypatch, capsys):
    source = capture_factory(2)
    monkeypatch.setattr(cli, "detect_surya_version", lambda _: (_ for _ in ()).throw(ValueError("version unavailable")))
    assert cli.main(["ocr", str(source.run_dir), "--json"]) == 2
    report = json.loads(capsys.readouterr().out)
    assert report["failures"][0]["phase"] == "setup/inspection"
    assert not (source.run_dir / "analysis").exists()


def test_compressed_ranges():
    assert compress_indices([209, 207, 208, 201, 103, 102, 101, 101]) == "101-103,201,207-209"
    assert compress_indices([]) == ""


def test_cli_real_fake_subprocess_and_real_artifact_storage(capture_factory, tmp_path, monkeypatch, capsys):
    source = capture_factory(3)
    before = _snapshot(source)
    executable = tmp_path / "fake Surya ;$literal"
    fixture = Path(__file__).parent / "fixtures" / "fake_surya.py"
    executable.write_text(f"#!{sys.executable}\n" + fixture.read_text(), encoding="utf-8")
    executable.chmod(0o755)
    report_path = tmp_path / "invocations.jsonl"
    monkeypatch.setenv("FAKE_SURYA_REPORT", str(report_path))
    monkeypatch.setenv("DZSRIP_SURYA_EXECUTABLE", str(executable))
    monkeypatch.setattr(cli, "detect_surya_version", lambda selected: "test-installed-version")
    assert cli.main(["ocr", str(source.run_dir), "--json"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["saved_indices"] == [1, 2, 3]
    assert len(report_path.read_text().splitlines()) == 1
    assert inspect_ocr_artifacts(source).valid == (1, 2, 3)
    for i in (1, 2, 3):
        artifact = load_ocr_artifact(source, i)
        assert artifact.engine_version == "test-installed-version"
        assert artifact.raw[0]["text_lines"][0]["text"] == artifact.page.lines[0].text
    assert _snapshot(source) == before


def test_cli_default_batches_and_timeout(capture_factory, fake_execution, cli_engine, capsys):
    source = capture_factory(23)
    assert cli.main(["ocr", str(source.run_dir), "--json"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert list(map(lambda call: len(call["screens"]), fake_execution)) == [10, 10, 3]
    assert all(call["timeout_seconds"] == 120 for call in fake_execution)
    assert report["counts"]["newly_saved"] == 23 and report["batches_completed"] == 3


def test_cli_explicit_replace_repairs_regular_invalid_file(capture_factory, cli_engine, capsys):
    source = capture_factory(3)
    _seed(source, 1)
    _corrupt(source, 2)
    assert cli.main(["ocr", str(source.run_dir), "--range", "1-2", "--replace", "--json"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["replaced_indices"] == [1, 2]
    assert report["unresolved_invalid_indices"] == []
    assert inspect_ocr_artifacts(source).valid == (1, 2)


def test_replace_does_not_work_around_unsafe_artifacts(capture_factory, fake_execution, tmp_path):
    source = capture_factory(2)
    directory = source.run_dir / "analysis" / "ocr"
    directory.mkdir(parents=True)
    outside = tmp_path / "outside.json"
    outside.write_bytes(b"never touch")
    link = directory / "000001.json"
    link.symlink_to(outside)
    plan = plan_ocr(source, inspect_ocr_artifacts(source), ranges="1", replace=True)
    result = run_ocr(source, plan, executable="fake", engine_version="v")
    assert result.exit_code == 1 and result.failures[0].phase == "save"
    assert result.saved == () and link.is_symlink() and outside.read_bytes() == b"never touch"


@pytest.mark.parametrize("value", [True, None, "120", 0, -1, float("nan"), float("inf")])
def test_runner_timeout_validation_is_before_execution(capture_factory, fake_execution, value):
    source = capture_factory(2)
    with pytest.raises(ValueError, match="timeout"):
        run_ocr(source, plan_ocr(source, inspect_ocr_artifacts(source)), executable="fake", engine_version="v", timeout_seconds=value)
    assert not fake_execution and not (source.run_dir / "analysis").exists()


def test_cli_status_inspection_error_and_setup_interrupt_are_json(capture_factory, monkeypatch, capsys):
    source = capture_factory(2)
    monkeypatch.setattr(cli, "inspect_ocr_artifacts", lambda _: (_ for _ in ()).throw(OCRArtifactError("unreadable directory")))
    assert cli.main(["ocr-status", str(source.run_dir), "--json"]) == 2
    assert "unreadable directory" in json.loads(capsys.readouterr().out)["failures"][0]["reason"]
    monkeypatch.setattr(cli, "load_analysis_source", lambda _: (_ for _ in ()).throw(KeyboardInterrupt()))
    assert cli.main(["ocr", str(source.run_dir), "--json"]) == 130
    assert json.loads(capsys.readouterr().out)["outcome"] == "interrupted"


def test_human_dry_run_prints_settings_and_planned_replacement(capture_factory, cli_engine, capsys):
    source = capture_factory(2)
    _seed(source, 1)
    assert cli.main(["ocr", str(source.run_dir), "--replace", "--dry-run"]) == 0
    out = capsys.readouterr()
    assert "planned replacements: 1" in out.out
    assert "timeout=120s per invocation" in out.err
    assert "Planned batch 1: captures 1-2" in out.err
    assert cli_engine == []
