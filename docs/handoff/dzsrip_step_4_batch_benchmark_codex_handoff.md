# dzsrip — Codex handoff: Step 4 batch-size benchmark

**Date:** 2027-01-01  
**Status:** Small, one-off qualification task; not a new pipeline milestone.  
**Goal:** Compare external Surya OCR throughput and reliability when the *same 30 screenshots* are processed in groups of 1, 10, or 30 using the existing `run_surya_batch()` API.

## Context and confirmed starting point

Phase A, Steps 1–3 and the Step 4 executor have been implemented. A live host-side smoke test has now succeeded on **two screenshots** from the validated `temp/Project Hail Mary` capture:

```text
screens=2
returned result keys=['000002', '000001']
raw_bytes=47365
elapsed_seconds=19.24774006701773
returncode=0
lines_per_screen=[11, 9]
```

The returned JSON-key order differed from input order, correctly demonstrating why results must be matched by identity. The source is a 677-screenshot, validated, UUID-bearing capture. The reference ebook material is for **local qualification only**, not test fixtures in Git.

The external environment is confirmed operational:

- Python 3.12.16, Surya OCR 0.17.1, CUDA-enabled PyTorch.
- NVIDIA GeForce RTX 5050, approximately 7.6 GiB reported VRAM.
- Surya executable: `/home/mike/venvs/surya-0.17.1/bin/surya_ocr`.
- Main dzsrip environment remains independent; do **not** install or import Surya into it.

The reviewed Step 4 code is `src/dzsrip/analysis/surya_execution.py`. Its current public interface is:

```python
from dzsrip.analysis import load_analysis_source, run_surya_batch

result = run_surya_batch(
    source=source,
    screens=source.screens[:10],
    executable="/home/mike/venvs/surya-0.17.1/bin/surya_ocr",
    timeout_seconds=600,
)
```

`SuryaBatchResult` exposes `pages`, `raw_json`, `raw_references`, `elapsed_seconds`, `stdout`, `stderr`, `returncode`, and derived `screens_processed`. The executor already creates temporary input symlinks, matches results to requested screens, rejects incomplete batches, and cleans up. **Reuse it unchanged.** Read the latest local source and `AGENTS.md` before editing; this handoff does not supersede the checkout.

## Requested work

Create a **temporary, local benchmark script**, e.g. `temp/bench_surya_batches.py`, runnable from the dzsrip repository root with:

```bash
.venv/bin/python temp/bench_surya_batches.py
```

Do not add a new dzsrip CLI subcommand, benchmark framework, scheduler, persistent worker, test dependency, or production configuration. Keep the script uncommitted; it can be removed after measurements are reviewed. A few easily edited constants near the top are fine:

```python
CAPTURE_DIR = "temp/Project Hail Mary"
SURYA_EXECUTABLE = "/home/mike/venvs/surya-0.17.1/bin/surya_ocr"
START_OFFSET = 100       # Select 30 consecutive screenshots, away from the cover
SAMPLE_SIZE = 30
TIMEOUT_SECONDS = 600   # Per invocation; host operator may adjust if needed
```

`START_OFFSET` is a **zero-based tuple offset** into `source.screens`, **not** a capture index. Load once via `load_analysis_source(CAPTURE_DIR)` and select `sample = source.screens[START_OFFSET:START_OFFSET + 30]`. Assert exactly 30 distinct `SourceScreen` objects; print the actual capture indices selected. This sample must be held constant across all comparisons, and no original screenshot should be altered.

### Benchmark matrix

| Case | Screens per `run_surya_batch()` | Number of invocations | Total screenshots processed |
|---|---:|---:|---:|
| A | 1 | 30 | 30 |
| B | 10 | 3 | 30 |
| C | 30 | 1 | 30 |

Process sequentially, with **no concurrency**. Keep the same executable, Surya internal settings, selected images, GPU, and timeout policy for each invocation. Do not change OCR model flags between cases. Test sizes in the order above unless there is a concrete reason otherwise; state the actual order in the report.

A separate **one-screenshot warm-up** before the measured runs is reasonable to reduce initial file/model-cache effects, preferably from a screenshot outside the measured 30. Record that warm-up's duration separately and **exclude it** from all matrix totals. Surya still starts a fresh process and loads its models for *every* measured invocation; do not introduce a persistent process. If no warm-up is used, explicitly say so. These timings are exploratory, not a controlled hardware benchmark.

### Measurements

For **every invocation** record:

- Case name (A/B/C), invocation number, capture indices, and count.
- `result.elapsed_seconds`: measured subprocess time (includes launch/model loading/inference/cleanup, but **excludes** staging and result adaptation).
- `time.perf_counter()` around the *entire* `run_surya_batch()` call: end-to-end wall time including staging, JSON parsing, adaptation, and cleanup.
- Return status (`returncode`) and `screens_processed`.
- Number of OCR lines per returned page; optional total raw-byte count for the invocation.
- Any `SuryaExecutionError` details (capture indices, elapsed time, exit code, bounded stderr/stdout). Avoid dumping captured book text.

Print **progress before each invocation** with `flush=True` (the function is synchronous and otherwise appears stalled), plus a short result line when it finishes. At the end, print a readable summary table with:

- Successful invocations / intended invocations.
- Screens completed / 30.
- Total **wall-clock** seconds per case, total Surya subprocess seconds, and effective screenshots per second (30 / total wall-clock seconds).
- Mean time per screenshot (total wall-clock seconds / 30).
- Relative throughput or speedup versus case A, when all three cases succeed.

Peak GPU memory from a separate `nvidia-smi` observation is **optional**, not necessary to finish this task. If measured, explain whether the figure is device-wide or process-specific, and note any unrelated GPU activity. Do not build a GPU-monitoring subsystem.

### Correctness and failure conditions

- Assert each successful invocation returns **exactly one normalized `OCRPage` per requested screenshot**, with capture indices and source provenance matching the requested `SourceScreen` objects, in request order. Use the actual model's fields; inspect source rather than assuming names.
- Verify expected raw-reference keys for each page using `dict(result.raw_references)` and the decoded `result.raw_json`; no missing, duplicate or unexpected keys should be accepted. The executor already enforces this; the benchmark can use small smoke assertions rather than duplicate all executor validation logic.
- Across cases A, B and C, compare **per-screen** line counts and exact normalized recognized-text sequences, keyed by `(run_id, capture_index)` or by the available existing identity fields. Report differences; do not silently normalize, strip, correct, reorder, or discard text. Geometry/confidence comparison is optional and should be reported separately if implemented. GPU inference may not be perfectly deterministic; a difference is a finding to investigate, not a reason to rewrite the Step 2/3 contracts.
- On a batch crash, timeout, malformed output, or OOM, **record the failure and stop the benchmark** (no partial acceptance and no automatic retries). The operator can rerun that case or adjust the timeout manually. Do not invent fallback batching or change the executor's all-or-nothing behavior.
- Never write normalized OCR artifacts to the capture directory. No permanent OCR storage is in scope. Keep raw JSON in memory only as needed for validation; **do not print or commit the copyrighted text or raw results**.
- The script should create no changes under the validated capture directory, and it should not interfere with the one-off test's temporary workspace cleanup.

### Suggested output form

```text
Sample: capture indices 101–130 (30 screens; actual indices printed by script)
Warm-up: 1 screen, <seconds> (excluded)
A (size 1): 30/30 successful, <total wall s>, <surya s>, <screens/s>
B (size 10): 3/3 successful, <total wall s>, <surya s>, <screens/s>
C (size 30): 1/1 successful, <total wall s>, <surya s>, <screens/s>
Differences in recognized text across modes: <none | list of indices/counts>
Notes: <GPU contention, OOM, surprising timing, cache behavior>
```

All numbers above are **placeholders**, not performance expectations. A report printed to the terminal is sufficient. If saving results would help the user share them, optionally write **summary-only** JSON or CSV in `/tmp` (no raw OCR output or captured text).

## Validation and handoff

1. Run the script's local syntax checks and any applicable existing synthetic unit tests; do not require Codex's sandbox to have access to `/home/mike/venvs/` or the GPU.
2. Give the user the exact command to execute locally in the dzsrip repository root. Since the script calls Surya synchronously, progress reporting is mandatory.
3. Ask the user to paste the summary (and any bounded failures). Do not claim that real benchmarking was performed unless it actually ran on the host.
4. Recommend a practical batch size and per-invocation timeout **only after** seeing the measurements. A conservative timeout margin can be considered then; do not build automatic calibration into Step 4.
5. Keep all production modules and contracts unchanged unless a real bug is demonstrated; report such a bug for discussion before changing scope.

**Explicit exclusions:** OCR artifact persistence (Step 5), batch scheduling and resume management, whole-book OCR orchestration, parallel GPU processes, Surya upgrades/model provisioning, new CLI options, layout or EPUB reconstruction. This is a temporary performance qualification script only.
