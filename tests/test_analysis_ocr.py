from dataclasses import FrozenInstanceError, replace
from pathlib import Path

import pytest

from dzsrip.analysis import OCRLine, OCRPage, SourceScreen


RUN_ID = "550e8400-e29b-41d4-a716-446655440000"


def _line(**changes):
    return OCRLine(**{
        "source_index": 0, "text": "  火星。 Hello!  ",
        "bbox": (0, 0, 20, 10), **changes,
    })


def _page(**changes):
    return OCRPage(**{
        "run_id": RUN_ID, "capture_index": 1, "content_sha256": "ab" * 32,
        "width": 100, "height": 60, "raw_evidence_ref": "raw:example-42",
        "lines": (_line(),), **changes,
    })


def test_source_provenance_and_distinct_screen_identity():
    screen = SourceScreen(1, Path("/unused/content.png"), "ab" * 32, 100, 60)
    page = _page(
        capture_index=screen.capture_index, content_sha256=screen.content_sha256,
        width=screen.width, height=screen.height,
    )
    another_run = replace(page, run_id="90d72304-0756-49f7-ab40-26f750498dba")
    another_screen = replace(page, capture_index=2)
    assert len({page, another_run, another_screen}) == 3
    assert page.content_sha256 == another_screen.content_sha256
    assert not hasattr(page, "content_path")


def test_records_and_nested_collections_are_immutable():
    line = _line(polygon=((0, 0), (20, 0), (10, 10)))
    page = _page(lines=(line,))
    with pytest.raises(FrozenInstanceError):
        page.width = 200
    with pytest.raises(FrozenInstanceError):
        line.text = "changed"
    with pytest.raises(TypeError):
        page.lines[0] = line
    with pytest.raises(TypeError):
        line.bbox[0] = 10
    with pytest.raises(TypeError):
        line.polygon[0][0] = 10
    assert not hasattr(page, "__dict__")
    assert not hasattr(line, "__dict__")


def test_empty_pages_and_all_text_observations_preserve_engine_order():
    assert _page(lines=()).lines == ()
    texts = ("", "   ", "\t", " ‘Hello’ 火星。\r\n😀e\u0301 é ")
    lines = tuple(
        _line(source_index=index, text=text, bbox=(0, 50 - index, 20, 60 - index))
        for index, text in enumerate(texts)
    )
    assert _page(lines=lines).lines == lines
    assert tuple(line.text for line in lines) == texts


@pytest.mark.parametrize("confidence", [None, 0, 0.0, 0.0001, 0.98, 1, 1.0])
def test_confidence_is_retained_without_filtering(confidence):
    line = _line(confidence=confidence)
    assert _page(lines=(line,)).lines[0].confidence is confidence


@pytest.mark.parametrize("reverse", [False, True])
def test_fractional_rotated_polygon_and_padded_box(reverse):
    polygon = ((5.5, 0.25), (20.25, 5.5), (15.5, 20.25), (0.25, 15.5))
    if reverse:
        polygon = polygon[::-1]
    line = _line(bbox=(0, 0, 25, 25), polygon=polygon)
    assert _page(lines=(line,)).lines[0].polygon == polygon


def test_concave_polygon_and_image_edge_coordinates():
    line = _line(
        bbox=(0, 0, 100, 60),
        polygon=((0, 0), (100, 0), (50, 30), (100, 60), (0, 60)),
    )
    assert _page(lines=(line,)).lines == (line,)


@pytest.mark.parametrize("bbox", [(2, 2, 3, 3), (0, 0, 10, 10)])
def test_box_inside_polygon_and_polygon_inside_box_are_valid(bbox):
    assert _line(bbox=bbox, polygon=((1, 1), (9, 1), (9, 9), (1, 9)))


def test_numeric_predicates_do_not_overflow_or_round_small_valid_shapes():
    enormous = 10 ** 400
    line = _line(
        bbox=(0, 0, enormous, enormous),
        polygon=((0, 0), (enormous, 0), (0, enormous)),
    )
    assert _page(width=enormous, height=enormous, lines=(line,))
    assert _line(
        bbox=(0.0, 0.0, 1e-200, 1e-200),
        polygon=((0.0, 0.0), (1e-200, 0.0), (0.0, 1e-200)),
    )


@pytest.mark.parametrize("field, value", [
    ("run_id", None), ("run_id", 7), ("run_id", "invalid"),
    ("run_id", RUN_ID.upper()), ("run_id", RUN_ID.replace("-", "")),
    ("run_id", "550e8400-e29b-11d4-a716-446655440000"),
    ("capture_index", True), ("capture_index", 0), ("capture_index", -1),
    ("capture_index", 1.0), ("capture_index", "1"),
    ("content_sha256", "AB" * 32), ("content_sha256", "g" * 64),
    ("content_sha256", "a" * 63), ("content_sha256", None),
    ("content_sha256", "a" * 64 + "\n"),
    ("width", True), ("width", 0), ("width", -1), ("width", 100.0),
    ("height", None), ("height", 0), ("height", float("inf")),
    ("raw_evidence_ref", ""), ("raw_evidence_ref", " \t\n"),
    ("raw_evidence_ref", None), ("raw_evidence_ref", Path("raw.json")),
    ("lines", []), ("lines", None), ("lines", ({"text": "bad"},)),
])
def test_invalid_page_fields_have_context(field, value):
    with pytest.raises(ValueError, match=rf"capture_index .*{field}"):
        _page(**{field: value})


@pytest.mark.parametrize("indices", [(1,), (0, 0), (0, 2), (1, 0)])
def test_line_indices_must_match_tuple_positions(indices):
    lines = tuple(_line(source_index=index) for index in indices)
    with pytest.raises(ValueError, match="capture_index 1, source_index .*source_index"):
        _page(lines=lines)


@pytest.mark.parametrize("field, value", [
    ("source_index", True), ("source_index", -1), ("source_index", 0.0),
    ("source_index", None), ("text", None), ("text", 123),
    ("text", "\ud800"),
    ("bbox", None), ("bbox", [0, 0, 20, 10]), ("bbox", (0, 0, 20)),
    ("bbox", (0, 0, 20, 10, 30)), ("bbox", (0, 0, 0, 10)),
    ("bbox", (0, 10, 20, 10)), ("bbox", (20, 0, 10, 10)),
    ("bbox", (-1, 0, 20, 10)), ("bbox", (0, -1, 20, 10)),
    ("confidence", True), ("confidence", "0.9"),
    ("confidence", -0.01), ("confidence", 1.01),
    ("confidence", float("nan")), ("confidence", float("inf")),
])
def test_invalid_line_fields_are_rejected(field, value):
    with pytest.raises(ValueError, match=rf"source_index .*{field}"):
        _line(**{field: value})


@pytest.mark.parametrize("position", range(4))
@pytest.mark.parametrize("value", [True, "1", None, float("nan"), float("inf"), -float("inf")])
def test_every_bbox_coordinate_requires_a_finite_number(position, value):
    bbox = [0, 0, 20, 10]
    bbox[position] = value
    with pytest.raises(ValueError, match="bbox"):
        _line(bbox=tuple(bbox))


@pytest.mark.parametrize("polygon", [
    [], (), ((0, 0), (1, 1)),
    ([0, 0], (10, 0), (0, 10)),
    ((0,), (10, 0), (0, 10)),
    ((0, 0, 1), (10, 0), (0, 10)),
    ((True, 0), (10, 0), (0, 10)),
    (("0", 0), (10, 0), (0, 10)),
    ((float("nan"), 0), (10, 0), (0, 10)),
    ((0, float("inf")), (10, 0), (0, 10)),
    ((-1, 0), (10, 0), (0, 10)),
    ((0, 0), (1, 1), (2, 2)),
    ((0, 0), (10, 0), (0, 10), (0, 0)),
    ((0, 0), (10, 10), (0, 10), (10, 0)),
    ((0, 0), (10, 10), (0, 10), (8, 0)),
    ((0, 0), (10, 0), (5, 0), (5, 10)),
    ((30, 30), (40, 30), (30, 40)),
])
def test_invalid_polygon_fails_without_repair(polygon):
    with pytest.raises(ValueError, match="source_index 0: polygon"):
        _line(polygon=polygon)


def test_disjoint_regions_fail_even_when_their_envelopes_overlap():
    with pytest.raises(ValueError, match="disjoint"):
        _line(bbox=(8, 8, 10, 10), polygon=((0, 0), (10, 0), (0, 10)))


@pytest.mark.parametrize("line, field", [
    (_line(bbox=(0, 0, 101, 10)), "bbox"),
    (_line(bbox=(0, 0, 20, 61)), "bbox"),
    (_line(polygon=((0, 0), (101, 0), (0, 10))), "polygon"),
    (_line(polygon=((0, 0), (10, 0), (0, 61))), "polygon"),
])
def test_page_applies_image_bounds_with_line_context(line, field):
    with pytest.raises(ValueError, match=rf"capture_index 1, source_index 0: {field}"):
        _page(lines=(line,))


def test_constructor_does_not_supply_required_fields_or_accept_extras():
    with pytest.raises(TypeError):
        OCRLine(source_index=0, text="no box")
    with pytest.raises(TypeError):
        OCRPage(run_id=RUN_ID)
    with pytest.raises(TypeError):
        _line(engine_specific={})
