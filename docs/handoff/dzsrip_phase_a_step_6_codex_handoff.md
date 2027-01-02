# dzsrip — Codex implementation handoff
## Phase A, Step 6: OCR orchestration, CLI, and host qualification

**Date:** 2027-01-01 (Pacific time)  
**Status:** Architecture discussed and approved; implementation requested  
**Repository on host:** `/home/mike/src/dzsrip`  
**Authority:** Inspect the *current working tree*, `AGENTS.md`, existing tests, and implementation records before editing. This handoff was cross-checked against the latest user-supplied Step 5 archive (`dzsrip(20270101-210920).zip`), but the live checkout is authoritative. Follow existing naming and error conventions where they differ from illustrative pseudocode.

## 1. Objective and boundaries

Connect the existing capture source, external Surya executor, and engine-neutral OCR artifact storage into a **usable, resumable OCR command**. Default behavior fills missing OCR artifacts across a completed capture; optional ranges and explicit replacement permit targeted work and deliberate reprocessing. A separate read-only status command shows completion and missing ranges.

```text
CLI: dzsrip ocr CAPTURE [options]
            |
            v
validate/load AnalysisSource -> read OCR inventory -> select/plan work
            |
            v
execute selected SourceScreens in batches (default: 10)
            |
            v
for each successful batch: map per-screen raw JSON -> save each artifact atomically
            |
            v
progress and final summary; rerun resumes by examining existing artifacts

CLI: dzsrip ocr-status CAPTURE [--json]
            |
            v
validate/load AnalysisSource -> read-only OCR inventory -> report
```

**KISS/STFU:** This is ordinary synchronous orchestration, not a task scheduler, daemon, OCR plugin architecture, background worker, durable queue, persistent resume journal, database, or manifest. No GUI, automatic retry, silent repair, adaptive GPU tuning, or new OCR engine. Keep Step 4 execution and Step 5 persistence as separate functions.

## 2. Existing concrete APIs: reuse, do not duplicate

The inspected Step 5 code exposes these APIs from `dzsrip.analysis`:

```python
source = load_analysis_source(run_dir)  # validated AnalysisSource
# source.run_id; source.run_dir; source.screens in source/capture order
# SourceScreen(capture_index, content_path, content_sha256, width, height)

inventory = inspect_ocr_artifacts(source)
# OCRInventory(valid: tuple[int, ...],
#              missing: tuple[int, ...],
#              invalid: tuple[tuple[int, str], ...])

batch = run_surya_batch(
    source=source, screens=selected_screens,
    executable=executable, timeout_seconds=timeout_seconds,
)
# SuryaBatchResult.pages: tuple[OCRPage, ...] in request order
# batch.raw_json: bytes containing Surya's whole results object
# batch.raw_references: tuple[(opaque_reference, raw_result_key), ...]
# batch.elapsed_seconds, stdout/stderr, returncode, screens_processed

save_ocr_artifact(
    source, page, raw_evidence=raw_for_one_screen,
    engine="surya", engine_version=actual_version,
    configuration={}, replace=explicit_replace,
)
# save commits one screenshot independently, atomically
```

Relevant existing files:

- `src/dzsrip/analysis/source.py`: `AnalysisSource` and source validation.
- `src/dzsrip/analysis/surya_execution.py`: `run_surya_batch`, `SuryaBatchResult`, `SuryaExecutionError`; external process and temporary symlinks.
- `src/dzsrip/analysis/surya_adapter.py`: engine-specific normalization, **not** process/version lookup.
- `src/dzsrip/analysis/ocr_artifacts.py`: `OCRArtifactError`, save/load/inventory and strict schema-v1 validation.
- `src/dzsrip/analysis/__init__.py`: public analysis exports.
- `src/dzsrip/cli.py`: existing `argparse` subcommand structure and `main(argv) -> int` conventions; `validate --json` already exists.
- `tests/test_analysis_surya_execution.py`, `tests/test_analysis_ocr_artifacts.py`, `tests/test_cli.py`: established testing approaches.

**Critical raw-evidence mapping:** Surya's output keys are not necessarily in input order. Decode `batch.raw_json` once; for each returned page, find `key = dict(batch.raw_references)[page.raw_evidence_ref]`, then pass **only** `decoded[key]` (the single screenshot's JSON value, typically a one-element list) to `save_ocr_artifact`. Do **not** attach the entire batch to each screenshot or assume JSON iteration order matches input order. Fail before saving a batch if basic expected page/reference/key cardinality is inconsistent. Do not add a second Surya adapter or repeat deep validation already guaranteed by Steps 4/5.

## 3. Settled CLI commands and options

**Proposed actual syntax** (use existing `argparse` style):

```text
dzsrip ocr CAPTURE [--range 100,105,110-120] [--replace]
                   [--batch-size N] [--timeout SECONDS]
                   [--surya-executable PATH] [--dry-run] [--json]

dzsrip ocr-status CAPTURE [--json]
```

The command name `ocr-status` is **settled**. The existing roadmap's earlier provisional `validate-ocr` name is obsolete; update that documentation.

Examples:

```bash
dzsrip ocr "temp/Project Hail Mary"                         # fill all missing
dzsrip ocr "temp/Project Hail Mary" --range 100-150         # fill missing in range
dzsrip ocr "temp/Project Hail Mary" --range 100-150,200-220 # multiple ranges
dzsrip ocr "temp/Project Hail Mary" --range 123 --replace   # reprocess/repair 123
dzsrip ocr "temp/Project Hail Mary" --replace               # rerun entire capture
dzsrip ocr "temp/Project Hail Mary" --range 100-150 --replace --dry-run
dzsrip ocr-status "temp/Project Hail Mary" --json
```

- `--range`: inclusive **capture indices**, not book/page numbers or zero-based positions. Accept `100,105,110-120`. Combine overlaps/duplicates and process in the existing `source.screens` order, not range-input order. Explicitly reject malformed, reversed, empty, negative, open-ended, or nonexistent indices **before any OCR or write**. No exclusion/slicing expression language. When no range is supplied, select every source screenshot.
- Without `--replace`: **process missing only**, skip valid; **leave invalid files untouched**. If selected invalid artifacts remain, report them and exit nonzero **after** processing selected missing screenshots; invalid artifacts elsewhere do not affect selection-scoped success.
- With `--replace`: process **every selected** screenshot, including valid, missing, and invalid regular artifacts, and atomically replace as each result arrives. **Never pre-delete old artifacts.** Step 5 rejects unsafe nonregular targets even with replacement; surface that error, do not work around it.
- `--batch-size`: positive integer, **default 10**, without arbitrary maximum. The final batch may be smaller. Batch size 10 is a tested operating choice for an RTX 5050; the Step 4 executor remains batch-size agnostic. Batch 30 previously failed with CUDA OOM.
- `--timeout`: **120 seconds per Surya invocation**, default; explicit override must be positive and finite. No per-screen watchdog or dynamic timeout formula.
- `--surya-executable`: explicit executable override; see resolution below.
- `--dry-run`: report selection counts, skip/replace work, invalid indices, intended batches and settings **without invoking Surya or writing files**. Read-only inventory/source inspection is permitted. An informative dry run is a successful plan (exit 0) even if it reports invalid selected artifacts; malformed range/source still errors. Do not require installed Surya or its version for dry-run.
- `--json`: machine-readable single result object on stdout; progress/diagnostics on stderr. Respect this for both commands, including failures and interruptions when feasible. Do not expose recognized text or raw JSON in status/progress output.

## 4. Orchestration function and planning

**Decision: a reusable orchestration function plus a thin CLI wrapper.** The CLI handles parsing, environment lookups, messages, and exit codes. Regular Python functions handle validated source selection, inventory-driven planning, per-batch execution, per-page saving and progress notifications. Favor one small orchestration module under `src/dzsrip/analysis/` (e.g. `ocr_workflow.py`) and modest data records; **do not** create a generic scheduler, runner registry, or dependency-injection framework.

An illustrative shape (not a mandatory signature):

```python
plan = plan_ocr(source, inventory, ranges=None, replace=False, batch_size=10)
result = run_ocr(
    source, plan, executable=resolved_surya,
    engine_version=detected_surya_version,
    timeout_seconds=120, on_progress=callback,
)
```

A read-only planner should be independently testable and reusable by `--dry-run`. The runner uses existing `run_surya_batch()` and `save_ocr_artifact()`; it does not mutate the original `run.json`, screenshots or `manifest.jsonl`. A new run **does not create** a second OCR-run identity or per-run manifest. The original capture validator must not depend on OCR artifacts.

**Selection/scoping examples:**

- If 600 artifacts are valid, 75 missing and 2 invalid, plain `ocr` processes the 75 missing, leaves 2 invalid, reports incomplete and exits nonzero.
- `ocr --range 100-150` is successful when those 51 selected screenshots have valid artifacts (existing or freshly saved), even if other screenshots elsewhere are missing/invalid.
- `ocr --range 123 --replace` intentionally reprocesses 123 even if its artifact is currently valid or corrupt.
- If no screenshot needs work and selected artifacts are all valid, exit 0 promptly without launching/locating Surya. If there are only invalid selected artifacts and no `--replace`, report and exit nonzero without launching Surya.
- Batching uses **only** screens requiring execution; never submit valid skipped pages to Surya. Gaps and noncontiguous indices are normal.

## 5. Failure, persistence, resume, and exit policy

- **Execution failure/timeout:** Stop at the *first* failing Surya batch; report its capture indices and bounded error diagnostics; **accept/save none** of that batch; do not start later batches. Previously saved artifacts remain intact. No automatic retries or fallback to smaller batches.
- **Artifact-save failure:** Stop at the *first* failed per-screenshot save. Any earlier files committed from this batch or previous batches remain intact; no rollback. Report affected capture index and filesystem error; do not attempt remaining pages. The next invocation will skip already valid artifacts unless `--replace` is used.
- **Existing invalid artifacts:** Different from execution/storage failure. Do not silently repair; keep processing unrelated **selected missing** screenshots, and report selected invalids at completion with nonzero exit. Explicit replacement is the only way to repair by OCR.
- **Ctrl+C:** Stop cleanly, terminate/reap Surya and any workers, clean temporary resources, preserve committed screenshot artifacts; an incomplete running OCR batch contributes zero saved results. If Ctrl+C happens between per-page saves, retain the files already committed. Return **130** and show a concise interruption summary when feasible. Running the command again resumes by inspecting files. No checkpoint file or persistent task state.
- **Review existing Step 4 process management first.** It currently starts Surya in a new POSIX session and calls `_kill_group()`/`process.wait()` in a `finally`. Verify by tests that KeyboardInterrupt during `process.wait()` always removes parent and descendants, including stuck descendants; if the user-requested graceful-then-force behavior is not satisfied, make a **minimal focused executor change** and regression tests. Avoid broad rewrite/signal framework.
- Exit codes: `ocr`: `0` if all **selected** artifacts are valid/handled, `1` for incomplete or failed work, `2` for usage/setup/invalid inputs (follow existing CLI style), `130` for user Ctrl+C. `ocr-status`: `0` if inspection succeeded even with missing/invalid artifacts; nonzero only if inspection itself failed. No accidental `0` on partial failure.
- This assumes a single local writer; no locking/parallel OCR processes. User reruns after a crash or interruption to resume from the real artifact inventory.

## 6. Surya executable and version provenance

**Executable resolution order:**

1. Explicit CLI `--surya-executable PATH`, if supplied.
2. `DZSRIP_SURYA_EXECUTABLE` environment variable, if set.
3. `surya_ocr` found on `PATH` (e.g. via `shutil.which`).
4. Otherwise, a clear actionable error.

Verify it is executable and usable, and pass the resolved executable to Step 4. Invalid explicitly selected paths should **fail**, not silently fall back. Do not hardcode `/home/mike/...` into production code. On the user's host, the verified path is `~/venvs/surya-0.17.1/bin/surya_ocr` (Python 3.12.16, Surya 0.17.1, RTX 5050). The host can set `DZSRIP_SURYA_EXECUTABLE="$HOME/venvs/surya-0.17.1/bin/surya_ocr"` once.

**Engine version decision (Option C):** Version lookup is the responsibility of the **engine-specific integration**—a small Surya-specific helper adjacent to its executor is fine—not the adapter, normalized model, or storage. For Surya, determine the installed `surya-ocr` distribution version **from the Python environment belonging to the selected Surya executable**, not from dzsrip's potentially different `.venv`. Python's `importlib.metadata` can supply the package version; the implementation must reliably associate it with the executable (e.g. the console-script interpreter). Do not assume `pip` is installed, parse arbitrary `surya_ocr --version` output (that flag is not provided in the verified CLI), or hardcode `0.17.1`. Fail with a clear error rather than inventing a version if reliable detection is unavailable. Keep it narrowly scoped; a future non-Python engine is free to use a different mechanism.

Every saved Step 5 artifact receives `engine="surya"`, the **actual detected version**, and `configuration={}` when no OCR options were explicitly supplied. The existing Step 4 CLI currently supplies no explicit model/OCR configuration flags; do not misrepresent Surya defaults as user-selected settings. If selected OCR settings are introduced in the future, record them as Step 5 already supports. Do not claim a model-weight revision is known merely from the distribution version.

Resolve executable/version **only if OCR will actually run**. `ocr-status`, `ocr --dry-run`, and a no-op `ocr` must not require a Surya installation.

## 7. Progress, results, status output

**Detailed progress was explicitly requested.** At startup report scope, counts (selected/valid/missing/invalid), work to do, batch size and total batches. During execution report each batch's actual capture indices (or accurate compressed ranges), completion time, average seconds per screenshot, cumulative newly saved / total to process, percentage, and a simple estimated remaining time computed from observed throughput. Make no guarantee about ETA accuracy. Progress should appear promptly (e.g. `flush=True`), including a *batch start* line so a synchronous Surya call never looks like a silent hang. No progress-bar dependency is needed.

The final summary should include: selected screens; previously valid and skipped; newly saved; intentionally replaced; selected invalid still unresolved; batches attempted/completed; total elapsed; exit/outcome; indices and bounded reasons for any failures. Preserve screenshot ordering and avoid printing OCR text or large raw evidence.

**`ocr-status`:** Inspect the whole validated capture and report total source screenshots, valid/missing/invalid counts, concise invalid reasons/indices, and **compressed inclusive ranges of missing capture indices** (e.g. `101-150,201,207-209`). It must be read-only and return 0 on successful inspection even if incomplete.

**JSON mode:** stdout must contain exactly one parseable JSON document. No progress or traceback mixed into stdout; send in-flight updates and diagnostics to stderr. A compact, stable documented structure should include outcome (`complete`, `incomplete`, `failed`, `interrupted` or equivalent), counts, selected/invalid/failure indices, timing and planned/processed batches. For `--dry-run`, include plan counts and planned batch groupings; do not assert that OCR ran. On ordinary failures, emit a JSON failure/incomplete result when the CLI has enough information, return appropriate nonzero exit. Avoid making JSON contain raw OCR content.

## 8. Required tests (offline; no real GPU dependency)

Write focused unit tests and CLI tests following existing patterns, using synthetic `AnalysisSource`, fake Surya executables/results, monkeypatching, or temporary paths. Ensure *real* separate Surya/torch packages are **not required to run normal tests**.

1. Source validation and no mutation of `run.json`, manifest, source PNGs; `ocr-status` missing-directory behavior.
2. Selection: no range, single indices, inclusive boundaries, multiple and overlapping/duplicate ranges, processing in source order; reject malformed and nonexistent indices before execution/write.
3. Inventory/planning: valid skipped, missing selected, invalid reported untouched; selected-only completion/exit status, out-of-range invalid ignored for `ocr` success.
4. Explicit `--replace` on valid and corrupt regular artifacts; no pre-deletion; default never overwrites. No-op runs do not require Surya/version.
5. Batch grouping for 10 by default, `--batch-size` overrides, noncontiguous selections, short final batches, zero pending; validate batch-size and timeout inputs.
6. Exact per-page raw JSON extraction using `raw_references`, including deliberately reversed raw result keys/order; engine metadata/version/configuration in saved artifact; no copying entire raw batch.
7. On Surya failure/timeout, save nothing from failing batch, stop further work and preserve earlier completed batches; correct indices/diagnostics/exit code.
8. On a save failure partway through a successful batch, preserve earlier committed screenshot artifacts, halt further saves/batches; verify resumption skips them.
9. Preexisting invalid selected artifact: process unrelated missing screens then nonzero; `--replace` repairs selected invalid regular file; no silent repair.
10. `--dry-run` performs no Surya process, no write/directory creation and produces correct plan (including `--replace`) with or without Surya installed.
11. CLI executable resolution priority CLI > env > PATH, including invalid override; version provenance from **selected Surya environment**, not dzsrip interpreter; failure to detect version reported clearly. Tests mock the environment/probe; no actual Surya installation.
12. Progress and ETA summary with mocked times; `--json` stdout strictly parseable (including incomplete/failure and `ocr-status`), progress on stderr.
13. Ctrl+C at subprocess wait, between batches and during per-screen saving: no orphaned fake child processes or leaked temporary workspace; previously saved artifacts preserved; exit 130, clean summary when possible.
14. Status lists missing ranges, invalid details, and informational exit 0 despite incompleteness; error if source/inventory cannot be inspected.
15. Existing Step 1–5 and CLI regression tests still pass without changing standalone OCR serialization, Step 4 result contracts, or Step 5 artifact schema.

If browser-related tests require an environment not available to Codex, record that explicitly; do not silently claim a browser-inclusive pass. No test should need the user's copyrighted Project Hail Mary OCR output in public Git.

## 9. Host integration / smoke tests (do not run in inaccessible Codex sandbox)

After offline tests pass, give the user exact commands to qualify **on Juni** against the user's separate Surya venv and private reference capture. The current reference capture contains **677 screenshots**. Screenshot `000001` already has a validated Step 5 artifact from the successful one-screen storage smoke test; do not overwrite it by default.

Suggested sequence (adapt commands to actual CLI):

```bash
export DZSRIP_SURYA_EXECUTABLE="$HOME/venvs/surya-0.17.1/bin/surya_ocr"
.venv/bin/dzsrip ocr-status "temp/Project Hail Mary"
.venv/bin/dzsrip ocr "temp/Project Hail Mary" --range 1-12 --dry-run
.venv/bin/dzsrip ocr "temp/Project Hail Mary" --range 2-3
.venv/bin/dzsrip ocr "temp/Project Hail Mary" --range 1-3 --json   # should skip valid
.venv/bin/dzsrip ocr-status "temp/Project Hail Mary" --json
```

Use the installed CLI command appropriate to the host checkout; if no `.venv/bin/dzsrip` executable exists, explain how to run through its entry point. **Do not automatically start the full 677-screen job** or delete/reprocess saved artifacts for qualification. Ask user for host output afterward. The expected 2-screen smoke on prior runs took roughly 19 seconds; observed 10-screen batches took ~20.6 seconds; default timeout 120 seconds is the user-selected policy. Validate stored results and summary counts. Separately verify the Ctrl+C behavior on a controlled fake/long-running batch; do not interrupt large real jobs just to test cleanup.

## 10. Documentation and handoff

- Update `README.md` or existing CLI documentation with concise usage examples, `--range` semantics, `--replace`, resumability, invalid-artifact handling, `--dry-run`, `--json`, batch default 10, timeout default 120, and executable resolution order.
- Update `docs/dzsrip_analysis_roadmap.md` to mark Step 6 implementation status and replace the provisional `validate-ocr` command name with **`ocr-status`**. Do not erase genuinely historical observations. Avoid claiming full-capture OCR or offline independence until qualified.
- Add a brief **OCR Engine Integration Contract** to existing architecture documentation: (i) execute selected `SourceScreen`s with unambiguous mapping and clear failures, (ii) normalize into valid engine-neutral `OCRPage`s via a dedicated adapter, (iii) supply per-screenshot raw JSON evidence plus engine name, accurate version and explicit settings, (iv) maintain batch failure semantics, and (v) use unchanged engine-neutral artifact storage. Version discovery method belongs to each engine's execution integration; it needn't be Python or support `--version`. **Documentation only**, no generic engine plugin interface or dispatcher today.
- Create a dated Step 6 implementation record under `docs/handoff/` summarizing changed files, exact API/CLI, tests and limitations, and the precise host smoke-test commands. Mark host GPU qualification as **pending** until the user runs it.
- Respect repository exclusions and private user data; do not commit private captures, OCR transcripts, virtual environments, caches or benchmarks unless already intentionally tracked.

## 11. Acceptance criteria / do-not-build list

**Done when:** `dzsrip ocr` and `dzsrip ocr-status` implement all behavior above; orchestration is independently callable/testable; source screenshots are never modified; each successful batch is saved immediately in per-screen schema-v1 files; a rerun resumes missing work; selected replacement is explicit and atomic; CLI progress, JSON and exit codes are correct; timeout/interrupt cleanup leaves no orphaned Surya workers; engine metadata is truthful; offline synthetic tests and existing relevant regressions pass; and Codex provides accurate local-host qualification commands.

**Do not build:** another OCR model/adapter, `--engine` selection, new OCR-run IDs, manifests, checkpoints, parallel workers, adaptive batch sizing/timeouts, per-page timers, automatic retries/repair, OCR accuracy heuristics, image recapture, layout reconstruction, EPUB export, a GPU benchmarking tool, persistent service, GUI, or a generic integration/plugin framework. Further OCR quality evaluation and layout work follow Step 6.
