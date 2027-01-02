# dzsrip — Codex implementation handoff
## Phase A, Step 4: External Surya OCR execution

**Prepared:** 2027-01-01  
**Status:** Architecture discussion complete; implementation requested.  
**Scope:** One synchronous, batch-capable invocation of external Surya 0.17.1 over an explicitly selected collection of validated capture screenshots. **No batch scheduler or persistent OCR artifact storage.**

## 1. Objective and context

dzsrip is an offline-after-provisioning ebook archival pipeline:

`capture -> validation -> OCR -> layout -> structural analysis -> reconstruction -> EPUB`

Completed: capture and validation; Phase A Step 1 (`AnalysisSource`); Step 1.5 (mandatory capture UUIDv4); Step 2 (immutable vendor-neutral `OCRPage`/`OCRLine` and deterministic UTF-8 JSON); Step 3 (Surya 0.17.1 JSON-to-`OCRPage` adapter). **Implement only Step 4 now.** The **current local checkout is authoritative**; inspect it and `AGENTS.md` before editing. Historic handoffs are context, not instructions to overwrite current code.

The application must remain independent of Surya's Python dependencies. It will launch a configured external `surya_ocr` executable; other engines may receive their own launchers/adapters later. Do not build a generic plugin/worker framework in this milestone.

## 2. Verified development environment (do not hardcode)

The user has provisioned a fresh, separate environment on the Linux host:

- **Surya:** `surya-ocr==0.17.1`
- **Python in Surya environment:** `3.12.16`
- **Current executable:** `/home/mike/venvs/surya-0.17.1/bin/surya_ocr`
- **Hardware:** NVIDIA GeForce RTX 5050, approximately 7.6 GiB reported VRAM; CUDA reported available.
- **CLI observed locally:** `surya_ocr [OPTIONS] INPUT_PATH`, with `--output_dir PATH`; invoking `--help` worked.
- **Actual one-image smoke test:** the new environment ran OCR on `temp/Project Hail Mary/content/000001.png` and wrote `results.json`. The result was keyed by `"000001"`, with one page object, line-level text/geometry, and `image_bbox` `[0.0, 0.0, 1025.0, 570.0]`; source image dimensions were independently confirmed as **1025 x 570**. There was an empty-text region, which is valid OCR evidence. This is evidence of basic execution and expected output shape, *not* a complete Step 4 integration test or benchmark.

Do **not** install Surya in dzsrip's `.venv`; do not add it to dzsrip's package dependencies; do not upgrade it. The executable path is a **runtime parameter**, not a constant in source. There may be model weights in an external cache; once provisioned, offline operation is intended but should be separately verified rather than assumed.

The local complete reference capture is `temp/Project Hail Mary/`: **677 screenshots**, validation **PASS**, `end_of_document`, with **1,352 exact verification comparisons, 0 warnings and 0 errors**. The directory name includes spaces. Treat these screenshots and the supplied `results.json` as **local/private test material, not repository fixtures**. Do not commit copyrighted book text, screenshots, OCR results, model caches, or secrets.

## 3. Existing contracts to reuse unchanged

Inspect these files in the current checkout:

- `src/dzsrip/analysis/source.py`: `load_analysis_source(run_dir)` returns validated `AnalysisSource`, containing mandatory `run_id: str` and ordered `screens: tuple[SourceScreen, ...]`; each `SourceScreen` has `capture_index`, resolved `content_path`, image SHA-256, width and height. Use these; do not rescan the capture directory for identity or reimplement validation.
- `src/dzsrip/analysis/ocr.py`: validated immutable `OCRPage`/`OCRLine` records with strict geometry and faithful text.
- `src/dzsrip/analysis/surya_adapter.py`: **`adapt_surya_page(payload, *, source, capture_index, raw_evidence_ref)`**. It accepts a decoded **single-entry, single-page** Surya result, not the entire multi-screen batch. It obtains provenance from `AnalysisSource` and rejects structurally malformed data.
- `src/dzsrip/analysis/ocr_serialization.py`: `save_ocr_page`/`load_ocr_page`; unchanged in this milestone.
- `src/dzsrip/analysis/__init__.py`: existing package exports.
- `docs/dzsrip_analysis_roadmap.md`: Step 4/Step 5 scope boundary.

Do not change capture files, validators, source identity semantics, normalized model validation, Step 3 adapter rules, or schema-v1 serialization unless a concrete blocker is found. Report a blocker rather than silently weakening validation.

## 4. Decisions settled with the user

1. **Batch-capable, synchronous, one process at a time.** The caller chooses a nonempty set/sequence of `SourceScreen` objects from one `AnalysisSource`; the executor performs **one Surya subprocess invocation** for that batch. No background daemon, concurrency, scheduler, automatic whole-book loop or async API.
2. **Keep individual screenshot identity.** Every submitted screenshot must have **exactly one matching result**. Never match results by ordinal position; use controlled filenames/result keys and explicit mapping. Preserve `(run_id, capture_index)` and original image hash/dimensions via `AnalysisSource`.
3. **Stage selected inputs in a temporary directory.** Since Surya CLI accepts a single input file or directory, create an isolated temporary batch input directory containing only selected screenshots, preferably using **symlinks** (not image copies). Create an isolated temporary output directory. Use controlled, unique screenshot filenames so input/result mapping is unambiguous. Verify that Surya 0.17.1 follows symlinks correctly; report a problem if it does not rather than silently changing assumptions. Temporary working data is not a persisted artifact.
4. **Configurable executable path and timeout.** Launch by an argv sequence with `subprocess`, **not** `shell=True` or shell string interpolation. Treat executable path as supplied configuration; do not assume a particular user's home directory. Timeout is **per invocation**, not per screenshot. No aggressive fixed time limit; the caller can tune it using measured batch durations.
5. **All or nothing.** Nonzero exit, timeout, missing/extra/duplicated/unmatchable page outputs, malformed JSON, invalid geometry, or other adapter failure => **entire batch fails**, raising a contextual error. Do not return successful partial pages or retry automatically. Manual rerun of a reasonably small failed batch is sufficient.
6. **Preserve the original raw output in memory.** Return the exact raw Surya JSON bytes (or equivalent byte-preserving representation) plus normalized per-screen `OCRPage` results and enough mapping to resolve each `raw_evidence_ref` within the returned batch result. Do not persist evidence or invent permanent paths in Step 4. Step 5 will establish final artifact references/storage.
7. **Measure elapsed time** inclusive of Surya process startup, model loading and recognition so later we can compare invocations containing 1, 10 and 30 screenshots.
8. **Temporary cleanup** on success and on failure; do not modify, move, rewrite, rename or delete any source capture evidence.

## 5. Suggested narrow public API

A small interface along these lines is sufficient; choose names/types consistent with the current repository and document them:

```python
result = run_surya_batch(
    source=source,                  # validated AnalysisSource
    screens=source.screens[:10],    # explicit batch of SourceScreen objects
    executable="/path/to/surya_ocr",
    timeout_seconds=300,
)

# result.pages: tuple[OCRPage, ...] in requested input order
# result.raw_json: bytes (exact original Surya JSON file contents)
# result.elapsed_seconds: float (whole invocation)
# result.screens_processed: int (same as len(result.pages) on success)
# result includes a minimal per-page raw-evidence reference/key mapping
```

An immutable result dataclass and a focused execution exception type are appropriate. Avoid introducing a general OCR engine interface, configuration hierarchy, batch manager or persistent job object now. An explicit nonempty input batch and unambiguous membership in the supplied `source.screens` are required; reject duplicate indices or screens from another capture.

**Raw evidence references:** `OCRPage.raw_evidence_ref` is a required opaque string in the existing Step 2 model. In this in-memory step, establish a simple, documented, unambiguous relationship from each page's reference to its original entry in `result.raw_json`. A logical in-memory key is fine; **do not call it a durable filesystem path**. Provide the mapping needed for Step 5 to persist the raw batch output and produce durable references later. The result itself must remain usable after the temporary workspace is deleted.

## 6. Execution and mapping requirements

1. Validate public arguments up front: `AnalysisSource`, nonempty sequence of distinct source-owned screens, executable specified, positive finite timeout (reject bool/non-finite), readable input files as applicable. Don't silently reorder or deduplicate requested screens.
2. Construct a temporary workspace **outside** the capture evidence directories. Stage only requested screenshots. Use unique, predictable names derived from `SourceScreen.capture_index` (e.g. `000041.png`); preserve the mapping to original `SourceScreen` objects independently from any Surya metadata. Avoid requiring source basenames or temp paths to be permanent identities.
3. Verify the exact CLI invocation and output file layout against the installed Surya **0.17.1**. A known starting point is `surya_ocr INPUT_PATH --output_dir OUTPUT_DIR`; don't assume additional flags, nested output paths, key suffixes or whether links are followed without checking. Do not automatically fetch/install/upgrade models as part of dzsrip code.
4. Run **one** subprocess, record wall-clock elapsed time, capture useful stdout/stderr and exit code for diagnostics. On timeout, ensure the subprocess (and any spawned descendants, where applicable on the host) is terminated, and raise a clear error naming the affected capture indices and timeout. Do not permit uncontrolled lingering GPU processes.
5. On a successful process exit, find exactly the expected Surya results JSON at the verified output location; don't choose arbitrary JSON files by globbing the entire workspace. Load as UTF-8/JSON with explicit rejection of malformed data, nonfinite numeric constants and **duplicate object keys** (normal `json.loads` otherwise silently overwrites duplicate keys). Keep the exact bytes unaltered as raw evidence.
6. Match the top-level Surya result keys against the **controlled staged input names**. Expect one entry per input, no missing/extra keys, no collisions, and no reliance on JSON iteration order or Surya's `page` field. If real Surya 0.17.1 uses a different predictable key convention, document/test that convention. Do not guess a match on ambiguous data.
7. For each matched result, wrap it as a **single-entry payload** and call the existing `adapt_surya_page(...)`, with the selected `AnalysisSource`, correct `capture_index`, and corresponding in-memory `raw_evidence_ref`. **Do not** pass the multi-entry batch payload directly to the single-page adapter. Reject the batch if any conversion fails, with error context pointing to screen/field when possible.
8. Return OCR pages in the same sequence the caller requested, regardless of JSON object/key order. Keep all line text exactly as returned by the engine, including empty strings and markup-like text; preserve line order, polygons and confidence; don't attempt layout, column sorting or OCR correction.
9. Discard the temporary workspace after collecting **all** return data (normalized pages, complete raw bytes, key/reference mapping and timing). If any step fails, clean up and return no partial successful result.

**Important:** An OCR page containing zero text lines is still a valid result; the requirement is exactly one *result entry/page object per screenshot*, not at least one detected text line. Low-confidence/garbled text is not a structural failure.

## 7. Failure policy and diagnostics

Raise a focused exception (or clear `ValueError`/runtime exception as consistent with the codebase) on:

- invalid/empty/duplicated input batch, wrong source/screen identity, unreadable input;
- executable missing, launch/permission failure, nonzero exit;
- timeout (with configured limit, elapsed duration, affected screen indices, available stderr);
- results file missing, ambiguous, unreadable, invalid UTF-8, malformed/duplicate-key/nonfinite JSON;
- result key mismatch, missing or unexpected result, duplicate identity, incorrect page cardinality;
- any failure from `adapt_surya_page`, including `image_bbox` vs source dimension mismatch or invalid line data.

Diagnostics should include enough process context to distinguish a bad command, GPU/model failure, timeout and malformed output, without dumping entire book-text payloads or unbounded logs. Do not suppress exceptions, silently discard lines/pages, automatically retry or return partial success. No persistent failure manifests or recovery state in Step 4.

## 8. Acceptance tests (no real GPU required)

Use a tiny temporary **fake Surya executable** in tests, invoked through the real subprocess path, to simulate the CLI and write synthetic JSON results. Synthetic test source records are fine; don't require the real book capture or browser in the automated tests. Cover at least:

1. A one-screen batch: subprocess invoked successfully; source identity/hash/dimensions and text/line-order match the existing models.
2. Multiple screens: one invocation for (e.g.) 3 screens; exact per-screen matching, correct return order despite shuffled output key order, no cross-assignment of lines.
3. **Selection**: only specified screenshots are staged, not the entire `content/` directory; temporary input names are unique and resolvable; filenames with spaces/unusual original paths don't break argv handling.
4. Single-item and larger batches use the same executor; explicit membership, duplicate indices, empty batch and wrong source are rejected.
5. `raw_json` preserves the original bytes; references in `OCRPage` resolve to corresponding returned raw-result entries; returned objects remain usable after temp cleanup.
6. Real Surya-style page payloads with zero text lines, empty text lines, low confidence, polygons, mixed English/Traditional Chinese and markup-like strings are preserved; no inferred reading order.
7. Missing, extra, duplicated, malformed or ambiguous result entries (including duplicate JSON keys and more than one page object per entry) reject **the whole batch**. Ensure no partial batch result escapes.
8. Missing/malformed JSON, invalid UTF-8, non-finite numbers and adapter validation failures are reported with useful screen context.
9. Spawn failure/nonzero exit, permission error and timeout; report useful diagnostics, clean temporary files, do not leave child processes running.
10. Timing is measured for the whole invocation; positive finite timeout validation; no network/GPU/Surya import needed in normal tests.
11. Confirm existing Step 1/1.5/2/3 regression tests pass; avoid altering their contracts.

Run `git diff --check` and the repository's test commands. Historical test invocation:

```bash
PLAYWRIGHT_BROWSERS_PATH="$PWD/.playwright-browsers" .venv/bin/pytest -q
```

Keep browser sandbox errors distinct from application-test failures. Use the local `AGENTS.md` and repository virtual environment as authoritative.

## 9. Optional local qualification AFTER unit tests

On the real Linux development host, **if the user permits the run and the environment is available**, execute a small smoke test against a few screens from `temp/Project Hail Mary/`, using the configured external executable. Validate that the batch JSON maps uniquely to the screenshots, all `OCRPage` objects pass the existing model, and raw output remains available in memory after workspace cleanup. Don't commit real OCR data.

For later *temporary* performance calibration, the user approved comparing the **same 30 screenshots** under:

| Run | Invocations | Screens/invocation |
| --- | ---: | ---: |
| A | 30 | 1 |
| B | 3 | 10 |
| C | 1 | 30 |

Measure end-to-end elapsed time, seconds per screenshot and GPU peak memory if readily available. Keep Surya's internal batch/GPU settings fixed. These are **development measurements**, not a permanent `calibrate` CLI, scheduler or automatic timeout tuning. The user's available GPU has ~7.6 GiB VRAM; a 30-image invocation may need adjustment if it fails. An initial timeout may be generously configured based on actual measurements; do not treat a heuristic as a guaranteed processing limit.

No need to benchmark the whole 677-screen capture now. No persistent OCR result storage is expected until Step 5.

## 10. Explicitly out of scope

- Permanent raw/normalized OCR artifact directories, run IDs, manifests, checksums, evidence persistence or resumption (Step 5).
- Processing all 677 screens in an automatic batch loop, batch scheduler, automatic retry, job queue, background service, concurrent GPU workers, caching.
- New user-facing CLI commands or production calibration/benchmark facility.
- Rewriting the capture validator, source contract, OCR models, serializer, Surya adapter or image filenames.
- Surya installation, dependency management inside dzsrip, model downloading/provisioning, new OCR backend support.
- Layout analysis, page-illustration detection, reading order, structural interpretation, text correction or EPUB output.
- Bundling copyrighted sample screenshots/OCR text into tests or the Git repository.

## 11. Expected deliverables and completion report

- Minimal executor module (suggest `src/dzsrip/analysis/surya_execution.py` or similarly named) and public export if appropriate.
- Focused subprocess-based tests and any small synthetic fixture(s).
- Short documentation/roadmap update limited to this milestone, marking Step 4 complete only if requirements are met.
- Report: changed files, exact test commands and counts/results, how the Surya 0.17.1 CLI output location and image-link behavior were verified, any optional local smoke/benchmark results, limitations and deviations.

**Do not automatically commit, push, delete environments or modify the user's reference capture.** Leave changes for review unless explicitly instructed otherwise. If a real Surya behavior conflicts with this design, report the smallest concrete incompatibility before expanding scope.
