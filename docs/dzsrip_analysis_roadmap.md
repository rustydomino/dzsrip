# dzsrip — OCR, layout analysis, and reconstruction roadmap

**Date:** 2026-12-10 (Pacific time)
**Status:** Capture and capture validation complete for this phase. Phase A, Step 1 is committed at `5e6ea51`. Steps 1.5–6 are implemented in the working tree; Step 5 has been reviewed and accepted. Step 4 has user-reported host qualification. Step 6 orchestration/CLI implementation is ready for review; its host GPU/full-capture qualification remains pending.

## 1. Project objective

Build a unified personal ebook archival pipeline:

`capture -> validation -> OCR -> layout analysis -> structural analysis -> reconstruction -> EPUB / archival export`

The existing dzsrip repository is the canonical project. The earlier DZS project contains reusable analysis code and tests. Development diverted to dzsrip because unreliable captures made evaluating the analysis algorithms difficult. Now that a validated capture baseline exists, selectively migrate DZS rather than starting over.

## 2. Development workflow

- Use the planning chat for architecture, algorithm design, diagnostic interpretation, and acceptance criteria.
- Use Codex for repository-aware implementation and testing.
- Treat the current local repository as authoritative over historical handoffs and proposed code snippets.
- Implement one scoped milestone at a time; review diffs and test results before committing and proceeding.
- This roadmap provides context, not authorization to implement all milestones at once. Individual implementation instructions govern each task.

## 3. Existing foundation

### dzsrip

Capture and capture validation are considered complete for this development phase. Existing capabilities include manifest-based screen identity, image integrity checks, capture provenance, verification statistics, warnings, and session outcome reporting. The current *Project Hail Mary* reference capture contains 677 screenshots in a validated, completed run with a valid run UUID. The earlier 401-screen capture is a distinct historical reference. Successful session completion does not establish whole-book completeness; the starting position is user-controlled. Capture recovery/resumption remains out of scope.

### DZS migration candidates

| Module | Plan |
|---|---|
| `ocr_model.py` | Retain and strengthen vendor-neutral models |
| `model.py` | Selectively migrate geometry; defer final document model |
| `ocr/surya.py` | Adapt legacy Surya JSON parser |
| `layout.py` | Migrate baseline, then improve column inference |
| `layout_profile.py` | Preserve global measurements; integrate them into inference |
| `line_analysis.py` | Preserve geometric line measurements |
| `content_analysis.py` | Preserve structural measurements; refine later |
| `serialization.py` | Selectively migrate useful serialization |
| `reporting.py` | Adapt diagnostics to new source contracts |
| `cli.py` | Merge useful functionality into dzsrip CLI |
| Tests | Migrate relevant tests with their implementations |
| Prototype | Historical reference, not production code |

The existing local column classifier uses extrema of line-start positions to establish a split. It is susceptible to unusual indentation, poetry, sparse pages, and false second columns. The current book-wide profile is primarily diagnostic rather than an input to classification. Preserve a baseline before changing algorithms.

## 4. Standing architectural decisions

- Capture source artifacts are immutable: never modify `run.json`, `manifest.jsonl`, `raw/`, or `content/` during analysis.
- Reuse the capture validator rather than create a parallel implementation.
- Manifest order and indices define screen identity. Repeated image hashes do not justify discarding screens.
- Capture runs require a persistent canonical UUIDv4 `run_id` in `run.json`. Screen identity is `(run_id, capture_index)`; paths are locators and image SHA-256 verifies source bytes.
- Separate capture integrity, analysis artifact integrity, and semantic/OCR quality.
- OCR provides observations; dzsrip determines logical reading order and document structure.
- Use physical text lines and source-image pixel coordinates as the primary analysis primitives.
- Preserve raw OCR output without modification and maintain provenance back to the source image.
- Keep OCR, layout, and reconstruction independently executable. Do not repeat expensive OCR merely to tune layout heuristics.
- Preserve measurement separately from interpretation. Warnings and confidence do not automatically imply failure.
- Prioritize horizontal English and Traditional Chinese, including mixed-script content. Vertical right-to-left text is deferred; unsupported cases should be flagged rather than silently mangled.
- Defer speculative recovery, caching, alternative engine implementations, and semantic heuristics until justified by evidence.

### OCR engine integration contract

Each engine integration must execute explicitly selected `SourceScreen`s with
unambiguous result mapping and clear whole-batch failures; normalize through its
dedicated adapter into the existing engine-neutral `OCRPage`; and supply the
per-screenshot raw JSON, engine name, accurate engine version and explicitly
selected settings to unchanged artifact storage. No failed execution batch is
eligible for saving; subsequent per-file saves remain independently atomic.
Version discovery belongs to that engine's execution integration, not the
adapter, models or storage. Surya queries installed distribution metadata using
its selected console-script interpreter; future engines need not use Python or
support a `--version` flag. This is a documentation contract, not a generic
plugin interface, registry, dispatcher or `--engine` option.

## 5. OCR backend decision

Use Surya OCR **0.17.1** initially, in a separate Python environment. Keep the normalized model vendor-neutral; do not implement additional engines now.

Verified current working environment (user-confirmed):

- Executable: `~/venvs/surya-0.17.1/bin/surya_ocr` (runtime configuration, never hardcode in application code)
- Python 3.12.16
- Surya OCR 0.17.1
- PyTorch 2.16.0+cu132
- CUDA available: Yes
- GPU: NVIDIA GeForce RTX 5050
- VRAM: Approximately 7.6 GiB

Historical prototype dependency observations: Transformers 4.56.1, Pillow 10.4.0 (main dzsrip requires Pillow 13+), and a conflict where `kernels` required `huggingface-hub>=1.32.0` but 0.36.2 was installed. CLI and sample OCR inference worked in that earlier environment. These historical versions/conflict have not been reverified for the current installation.

Preserve the working environment and export its dependency inventory with `uv pip freeze --python ~/venvs/surya-0.17.1/bin/python > surya-requirements.txt` if not already done. Exact model revisions and full reproducibility still need documentation.

### Historical sample OCR observations

Two sample screenshots were inspected: English screen 000010 and a Traditional Chinese two-column screenshot. English yielded 31 recognized lines, including both scene separators; Chinese yielded 50 recognized lines and good apparent preservation of Traditional Chinese characters and punctuation. English curly quotation marks were normalized to straight quotes. These are qualitative smoke tests, not a formal accuracy benchmark.

Surya interleaves columns in approximately vertical screen order. Character boxes are unreliable: repeated large boxes are assigned to multiple distinct characters even when `bbox_valid` is true. Word arrays were empty and `original_text_good` was false in both samples. Preserve these fields in raw JSON but do not depend on them or infer their semantics.

Recognition confidence is diagnostic; do not automatically discard or correct low-confidence text. Chinese recognition took approximately 2.7 seconds for 50 lines, excluding other overhead. No alternative-engine bake-off is currently required.

## 6. Phase A — OCR integration (six steps)

### Step 1 — Validated capture source interface [COMPLETE]

Committed at `5e6ea51` on 2026-12-11. The following describes the completed assignment.

Implement a read-only source loader under `src/dzsrip/analysis/` (names provisional). Reuse the existing validator with full image and applicable verification checks. Reject invalid or incomplete sessions; accept both successful stop reasons (`requested_count_reached`, `end_of_document`). Preserve warnings and provenance. Expose immutable source records containing capture index, resolved image path, SHA-256, width and height. Return manifest order, preserve duplicates, and never infer whole-book completeness.

Tests: successful outcomes, invalid/incomplete runs, missing/corrupt images, hash mismatch, ordering, duplicates, warning preservation, dimensions, source immutability. Reuse fixture builders. No new dependencies or CLI commands. Avoid redundant image decoding if a clean existing integration point permits it.

Deliverable: tested source interface only. OCR models, execution and storage remain out of scope for this assignment.

### Step 1.5 — Persistent capture identity [COMPLETE]

New capture attempts receive one UUIDv4 in their initial run status, retained through all later status updates. The validator requires canonical lowercase, hyphenated UUIDv4 strings and exposes the validated `run_id`; `AnalysisSource.run_id` is required. Missing or invalid IDs fail without automatic repair or backward compatibility. Capture paths, filenames, manifests and existing hashes are unchanged.

The user supplied a completed 677-screen verified run (distinct from the historical 401-screen reference described above). It was backed up, validated with the pre-change validator, given an ID once, then validated with the strict validator and loaded through `AnalysisSource`. All 1,352 comparisons were exact. See [the migration record and one-time procedure](handoff/capture_identity_migration_2026-12-31.md). No permanent migration command was added.

### Step 2 — Normalized OCR models and serialization [COMPLETE]

Implemented in `analysis/ocr.py` and `analysis/ocr_serialization.py`, exported through `dzsrip.analysis`: `OCRLine`, `OCRPage`, `save_ocr_page()` and `load_ocr_page()`. Frozen, slotted records use immutable tuples, mandatory UUIDv4/source-image provenance, an opaque nonempty raw-evidence reference, and contiguous zero-based engine line indices. Empty pages and empty/whitespace-only line text are retained. Text and engine ordering are never normalized or inferred.

Bounding boxes use `(left, top, right, bottom)` pixel edges, allow fractions, require positive area and must fit image dimensions. Optional polygons have at least three distinct vertices, implicit closure, nonzero area and no self-intersections; either winding direction is allowed. Polygon/bbox intersection (including boundary contact) is required, not matching envelopes. Image bounds are checked at page construction. Exact arithmetic on supplied finite numbers avoids geometric overflow/rounding without changing stored coordinates. Confidence is optional and strictly finite in `[0, 1]`; booleans are rejected as numbers. Invalid observations reject the whole page with contextual errors. Unicode strings must be UTF-8 encodable; raw references are preserved without path interpretation or resolution.

Schema-v1 JSON uses sorted keys, two-space indentation, UTF-8 without BOM, readable Unicode and exactly one final LF. Integer/float spelling and text round-trip stably; absent optional line keys load as `None` and save as `null`. Loading rejects unknown/missing fields, duplicate keys, non-finite numbers and unsupported versions. Saving uses a unique temporary file beside the destination followed by atomic replacement and cleanup on failure. No artifact hierarchy, raw-evidence writer or engine adapter is included. Synthetic tests cover these contracts without browser, GPU or reference-capture access.

### Step 3 — Surya JSON adapter [COMPLETE]

Implemented in `analysis/surya_adapter.py`, exported as `dzsrip.analysis.adapt_surya_page(payload, *, source, capture_index, raw_evidence_ref)`. The caller supplies already decoded JSON and a validated `AnalysisSource`; the adapter never reloads capture evidence. Exactly one matching `SourceScreen`, one top-level result entry and one page object are required. Source identity/hash/dimensions come solely from the selected screen and source run ID. Engine keys and page numbers are not capture identities. `image_bbox` must be the full `(0, 0, width, height)` source rectangle; a present Surya `page` must be a positive integer but need not equal the capture index or 1.

Every engine line is retained in array order, including empty/whitespace-only text and low-confidence results. Bboxes and optional polygons become immutable tuples without coordinate coercion; optional missing/null polygon and confidence become `None`. Existing OCR models enforce geometry and provenance. Extra engine metadata is ignored for normalization and left untouched in the original payload. Malformed structure or any invalid observation rejects the whole page with capture/line context. No file matching, raw-evidence writing, inference, or batch accounting is implemented. Zero detected lines do not establish a blank screenshot.

Qualification on 2026-12-31: 103 synthetic adapter tests and 313 analysis regression tests passed. A read-only local smoke test on `temp/OCR_output` accepted all 410 historical pages and 20,231 lines with zero failures, preserving the whitespace-only line, exact text/geometry/confidence and JSON file bytes. That smoke test used deliberately synthetic provenance matching 1537 x 930 images; it establishes structural compatibility, not original screenshot correspondence or OCR accuracy. Historical book text is not committed or required by automated tests.

### Step 4 — External OCR execution [COMPLETE; HOST RESULTS USER-REPORTED]

Implemented in `analysis/surya_execution.py`, exported as `run_surya_batch(source=..., screens=..., executable=..., timeout_seconds=...)` with immutable `SuryaBatchResult` and contextual `SuryaExecutionError`. One synchronous subprocess processes an explicit ordered batch of source-owned screenshots, staged as symlinks under controlled capture-index names in a temporary workspace outside the capture. Strict result-key/cardinality/JSON checks and the existing single-page adapter enforce all-or-nothing conversion. Raw JSON bytes, per-page reference/key mapping, timing, exit code and bounded log tails survive workspace cleanup in memory. On POSIX, timeout/interruption and leftover descendant cleanup target a private process group. No artifact persistence, automatic retry, batch scheduler or Surya dependency is added.

Pinned v0.17.1 upstream source verifies the expected CLI, nested `output/inputs/results.json` location and filename-stem keys. Real subprocess tests use a synthetic fake executable and read PNGs through staged symlinks. The subsequent handoffs report a successful two-screen host run (19.24774006701773 subprocess seconds, 47,365 raw bytes, line counts 11 and 9), with raw keys returned in reverse order and correct source mapping. These are user-reported host observations, not GPU runs performed by Codex. Offline operation remains unqualified. See the original [Step 4 implementation record](handoff/dzsrip_step_4_execution_2027-01-01.md) and subsequent [benchmark](handoff/dzsrip_step_4_batch_benchmark_codex_handoff.md) / [Step 5 handoff](handoff/dzsrip_phase_a_step_5_codex_handoff.md).

Finalized host benchmark decision for the same 30 screenshots on the RTX 5050:

| Screens per invocation | Time for 30 screenshots | Outcome |
| --- | --- | --- |
| 1 | 270.668 seconds | Successful baseline |
| 10 | 61.840 seconds | Successful; approximately 4.38× speedup |
| 30 | Not completed | Failed with CUDA out-of-memory |

The operating batch size is **10 screenshots**. This is an operating choice for orchestration, not a hardcoded executor limit or storage constraint.

### Step 5 — OCR artifact storage and integrity validation [COMPLETE]

Implemented in `analysis/ocr_artifacts.py`: `save_ocr_artifact`, `load_ocr_artifact`, `inspect_ocr_artifacts`, `OCRArtifact`, `OCRInventory`, and `OCRArtifactError`. Each screenshot has one self-contained `analysis/ocr/{capture_index:06d}.json`, independent of execution batches and engine. Its strict schema-v1 envelope contains exactly `schema_version`, `engine`, `engine_version`, `configuration`, `normalized` (the unchanged standalone page schema v1) and `raw` (the caller-selected per-screenshot JSON object/array). There is no OCR-run ID, manifest, artifact checksum, batch directory or history.

Settled directory structure:

```text
capture-run/
  run.json
  manifest.jsonl
  raw/
  content/
  analysis/
    ocr/
      000001.json
      000002.json
      ...
```

Default saves never overwrite existing files, including corrupt artifacts; `replace=True` deliberately replaces one regular artifact atomically. Complete validation/encoding precedes writes. POSIX no-follow directory descriptors reject symlinked storage directories and symlink/special-file targets. A synced unique temporary file is published using an atomic no-clobber hard link for creation or atomic rename for explicit replacement. Unsupported filesystem operations fail explicitly; there is no fallback storage. Ordinary operation assumes one local writer and no concurrent directory renames. Each screenshot is an independent commit, without batch rollback.

Load and inventory reuse normalized validation and compare UUID, capture index, image hash and dimensions with the supplied `AnalysisSource`, without reloading the capture or reading/rehashing screenshots. Raw/configuration are strict finite JSON data, not engine-validated semantics. Duplicate keys, unsupported schemas, unknown/missing fields and malformed UTF-8/data fail explicitly. Inventory reports source-ordered valid/missing indices and invalid reasons; absent OCR directories are missing, inaccessible directories are errors, and nothing is created or repaired. Empty OCR pages are valid. See [Step 5 implementation/schema/API details](handoff/dzsrip_step_5_artifacts_2027-01-01.md).

### Step 6 — CLI and real-capture qualification [IMPLEMENTED; HOST QUALIFICATION PENDING]

Implemented `dzsrip ocr` and the settled read-only command **`dzsrip ocr-status`**. Reusable `plan_ocr`/`run_ocr` in `analysis/ocr_workflow.py` select capture-index ranges in source order, skip valid files, fill missing files and leave invalid selected files unresolved without explicit `--replace`. Replacement never pre-deletes artifacts. Successful execution batches are mapped once by raw references, checked before saving, and immediately saved per screenshot through Step 5. Earlier commits survive later execution/save failure or interruption; reruns inventory actual files without a resume journal.

Operating defaults are batch size 10 and timeout 120 seconds per invocation, both overridable without a fixed batch maximum or dynamic tuning. The CLI supports inclusive `--range`, `--replace`, `--dry-run`, `--surya-executable` and `--json`, with detailed flushed stderr progress and one JSON stdout object. Status returns counts/invalid reasons and compressed missing ranges; successful inspection is informational even when incomplete. Invalid selected artifacts cause default OCR to exit incomplete only after selected missing work is processed; other selections are unaffected.

`analysis/surya_environment.py` resolves explicit CLI selection, then `DZSRIP_SURYA_EXECUTABLE`, then PATH. It probes `surya-ocr` metadata using the selected console-script Python without resolving away its venv identity, assuming pip, parsing nonexistent version flags or hardcoding a version. Lookup is deferred for dry runs, status and no-op OCR. Step 4 cleanup now gives the private process group a short graceful termination interval before forcing remaining workers to stop and reaping the parent; controlled fake-worker interruption tests cover this path. No engine/model/storage schema or capture contract is changed.

Synthetic planner/CLI/subprocess/storage tests and a controlled real CLI SIGINT test qualify the implementation without Surya/GPU/book content. Host commands are documented in the [Step 6 implementation record](handoff/dzsrip_step_6_implementation_2027-01-01.md); they preserve the existing screenshot-1 artifact by default. Host GPU/full-capture OCR, offline operation, representative English/Traditional Chinese quality inspection and future line-box diagnostics remain unqualified. No full 677-screen job has been started by Codex.

## 7. Phase B — Layout analysis

Detailed implementation steps will be specified after Phase A.

1. Migrate existing DZS layout, profiling, line analysis and content measurement algorithms and tests without intentional behavioral changes. Establish baseline results on normalized OCR.
2. Add visual diagnostics for line boxes, source IDs, inferred columns, reading order, anchors, page classification and anomaly reasons. Provide compact book-wide summaries.
3. Improve book-wide profiling: robust typical margins, anchors, widths, line heights, gaps and recurring indentation bands. Support single-column as well as two-column books. Learn from representative pages without letting outliers dominate.
4. Introduce profile-informed per-page inference: use full line extents and vertical relationships, not merely line-start extrema. Distinguish true side-by-side columns from indentation and vertically separated regions. Preserve legitimate sparse right columns. Flag ambiguous or unsupported layouts.
5. Establish deterministic logical reading order for horizontal text, normally left column top-to-bottom followed by right column top-to-bottom. Preserve source identity and avoid discarding lines.
6. Validate against real reference pages including ordinary prose, poetry, scene separators, sparse chapter endings, single-column pages, front matter, TOC-like material, and Chinese dialogue. Compare against baseline and retain regression tests.

## 8. Phase C — Structural analysis

Build on correctly ordered lines and geometric measurements. Infer paragraph starts/ends, headings, scene separators, poetry, lists and other content structures. Use book-wide spacing and indentation where useful. Treat Chinese and English differently where justified; avoid assuming word boundaries. Keep confidence/review status distinct from OCR confidence. Estimate CJK character width from reliable full-line geometry only if experiments support it; do not rely on current Surya character boxes.

## 9. Phase D — Reconstruction and recollation

Join content across columns and screen boundaries; handle paragraph continuation, English dehyphenation, CJK joining, chapter structure and ordering. Preserve traceability to original screens and lines. Design the final document model after upstream contracts stabilize. Establish tests for cross-boundary reconstruction and ambiguous cases. Do not infer missing content or silently rewrite uncertain text.

## 10. Phase E — Export

Generate EPUB and optional archival exports from reconstructed document structures. Preserve text, meaningful formatting and metadata where supported. Define validation and round-trip tests at this phase. Keep capture and intermediate evidence available independently of the export.

## 11. General completion criteria for implementation assignments

- Existing and new focused tests pass; run full suite where practical and report environment limitations.
- No unrelated refactors or regressions.
- `git diff --check` passes.
- Report changed files, decisions, tests, and unresolved concerns.
- Leave changes uncommitted for review unless explicitly instructed otherwise.

## 12. Current checkpoint and unresolved decisions

Phase A, Steps 1–6 now provide validated capture identity/input, immutable OCR models, deterministic normalized JSON, the Surya adapter/executor, per-screenshot artifact storage/inventory and reusable orchestration with OCR/status commands. The 677-screen capture is migrated; earlier host OCR smoke and batch-size findings are user-reported. Step 5 is accepted. Step 6 implementation remains in the working tree for review with host qualification pending; no real-book OCR or persistence job was run by Codex for this milestone. Layout/quality/host qualification follows separately; this roadmap does not authorize broader implementation.

Per-screenshot artifact schema/layout, explicit replacement, CLI names and selection/resume behavior are settled by Steps 5–6; OCR-run identities/manifests are deliberately absent. Host/full-capture qualification and exact external model revision provenance remain open, as do offline engine operation and quantitative OCR/layout quality. Capture identity, normalized models and both JSON schemas are established; the current source is authoritative.
