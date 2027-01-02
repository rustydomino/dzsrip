"""Engine-neutral, per-screenshot OCR envelopes with structural/source checks.

POSIX no-follow directory descriptors anchor storage operations. Ordinary use
assumes a single local writer and no concurrent directory renames/permission
changes. Default publication is an atomic hard link (no clobber); explicit
replacement is an atomic rename. Filesystems without these operations fail
explicitly. This is not a power-loss journal or semantic/raw-vs-text validator.
"""

from __future__ import annotations

import json
import math
import os
import stat
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

from .ocr import OCRPage, _text
from .ocr_serialization import (
    _fields, _page_from_data, _page_to_data, _reject_constant, _unique_object,
)
from .source import AnalysisSource, SourceScreen


class OCRArtifactError(ValueError):
    """An artifact operation failed; the message identifies source/path/reason."""


@dataclass(frozen=True, slots=True)
class OCRArtifact:
    """A validated page plus detached JSON data; raw/configuration remain JSON trees."""

    page: OCRPage
    raw: object
    engine: str
    engine_version: str
    configuration: dict


@dataclass(frozen=True, slots=True)
class OCRInventory:
    """Source-ordered indices; invalid contains (capture index, reason) pairs."""

    valid: tuple[int, ...]
    missing: tuple[int, ...]
    invalid: tuple[tuple[int, str], ...]


def _error(index: object, path: Path, error: object) -> OCRArtifactError:
    return OCRArtifactError(f"capture_index {index!r}: {path}: {str(error)[:500]}")


def _select(source: AnalysisSource, index: int) -> tuple[SourceScreen, Path]:
    if not isinstance(source, AnalysisSource):
        raise OCRArtifactError("source must be an already validated AnalysisSource")
    directory = Path(source.run_dir) / "analysis" / "ocr"
    if type(index) is not int or index < 1:
        raise _error(index, directory, "capture_index must be a positive integer")
    path = directory / f"{index:06d}.json"
    matches = [screen for screen in source.screens if screen.capture_index == index]
    if len(matches) != 1:
        raise _error(index, path, "expected one unique source screen")
    return matches[0], path


def _bind(source: AnalysisSource, screen: SourceScreen, page: OCRPage) -> None:
    if (
        page.run_id, page.capture_index, page.content_sha256, page.width, page.height,
    ) != (
        source.run_id, screen.capture_index, screen.content_sha256, screen.width, screen.height,
    ):
        raise ValueError("normalized page provenance does not match the source screen")


def _json_value(value: object, field: str, parents: set[int] | None = None) -> None:
    """Validate JSON trees without silently coercing Python keys/tuples/objects."""
    if value is None or type(value) in (bool, int):
        return
    if type(value) is str:
        _text(value, field, "artifact")
        return
    if type(value) is float:
        if not math.isfinite(value):
            raise ValueError(f"{field}: non-finite number")
        return
    if type(value) not in (dict, list):
        raise ValueError(f"{field}: expected JSON-compatible data")
    if parents is None:
        parents = set()
    identity = id(value)
    if identity in parents:
        raise ValueError(f"{field}: cyclic JSON data")
    parents.add(identity)
    try:
        if type(value) is dict:
            for key, item in value.items():
                if type(key) is not str:
                    raise ValueError(f"{field}: JSON object keys must be strings")
                _text(key, field, "artifact")
                _json_value(item, field, parents)
        else:
            for item in value:
                _json_value(item, field, parents)
    finally:
        parents.remove(identity)


def _metadata(engine, engine_version, configuration, raw) -> None:
    _text(engine, "engine", "artifact", nonempty=True)
    _text(engine_version, "engine_version", "artifact", nonempty=True)
    if type(configuration) is not dict:
        raise ValueError("configuration must be a JSON object")
    if type(raw) not in (dict, list):
        raise ValueError("raw must be a non-null JSON object or array")
    _json_value(configuration, "configuration")
    _json_value(raw, "raw")


def _finite_float(value: str) -> float:
    result = float(value)
    if not math.isfinite(result):
        raise ValueError("non-finite JSON number")
    return result


@contextmanager
def _storage_directory(source: AnalysisSource, *, create: bool):
    if os.name != "posix" or not hasattr(os, "O_NOFOLLOW"):
        raise OSError("OCR storage requires POSIX no-follow directory operations")
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    descriptor = os.open(source.run_dir, flags)
    try:
        for component in ("analysis", "ocr"):
            if create:
                try:
                    os.mkdir(component, dir_fd=descriptor)
                except FileExistsError:
                    pass
            try:
                child = os.open(component, flags, dir_fd=descriptor)
            except FileNotFoundError:
                if create:
                    raise
                yield None
                return
            except OSError as error:
                raise OSError(f"storage directory {component}: unsafe or inaccessible: {error}") from error
            os.close(descriptor)
            descriptor = child
        yield descriptor
    finally:
        os.close(descriptor)


def _regular_entry(directory: int, name: str) -> bool:
    try:
        info = os.stat(name, dir_fd=directory, follow_symlinks=False)
    except FileNotFoundError:
        return False
    if not stat.S_ISREG(info.st_mode):
        raise ValueError("artifact must be a regular file, not a symlink/directory/special file")
    return True


def _read(source: AnalysisSource, screen: SourceScreen, directory: int) -> OCRArtifact:
    name = f"{screen.capture_index:06d}.json"
    if not _regular_entry(directory, name):
        raise FileNotFoundError("artifact is missing")
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    with os.fdopen(os.open(name, flags, dir_fd=directory), "rb") as stream:
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            raise ValueError("artifact must be a regular file")
        data = json.loads(
            stream.read().decode("utf-8"), object_pairs_hook=_unique_object,
            parse_constant=_reject_constant, parse_float=_finite_float,
        )
    envelope = _fields(data, {
        "schema_version", "engine", "engine_version", "configuration", "normalized", "raw",
    }, set(), "OCR artifact")
    if type(envelope["schema_version"]) is not int or envelope["schema_version"] != 1:
        raise ValueError("unsupported artifact schema_version; expected integer 1")
    page = _page_from_data(envelope["normalized"])
    _bind(source, screen, page)
    _metadata(envelope["engine"], envelope["engine_version"], envelope["configuration"], envelope["raw"])
    return OCRArtifact(
        page, envelope["raw"], envelope["engine"], envelope["engine_version"],
        envelope["configuration"],
    )


def save_ocr_artifact(
    source: AnalysisSource, page: OCRPage, *, raw_evidence: object,
    engine: str, engine_version: str, configuration: dict, replace: bool = False,
) -> Path:
    """Save one complete envelope atomically; default publication never clobbers.

    raw_evidence is the caller-selected per-screenshot JSON data, not a batch.
    The raw/page semantic relationship is intentionally not engine-validated.
    """
    if type(page) is not OCRPage:
        raise OCRArtifactError("page must be an OCRPage")
    screen, path = _select(source, page.capture_index)
    try:
        if type(replace) is not bool:
            raise ValueError("replace must be a bool")
        _bind(source, screen, page)
        _metadata(engine, engine_version, configuration, raw_evidence)
        encoded = (json.dumps({
            "schema_version": 1, "engine": engine, "engine_version": engine_version,
            "configuration": configuration, "normalized": _page_to_data(page), "raw": raw_evidence,
        }, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False) + "\n").encode("utf-8")
        with _storage_directory(source, create=True) as directory:
            if _regular_entry(directory, path.name) and not replace:
                raise FileExistsError("artifact already exists; explicit replace=True is required")
            temporary = f".{path.name}.{uuid4().hex}.tmp"
            descriptor = os.open(
                temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                0o600, dir_fd=directory,
            )
            try:
                with os.fdopen(descriptor, "wb") as stream:
                    stream.write(encoded)
                    stream.flush()
                    os.fsync(stream.fileno())
                if replace:
                    os.replace(temporary, path.name, src_dir_fd=directory, dst_dir_fd=directory)
                else:
                    try:
                        os.link(
                            temporary, path.name, src_dir_fd=directory,
                            dst_dir_fd=directory, follow_symlinks=False,
                        )
                    except FileExistsError as error:
                        raise FileExistsError("artifact already exists; no-overwrite publish refused") from error
            finally:
                try:
                    os.unlink(temporary, dir_fd=directory)
                except FileNotFoundError:
                    pass
        return path
    except (OSError, ValueError, TypeError, RecursionError) as error:
        raise _error(page.capture_index, path, error) from error


def load_ocr_artifact(source: AnalysisSource, capture_index: int) -> OCRArtifact:
    """Read and validate structure/provenance only; never reopen source PNGs."""
    screen, path = _select(source, capture_index)
    try:
        with _storage_directory(source, create=False) as directory:
            if directory is None:
                raise FileNotFoundError("artifact is missing")
            return _read(source, screen, directory)
    except (OSError, ValueError, TypeError, RecursionError) as error:
        raise _error(capture_index, path, error) from error


def inspect_ocr_artifacts(source: AnalysisSource) -> OCRInventory:
    """Classify expected source screens without creating or repairing anything.

    Unreadable/unsafe directories raise; unreadable or corrupt expected files are
    invalid. Stray files do not create identities and are not managed here.
    """
    if not isinstance(source, AnalysisSource):
        raise OCRArtifactError("source must be an already validated AnalysisSource")
    selected = [_select(source, screen.capture_index) for screen in source.screens]
    directory_path = Path(source.run_dir) / "analysis" / "ocr"
    valid, missing, invalid = [], [], []
    try:
        with _storage_directory(source, create=False) as directory:
            if directory is None:
                return OCRInventory((), tuple(screen.capture_index for screen, _ in selected), ())
            # Require a readable directory, rather than treating access errors as absence.
            if not os.access(".", os.R_OK | os.X_OK, dir_fd=directory, effective_ids=True):
                raise PermissionError("OCR directory is not readable/searchable")
            with os.scandir(directory) as entries:
                for _ in entries:
                    pass
            for screen, path in selected:
                try:
                    _read(source, screen, directory)
                except FileNotFoundError:
                    missing.append(screen.capture_index)
                except (OSError, ValueError, TypeError, RecursionError) as error:
                    invalid.append((screen.capture_index, str(_error(screen.capture_index, path, error))))
                else:
                    valid.append(screen.capture_index)
    except OSError as error:
        raise OCRArtifactError(f"storage directory {directory_path}: unsafe or inaccessible: {error}") from error
    return OCRInventory(tuple(valid), tuple(missing), tuple(invalid))
