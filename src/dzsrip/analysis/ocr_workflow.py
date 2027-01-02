"""Synchronous, inventory-driven OCR planning and immediate per-screen saves."""

from __future__ import annotations

import json
import math
import re
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from .ocr import OCRPage
from .ocr_artifacts import OCRArtifactError, OCRInventory, save_ocr_artifact
from .source import AnalysisSource, SourceScreen
from .surya_execution import SuryaExecutionError, run_surya_batch


def validate_timeout(value: int | float) -> float:
    if type(value) not in (int, float):
        raise ValueError("timeout must be a positive finite number")
    try:
        result = float(value)
    except OverflowError as error:
        raise ValueError("timeout must be a positive finite number") from error
    if not math.isfinite(result) or result <= 0:
        raise ValueError("timeout must be a positive finite number")
    return result


def compress_indices(indices) -> str:
    """Inclusive display ranges; this does not change execution order."""
    values = sorted(set(indices))
    ranges = []
    for value in values:
        if ranges and value == ranges[-1][1] + 1:
            ranges[-1][1] = value
        else:
            ranges.append([value, value])
    return ",".join(str(a) if a == b else f"{a}-{b}" for a, b in ranges)


@dataclass(frozen=True, slots=True)
class OCRPlan:
    run_id: str
    selected: tuple[SourceScreen, ...]
    previously_valid: tuple[int, ...]
    missing: tuple[int, ...]
    invalid: tuple[tuple[int, str], ...]
    work: tuple[SourceScreen, ...]
    replace: bool
    batch_size: int

    @property
    def batches(self) -> tuple[tuple[SourceScreen, ...], ...]:
        return tuple(self.work[i:i + self.batch_size] for i in range(0, len(self.work), self.batch_size))

    def report(self) -> dict:
        existing = set(self.previously_valid) | {i for i, _ in self.invalid}
        planned_replacements = [s.capture_index for s in self.work if s.capture_index in existing]
        return {
            "run_id": self.run_id,
            "selected_indices": [screen.capture_index for screen in self.selected],
            "previously_valid_indices": list(self.previously_valid),
            "skipped_valid_indices": [] if self.replace else list(self.previously_valid),
            "missing_indices": list(self.missing),
            "invalid_indices": [index for index, _ in self.invalid],
            "invalid_reasons": [{"capture_index": i, "reason": reason} for i, reason in self.invalid],
            "work_indices": [screen.capture_index for screen in self.work],
            "planned_replacement_indices": planned_replacements,
            "planned_batches": [[screen.capture_index for screen in batch] for batch in self.batches],
            "counts": {
                "selected": len(self.selected), "previously_valid": len(self.previously_valid),
                "skipped_valid": 0 if self.replace else len(self.previously_valid),
                "missing": len(self.missing), "invalid": len(self.invalid), "work": len(self.work),
                "planned_replacements": len(planned_replacements),
            },
            "replace": self.replace, "batch_size": self.batch_size,
        }


def plan_ocr(
    source: AnalysisSource, inventory: OCRInventory, *, ranges: str | None = None,
    replace: bool = False, batch_size: int = 10,
) -> OCRPlan:
    if not isinstance(source, AnalysisSource) or not isinstance(inventory, OCRInventory):
        raise ValueError("planning requires AnalysisSource and OCRInventory")
    if type(batch_size) is not int or batch_size <= 0:
        raise ValueError("batch_size must be a positive integer")
    if type(replace) is not bool:
        raise ValueError("replace must be a bool")
    indices = tuple(screen.capture_index for screen in source.screens)
    if any(type(i) is not int or i < 1 for i in indices) or len(set(indices)) != len(indices):
        raise ValueError("source must contain unique positive capture indices")
    available = set(indices)
    groups = (inventory.valid, inventory.missing, tuple(i for i, _ in inventory.invalid))
    if set().union(*map(set, groups)) != available or sum(map(len, groups)) != len(available):
        raise ValueError("inventory must classify each source screen exactly once")
    selected_indices = available
    if ranges is not None:
        if not isinstance(ranges, str) or not ranges.strip():
            raise ValueError("range must be a nonempty list of capture indices/ranges")
        selected_indices = set()
        for token in ranges.split(","):
            token = token.strip()
            if not re.fullmatch(r"[0-9]+(?:-[0-9]+)?", token):
                raise ValueError("malformed range; expected e.g. 100,105,110-120")
            parts = token.split("-")
            lower, upper = int(parts[0]), int(parts[-1])
            if lower < 1 or upper < lower:
                raise ValueError("ranges must be positive, inclusive and not reversed")
            present = {index for index in available if lower <= index <= upper}
            if len(present) != upper - lower + 1:
                raise ValueError("range includes nonexistent capture indices")
            selected_indices.update(present)
    selected = tuple(s for s in source.screens if s.capture_index in selected_indices)
    valid, missing, invalid = set(inventory.valid), set(inventory.missing), dict(inventory.invalid)
    return OCRPlan(
        source.run_id, selected,
        tuple(s.capture_index for s in selected if s.capture_index in valid),
        tuple(s.capture_index for s in selected if s.capture_index in missing),
        tuple((s.capture_index, invalid[s.capture_index]) for s in selected if s.capture_index in invalid),
        tuple(s for s in selected if replace or s.capture_index in missing), replace, batch_size,
    )


@dataclass(frozen=True, slots=True)
class OCRFailure:
    capture_indices: tuple[int, ...]
    phase: str
    reason: str
    returncode: int | None = None
    stdout: str = ""
    stderr: str = ""


@dataclass(frozen=True, slots=True)
class OCRRunResult:
    plan: OCRPlan
    outcome: str
    saved: tuple[int, ...]
    replaced: tuple[int, ...]
    batches_attempted: int
    batches_completed: int
    elapsed_seconds: float
    failures: tuple[OCRFailure, ...]

    @property
    def exit_code(self) -> int:
        return {"complete": 0, "incomplete": 1, "failed": 1, "interrupted": 130}[self.outcome]

    def report(self) -> dict:
        report = self.plan.report()
        unresolved = [i for i, _ in self.plan.invalid if i not in self.saved]
        report.update(
            outcome=self.outcome, exit_code=self.exit_code, saved_indices=list(self.saved),
            replaced_indices=list(self.replaced), unresolved_invalid_indices=unresolved,
            pending_indices=[s.capture_index for s in self.plan.work if s.capture_index not in self.saved],
            batches_attempted=self.batches_attempted, batches_completed=self.batches_completed,
            elapsed_seconds=self.elapsed_seconds,
            failures=[{
                "capture_indices": list(f.capture_indices), "phase": f.phase, "reason": f.reason,
                "returncode": f.returncode, "stdout_tail": f.stdout, "stderr_tail": f.stderr,
            } for f in self.failures],
        )
        report["counts"].update(newly_saved=len(self.saved), replaced=len(self.replaced), unresolved_invalid=len(unresolved))
        return report


def _batch_entries(source, screens, batch):
    """Basic cross-entry accounting before the first save; not another adapter."""
    if (batch.returncode != 0 or batch.screens_processed != len(screens)
        or len(batch.pages) != len(screens) or any(type(page) is not OCRPage for page in batch.pages)):
        raise ValueError("batch status/page cardinality mismatch")
    raw = json.loads(batch.raw_json)
    references = dict(batch.raw_references)
    if (
        type(raw) is not dict or len(raw) != len(screens)
        or len(batch.raw_references) != len(screens) or len(references) != len(screens)
        or len(set(references.values())) != len(screens)
        or set(references.values()) != set(raw)
        or {page.raw_evidence_ref for page in batch.pages} != set(references)
    ):
        raise ValueError("batch raw reference/key cardinality mismatch")
    entries = []
    for screen, page in zip(screens, batch.pages):
        if type(page) is not OCRPage or (
            page.run_id, page.capture_index, page.content_sha256, page.width, page.height,
        ) != (
            source.run_id, screen.capture_index, screen.content_sha256, screen.width, screen.height,
        ):
            raise ValueError(f"capture {screen.capture_index}: batch provenance/order mismatch")
        value = raw[references[page.raw_evidence_ref]]
        if type(value) is not list or len(value) != 1 or type(value[0]) is not dict:
            raise ValueError(f"capture {screen.capture_index}: raw page cardinality mismatch")
        entries.append((page, value))
    return entries


def run_ocr(
    source: AnalysisSource, plan: OCRPlan, *, executable: str | Path | None = None,
    engine_version: str | None = None, timeout_seconds: int | float = 120,
    on_progress: Callable[[dict], None] | None = None,
) -> OCRRunResult:
    """Execute only planned work and save successful batches per screenshot.

    Setup/plan errors raise ValueError. Execution/save failures or interruptions
    return a summary of confirmed commits. The next inventory is authoritative
    if interrupted inside the tiny publish-to-return window of an atomic save.
    """
    timeout = validate_timeout(timeout_seconds)
    if not isinstance(source, AnalysisSource) or not isinstance(plan, OCRPlan) or plan.run_id != source.run_id:
        raise ValueError("plan must belong to the supplied AnalysisSource")
    if type(plan.batch_size) is not int or plan.batch_size <= 0:
        raise ValueError("plan batch_size must be positive")
    if len({s.capture_index for s in plan.selected}) != len(plan.selected) or (
        len({s.capture_index for s in plan.work}) != len(plan.work)
        or any(s not in plan.selected for s in plan.work)
    ):
        raise ValueError("plan must contain distinct, selected work screens")
    for screen in plan.selected:
        matches = [s for s in source.screens if s.capture_index == screen.capture_index]
        if len(matches) != 1 or matches[0] != screen:
            raise ValueError("plan contains a screen not uniquely owned by the source")
    if plan.work and (not executable or not isinstance(engine_version, str) or not engine_version.strip()):
        raise ValueError("OCR work requires an executable and detected engine_version")
    saved, replaced, failures = [], [], []
    attempted = completed = 0
    started = time.perf_counter()
    current = ()
    phase = "progress"
    existing = set(plan.previously_valid) | {i for i, _ in plan.invalid}

    def emit(event, **details):
        elapsed = time.perf_counter() - started
        total = len(plan.work)
        rate = len(saved) / elapsed if elapsed > 0 else 0
        if on_progress:
            on_progress({
                "event": event, "newly_saved": len(saved), "total_work": total,
                "percent": 100 * len(saved) / total if total else 100.0,
                "elapsed_seconds": elapsed,
                "eta_seconds": (total - len(saved)) / rate if rate > 0 else None,
                **details,
            })

    outcome = "complete"
    try:
        emit("start", batches=len(plan.batches))
        for number, screens in enumerate(plan.batches, start=1):
            current = tuple(s.capture_index for s in screens)
            phase = "progress"
            emit("batch_start", batch=number, capture_indices=current)
            attempted += 1
            phase = "execution"
            batch_started = time.perf_counter()
            batch = run_surya_batch(source=source, screens=screens, executable=executable, timeout_seconds=timeout)
            phase = "mapping"
            entries = _batch_entries(source, screens, batch)
            for page, raw in entries:
                current = (page.capture_index,)
                phase = "save"
                save_ocr_artifact(
                    source, page, raw_evidence=raw, engine="surya", engine_version=engine_version,
                    configuration={}, replace=plan.replace,
                )
                saved.append(page.capture_index)
                if page.capture_index in existing:
                    replaced.append(page.capture_index)
                phase = "progress"
                emit("saved", batch=number, capture_indices=current)
            completed += 1
            duration = time.perf_counter() - batch_started
            current = tuple(s.capture_index for s in screens)
            emit("batch_complete", batch=number, capture_indices=current,
                 batch_elapsed_seconds=duration, seconds_per_screen=duration / len(screens),
                 subprocess_seconds=batch.elapsed_seconds)
    except KeyboardInterrupt:
        outcome = "interrupted"
        failures.append(OCRFailure(current, phase, "Interrupted by user"))
    except (SuryaExecutionError, OCRArtifactError, OSError, ValueError, TypeError, KeyError) as error:
        outcome = "failed"
        failures.append(OCRFailure(
            current, phase, str(error).partition("; stderr tail:")[0][:1500],
            getattr(error, "returncode", None), getattr(error, "stdout", "")[-2048:],
            getattr(error, "stderr", "")[-2048:],
        ))
    if outcome == "complete" and any(i not in saved for i, _ in plan.invalid):
        outcome = "incomplete"
    return OCRRunResult(plan, outcome, tuple(saved), tuple(replaced), attempted, completed,
                        time.perf_counter() - started, tuple(failures))
