# dzsrip — OCR, layout analysis, and reconstruction roadmap

**Date:** 2026-12-10 (Pacific time)
**Status:** Capture and capture validation complete for this phase. Phase A, Step 1 is committed at `5e6ea51`; Step 2 is the next proposed implementation milestone.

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

Capture and capture validation are considered complete for this development phase. Existing capabilities include manifest-based screen identity, image integrity checks, capture provenance, verification statistics, warnings, and session outcome reporting. The reference English capture contains 401 screens. Successful session completion does not establish whole-book completeness; the starting position is user-controlled. Capture recovery/resumption remains out of scope.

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
- Separate capture integrity, analysis artifact integrity, and semantic/OCR quality.
- OCR provides observations; dzsrip determines logical reading order and document structure.
- Use physical text lines and source-image pixel coordinates as the primary analysis primitives.
- Preserve raw OCR output without modification and maintain provenance back to the source image.
- Keep OCR, layout, and reconstruction independently executable. Do not repeat expensive OCR merely to tune layout heuristics.
- Preserve measurement separately from interpretation. Warnings and confidence do not automatically imply failure.
- Prioritize horizontal English and Traditional Chinese, including mixed-script content. Vertical right-to-left text is deferred; unsupported cases should be flagged rather than silently mangled.
- Defer speculative recovery, caching, alternative engine implementations, and semantic heuristics until justified by evidence.

## 5. OCR backend decision

Use Surya OCR **0.17.1** initially, in a separate Python environment. Keep the normalized model vendor-neutral; do not implement additional engines now.

Recovered reference environment on juni:

- Executable: `/home/mike/src/dzs/prototype/.venv/bin/surya_ocr` (development configuration, never hardcode in application code)
- Python 3.12.16
- Transformers 4.56.1
- PyTorch 2.15.0+cu132
- CUDA runtime 13.2; NVIDIA GeForce RTX 5050 detected
- Pillow 10.4.0 (main dzsrip environment requires Pillow 13+)
- Known dependency conflict: `kernels` requires `huggingface-hub>=1.32.0`, installed version is 0.36.2. CLI and sample OCR inference work. Do not blindly upgrade this environment.

Preserve the working environment and export its dependency inventory with `uv pip freeze --python prototype/.venv/bin/python > surya-requirements.txt` from the DZS repository if not already done. Exact model revisions and full reproducibility still need documentation.

### Observed OCR behavior

Two sample screenshots were inspected: English screen 000010 and a Traditional Chinese two-column screenshot. English yielded 31 recognized lines, including both scene separators; Chinese yielded 50 recognized lines and good apparent preservation of Traditional Chinese characters and punctuation. English curly quotation marks were normalized to straight quotes. These are qualitative smoke tests, not a formal accuracy benchmark.

Surya interleaves columns in approximately vertical screen order. Character boxes are unreliable: repeated large boxes are assigned to multiple distinct characters even when `bbox_valid` is true. Word arrays were empty and `original_text_good` was false in both samples. Preserve these fields in raw JSON but do not depend on them or infer their semantics.

Recognition confidence is diagnostic; do not automatically discard or correct low-confidence text. Chinese recognition took approximately 2.7 seconds for 50 lines, excluding other overhead. No alternative-engine bake-off is currently required.

## 6. Phase A — OCR integration (six steps)

### Step 1 — Validated capture source interface [COMPLETE]

Committed at `5e6ea51` on 2026-12-11. The following describes the completed assignment.

Implement a read-only source loader under `src/dzsrip/analysis/` (names provisional). Reuse the existing validator with full image and applicable verification checks. Reject invalid or incomplete sessions; accept both successful stop reasons (`requested_count_reached`, `end_of_document`). Preserve warnings and provenance. Expose immutable source records containing capture index, resolved image path, SHA-256, width and height. Return manifest order, preserve duplicates, and never infer whole-book completeness.

Tests: successful outcomes, invalid/incomplete runs, missing/corrupt images, hash mismatch, ordering, duplicates, warning preservation, dimensions, source immutability. Reuse fixture builders. No new dependencies or CLI commands. Avoid redundant image decoding if a clean existing integration point permits it.

Deliverable: tested source interface only. OCR models, execution and storage remain out of scope for this assignment.

### Step 2 — Normalized OCR models and serialization [NEXT]

Selectively migrate DZS geometry and OCR models. Define page identity, source image SHA-256 and dimensions, raw-source reference, and ordered physical line records with source index, exact recognized text, bounding box, polygon and confidence. Use source-image pixel coordinates. Do not strip text, normalize Unicode, reorder, or silently drop malformed records. Do not assume whitespace-delimited words. Keep engine-specific character/word data in raw evidence. Define deterministic serialization and validate geometry, including finite coordinates and image bounds; specify handling of malformed or missing fields before implementation.

### Step 3 — Surya JSON adapter

Adapt the existing parser to Surya 0.17.1 output (`image_bbox`, `page`, `text_lines`, line text/bbox/polygon/confidence). Map results unambiguously to manifest screen identities, preserving original line order. Detect missing, unexpected, duplicate or ambiguous results. Preserve raw engine output. Test with saved and synthetic JSON fixtures without requiring Surya or GPU access. Empty recognition is not automatically evidence that a screen is blank.

### Step 4 — External OCR execution

Invoke a configurable Surya executable via subprocess, without importing Surya into the main dzsrip environment. Investigate one batch invocation over validated inputs to avoid repeated model initialization. Verify directory processing and result mapping experimentally; use batching/chunking only if required. Capture exit status and diagnostics, handle failed or partial output explicitly, and avoid shell interpolation. Do not hardcode machine-specific paths. Normal operation should be offline once models are provisioned; verify this rather than assume it.

### Step 5 — OCR artifact storage and integrity validation

Give every OCR run its own identity; never overwrite previous results. Record source capture provenance, engine/model versions and configuration when available, run outcome, source identities, raw output and normalized artifact hashes. Account for every expected screen, including empty results and failures. Validate artifact integrity independently from OCR quality. Keep exact schemas and failure policies subject to review before implementation.

Proposed directory structure (not yet finalized):

```text
capture-run/
  run.json
  manifest.jsonl
  raw/
  content/
  analysis/
    ocr/
      <ocr-run-id>/
        run.json
        manifest.jsonl
        raw/results.json
        normalized/000001.json
        normalized/...
        diagnostics/
```

### Step 6 — CLI and real-capture qualification

Integrate commands provisionally named `dzsrip ocr` and `dzsrip validate-ocr`. Follow existing CLI and exit-status conventions. Process the 401-screen reference capture; verify complete correspondence to source indices and hashes. Inspect representative English and Traditional Chinese examples and generate basic line-box overlays. Record timing and failures without claiming perfect recognition. Establish fixtures for subsequent analysis development.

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

Phase A, Step 1 is complete: `dzsrip.analysis.load_analysis_source()` provides the validated capture source interface. The next proposed implementation task is **Phase A, Step 2**, normalized OCR models and deterministic serialization. This roadmap does not authorize implementation of later milestones.

Proposed package paths, artifact schema, run identity scheme, CLI names, strict handling of malformed OCR geometry, batch execution behavior and model provenance are not finalized. Resolve them at their respective milestones. The existing source tree remains authoritative. The real screenshot/OCR corpus is not included in the planning-chat source archives; quantitative algorithm performance remains to be evaluated locally.
