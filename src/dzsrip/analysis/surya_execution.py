"""One synchronous external Surya 0.17.1 invocation over selected screenshots.

Inputs are symlinks named by capture index. Surya's directory CLI writes
output/inputs/results.json and keys results by input filename stem. References
are scoped to the returned batch: dict(result.raw_references)[page.raw_evidence_ref]
selects the matching entry in JSON decoded from result.raw_json. They are not
durable paths or globally unique OCR artifact identities.
"""

from __future__ import annotations

import json
import math
import os
import signal
import subprocess
import tempfile
import time
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from .ocr import OCRPage
from .source import AnalysisSource, SourceScreen
from .surya_adapter import adapt_surya_page

_LOG_LIMIT = 4096


class SuryaExecutionError(RuntimeError):
    """A whole batch failed; diagnostics contain bounded process log tails."""

    def __init__(
        self, message: str, *, capture_indices: tuple[int, ...] = (),
        elapsed_seconds: float = 0.0, returncode: int | None = None,
        stdout: str = "", stderr: str = "",
    ):
        self.capture_indices = capture_indices
        self.elapsed_seconds = elapsed_seconds
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr
        detail = (
            f"{message}; captures={capture_indices}, elapsed={elapsed_seconds:.3f}s, "
            f"exit={returncode}"
        )
        if stderr:
            detail += f"; stderr tail: {stderr}"
        super().__init__(detail)


@dataclass(frozen=True, slots=True)
class SuryaBatchResult:
    """Complete in-memory evidence and pages, usable after temporary cleanup.

    pages and (opaque reference, raw JSON result key) pairs follow request order.
    elapsed_seconds measures process launch through process-group cleanup;
    stdout/stderr are at most 4096 bytes each, decoded with replacement.
    """

    pages: tuple[OCRPage, ...]
    raw_json: bytes
    raw_references: tuple[tuple[str, str], ...]
    elapsed_seconds: float
    stdout: str
    stderr: str
    returncode: int

    @property
    def screens_processed(self) -> int:
        return len(self.pages)


def _log_tail(stream) -> str:
    stream.flush()
    stream.seek(0, os.SEEK_END)
    stream.seek(max(0, stream.tell() - _LOG_LIMIT))
    return stream.read(_LOG_LIMIT).decode("utf-8", errors="replace")


def _kill_group(process: subprocess.Popen) -> None:
    """Give the private process group a short grace period, then force/reap."""
    def send(sig):
        if os.name == "posix":
            try:
                os.killpg(process.pid, sig)
            except ProcessLookupError:
                pass
        elif process.poll() is None:
            process.terminate() if sig == signal.SIGTERM else process.kill()

    try:
        send(signal.SIGTERM)
        deadline = time.monotonic() + 0.5
        while time.monotonic() < deadline:
            process.poll()  # Reap the parent while also giving descendants time.
            if os.name == "posix":
                try:
                    os.killpg(process.pid, 0)
                except ProcessLookupError:
                    break
            elif process.poll() is not None:
                break
            time.sleep(0.02)
    finally:
        send(signal.SIGKILL)
        while True:
            try:
                process.wait()
                break
            except KeyboardInterrupt:
                # A second Ctrl+C must not abandon a child already being reaped.
                continue


def _unique_object(pairs: list[tuple[str, object]]) -> dict:
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON key: {key[:80]!r}")
        result[key] = value
    return result


def _reject_constant(value: str) -> None:
    raise ValueError(f"non-finite JSON number: {value}")


def _finite_float(value: str) -> float:
    number = float(value)
    if not math.isfinite(number):
        raise ValueError("non-finite JSON number")
    return number


def _key_preview(keys: set[str]) -> str:
    return repr([key[:80] for key in sorted(keys)[:8]]) + f" ({len(keys)} keys)"


def run_surya_batch(
    *, source: AnalysisSource, screens: Sequence[SourceScreen],
    executable: str | Path, timeout_seconds: int | float,
) -> SuryaBatchResult:
    """Run one explicit nonempty batch, preserving input order and source files.

    Requires a provisioned external executable; no Surya imports or automatic
    installation, retries, batch loops or evidence persistence occur here.
    POSIX hosts use a separate process group for descendant cleanup. Offline
    model/cache configuration belongs to the external environment, not this API.
    """

    if not isinstance(source, AnalysisSource):
        raise SuryaExecutionError("source must be a validated AnalysisSource")
    if not isinstance(screens, Sequence) or isinstance(screens, (str, bytes)) or not screens:
        raise SuryaExecutionError("screens must be an explicit nonempty sequence")
    selected = tuple(screens)
    if any(not isinstance(screen, SourceScreen) for screen in selected):
        raise SuryaExecutionError("screens must contain SourceScreen records")
    indices = tuple(screen.capture_index for screen in selected)

    def fail(message: str, **diagnostics) -> SuryaExecutionError:
        return SuryaExecutionError(message, capture_indices=indices, **diagnostics)

    if any(type(index) is not int or index < 1 for index in indices):
        raise fail("capture indices must be positive integers")
    if len(set(indices)) != len(indices):
        raise fail("duplicate requested capture indices")
    for screen in selected:
        matches = [item for item in source.screens if item.capture_index == screen.capture_index]
        if len(matches) != 1 or matches[0] != screen:
            raise fail(f"capture {screen.capture_index}: screen is not unambiguously source-owned")
        try:
            if not screen.content_path.is_file():
                raise OSError("not a readable file")
            with screen.content_path.open("rb") as stream:
                stream.read(1)
        except OSError as error:
            raise fail(f"capture {screen.capture_index}: unreadable input: {error}") from error
    try:
        command = os.fspath(executable)
    except TypeError as error:
        raise fail("executable must be a specified string or path") from error
    if not isinstance(command, str) or not command or command.isspace():
        raise fail("executable must be a specified string or path")
    if "\0" in command:
        raise fail("executable must not contain NUL characters")
    if isinstance(executable, Path) or os.sep in command:
        command = str(Path(command).absolute())
    if type(timeout_seconds) not in (int, float):
        raise fail("timeout_seconds must be positive and finite (not bool)")
    try:
        timeout = float(timeout_seconds)
    except OverflowError as error:
        raise fail("timeout_seconds must be positive and finite") from error
    if not math.isfinite(timeout) or timeout <= 0:
        raise fail("timeout_seconds must be positive and finite")
    # Check before creating anything so TMPDIR cannot place work inside evidence.
    temporary_root = Path(tempfile.gettempdir()).resolve()
    if temporary_root.is_relative_to(source.run_dir.resolve()):
        raise fail("temporary workspace must be outside the capture directory")

    elapsed = 0.0
    stdout = stderr = ""
    returncode = None
    try:
        with tempfile.TemporaryDirectory(prefix="dzsrip-surya-", dir=temporary_root) as temporary:
            workspace = Path(temporary)
            inputs, output = workspace / "inputs", workspace / "output"
            inputs.mkdir()
            output.mkdir()
            keys = tuple(f"{index:06d}" for index in indices)
            for screen, key in zip(selected, keys):
                (inputs / f"{key}.png").symlink_to(screen.content_path.resolve(strict=True))
            with (workspace / "stdout.log").open("w+b") as out, (
                workspace / "stderr.log"
            ).open("w+b") as err:
                started = time.perf_counter()
                process = subprocess.Popen(
                    [command, str(inputs), "--output_dir", str(output)],
                    cwd=workspace, stdin=subprocess.DEVNULL, stdout=out, stderr=err,
                    start_new_session=(os.name == "posix"),
                )
                timed_out = False
                try:
                    process.wait(timeout=timeout)
                except subprocess.TimeoutExpired:
                    timed_out = True
                finally:
                    _kill_group(process)
                    elapsed = time.perf_counter() - started
                    returncode = process.returncode
                    stdout, stderr = _log_tail(out), _log_tail(err)
            diagnostics = dict(
                elapsed_seconds=elapsed, returncode=returncode, stdout=stdout, stderr=stderr,
            )
            if timed_out:
                raise fail(f"Surya timed out after {timeout_seconds} seconds", **diagnostics)
            if returncode != 0:
                raise fail("Surya exited unsuccessfully", **diagnostics)
            result_path = output / inputs.name / "results.json"
            try:
                raw_json = result_path.read_bytes()
            except OSError as error:
                raise fail("expected output/inputs/results.json is missing or unreadable", **diagnostics) from error
            try:
                decoded = json.loads(
                    raw_json.decode("utf-8"), object_pairs_hook=_unique_object,
                    parse_constant=_reject_constant, parse_float=_finite_float,
                )
                if type(decoded) is not dict:
                    raise ValueError("results must be an object keyed by staged filename stems")
                missing, extra = set(keys) - decoded.keys(), decoded.keys() - set(keys)
                if missing or extra:
                    raise ValueError(
                        f"result key mismatch: missing {_key_preview(missing)}, "
                        f"unexpected {_key_preview(extra)}"
                    )
                references = tuple((f"surya:{key}", key) for key in keys)
                pages = tuple(
                    adapt_surya_page(
                        {key: decoded[key]}, source=source, capture_index=screen.capture_index,
                        raw_evidence_ref=reference,
                    )
                    for screen, (reference, key) in zip(selected, references)
                )
            except (ValueError, UnicodeError) as error:
                raise fail(f"invalid Surya results: {error}", **diagnostics) from error
            result = SuryaBatchResult(
                pages, raw_json, references, elapsed, stdout, stderr, returncode,
            )
        return result
    except OSError as error:
        raise fail(
            f"Surya launch/workspace I/O failed: {error}",
            elapsed_seconds=elapsed, returncode=returncode, stdout=stdout, stderr=stderr,
        ) from error
