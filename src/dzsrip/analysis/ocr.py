"""Immutable OCR observations in source-image pixel-edge coordinates.

These records preserve engine order and exact text, not inferred reading order.
Polygon rings are simple, implicitly closed, and have distinct vertices. Either
winding direction is accepted. Geometric predicates use exact arithmetic on the
supplied numbers; coordinates themselves are never converted or rounded.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from fractions import Fraction
from uuid import UUID

Number = int | float
Point = tuple[Number, Number]
BoundingBox = tuple[Number, Number, Number, Number]


def _number(value: object, field: str, context: str) -> None:
    if type(value) not in (int, float) or (
        type(value) is float and not math.isfinite(value)
    ):
        raise ValueError(f"{context}: {field} must be a finite int or float")


def _text(value: object, field: str, context: str, *, nonempty: bool = False) -> None:
    if not isinstance(value, str):
        raise ValueError(f"{context}: {field} must be a string")
    if nonempty and (not value or value.isspace()):
        raise ValueError(f"{context}: {field} must be nonempty")
    try:
        value.encode("utf-8")
    except UnicodeError as error:
        raise ValueError(f"{context}: {field} must be valid UTF-8 text") from error


def _cross(a: Point, b: Point, c: Point) -> Fraction:
    ax, ay = map(Fraction, a)
    bx, by = map(Fraction, b)
    cx, cy = map(Fraction, c)
    return (bx - ax) * (cy - ay) - (by - ay) * (cx - ax)


def _on_segment(a: Point, b: Point, p: Point) -> bool:
    return (
        _cross(a, b, p) == 0
        and min(a[0], b[0]) <= p[0] <= max(a[0], b[0])
        and min(a[1], b[1]) <= p[1] <= max(a[1], b[1])
    )


def _edges(points: tuple[Point, ...]) -> tuple[tuple[Point, Point], ...]:
    return tuple(zip(points, points[1:] + points[:1]))


def _intersect(a: Point, b: Point, c: Point, d: Point) -> bool:
    ab_c, ab_d = _cross(a, b, c), _cross(a, b, d)
    cd_a, cd_b = _cross(c, d, a), _cross(c, d, b)
    return (
        ab_c * ab_d < 0 and cd_a * cd_b < 0
        or ab_c == 0 and _on_segment(a, b, c)
        or ab_d == 0 and _on_segment(a, b, d)
        or cd_a == 0 and _on_segment(c, d, a)
        or cd_b == 0 and _on_segment(c, d, b)
    )


def _contains(polygon: tuple[Point, ...], p: Point) -> bool:
    winding = 0
    for a, b in _edges(polygon):
        if _on_segment(a, b, p):
            return True
        if a[1] <= p[1] < b[1] and _cross(a, b, p) > 0:
            winding += 1
        elif b[1] <= p[1] < a[1] and _cross(a, b, p) < 0:
            winding -= 1
    return winding != 0


def _overlaps_box(polygon: tuple[Point, ...], bbox: BoundingBox) -> bool:
    left, top, right, bottom = bbox
    corners = ((left, top), (right, top), (right, bottom), (left, bottom))
    return (
        any(left <= x <= right and top <= y <= bottom for x, y in polygon)
        or any(_contains(polygon, point) for point in corners)
        or any(
            _intersect(a, b, c, d)
            for a, b in _edges(polygon)
            for c, d in _edges(corners)
        )
    )


@dataclass(frozen=True, slots=True)
class OCRLine:
    """One engine-reported text region, including empty or whitespace text."""

    source_index: int
    text: str
    bbox: BoundingBox
    polygon: tuple[Point, ...] | None = None
    confidence: Number | None = None

    def __post_init__(self) -> None:
        context = f"source_index {self.source_index!r}"
        if type(self.source_index) is not int or self.source_index < 0:
            raise ValueError(f"{context}: source_index must be a nonnegative integer")
        _text(self.text, "text", context)
        if type(self.bbox) is not tuple or len(self.bbox) != 4:
            raise ValueError(f"{context}: bbox must be a tuple of four coordinates")
        for index, value in enumerate(self.bbox):
            _number(value, f"bbox[{index}]", context)
        left, top, right, bottom = self.bbox
        if not (0 <= left < right and 0 <= top < bottom):
            raise ValueError(f"{context}: bbox must have nonnegative edges and positive area")
        if self.confidence is not None:
            _number(self.confidence, "confidence", context)
            if not 0 <= self.confidence <= 1:
                raise ValueError(f"{context}: confidence must be in [0, 1]")
        if self.polygon is None:
            return
        if type(self.polygon) is not tuple or len(self.polygon) < 3:
            raise ValueError(f"{context}: polygon must be a tuple of at least three vertices")
        for index, point in enumerate(self.polygon):
            if type(point) is not tuple or len(point) != 2:
                raise ValueError(f"{context}: polygon[{index}] must be a 2D tuple")
            for value in point:
                _number(value, f"polygon[{index}]", context)
            if min(point) < 0:
                raise ValueError(f"{context}: polygon coordinates must be nonnegative")
        if len(set(self.polygon)) != len(self.polygon):
            raise ValueError(f"{context}: polygon vertices must be distinct (no closing duplicate)")
        area = sum(
            _cross(self.polygon[0], a, b)
            for a, b in zip(self.polygon[1:-1], self.polygon[2:])
        )
        if area == 0:
            raise ValueError(f"{context}: polygon must have nonzero area")
        edges = _edges(self.polygon)
        for i, (a, b) in enumerate(edges):
            for j in range(i + 1, len(edges)):
                if j == i + 1 or (i == 0 and j == len(edges) - 1):
                    continue
                if _intersect(a, b, *edges[j]):
                    raise ValueError(f"{context}: polygon must not self-intersect")
        if not _overlaps_box(self.polygon, self.bbox):
            raise ValueError(f"{context}: polygon and bbox are disjoint")


@dataclass(frozen=True, slots=True)
class OCRPage:
    """OCR observations for one screenshot identified by (run_id, capture_index).

    raw_evidence_ref is an opaque nonempty string: it is preserved, not resolved
    or interpreted as a filesystem path. Image-edge coordinates are inclusive.
    """

    run_id: str
    capture_index: int
    content_sha256: str
    width: int
    height: int
    raw_evidence_ref: str
    lines: tuple[OCRLine, ...]

    def __post_init__(self) -> None:
        context = f"capture_index {self.capture_index!r}"
        if type(self.capture_index) is not int or self.capture_index < 1:
            raise ValueError(f"{context}: capture_index must be a positive integer")
        try:
            parsed = UUID(self.run_id) if isinstance(self.run_id, str) else None
        except ValueError:
            parsed = None
        if parsed is None or parsed.version != 4 or str(parsed) != self.run_id:
            raise ValueError(f"{context}: run_id must be a canonical UUIDv4 string")
        if not isinstance(self.content_sha256, str) or not re.fullmatch(
            r"[0-9a-f]{64}", self.content_sha256
        ):
            raise ValueError(f"{context}: content_sha256 must be 64 lowercase hex characters")
        for field in ("width", "height"):
            value = getattr(self, field)
            if type(value) is not int or value <= 0:
                raise ValueError(f"{context}: {field} must be a positive integer")
        _text(self.raw_evidence_ref, "raw_evidence_ref", context, nonempty=True)
        if type(self.lines) is not tuple:
            raise ValueError(f"{context}: lines must be a tuple of OCRLine records")
        for index, line in enumerate(self.lines):
            line_context = f"{context}, source_index {index}"
            if type(line) is not OCRLine:
                raise ValueError(f"{line_context}: lines[{index}] must be an OCRLine")
            if line.source_index != index:
                raise ValueError(f"{line_context}: source_index must equal its position in lines")
            if line.bbox[2] > self.width or line.bbox[3] > self.height:
                raise ValueError(f"{line_context}: bbox exceeds image bounds")
            if line.polygon is not None and any(
                x > self.width or y > self.height for x, y in line.polygon
            ):
                raise ValueError(f"{line_context}: polygon exceeds image bounds")
