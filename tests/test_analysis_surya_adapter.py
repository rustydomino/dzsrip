import copy
from dataclasses import asdict, replace

import pytest

from dzsrip.analysis import (
    AnalysisSource, SourceScreen, adapt_surya_page, load_ocr_page, save_ocr_page,
)


@pytest.fixture
def source(tmp_path):
    # Synthetic provenance only: no screenshot or capture files are needed here.
    return AnalysisSource(
        run_dir=tmp_path / "capture",
        run_id="550e8400-e29b-41d4-a716-446655440000",
        screens=(
            SourceScreen(1, tmp_path / "missing-1.png", "ab" * 32, 50, 30),
            SourceScreen(2, tmp_path / "missing-2.png", "cd" * 32, 100, 60),
        ),
        run_status="completed", stop_reason="requested_count_reached",
        requested_count=2, capture_mode="verified", reader="synthetic",
        warnings=(), end_of_document_reached=False,
    )


def _line(**changes):
    return {
        "text": "  Hello 火星。  ", "bbox": [10, 10.0, 40, 20.5],
        "polygon": [[10, 10.0], [40, 10], [40, 20.5], [10, 20.5]],
        "confidence": 0.01,
        "chars": [{"text": "x", "bbox": [0, 0, 100, 60]}],
        "words": [{"text": "ignored metadata"}], "original_text_good": False,
        **changes,
    }


def _payload(lines=None):
    return {"unrelated-00999-output-name": [{
        "image_bbox": [0.0, 0.0, 100.0, 60.0], "page": 17,
        "text_lines": [_line()] if lines is None else lines,
    }]}


def _result(payload):
    return next(iter(payload.values()))[0]


def _adapt(payload, source, **changes):
    return adapt_surya_page(payload, **{
        "source": source, "capture_index": 2,
        "raw_evidence_ref": "opaque:歷史-result-42", **changes,
    })


def test_provenance_is_copied_from_exact_source_screen(source, monkeypatch):
    from dzsrip.analysis import source as source_module

    def forbidden_reload(*args, **kwargs):
        pytest.fail("The adapter must not reload or revalidate a capture")

    monkeypatch.setattr(source_module, "load_analysis_source", forbidden_reload)
    monkeypatch.setattr(source_module, "validate_manifest", forbidden_reload)
    payload = _payload()
    payload["different-prefix-00002"] = payload.pop("unrelated-00999-output-name")
    page = _adapt(payload, source)
    screen = source.screens[1]

    assert page.run_id == source.run_id
    assert page.capture_index == screen.capture_index == 2
    assert page.content_sha256 == screen.content_sha256
    assert (page.width, page.height) == (screen.width, screen.height)
    assert page.raw_evidence_ref == "opaque:歷史-result-42"
    assert page.lines[0].confidence == 0.01
    assert page.lines[0].bbox == (10, 10.0, 40, 20.5)
    assert [type(value) for value in page.lines[0].bbox] == [int, float, int, float]


def test_every_text_observation_is_preserved_in_engine_order(source):
    texts = ("", "   ", "\t", "繁體中文。", " ‘Hello’ 火星😀e\u0301 é\r\n ", "<b>&amp;</b>")
    payload = _payload([
        _line(
            text=text, bbox=[50 if i % 2 else 0, 50 - i, 70 if i % 2 else 20, 60 - i],
            polygon=None, confidence=0,
        )
        for i, text in enumerate(texts)
    ])
    page = _adapt(payload, source)
    assert tuple(line.text for line in page.lines) == texts
    assert tuple(line.source_index for line in page.lines) == tuple(range(len(texts)))
    assert all(line.confidence == 0 for line in page.lines)


@pytest.mark.parametrize("mode", ["missing", "null", "present"])
def test_optional_observations_preserve_values_and_orientation(source, mode):
    line = _line(
        bbox=[0, 0, 30, 30], confidence=1,
        polygon=[[0.5, 15], [15, 0.5], [29.5, 15], [15, 29.5]],
    )
    if mode == "missing":
        del line["polygon"], line["confidence"]
    elif mode == "null":
        line["polygon"] = line["confidence"] = None
    page = _adapt(_payload([line]), source)
    observed = page.lines[0]
    if mode == "present":
        assert observed.confidence == 1
        assert observed.polygon == tuple(tuple(point) for point in line["polygon"])
    else:
        assert observed.polygon is None and observed.confidence is None


def test_empty_detection_is_a_valid_zero_line_observation(source):
    page = _adapt(_payload([]), source)
    assert page.lines == ()
    assert page.capture_index == 2
    assert not hasattr(page, "blank")


def test_extra_engine_metadata_is_ignored_without_mutation_or_aliasing(source):
    payload = _payload()
    raw_page = _result(payload)
    raw_page["unknown_engine_field"] = {"nested": [False, None, "value"]}
    raw_page["run_id"] = "engine metadata cannot replace capture identity"
    raw_page["text_lines"][0]["source_index"] = 9000
    before = copy.deepcopy(payload)
    source_before = asdict(source)
    page = _adapt(payload, source)

    assert payload == before
    assert asdict(source) == source_before
    assert page.run_id == source.run_id
    assert page.lines[0].source_index == 0
    assert set(asdict(page.lines[0])) == {"text", "source_index", "bbox", "polygon", "confidence"}
    assert page.lines[0].text == raw_page["text_lines"][0]["text"]
    raw_page["text_lines"][0]["bbox"][0] = 99
    raw_page["text_lines"][0]["polygon"][0][0] = 99
    assert page.lines[0].bbox[0] == 10
    assert page.lines[0].polygon[0][0] == 10


def test_adapter_output_round_trips_through_existing_serializer(source, tmp_path):
    page = _adapt(_payload([_line(), _line(text="", polygon=None, confidence=None)]), source)
    one, two = tmp_path / "one.json", tmp_path / "two.json"
    save_ocr_page(page, one)
    loaded = load_ocr_page(one)
    save_ocr_page(loaded, two)
    assert loaded == page
    assert one.read_bytes() == two.read_bytes()


@pytest.mark.parametrize("payload, field", [
    (None, "payload"), ([], "payload"), ({}, "payload"),
    ({"a": [], "b": []}, "payload"), ({7: [{}]}, "result key"),
    ({"a": {}}, "result pages"), ({"a": None}, "result pages"),
    ({"a": ({},)}, "result pages"), ({"a": []}, "exactly one result page"),
    ({"a": [{}, {}]}, "exactly one result page"),
    ({"a": [None]}, "result page"), ({"a": [[]]}, "result page"),
    ({"a": [{}]}, "text_lines"),
    ({"a": [{"text_lines": []}]}, "image_bbox"),
])
def test_malformed_or_ambiguous_wrapper_is_rejected(source, payload, field):
    with pytest.raises(ValueError, match=rf"capture_index 2: .*{field}"):
        _adapt(payload, source)


@pytest.mark.parametrize("field, value", [
    ("text_lines", None), ("text_lines", {}), ("text_lines", ()),
    ("page", True), ("page", False), ("page", 0), ("page", -1),
    ("page", 1.0), ("page", "1"), ("page", None),
    ("image_bbox", None), ("image_bbox", (0, 0, 100, 60)),
    ("image_bbox", [0, 0, 100]), ("image_bbox", [0, 0, 100, 60, 1]),
    ("image_bbox", [False, 0, 100, 60]),
    ("image_bbox", [0, 0, "100", 60]),
    ("image_bbox", [0, 0, float("inf"), 60]),
    ("image_bbox", [0, float("nan"), 100, 60]),
    ("image_bbox", [1, 0, 101, 60]), ("image_bbox", [0, -1, 100, 59]),
    ("image_bbox", [0, 0, 99, 60]), ("image_bbox", [0, 0, 100, 61]),
    ("image_bbox", [100, 60, 0, 0]),
])
def test_invalid_page_structure_and_image_extent_fail(source, field, value):
    payload = _payload()
    _result(payload)[field] = value
    with pytest.raises(ValueError, match=rf"capture_index 2: .*{field}"):
        _adapt(payload, source)


def test_surya_page_is_optional_and_never_the_capture_index(source):
    payload = _payload()
    assert _adapt(payload, source).capture_index == 2
    del _result(payload)["page"]
    assert _adapt(payload, source).capture_index == 2


@pytest.mark.parametrize("entry", [None, "line", [], 1])
def test_nonobject_line_rejects_entire_page_with_original_position(source, entry):
    payload = _payload([_line(), entry, _line()])
    with pytest.raises(ValueError, match="capture_index 2, source_index 1: text_lines"):
        _adapt(payload, source)


@pytest.mark.parametrize("field", ["text", "bbox"])
def test_missing_required_line_field_is_not_silently_defaulted(source, field):
    line = _line()
    del line[field]
    with pytest.raises(ValueError, match=rf"capture_index 2, source_index 1: missing {field}"):
        _adapt(_payload([_line(), line]), source)


@pytest.mark.parametrize("field, value", [
    ("text", None), ("text", 123), ("text", ["text"]),
    ("bbox", None), ("bbox", {}), ("bbox", (0, 0, 20, 10)),
    ("bbox", [0, 0, 20]), ("bbox", [0, 0, 0, 10]),
    ("bbox", [20, 0, 10, 10]), ("bbox", [-1, 0, 20, 10]),
    ("bbox", [0, 0, 101, 10]), ("bbox", [0, 0, 20, 61]),
    ("bbox", [False, 0, 20, 10]), ("bbox", [0, 0, "20", 10]),
    ("bbox", [0, 0, float("nan"), 10]),
    ("bbox", [0, 0, 20, float("inf")]),
    ("polygon", {}), ("polygon", ()), ("polygon", []),
    ("polygon", [0, 1, 2]), ("polygon", [[0, 0], [20], [0, 10]]),
    ("polygon", [[0, 0], [20, 0], [0, 10, 5]]),
    ("polygon", [[0, 0], [10, 10], [20, 20]]),
    ("polygon", [[10, 10], [101, 10], [40, 20]]),
    ("polygon", [[10, 10], [40, 10], [40, 61]]),
    ("polygon", [[10, 10], [True, 10], [40, 20]]),
    ("polygon", [[10, 10], [40, 10], [40, float("inf")]]),
    ("confidence", "0.9"), ("confidence", True),
    ("confidence", -0.1), ("confidence", 1.1),
    ("confidence", float("nan")), ("confidence", float("inf")),
])
def test_bad_observation_rejects_whole_result_without_mutating_input(source, field, value):
    payload = _payload([_line(), _line(**{field: value}), _line()])
    # repr also gives a stable comparison for deliberate NaN fixtures.
    before = repr(payload)
    with pytest.raises(ValueError, match=rf"capture_index 2, source_index 1: .*{field}"):
        _adapt(payload, source)
    assert repr(payload) == before


@pytest.mark.parametrize("index", [True, False, 0, -1, 2.0, "2", None, 3])
def test_requested_capture_index_must_match_exactly_one_screen(source, index):
    with pytest.raises(ValueError, match="capture_index"):
        _adapt(_payload(), source, capture_index=index)


def test_ambiguous_source_records_are_rejected(source):
    ambiguous = replace(source, screens=(source.screens[1], source.screens[1]))
    with pytest.raises(ValueError, match="capture_index 2: ambiguous SourceScreen"):
        _adapt(_payload(), ambiguous)


@pytest.mark.parametrize("field, value", [
    ("run_id", "invalid"), ("run_id", None), ("run_id", "550e8400-e29b-11d4-a716-446655440000"),
])
def test_invalid_capture_identity_is_not_repaired(source, field, value):
    invalid_source = replace(source, **{field: value})
    with pytest.raises(ValueError, match=rf"capture_index 2: {field}"):
        _adapt(_payload(), invalid_source)


def test_invalid_source_hash_is_rejected_by_existing_model(source):
    bad_screen = replace(source.screens[1], content_sha256="bad hash")
    with pytest.raises(ValueError, match="capture_index 2: content_sha256"):
        _adapt(_payload(), replace(source, screens=(bad_screen,)))


@pytest.mark.parametrize("reference", [None, "", " \t", 1])
def test_raw_reference_must_be_valid_and_is_never_invented(source, reference):
    with pytest.raises(ValueError, match="capture_index 2: raw_evidence_ref"):
        _adapt(_payload(), source, raw_evidence_ref=reference)


def test_source_must_be_supplied_as_analysis_source():
    with pytest.raises(ValueError, match="capture_index 2: source"):
        _adapt(_payload(), None)
