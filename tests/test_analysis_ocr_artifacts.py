import errno
import json
import os
from dataclasses import replace
from hashlib import sha256
from pathlib import Path

import pytest
from PIL import Image

from dzsrip.analysis import (
    OCRArtifactError, OCRLine, OCRPage, inspect_ocr_artifacts,
    load_analysis_source, load_ocr_artifact, load_ocr_page,
    save_ocr_artifact, save_ocr_page,
)
from dzsrip.capture.validator import validate_manifest


@pytest.fixture
def source(tmp_path):
    root = tmp_path / "capture with spaces"
    (root / "raw").mkdir(parents=True)
    (root / "content").mkdir()
    records = []
    for index in range(1, 4):
        for folder in ("raw", "content"):
            Image.new("RGB", (100, 60), (index, 2, 3)).save(root / folder / f"{index:06d}.png")
        records.append({
            "index": index, "timestamp_utc": "2027-01-01T00:00:30+00:00",
            "raw_viewport": f"raw/{index:06d}.png",
            "content_image": f"content/{index:06d}.png",
            "content_sha256": sha256((root / "content" / f"{index:06d}.png").read_bytes()).hexdigest(),
        })
    (root / "manifest.jsonl").write_text("".join(json.dumps(r) + "\n" for r in records))
    (root / "run.json").write_text(json.dumps({
        "run_id": "550e8400-e29b-41d4-a716-446655440000",
        "run_status": "completed", "stop_reason": "requested_count_reached",
        "screens_saved": 3, "requested_count": 3, "capture_mode": "fast", "reader": "synthetic",
        "started_utc": "2027-01-01T00:00:00+00:00", "finished_utc": "2027-01-01T00:01:00+00:00",
    }))
    return load_analysis_source(root)


def _page(source, index=1, *, empty=False):
    screen = next(s for s in source.screens if s.capture_index == index)
    texts = ("", "   ", " \t‘Hello’ 繁體中文。😀e\u0301 é\r\n ")
    return OCRPage(
        source.run_id, index, screen.content_sha256, screen.width, screen.height,
        f"opaque:test:{index}", () if empty else tuple(
            OCRLine(i, text, (0, -0.0, 100.0, 60),
                    ((0, 0), (100, 0), (100, 60), (0, 60)) if i == 2 else None,
                    0 if i == 0 else None)
            for i, text in enumerate(texts)
        ),
    )


def _save(source, page=None, **changes):
    return save_ocr_artifact(source, page or _page(source), **{
        "raw_evidence": [{
            "text_lines": [{"text": "  原始 text \t\r\n", "chars": [{"text": "原", "bbox": [1, 2, 3.5, 4]}],
                            "words": [{"text": "  preserved  "}], "extra": [False, None, 0.0]}],
            "image_bbox": [0, 0, 100, 60], "page": 1,
        }],
        "engine": "surya", "engine_version": "0.17.1",
        "configuration": {"disable_math": True, "nested": {"values": [1, 1.0, None]}},
        **changes,
    })


def _evidence(source):
    paths = [source.run_dir / "run.json", source.run_dir / "manifest.jsonl"]
    paths += list((source.run_dir / "raw").glob("*.png"))
    paths += list((source.run_dir / "content").glob("*.png"))
    return {str(path.relative_to(source.run_dir)): path.read_bytes() for path in paths}


def _rewrite(path, change):
    data = json.loads(path.read_bytes())
    change(data)
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def _assert_no_temporaries(source):
    directory = source.run_dir / "analysis" / "ocr"
    assert not directory.exists() or not list(directory.glob("*.tmp"))


def test_self_contained_deterministic_roundtrip_and_legacy_format(source, tmp_path):
    before = _evidence(source)
    page = _page(source)
    path = _save(source, page)
    assert path == source.run_dir / "analysis" / "ocr" / "000001.json"
    original = path.read_bytes()
    loaded = load_ocr_artifact(source, 1)
    assert loaded.page == page
    assert loaded.engine == "surya" and loaded.engine_version == "0.17.1"
    assert loaded.configuration["disable_math"] is True
    assert loaded.raw[0]["text_lines"][0]["chars"][0]["bbox"] == [1, 2, 3.5, 4]
    assert loaded.raw[0]["text_lines"][0]["words"][0]["text"] == "  preserved  "
    assert loaded.raw[0]["text_lines"][0]["text"] == "  原始 text \t\r\n"
    assert original.endswith(b"\n") and not original.endswith(b"\n\n")
    assert not original.startswith(b"\xef\xbb\xbf")
    assert "繁體中文。😀e\u0301 é".encode() in original
    data = json.loads(original)
    assert set(data) == {"schema_version", "engine", "engine_version", "configuration", "normalized", "raw"}
    assert data["schema_version"] == data["normalized"]["schema_version"] == 1
    assert list(data) == sorted(data)
    assert b'\n  "configuration": {' in original
    _save(source, page, replace=True)
    assert path.read_bytes() == original
    # Re-saving loaded logical data preserves bytes and the standalone normalized schema.
    save_ocr_artifact(source, loaded.page, raw_evidence=loaded.raw, engine=loaded.engine,
                      engine_version=loaded.engine_version, configuration=loaded.configuration, replace=True)
    assert path.read_bytes() == original
    normalized = tmp_path / "normalized.json"
    save_ocr_page(page, normalized)
    assert json.loads(normalized.read_bytes()) == data["normalized"]
    assert load_ocr_page(normalized) == page
    assert _evidence(source) == before
    assert validate_manifest(source.run_dir, check_images=True)["valid"] is True
    assert sorted(p.name for p in path.parent.iterdir()) == ["000001.json"]


def test_multiple_engines_and_explicit_replacement_are_per_screenshot(source):
    first = _save(source, _page(source, 1))
    other_raw = {"regions": [{"label": "invented data", "points": [2, 1]}]}
    _save(source, _page(source, 2), engine="invented-engine", engine_version="2", raw_evidence=other_raw,
          configuration={})
    second_before = load_ocr_artifact(source, 2)
    _save(source, _page(source, 1), engine="invented-engine", replace=True, raw_evidence={})
    assert load_ocr_artifact(source, 1).engine == "invented-engine"
    assert load_ocr_artifact(source, 2) == second_before
    assert second_before.raw == other_raw
    assert sorted(p.name for p in first.parent.iterdir()) == ["000001.json", "000002.json"]


@pytest.mark.parametrize("empty", [False, True])
def test_empty_pages_and_empty_text_lines_are_valid(source, empty):
    page = _page(source, empty=empty)
    _save(source, page, raw_evidence=[])
    assert load_ocr_artifact(source, 1).page == page
    assert inspect_ocr_artifacts(source).valid == (1,)


@pytest.mark.parametrize("field, value", [
    ("run_id", "90d72304-0756-49f7-ab40-26f750498dba"),
    ("capture_index", 2), ("capture_index", 999),
    ("content_sha256", "ff"*32), ("width", 101), ("height", 61),
])
def test_save_requires_full_source_binding_before_creating_directories(source, field, value):
    page = replace(_page(source), **{field: value})
    with pytest.raises(OCRArtifactError, match="capture_index .*analysis/ocr"):
        _save(source, page)
    assert not (source.run_dir / "analysis").exists()


@pytest.mark.parametrize("field, value", [
    ("run_id", "90d72304-0756-49f7-ab40-26f750498dba"), ("capture_index", 2),
    ("content_sha256", "ff"*32), ("width", 101), ("height", 61),
])
def test_internal_provenance_cannot_be_substituted_by_filename(source, field, value):
    path = _save(source)
    _rewrite(path, lambda data: data["normalized"].update({field: value}))
    with pytest.raises(OCRArtifactError, match="provenance"):
        load_ocr_artifact(source, 1)


def test_duplicate_membership_and_invalid_arguments_are_explicit(source):
    duplicate = replace(source, screens=(source.screens[0], source.screens[0]))
    for operation in (
        lambda: _save(duplicate), lambda: load_ocr_artifact(duplicate, 1),
        lambda: inspect_ocr_artifacts(duplicate),
    ):
        with pytest.raises(OCRArtifactError, match="unique source screen"):
            operation()
    for index in (True, 0, -1, 1.0, "1", 999):
        with pytest.raises(OCRArtifactError, match="capture_index"):
            load_ocr_artifact(source, index)
    for operation in (
        lambda: load_ocr_artifact(None, 1), lambda: inspect_ocr_artifacts(None),
        lambda: save_ocr_artifact(source, {}, raw_evidence=[], engine="x", engine_version="1", configuration={}),
    ):
        with pytest.raises(OCRArtifactError):
            operation()


def test_more_than_six_digits_and_equal_image_hashes_do_not_collapse_screens(source):
    first = source.screens[0]
    large = replace(first, capture_index=1234567)
    source = replace(source, screens=(first, large))
    _save(source, _page(source, 1))
    path = _save(source, _page(source, 1234567))
    assert path.name == "1234567.json"
    assert inspect_ocr_artifacts(source).valid == (1, 1234567)


@pytest.mark.parametrize("field, value", [
    ("engine", ""), ("engine", " \t"), ("engine", None), ("engine", 1),
    ("engine_version", ""), ("engine_version", False), ("engine_version", "\ud800"),
    ("configuration", []), ("configuration", None), ("configuration", {1: "bad key"}),
    ("configuration", {"x": float("nan")}), ("configuration", {"x": (1, 2)}),
    ("raw_evidence", None), ("raw_evidence", "JSON is not a string"), ("raw_evidence", 1),
    ("raw_evidence", True), ("raw_evidence", ([],)),
    ("raw_evidence", [{"x": float("inf")}]), ("raw_evidence", {"x": b"bytes"}),
    ("raw_evidence", {False: "bad key"}), ("raw_evidence", {"x": "\ud800"}),
    ("replace", "yes"),
])
def test_invalid_save_data_is_rejected_before_any_artifact_is_created(source, field, value):
    with pytest.raises(OCRArtifactError, match="capture_index 1: .*000001.json"):
        _save(source, **{field: value})
    assert not (source.run_dir / "analysis").exists()


def test_cycles_are_rejected_without_modifying_caller_data(source):
    raw = []
    raw.append(raw)
    with pytest.raises(OCRArtifactError, match="cyclic JSON"):
        _save(source, raw_evidence=raw)
    assert raw[0] is raw
    assert not (source.run_dir / "analysis").exists()


@pytest.mark.parametrize("field", ["schema_version", "engine", "engine_version", "configuration", "normalized", "raw"])
def test_missing_envelope_fields_are_not_defaulted(source, field):
    path = _save(source)
    _rewrite(path, lambda data: data.pop(field))
    with pytest.raises(OCRArtifactError, match="missing fields"):
        load_ocr_artifact(source, 1)


@pytest.mark.parametrize("version", [None, True, 1.0, "1", 0, 2])
@pytest.mark.parametrize("nested", [False, True])
def test_versions_are_independent_strict_integer_one(source, version, nested):
    path = _save(source)
    _rewrite(path, lambda data: (data["normalized"] if nested else data).update(schema_version=version))
    with pytest.raises(OCRArtifactError, match="schema_version"):
        load_ocr_artifact(source, 1)


@pytest.mark.parametrize("field, value", [
    ("engine", ""), ("engine_version", None), ("configuration", []),
    ("raw", None), ("raw", "text"), ("raw", 0), ("raw", False), ("normalized", {}),
])
def test_invalid_loaded_metadata_or_normalized_data_fail(source, field, value):
    path = _save(source)
    _rewrite(path, lambda data: data.update({field: value}))
    with pytest.raises(OCRArtifactError):
        load_ocr_artifact(source, 1)


@pytest.mark.parametrize("level", ["outer", "normalized", "line"])
def test_unknown_keys_reject_instead_of_losing_data(source, level):
    path = _save(source)
    def add(data):
        target = data if level == "outer" else data["normalized"]
        if level == "line":
            target = target["lines"][0]
        target["unexpected"] = "synthetic"
    _rewrite(path, add)
    with pytest.raises(OCRArtifactError, match="unexpected fields"):
        load_ocr_artifact(source, 1)


@pytest.mark.parametrize("payload, message", [
    (b"{truncated", "Expecting"), (b"\xff", "utf-8"),
    (b"[]", "expected an object"), (b"null", "expected an object"),
    (b'{"schema_version":1,"schema_version":1}', "duplicate JSON key"),
    (b'{"raw":{"x":1,"x":2}}', "duplicate JSON key"),
    (b'{"raw":[{"x":1,"x":2}]}', "duplicate JSON key"),
    (b'{"normalized":{"text":"a","text":"b"}}', "duplicate JSON key"),
    (b'{"raw":{"x":NaN}}', "non-finite"),
    (b'{"configuration":{"x":Infinity}}', "non-finite"),
    (b'{"raw":{"x":1e999}}', "non-finite"),
    (b'\xef\xbb\xbf{}', "BOM"),
])
def test_strict_json_reader_covers_nested_raw_and_overflow(source, payload, message):
    path = _save(source)
    path.write_bytes(payload)
    with pytest.raises(OCRArtifactError, match=message):
        load_ocr_artifact(source, 1)
    assert path.read_bytes() == payload


def test_load_is_structure_and_provenance_only_and_never_reads_images(source, monkeypatch):
    from dzsrip.analysis import source as source_module
    path = _save(source)
    _rewrite(path, lambda data: data.update(engine="totally-independent", raw={"different": [True]}))
    for screen in source.screens:
        screen.content_path.unlink()
    monkeypatch.setattr(source_module, "load_analysis_source", lambda *a: pytest.fail("capture reload"))
    monkeypatch.setattr(source_module, "validate_manifest", lambda *a, **k: pytest.fail("capture validation"))
    assert load_ocr_artifact(source, 1).raw == {"different": [True]}
    assert inspect_ocr_artifacts(source).valid == (1,)


@pytest.mark.parametrize("corrupt", [False, True])
def test_default_never_overwrites_valid_or_corrupt_file(source, corrupt):
    path = _save(source)
    if corrupt:
        path.write_bytes(b"corrupt existing artifact")
    before = path.read_bytes()
    with pytest.raises(OCRArtifactError, match="already exists"):
        _save(source, engine_version="2")
    assert path.read_bytes() == before
    _save(source, engine_version="2", replace=True)
    assert load_ocr_artifact(source, 1).engine_version == "2"
    _assert_no_temporaries(source)


def test_no_clobber_publish_protects_a_competing_file(source, monkeypatch):
    from dzsrip.analysis import ocr_artifacts as storage
    path = source.run_dir / "analysis" / "ocr" / "000001.json"
    original_link = storage.os.link
    def competing_link(*args, **kwargs):
        path.write_bytes(b"competitor owns this file")
        return original_link(*args, **kwargs)
    monkeypatch.setattr(storage.os, "link", competing_link)
    with pytest.raises(OCRArtifactError, match="already exists"):
        _save(source)
    assert path.read_bytes() == b"competitor owns this file"
    _assert_no_temporaries(source)


@pytest.mark.parametrize("existing", [False, True])
@pytest.mark.parametrize("failure", ["write", "fsync", "publish"])
def test_atomic_failures_preserve_previous_file_and_remove_temporary(source, monkeypatch, existing, failure):
    from dzsrip.analysis import ocr_artifacts as storage
    path = _save(source) if existing else source.run_dir / "analysis" / "ocr" / "000001.json"
    previous = path.read_bytes() if existing else None
    def disk_full(*args, **kwargs):
        raise OSError(errno.ENOSPC, "synthetic disk full")
    if failure == "write":
        real_fdopen = storage.os.fdopen
        class PartialWrite:
            def __init__(self, fd, mode):
                self.stream = real_fdopen(fd, mode)
            def __enter__(self):
                return self
            def __exit__(self, *args):
                self.stream.close()
            def write(self, data):
                self.stream.write(data[:20])
                disk_full()
        monkeypatch.setattr(storage.os, "fdopen", PartialWrite)
    elif failure == "fsync":
        monkeypatch.setattr(storage.os, "fsync", disk_full)
    else:
        monkeypatch.setattr(storage.os, "replace" if existing else "link", disk_full)
    with pytest.raises(OCRArtifactError, match="synthetic disk full"):
        _save(source, replace=existing)
    assert path.read_bytes() == previous if existing else not path.exists()
    _assert_no_temporaries(source)


def test_serialization_failure_preserves_existing_bytes(source):
    path = _save(source)
    previous = path.read_bytes()
    with pytest.raises(OCRArtifactError):
        _save(source, replace=True, raw_evidence={"not JSON": object()})
    assert path.read_bytes() == previous
    _assert_no_temporaries(source)


def test_independent_commits_survive_a_later_failure(source, monkeypatch):
    from dzsrip.analysis import ocr_artifacts as storage
    _save(source, _page(source, 1))
    _save(source, _page(source, 2))
    def fail(*args, **kwargs):
        raise PermissionError("synthetic publication denial")
    with monkeypatch.context() as context:
        context.setattr(storage.os, "link", fail)
        with pytest.raises(OCRArtifactError, match="publication denial"):
            _save(source, _page(source, 3))
    inventory = inspect_ocr_artifacts(source)
    assert inventory.valid == (1, 2) and inventory.missing == (3,) and inventory.invalid == ()
    _assert_no_temporaries(source)


def test_inventory_absent_directory_is_read_only_and_reports_all_missing(source):
    before = _evidence(source)
    inventory = inspect_ocr_artifacts(source)
    assert inventory.valid == () and inventory.missing == (1, 2, 3) and inventory.invalid == ()
    assert not (source.run_dir / "analysis").exists()
    with pytest.raises(OCRArtifactError, match="missing"):
        load_ocr_artifact(source, 1)
    assert not (source.run_dir / "analysis").exists()
    assert _evidence(source) == before


def test_inventory_classifies_only_source_screens_without_repair(source):
    first = _save(source, _page(source, 1, empty=True))
    third = _save(source, _page(source, 3))
    third.write_bytes(b"corrupt")
    (first.parent / "999999.json").write_bytes(b"stray data")
    before = {p.name: p.read_bytes() for p in first.parent.iterdir()}
    inventory = inspect_ocr_artifacts(source)
    assert inventory.valid == (1,) and inventory.missing == (2,)
    assert tuple(index for index, _ in inventory.invalid) == (3,)
    assert "000003.json" in inventory.invalid[0][1]
    assert {p.name: p.read_bytes() for p in first.parent.iterdir()} == before


@pytest.mark.parametrize("component", ["analysis", "ocr"])
def test_symlinked_storage_directories_are_rejected_for_all_operations(source, tmp_path, component):
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "sentinel").write_bytes(b"unchanged")
    link = source.run_dir / "analysis"
    if component == "ocr":
        link.mkdir()
        link = link / "ocr"
    link.symlink_to(outside, target_is_directory=True)
    for operation in (lambda: _save(source), lambda: load_ocr_artifact(source, 1), lambda: inspect_ocr_artifacts(source)):
        with pytest.raises(OCRArtifactError):
            operation()
    assert sorted(p.name for p in outside.iterdir()) == ["sentinel"]
    assert (outside / "sentinel").read_bytes() == b"unchanged"


@pytest.mark.parametrize("kind", ["symlink", "dangling", "directory", "fifo"])
def test_artifact_must_be_regular_and_never_follows_links(source, tmp_path, kind):
    directory = source.run_dir / "analysis" / "ocr"
    directory.mkdir(parents=True)
    target = directory / "000001.json"
    outside = tmp_path / "outside.json"
    if kind == "symlink":
        outside.write_bytes(b"outside is untouched")
        target.symlink_to(outside)
    elif kind == "dangling":
        target.symlink_to(outside)
    elif kind == "directory":
        target.mkdir()
    else:
        os.mkfifo(target)
    for operation in (lambda: _save(source), lambda: _save(source, replace=True), lambda: load_ocr_artifact(source, 1)):
        with pytest.raises(OCRArtifactError, match="regular file"):
            operation()
    inventory = inspect_ocr_artifacts(source)
    assert tuple(index for index, _ in inventory.invalid) == (1,)
    assert inventory.missing == (2, 3)
    assert outside.read_bytes() == b"outside is untouched" if kind == "symlink" else not outside.exists()


@pytest.mark.parametrize("component", ["analysis", "ocr"])
def test_directory_permissions_are_errors_not_missing(source, monkeypatch, component):
    from dzsrip.analysis import ocr_artifacts as storage
    _save(source)
    original_open = storage.os.open
    def denied(path, *args, **kwargs):
        if path == component:
            raise PermissionError("synthetic directory denial")
        return original_open(path, *args, **kwargs)
    monkeypatch.setattr(storage.os, "open", denied)
    with pytest.raises(OCRArtifactError, match="directory.*inaccessible"):
        inspect_ocr_artifacts(source)
    with pytest.raises(OCRArtifactError, match="directory denial"):
        load_ocr_artifact(source, 1)


def test_unreadable_expected_artifact_is_invalid_not_missing(source, monkeypatch):
    from dzsrip.analysis import ocr_artifacts as storage
    _save(source)
    original_open = storage.os.open
    def denied(path, *args, **kwargs):
        if path == "000001.json":
            raise PermissionError("synthetic file denial")
        return original_open(path, *args, **kwargs)
    monkeypatch.setattr(storage.os, "open", denied)
    inventory = inspect_ocr_artifacts(source)
    assert inventory.valid == () and inventory.missing == (2, 3)
    assert tuple(index for index, _ in inventory.invalid) == (1,)
    assert "file denial" in inventory.invalid[0][1]


def test_inventory_directory_listing_denial_is_not_all_missing(source, monkeypatch):
    from dzsrip.analysis import ocr_artifacts as storage
    _save(source)
    def denied(*args, **kwargs):
        raise PermissionError("synthetic listing denial")
    monkeypatch.setattr(storage.os, "scandir", denied)
    with pytest.raises(OCRArtifactError, match="directory.*listing denial"):
        inspect_ocr_artifacts(source)


@pytest.mark.parametrize("component", ["analysis", "ocr"])
def test_regular_files_at_storage_directory_paths_are_rejected(source, component):
    target = source.run_dir / "analysis"
    if component == "ocr":
        target.mkdir()
        target = target / "ocr"
    target.write_bytes(b"unexpected file, never overwrite")
    for operation in (lambda: _save(source), lambda: load_ocr_artifact(source, 1), lambda: inspect_ocr_artifacts(source)):
        with pytest.raises(OCRArtifactError):
            operation()
    assert target.read_bytes() == b"unexpected file, never overwrite"


def test_invalid_normalized_geometry_is_not_bypassed_by_the_envelope(source):
    path = _save(source)
    _rewrite(path, lambda data: data["normalized"]["lines"][0].update(bbox=[0, 0, 0, 1]))
    with pytest.raises(OCRArtifactError, match="source_index 0: bbox"):
        load_ocr_artifact(source, 1)
    assert tuple(index for index, _ in inspect_ocr_artifacts(source).invalid) == (1,)


def test_loaded_raw_and_configuration_are_detached_json_data(source):
    _save(source)
    loaded = load_ocr_artifact(source, 1)
    loaded.raw[0]["text_lines"].clear()
    loaded.configuration.clear()
    again = load_ocr_artifact(source, 1)
    assert again.raw[0]["text_lines"]
    assert again.configuration["disable_math"] is True


def test_nonsearchable_directory_is_a_global_inventory_error(source, monkeypatch):
    from dzsrip.analysis import ocr_artifacts as storage
    _save(source)
    monkeypatch.setattr(storage.os, "access", lambda *args, **kwargs: False)
    with pytest.raises(OCRArtifactError, match="directory.*not readable/searchable"):
        inspect_ocr_artifacts(source)
