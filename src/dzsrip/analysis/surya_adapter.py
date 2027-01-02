"""Faithful conversion of one decoded Surya 0.17.1 screenshot result.

The caller supplies validated capture provenance and an opaque raw-evidence
reference. Engine result keys and page numbers never determine capture identity.
This module performs no file access, inference, evidence storage or line sorting.
"""

from __future__ import annotations

import math

from .ocr import OCRLine, OCRPage
from .source import AnalysisSource


def _array(value: object, field: str, context: str) -> list:
    if type(value) is not list:
        raise ValueError(f"{context}: {field} must be a JSON array")
    return value


def adapt_surya_page(
    payload: dict[str, object],
    *,
    source: AnalysisSource,
    capture_index: int,
    raw_evidence_ref: str,
) -> OCRPage:
    """Adapt exactly one result for one explicitly selected source screen.

    Required image_bbox is the full (0, 0, width, height) source rectangle.
    Missing polygon/confidence values become None; present values are preserved.
    Extra engine metadata remains untouched in payload and is not normalized.
    A malformed observation rejects the entire page with a contextual ValueError.
    """

    context = f"capture_index {capture_index!r}"
    if type(capture_index) is not int or capture_index < 1:
        raise ValueError(f"{context}: capture_index must be a positive integer")
    if not isinstance(source, AnalysisSource):
        raise ValueError(f"{context}: source must be an already validated AnalysisSource")
    matches = [screen for screen in source.screens if screen.capture_index == capture_index]
    if not matches:
        raise ValueError(f"{context}: no matching SourceScreen")
    if len(matches) != 1:
        raise ValueError(f"{context}: ambiguous SourceScreen match ({len(matches)} records)")
    screen = matches[0]

    if type(payload) is not dict or len(payload) != 1:
        raise ValueError(f"{context}: payload must contain exactly one result entry")
    result_key, results = next(iter(payload.items()))
    if not isinstance(result_key, str):
        raise ValueError(f"{context}: result key must be a string")
    results = _array(results, "result pages", context)
    if len(results) != 1:
        raise ValueError(f"{context}: expected exactly one result page, got {len(results)}")
    page = results[0]
    if type(page) is not dict:
        raise ValueError(f"{context}: result page must be an object")
    for field in ("text_lines", "image_bbox"):
        if field not in page:
            raise ValueError(f"{context}: missing {field}")
    if "page" in page and (type(page["page"]) is not int or page["page"] < 1):
        raise ValueError(f"{context}: Surya page must be a positive integer when present")
    image_bbox = _array(page["image_bbox"], "image_bbox", context)
    if len(image_bbox) != 4 or any(
        type(value) not in (int, float)
        or (type(value) is float and not math.isfinite(value))
        for value in image_bbox
    ):
        raise ValueError(f"{context}: image_bbox must contain four finite numbers")
    if tuple(image_bbox) != (0, 0, screen.width, screen.height):
        raise ValueError(
            f"{context}: image_bbox must match full source image "
            f"(0, 0, {screen.width}, {screen.height})"
        )

    lines = []
    for index, record in enumerate(_array(page["text_lines"], "text_lines", context)):
        line_context = f"{context}, source_index {index}"
        if type(record) is not dict:
            raise ValueError(f"{line_context}: text_lines entry must be an object")
        for field in ("text", "bbox"):
            if field not in record:
                raise ValueError(f"{line_context}: missing {field}")
        bbox = tuple(_array(record["bbox"], "bbox", line_context))
        polygon = record.get("polygon")
        if polygon is not None:
            polygon = tuple(
                tuple(_array(point, f"polygon[{position}]", line_context))
                for position, point in enumerate(_array(polygon, "polygon", line_context))
            )
        try:
            lines.append(OCRLine(
                source_index=index,
                text=record["text"],
                bbox=bbox,
                polygon=polygon,
                confidence=record.get("confidence"),
            ))
        except ValueError as error:
            raise ValueError(f"{line_context}: {error}") from error

    return OCRPage(
        run_id=source.run_id,
        capture_index=screen.capture_index,
        content_sha256=screen.content_sha256,
        width=screen.width,
        height=screen.height,
        raw_evidence_ref=raw_evidence_ref,
        lines=tuple(lines),
    )
