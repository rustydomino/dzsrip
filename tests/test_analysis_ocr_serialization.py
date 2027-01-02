import json
from dataclasses import asdict

import pytest

from dzsrip.analysis import OCRLine, OCRPage, load_ocr_page, save_ocr_page


def _page():
    texts = ("", "   ", " \t‘Hello’ 繁體中文。😀e\u0301 é\r\n ")
    return OCRPage(
        run_id="550e8400-e29b-41d4-a716-446655440000",
        capture_index=7, content_sha256="ab" * 32, width=100, height=60,
        raw_evidence_ref="engine:原始-42",
        lines=tuple(
            OCRLine(
                source_index=index, text=text,
                bbox=(0, -0.0, 100.0, 60),
                polygon=((0, 1.5), (100, 0), (99.25, 60), (0, 59.5))
                if index == 2 else None,
                confidence=0 if index == 0 else 1.0 if index == 1 else None,
            )
            for index, text in enumerate(texts)
        ),
    )


def _data():
    return json.loads(json.dumps({"schema_version": 1, **asdict(_page())}))


def _write(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def test_deterministic_utf8_bytes_and_lossless_round_trip(tmp_path):
    page = _page()
    first, second, third = (tmp_path / name for name in ("one", "two", "three"))
    save_ocr_page(page, first)
    save_ocr_page(page, second)
    loaded = load_ocr_page(str(first))
    save_ocr_page(loaded, third)
    encoded = first.read_bytes()

    assert encoded == second.read_bytes() == third.read_bytes()
    assert loaded == page
    assert encoded.endswith(b"\n") and not encoded.endswith(b"\n\n")
    assert not encoded.startswith(b"\xef\xbb\xbf")
    assert "繁體中文。😀e\u0301 é".encode("utf-8") in encoded
    assert b"\\r\\n" in encoded and b"\\t" in encoded
    assert b'\n  "capture_index": 7,' in encoded
    decoded = json.loads(encoded)
    assert decoded["schema_version"] == 1
    assert list(decoded) == sorted(decoded)
    assert all(list(line) == sorted(line) for line in decoded["lines"])
    assert decoded["lines"][0]["polygon"] is None
    assert decoded["lines"][2]["confidence"] is None
    assert [line.text for line in loaded.lines] == [line.text for line in page.lines]
    assert [type(n) for n in loaded.lines[0].bbox] == [int, float, float, int]
    assert type(loaded.lines[0].confidence) is int
    assert type(loaded.lines[1].confidence) is float
    assert b"-0.0" in encoded
    assert {path.name for path in tmp_path.iterdir()} == {"one", "two", "three"}


def test_zero_line_page_round_trip(tmp_path):
    data = _data()
    data["lines"] = []
    path = tmp_path / "page.json"
    _write(path, data)
    loaded = load_ocr_page(path)
    assert loaded.lines == ()
    save_ocr_page(loaded, path)
    assert load_ocr_page(path) == loaded


def test_optional_keys_may_be_absent_but_are_always_saved(tmp_path):
    data = _data()
    for line in data["lines"]:
        del line["polygon"], line["confidence"]
    path = tmp_path / "page.json"
    _write(path, data)
    page = load_ocr_page(path)
    assert all(line.polygon is None and line.confidence is None for line in page.lines)
    save_ocr_page(page, path)
    assert all(
        line["polygon"] is None and line["confidence"] is None
        for line in json.loads(path.read_bytes())["lines"]
    )


@pytest.mark.parametrize("field", [
    "schema_version", "run_id", "capture_index", "content_sha256",
    "width", "height", "raw_evidence_ref", "lines",
])
def test_required_page_fields_cannot_be_omitted(tmp_path, field):
    data = _data()
    del data[field]
    path = tmp_path / "page.json"
    _write(path, data)
    with pytest.raises(ValueError, match=rf"missing fields: .*{field}"):
        load_ocr_page(path)


@pytest.mark.parametrize("version", [None, True, False, 1.0, "1", 0, 2, [], {}])
def test_schema_version_is_a_strict_integer_one(tmp_path, version):
    data = _data()
    data["schema_version"] = version
    path = tmp_path / "page.json"
    _write(path, data)
    with pytest.raises(ValueError, match="schema_version"):
        load_ocr_page(path)


@pytest.mark.parametrize("field, value", [
    ("run_id", None), ("run_id", "not a UUID"),
    ("run_id", "550e8400-e29b-11d4-a716-446655440000"),
    ("capture_index", True), ("capture_index", 0),
    ("content_sha256", "AB" * 32), ("width", False), ("height", 1.5),
    ("raw_evidence_ref", ""), ("raw_evidence_ref", 3),
    ("lines", None), ("lines", {}), ("lines", [None]),
])
def test_loading_invalid_page_data_is_read_only(tmp_path, field, value):
    data = _data()
    data[field] = value
    path = tmp_path / "page.json"
    _write(path, data)
    before = path.read_bytes()
    with pytest.raises(ValueError, match="capture_index"):
        load_ocr_page(path)
    assert path.read_bytes() == before
    assert list(tmp_path.iterdir()) == [path]


@pytest.mark.parametrize("field", ["source_index", "text", "bbox"])
def test_required_line_fields_cannot_be_omitted(tmp_path, field):
    data = _data()
    del data["lines"][1][field]
    path = tmp_path / "page.json"
    _write(path, data)
    with pytest.raises(ValueError, match=rf"capture_index 7, source_index 1: missing fields: {field}"):
        load_ocr_page(path)


@pytest.mark.parametrize("field, value", [
    ("source_index", True), ("source_index", 0), ("source_index", 5),
    ("text", None), ("text", ["bad"]), ("bbox", None), ("bbox", {}),
    ("bbox", [0, 0, 1]), ("bbox", [0, 0, 0, 10]),
    ("bbox", [False, 0, 20, 10]), ("bbox", [0, 0, 101, 10]),
    ("polygon", {}), ("polygon", [0, 1, 2]),
    ("polygon", [[0, 0], [1], [2, 2]]),
    ("polygon", [[0, 0], [101, 0], [0, 20]]),
    ("polygon", [[0, 0], [1, 1], [2, 2]]),
    ("confidence", "0.5"), ("confidence", False), ("confidence", 1.5),
])
def test_one_bad_line_rejects_whole_page_with_context(tmp_path, field, value):
    data = _data()
    data["lines"][1][field] = value
    path = tmp_path / "page.json"
    _write(path, data)
    before = path.read_bytes()
    with pytest.raises(ValueError, match=rf"capture_index 7, source_index 1: .*{field}"):
        load_ocr_page(path)
    assert path.read_bytes() == before


@pytest.mark.parametrize("level", ["page", "line"])
def test_unknown_fields_are_not_silently_dropped(tmp_path, level):
    data = _data()
    target = data if level == "page" else data["lines"][0]
    target["unrecognized"] = "preserve in raw evidence instead"
    path = tmp_path / "page.json"
    _write(path, data)
    with pytest.raises(ValueError, match="unexpected fields: unrecognized"):
        load_ocr_page(path)


@pytest.mark.parametrize("encoded, expected", [
    (b"{", "Expecting"), (b"[]", "expected an object"),
    (b"null", "expected an object"), (b"true", "expected an object"),
    (b"\xff", "utf-8"), (b'"\\ud800"', "expected an object"),
    (b'{"schema_version": 1, "schema_version": 2}', "duplicate JSON key"),
    (b'{"lines": [{"text": "a", "text": "b"}]}', "duplicate JSON key"),
    (b'{"confidence": NaN}', "non-finite JSON number"),
    (b'{"confidence": Infinity}', "non-finite JSON number"),
    (b'{"confidence": -Infinity}', "non-finite JSON number"),
    (b'\xef\xbb\xbf{}', "BOM"),
])
def test_invalid_json_and_duplicate_keys_are_explicit(tmp_path, encoded, expected):
    path = tmp_path / "page.json"
    path.write_bytes(encoded)
    with pytest.raises(ValueError, match=expected):
        load_ocr_page(path)
    assert path.read_bytes() == encoded


@pytest.mark.parametrize("field", ["bbox", "polygon", "confidence"])
def test_exponent_overflow_is_rejected_as_nonfinite_geometry(tmp_path, field):
    data = _data()
    data["lines"][0][field] = {
        "bbox": [0, 0, "OVERFLOW", 10],
        "polygon": [[0, 0], [20, 0], [0, "OVERFLOW"]],
        "confidence": "OVERFLOW",
    }[field]
    path = tmp_path / "page.json"
    path.write_text(json.dumps(data).replace('"OVERFLOW"', "1e999"))
    with pytest.raises(ValueError, match=rf"source_index 0: .*{field}.*finite"):
        load_ocr_page(path)


def test_failed_atomic_replace_preserves_destination_and_cleans_temp(tmp_path, monkeypatch):
    from dzsrip.analysis import ocr_serialization

    path = tmp_path / "page.json"
    path.write_bytes(b"original")

    def fail_replace(temporary, destination):
        assert temporary.parent == path.parent
        assert destination == path
        assert load_ocr_page(temporary) == _page()
        raise OSError("replace failed")

    monkeypatch.setattr(ocr_serialization.Path, "replace", fail_replace)
    with pytest.raises(OSError, match="replace failed"):
        save_ocr_page(_page(), path)
    assert path.read_bytes() == b"original"
    assert list(tmp_path.iterdir()) == [path]


def test_save_requires_page_and_does_not_create_directory_hierarchy(tmp_path):
    with pytest.raises(ValueError, match="OCRPage"):
        save_ocr_page({}, tmp_path / "page.json")
    with pytest.raises(FileNotFoundError):
        save_ocr_page(_page(), tmp_path / "missing" / "page.json")
    assert list(tmp_path.iterdir()) == []
