# Step 6 implementation — OCR orchestration and CLI

**Date:** 2027-01-01 (Pacific)

**Status:** Implemented in the working tree; offline regression checks passed. **Host GPU qualification pending.**

Implements [the Step 6 handoff](dzsrip_phase_a_step_6_codex_handoff.md), reusing
the existing validated capture source, Surya executor, and schema-v1 artifact
storage. No real-book OCR or persistence job was run for this implementation.
The current reference capture has 677 screenshots; screenshot 1's existing
validated artifact is reported by the handoff, not newly verified here.

## Changed files and API

- `src/dzsrip/analysis/ocr_workflow.py`: reusable read-only `plan_ocr`, execution
  via `run_ocr`, `OCRPlan`/`OCRRunResult`, range compression and timeout validation.
- `src/dzsrip/analysis/surya_environment.py`: executable resolution and version
  discovery from the selected console script's Python environment.
- `src/dzsrip/analysis/__init__.py`: public workflow exports.
- `src/dzsrip/cli.py`: `ocr`, `ocr-status`, progress, human/JSON summaries and
  setup/usage/interruption handling.
- `src/dzsrip/analysis/surya_execution.py`: focused process cleanup change:
  SIGTERM to the private group, up to 0.5 seconds of grace, then SIGKILL and
  parent reaping. Existing executor result and persistence schemas are unchanged.
- `tests/test_ocr_workflow_cli.py`, `tests/test_surya_environment.py`,
  `tests/test_ocr_cli_interrupt.py`, `tests/test_analysis_surya_execution.py`,
  `tests/fixtures/fake_surya.py`: synthetic workflow, environment, CLI and
  subprocess/worker cleanup coverage.
- `README.md`, `docs/dzsrip_analysis_roadmap.md`, and this record: CLI usage,
  integration contract, implementation status and qualification instructions.

```python
plan = plan_ocr(source, inventory, ranges=None, replace=False, batch_size=10)
result = run_ocr(
    source, plan, executable=resolved_surya, engine_version=detected_version,
    timeout_seconds=120, on_progress=callback,
)
report = result.report()
```

The planner consumes one validated `AnalysisSource` and its `OCRInventory`.
Selections use inclusive capture indices and retain source order. Default work
contains only missing screenshots. Selected invalid artifacts remain untouched
and make execution incomplete after unrelated selected missing work finishes.
Explicit replacement processes all selected screenshots without pre-deletion.

The runner decodes each successful batch's raw JSON once, maps evidence using
`raw_references`, checks batch accounting before saving, and commits each
screenshot independently through `save_ocr_artifact`. Artifacts receive
`engine="surya"`, the detected distribution version, and `configuration={}`.
Execution failure saves none of that batch; storage failure preserves earlier
commits and stops immediately. Reruns inspect actual artifacts to resume.

## CLI and reports

```text
dzsrip ocr CAPTURE [--range 100,105,110-120] [--replace]
                  [--batch-size N] [--timeout SECONDS]
                  [--surya-executable PATH] [--dry-run] [--json]
dzsrip ocr-status CAPTURE [--json]
```

Defaults are 10 screenshots per batch and 120 seconds per Surya invocation.
Batch size is a positive operating setting, without a fixed executor maximum.
Resolution is explicit option, then `DZSRIP_SURYA_EXECUTABLE`, then PATH.
Invalid explicit/environment selections fail without fallback. Version lookup
uses `importlib.metadata` in the selected console script's interpreter, retaining
its venv path. Direct Python and simple `env`/`env -S` shebangs are supported;
ambiguous shell/binary wrappers fail rather than guessing. Dry runs, status and
no-op execution do not resolve or probe Surya.

JSON stdout contains exactly one result document; flushed progress goes to
stderr. OCR reports include `command`, `outcome`, `exit_code`, `run_id`,
`selected_indices`, `previously_valid_indices`, `skipped_valid_indices`,
`missing_indices`, `invalid_indices`, `invalid_reasons`, `work_indices`,
`planned_replacement_indices`, `planned_batches`, `counts`, `replace`,
`batch_size`, `settings`, `saved_indices`, `replaced_indices`,
`unresolved_invalid_indices`, attempted/completed batch counts, elapsed time
and bounded failures. Execution also reports `pending_indices`. Counts distinguish
initial inventory, planned replacements and confirmed saves/replacements.
Dry runs use outcome `planned`, zero attempted batches and empty saved indices.
Setup/usage failures include only fields known when the error occurred.

Status reports capture-wide valid/missing/invalid indices and counts, invalid
reasons, compressed inclusive `missing_ranges`, outcome and inspection time.
It remains read-only, including when OCR directories are absent.

| Command/result | Exit code |
| --- | --- |
| OCR selected work complete, or valid dry-run plan | 0 |
| OCR selected work incomplete, execution or storage failure | 1 |
| Usage, source, inspection or executable/version setup failure | 2 |
| Ctrl+C | 130 |
| Status inspection succeeds, including incomplete coverage | 0 |

Ctrl+C preserves confirmed screenshot commits and cleans the external private
process group and workspace. If interrupted in the tiny atomic publish-to-return
window, the summary can undercount a published artifact; subsequent inventory is
authoritative. One local writer is assumed; no queue, lock, checkpoint, retry,
fallback, new identity, model flags or dependency changes were introduced.

## Verification

Focused workflow/environment/CLI/executor checks: **159 passed**. Broader
repository regression check: **869 passed, 25 skipped**. The skipped tests use
browser page fixtures in `test_capture_engine.py`, `test_end_detection.py` and
`test_synthetic_reader.py`; AGENTS.md permits skipping them for this task because
it adds no screen-capture step. This is not a browser-inclusive full-suite pass.

Tests used the repository's `.venv/bin/pytest`/`.venv/bin/python` and
`PLAYWRIGHT_BROWSERS_PATH="$PWD/.playwright-browsers"`. They cover source
immutability, range validation/order, selection-scoped success, replacement,
batching, reversed raw-key mapping, exact per-screenshot evidence, dry/no-op
behavior, JSON/error/exit contracts, partial-save resume and progress/ETA.
A temporary separate Python venv with synthetic distribution metadata tests
version provenance without Surya, torch, pip or GPU installation. Real fake-OCR
subprocess tests include SIGINT to the CLI while a worker ignores SIGTERM;
they verify exit 130, worker termination and workspace cleanup.

## Host qualification — pending

On Juni, from the repository root, run this bounded smoke sequence:

```bash
export DZSRIP_SURYA_EXECUTABLE="$HOME/venvs/surya-0.17.1/bin/surya_ocr"
.venv/bin/dzsrip ocr-status "temp/Project Hail Mary"
.venv/bin/dzsrip ocr "temp/Project Hail Mary" --range 1-12 --dry-run
.venv/bin/dzsrip ocr "temp/Project Hail Mary" --range 2-3
.venv/bin/dzsrip ocr "temp/Project Hail Mary" --range 1-3 --json
.venv/bin/dzsrip ocr-status "temp/Project Hail Mary" --json
```

If the console entry point is unavailable, substitute
`.venv/bin/python -m dzsrip.cli` for `.venv/bin/dzsrip`.
The dry run must not write files. The two-screen command fills only missing
screens 2–3; it never replaces valid artifacts. The next command should skip
all three if they are valid, with zero attempted batches and no Surya probe.
Its capture-wide status can still be incomplete. Request the host stdout,
stderr and exit statuses for review, and check the new stored-artifact inventory
before recording host qualification. Do not pass `--replace` for this sequence.

No full 677-screen job was started. Real GPU orchestration, full-capture OCR,
offline model operation, representative English/Traditional Chinese accuracy
and layout diagnostics remain unqualified. Distribution version does not
identify an exact model-weight revision. Cleanup qualification used controlled
synthetic processes; no large real job needs to be interrupted to test it.
