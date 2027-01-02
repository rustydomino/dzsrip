"""Strict schema-v1 OCR JSON: sorted keys, two spaces, UTF-8, one final LF.

Integer/float values and engine line/vertex order are retained. Optional fields
may be absent on load but are always written as null when unavailable. Atomic
saves use a unique temporary file beside the destination; no directories are
created and no raw engine evidence is written or resolved.
"""

from __future__ import annotations

import json
import tempfile
from dataclasses import asdict
from pathlib import Path

from .ocr import OCRLine, OCRPage


def _fields(value: object, required: set[str], optional: set[str], context: str) -> dict:
    if type(value) is not dict:
        raise ValueError(f"{context}: expected an object")
    missing = required - value.keys()
    unexpected = value.keys() - required - optional
    if missing:
        raise ValueError(f"{context}: missing fields: {', '.join(sorted(missing))}")
    if unexpected:
        raise ValueError(f"{context}: unexpected fields: {', '.join(sorted(unexpected))}")
    return value


def _array(value: object, field: str, context: str) -> list:
    if type(value) is not list:
        raise ValueError(f"{context}: {field} must be a JSON array")
    return value


def _unique_object(pairs: list[tuple[str, object]]) -> dict:
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON key: {key}")
        result[key] = value
    return result


def _reject_constant(value: str) -> None:
    raise ValueError(f"non-finite JSON number: {value}")


def _page_to_data(page: OCRPage) -> dict:
    """The shared schema-v1 representation, including its nested version tag."""
    if type(page) is not OCRPage:
        raise ValueError("page must be an OCRPage")
    return {"schema_version": 1, **asdict(page)}


def _page_from_data(data: object) -> OCRPage:
    """Validate decoded normalized JSON, for standalone pages or envelopes."""
    context = (
        f"capture_index {data.get('capture_index')!r}"
        if type(data) is dict else "OCR page"
    )
    page = _fields(data, {
        "schema_version", "run_id", "capture_index", "content_sha256",
        "width", "height", "raw_evidence_ref", "lines",
    }, set(), context)
    version = page["schema_version"]
    if type(version) is not int or version != 1:
        raise ValueError(f"{context}: unsupported schema_version {version!r}; expected integer 1")
    lines = []
    for index, value in enumerate(_array(page["lines"], "lines", context)):
        line_context = f"{context}, source_index {index}"
        line = _fields(value, {"source_index", "text", "bbox"}, {
            "polygon", "confidence",
        }, line_context)
        bbox = tuple(_array(line["bbox"], "bbox", line_context))
        polygon = line.get("polygon")
        if polygon is not None:
            polygon = tuple(
                tuple(_array(point, f"polygon[{position}]", line_context))
                for position, point in enumerate(_array(polygon, "polygon", line_context))
            )
        try:
            lines.append(OCRLine(
                source_index=line["source_index"], text=line["text"], bbox=bbox,
                polygon=polygon, confidence=line.get("confidence"),
            ))
        except ValueError as error:
            raise ValueError(f"{line_context}: {error}") from error
    return OCRPage(
        run_id=page["run_id"], capture_index=page["capture_index"],
        content_sha256=page["content_sha256"],
        width=page["width"], height=page["height"],
        raw_evidence_ref=page["raw_evidence_ref"], lines=tuple(lines),
    )


def save_ocr_page(page: OCRPage, path: str | Path) -> None:
    """Atomically save one validated page; preserve any existing file on failure."""

    data = _page_to_data(page)
    encoded = (json.dumps(
        data, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False,
    ) + "\n").encode("utf-8")
    destination = Path(path)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(
            dir=destination.parent, prefix=f".{destination.name}.", suffix=".tmp",
            delete=False,
        ) as stream:
            temporary = Path(stream.name)
            stream.write(encoded)
        temporary.replace(destination)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def load_ocr_page(path: str | Path) -> OCRPage:
    """Decode a complete page, rejecting unknown fields and invalid observations."""

    path = Path(path)
    try:
        data = json.loads(
            path.read_text(encoding="utf-8"),
            object_pairs_hook=_unique_object,
            parse_constant=_reject_constant,
        )
        return _page_from_data(data)
    except (ValueError, UnicodeError) as error:
        raise ValueError(f"{path}: {error}") from error
