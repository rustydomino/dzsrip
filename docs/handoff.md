# dzsrip development handoff — 2026-12-11

**Current milestone.** Capture and validation are complete for this phase. Phase A, Step 1 (validated capture source) is committed on `main` at `5e6ea51`. The [analysis roadmap](dzsrip_analysis_roadmap.md) marks Step 1 complete and Step 2 as the next proposed assignment.

## Confirmed checkpoint

- Local `main` is one commit ahead of the local `origin/main` reference (`eed6b45`). The working tree has a pre-existing edit to `.gitignore` and untracked files, including `docs/` and the legacy source archive `dzs_old.zip`. The analysis source and its tests are tracked at HEAD.
- `dzsrip.analysis.load_analysis_source(run_dir)` runs the existing validator with full image checks and automatic round-trip verification based on capture mode. It raises `AnalysisSourceError` for invalid or incomplete sessions. Both `requested_count_reached` and `end_of_document` qualify. The starting position is user-controlled, so whole-book coverage remains unknown.
- The loader treats capture evidence as read-only. Its frozen source records preserve manifest indices and order, including duplicate hashes. Each screen exposes a resolved content path, SHA-256 and pixel dimensions. The source carries validation warnings, reader, capture mode and session outcome. For legacy runs missing capture mode, the validator disables automatic round-trip checks and emits a warning.
- Latest observed Step 1 runs on December 10: **11 focused tests passed** and **303 full-suite tests passed in 36.71 s**. These are prior execution results. To reproduce from the repo root, run `PLAYWRIGHT_BROWSERS_PATH="$PWD/.playwright-browsers" .venv/bin/pytest`.

## Next task and open decisions

**Phase A, Step 2 — vendor-neutral OCR models and deterministic serialization.** Start with `src/dzs/ocr_model.py`, geometry in `src/dzs/model.py`, and their tests in `dzs_old.zip`. Use the committed `SourceScreen` as the source of capture identity, hash and dimensions.

1. Agree on the page and physical-line contract, including the raw OCR reference, source line index, exact text, bounding box, polygon and confidence in the model. Express geometry in source-image pixels. Decide which fields are required and how missing, non-finite or out-of-bounds geometry is reported.
2. Implement deterministic serialization and round-trip tests that preserve engine line order, whitespace and Unicode, including mixed English and Traditional Chinese. Keep raw engine evidence intact. Logical reading order belongs to the later layout phase.

The roadmap selects Surya 0.17.1 in a separate environment for later adapter and execution steps. It records sample OCR observations and a 401-screen English reference capture. End-to-end OCR qualification on that capture remains open.
