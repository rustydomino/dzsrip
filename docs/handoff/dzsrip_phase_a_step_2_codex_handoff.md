# dzsrip — Codex implementation handoff
## Phase A, Step 2: Vendor-neutral OCR models and deterministic serialization

**Date:** 2026-12-31 (Pacific time)  
**Status:** Design discussion complete; this document authorizes only the bounded Step 2 implementation described below.  
**Repository:** `/home/mike/src/dzsrip`  
**Source-review caveat:** The repository ZIP reviewed for this handoff was at commit `d5fedf7`, **before** Step 1.5. The user's current local checkout is authoritative; inspect it and `AGENTS.md` before editing. Do not copy old signatures over newer code.

## 1. Context and objective

The project is an offline-after-provisioning personal ebook archival pipeline:

`capture -> validation -> OCR -> layout -> structural analysis -> reconstruction -> EPUB / archival export`

Capture, capture validation, and the validated `AnalysisSource` input interface are implemented. **Phase A, Step 1.5 (persistent capture identity) has also been completed:** new runs have mandatory UUIDv4 `run_id` values, the existing reference capture was migrated, the user verified its UUID, and the user reports that the test suite passes. A completed capture of *Project Hail Mary* currently lives at `temp/Project Hail Mary/` in the local repo. The user ran `dzsrip validate` on it and reported `PASS`: 677 screens, end-of-document stop, 1,352/1,352 exact verification comparisons, zero warnings and errors. Treat this as user-reported current-state evidence, **not** as something independently re-tested by this handoff.

**Objective of Step 2:** Create small, immutable, engine-independent models for **one OCR page per captured screenshot** and **one record per physical text-line region reported by an OCR engine**. Provide deterministic, lossless-for-the-normalized-model JSON serialization/deserialization with strict structural validation.

This step **does not perform OCR**. Surya integration and actual OCR artifact storage are subsequent milestones.

## 2. Agreed architecture decisions (do not reopen without a concrete blocker)

1. **Two primary models:** `OCRPage` and `OCRLine`, preferably `@dataclass(frozen=True, slots=True)` with immutable nested tuples. No general-purpose domain hierarchy.
2. **Source provenance:** Every page identifies its capture using mandatory `run_id` (canonical UUIDv4), `capture_index`, `content_sha256`, `width`, and `height`. The durable screen identity is `(run_id, capture_index)`; the hash checks image identity. **Do not use absolute paths as identities.**
3. **Raw OCR evidence:** Preserve the original engine output separately in later stages; the normalized page contains one required, nonempty, portable `raw_evidence_ref`. It is an **opaque reference**, not necessarily a path. No raw-file writer, locator, resolver, or directory layout in Step 2.
4. **Line granularity:** `OCRLine` is whatever *line-like text region the OCR engine reports*, not a guarantee of a perfectly horizontal printed line. No normalized word/character models. Keep any engine-specific character, word, and other detail in the separate raw OCR evidence when that storage is implemented.
5. **Engine order:** Preserve every engine-reported line in original output order, including lines whose text is `""` or whitespace only. Use a zero-based `source_index` recording its position in the engine's returned line sequence. Do not infer logical reading order or renumber based on geometry.
6. **Exact text:** Preserve Unicode code-point sequences and all whitespace exactly. No `.strip()`, `.split()`-based tokenization, Unicode normalization, spelling correction, text replacement, or confidence-based filtering. Traditional Chinese, English, and mixed-script text must round-trip unchanged.
7. **Bounding box:** Required for every line, using source-image pixel coordinates `(left, top, right, bottom)`. The image origin is upper-left, +x right, +y down. Fractional coordinates are allowed. `0 <= left < right <= width` and `0 <= top < bottom <= height`; `right == width` and `bottom == height` are valid image-edge coordinates. Reject booleans, nonnumeric, NaN and infinity; zero-area rectangles are invalid.
8. **Polygon:** Optional (`None` when unavailable), but faithfully preserve it when supplied. It conveys orientation or more precise geometry, including diagonal text. Do not fabricate polygons or straighten text. Validate structural shape, finite points, image bounds, and nondegeneracy; avoid demanding that its envelope equal the bounding box exactly.
9. **Confidence:** Optional (`None` when unavailable). When present, a finite numeric value in `[0.0, 1.0]`; reject invalid/unconvertible scales rather than guessing. It is diagnostic, not a threshold for dropping or modifying text. Do not interpret `0.98` as calibrated 98% probability of correctness.
10. **Malformed data:** **Reject the entire normalized page with a clear error** if any required field, line, geometry, or relation is structurally invalid. Never silently skip a line, clip coordinates, repair a polygon, insert defaults for required fields, or partially accept a page. A page containing zero detected lines is valid.
11. **Serialization:** JSON schema version `1`, UTF-8, stable deterministic formatting, exactly preserved recognized text, strict load-time validation, and stable save/load/save round trips. Use only the Python standard library for JSON; no database or additional serializer dependency.
12. **Illustrations:** Eventually preserve maps/diagrams/graphics as images in the EPUB. **Still keep all OCR observations**, including labels found in illustrations. Text-vs-graphic classification, region extraction, and reconstruction are later concerns.

## 3. Proposed minimal data contract

Codex may make small naming/layout adjustments to match repository conventions, but **do not add further conceptual fields without a demonstrated requirement**.

### `OCRLine`

| Field | Required? | Meaning |
| --- | --- | --- |
| `source_index: int` | Yes | Zero-based position of this record in the original engine line sequence |
| `text: str` | Yes | Exact returned line text; empty/whitespace strings allowed |
| `bbox: tuple[number, number, number, number]` | Yes | `(left, top, right, bottom)` in source-image pixels |
| `polygon: tuple[tuple[number, number], ...] \| None` | No | Original polygon vertices in reported order; not synthesized |
| `confidence: number \| None` | No | Finite score between 0 and 1, diagnostic only |

Here, `number` means an `int` or `float`, excluding `bool`; integers and fractional pixel values are both valid. Use one clear tuple-based Python representation. Require tuple values in constructed immutable models (and construct tuples when decoding JSON); do not hide mutable lists in a frozen dataclass.

### `OCRPage`

| Field | Required? | Meaning |
| --- | --- | --- |
| `run_id: str` | Yes | Canonical lowercase UUIDv4 string, from the validated capture source |
| `capture_index: int` | Yes | Positive (1-based) screen index from the capture manifest |
| `content_sha256: str` | Yes | Canonical lowercase 64-character hex hash for captured content PNG |
| `width: int`, `height: int` | Yes | Positive source-image pixel dimensions |
| `raw_evidence_ref: str` | Yes | Nonempty portable opaque identifier for preserved engine output |
| `lines: tuple[OCRLine, ...]` | Yes | Ordered OCR line records; may be empty |

Use `AnalysisSource.run_id` plus `SourceScreen` fields as the eventual source for the page's provenance. Do **not** create a second capture loader or reimplement capture validation here. No `Path` to the source screenshot in the serialized OCR identity; the existing analysis-source API supplies local paths when needed.

**Line numbering distinction:** capture screen indices are **1-based** in the existing manifest; line `source_index` values are **0-based** *within each OCR page*. An `OCRPage`'s ordered tuple should have indices `0, 1, ..., len(lines)-1` in that exact tuple order, including empty-text entries. If a future engine exposes additional native identifiers, retain them in its raw output rather than conflating them with this ordinal.

### Geometry validation specifics

- Coordinates refer to **pixel edges**, so right/bottom may equal the image width/height. No rounding, clipping or automatic coordinate conversions.
- Require a polygon, when provided, to have at least three 2D vertices, finite in-bounds coordinates, and nonzero area. Reject invalid shape, repeated/degenerate all-collinear geometry, and clearly self-contradictory values.
- A polygon and its bbox should represent the same approximate region; reject an **obviously disjoint** polygon/bbox, but **do not** demand exact envelope equality or introduce an arbitrary pixel-tolerance heuristic. Slight differences or box padding are expected from engines.
- Avoid a computational-geometry framework or external dependency. If real Surya samples expose a shape this simple representation cannot express faithfully, **report that incompatibility rather than silently altering the evidence**.
- Validation of image bounds belongs at `OCRPage` construction/decoding, where width and height are known; line-local validation can check shape, types, and finite values.

### Errors and immutability

Validation should occur on construction/loading, not depend on callers remembering a separate `validate()` step. Prefer a single small, actionable `ValueError`-style exception type (or `ValueError` with consistent messages). Include `capture_index`, `source_index` where available, and the offending field in error messages. Frozen dataclasses must not contain mutable dictionaries/lists. Reject unexpected or malformed JSON fields rather than silently drop their contents.

## 4. Minimal public API and file placement

Suggested modules (adjust only for clear alignment with existing conventions):

- `src/dzsrip/analysis/ocr.py` — `OCRLine`, `OCRPage`, validation helpers.
- `src/dzsrip/analysis/ocr_serialization.py` — `save_ocr_page(page, path)` and `load_ocr_page(path)`.
- `src/dzsrip/analysis/__init__.py` — export the four user-facing symbols; optionally export one small validation exception if introduced.
- `tests/test_analysis_ocr.py` and `tests/test_analysis_ocr_serialization.py` — synthetic tests, with no Surya/GPU requirement.

Intended use:

```python
page = OCRPage(
    run_id=source.run_id,
    capture_index=screen.capture_index,
    content_sha256=screen.content_sha256,
    width=screen.width,
    height=screen.height,
    raw_evidence_ref="surya-example-raw-42",  # opaque fixture reference
    lines=(
        OCRLine(
            source_index=0,
            text="  The spaceship landed on 火星。  ",
            bbox=(10, 20, 350.5, 44),
            polygon=None,
            confidence=0.98,
        ),
    ),
)
save_ocr_page(page, "page.json")
assert load_ocr_page("page.json") == page
```

This example illustrates the proposed API, not a request to create actual OCR results. Keep serialization independent of importing or running Surya.

## 5. JSON serialization contract (v1)

1. Store `schema_version: 1` at the **top level of the serialized JSON**, not as a free-standing required domain field on `OCRPage`. Reject unsupported versions explicitly. Never silently reinterpret future-version data.
2. Serialize all model fields with stable, documented key order (e.g. `sort_keys=True`) and consistent indentation (e.g. 2 spaces), and append exactly one final newline. Save encoded as UTF-8 without BOM; use `ensure_ascii=False` for readable Chinese and mixed Unicode.
3. Serialize tuples as JSON arrays, polygons as ordered lists of `(x, y)` coordinate pairs, and nullable `polygon` and `confidence` consistently as `null`. For optional fields, accepting an absent key as `None` on *load* is acceptable; writing must always use the same canonical representation.
4. Reject NaN/Infinity during writing and reading; Python's `json` permits them by default unless configured/checked. Reject unexpected types, unknown required-field omissions, unexpected keys (to prevent silent loss), and JSON duplicate object keys where practical.
5. Treat `schema_version` and each numeric/structural field as properly typed; **booleans are not valid integers or numeric geometry** despite Python's `bool` subclassing `int`.
6. Saving the same valid object twice must produce byte-identical files. `save -> load -> save` must also produce byte-identical output for files created by our serializer, including float/int numeric spelling and optional-field treatment. Round-tripped Python objects must compare equal.
7. Preserve text exactly; in particular, no normalization of composed/decomposed Unicode, newlines embedded *inside recognized text*, tabs, leading/trailing spaces, or Traditional Chinese punctuation.
8. Use ordinary filesystem path arguments for the *saved normalized JSON artifact*. This is distinct from the opaque, portable `raw_evidence_ref` inside the page.
9. Prefer atomic save (`temporary file in destination directory -> replace`) to avoid leaving partial files, following existing repository conventions if convenient. Do not introduce an artifact-storage directory hierarchy or persistence framework. Load failures must be explicit, not produce partial objects.

Deterministic serialization is a **normalized OCR artifact** guarantee, not a claim that independent Surya runs produce identical recognition output.

## 6. Acceptance tests

Use compact synthetic objects/JSON fixtures. **Do not invoke Surya, a GPU, the browser, or the real 677-screen reference capture** in Step 2 unit tests.

### Valid cases

1. One page with several lines round-trips exactly; dataclasses and nested collections are immutable.
2. Zero-line page is valid; a line with `text=""` and one with `text="   "` are retained at their original indices.
3. Lines preserve supplied order even when their coordinates suggest a different visual/column reading order.
4. English, Traditional Chinese, mixed scripts, emoji, combining marks, curly quotes, tabs, CR/LF inside strings, and leading/trailing whitespace survive unchanged.
5. Optional `polygon=None` and `confidence=None` round-trip; polygons with fractional/rotated positions are preserved in original vertex order when present.
6. Confidence 0.0 and 1.0 accepted; any finite confidence in between accepted, with no filtering based on score.
7. Bounding boxes touching image edges are accepted; fractional valid coordinates round-trip.
8. Same `capture_index` in **different** `run_id`s is distinguishable. Same image hash appearing on distinct screens is not deduplicated.
9. Two saves of the same page yield byte-identical UTF-8 JSON; save/load/save yields exactly the same bytes, including Chinese text and the single final newline.
10. Constructed and loaded objects are equivalent, and the serialized schema version is present and checked.

### Invalid cases

11. Missing/wrong-type page fields, bad/missing/non-v4 `run_id`, invalid capture index, invalid image hash, invalid image dimensions, empty/non-string raw reference, malformed line object, duplicate/gapped/out-of-order line indices, wrong-type line text, unexpected fields.
12. Bounding boxes missing, wrong length, nonnumeric/bool/non-finite values, zero or negative area, negative coordinates, or outside `[0,width] x [0,height]`.
13. Malformed polygons (bad vertex shape/count, nonnumeric/non-finite/out-of-bounds coordinates, zero-area polygons), or clearly disjoint bbox/polygon. **No automatic repair or omission**.
14. Confidence below 0, above 1, NaN, infinity, strings, booleans; incorrect numeric types.
15. Invalid JSON, invalid UTF-8, unsupported/missing/wrong-type schema version, truncated input, and duplicate keys where handled.
16. If a line is invalid, the **whole page fails** with a contextual error; there is no partial object, silent line loss, or mutated source evidence.

## 7. Out of scope — explicit boundaries

Do **not** implement or modify any of the following as part of this task:

- Surya JSON parsing/adapter (Phase A, Step 3), execution or model provisioning (Step 4), GPU dependencies, or subprocess integration.
- Actual storage of raw engine output, raw-evidence resolution, OCR-run identities, OCR artifact manifests/hashes, or artifact directory layout (Step 5).
- New CLI commands or real-book OCR qualification (Step 6).
- OCRCharacter/OCRWord models; text correction, word segmentation, confidence filtering, language conversion, script-specific heuristics.
- Reading-order inference, column handling, paragraph/heading analysis, graphics detection, region cropping, layout, reconstruction, or EPUB generation.
- Capture migration, any further capture UUID work, changes to screenshots, hashes, filenames or run directories.
- A generic schema framework, database, caching subsystem, or speculative future-engine implementation.

Preserve the fact that Surya may recognize angled labels in maps or other graphics, but recognition is **not** a commitment to reproduce those labels as EPUB text. The reconstruction plan is to retain illustrations as images later.

## 8. Execution and verification instructions

1. Read current `AGENTS.md`, `src/dzsrip/analysis/source.py`, `src/dzsrip/analysis/__init__.py`, `docs/dzsrip_analysis_roadmap.md`, and existing analysis tests **in the local checkout**. Confirm Step 1.5 `run_id` interface is present. The ZIP reviewed for this handoff predated that change.
2. Implement only the small model/serialization layer above and focused synthetic tests. Do not modify the Project Hail Mary reference capture or files in `temp/`.
3. Update the roadmap's Step 2 status accurately after implementation, without prematurely marking later steps complete.
4. Follow the repository's testing convention:

   ```bash
   PLAYWRIGHT_BROWSERS_PATH="$PWD/.playwright-browsers" .venv/bin/pytest -q
   PLAYWRIGHT_BROWSERS_PATH="$PWD/.playwright-browsers" .venv/bin/python
   git diff --check
   ```

5. Run focused tests first, then the full suite if practical. Report genuine test failures separately from Playwright/Chromium sandbox setup restrictions. Do not claim a full pass if browser setup tests were skipped or failed.
6. Report changed files, public API, geometry/polygon policy (especially any necessary small clarification), deterministic JSON formatting details, tests run and results, and any unresolved issue.
7. **Leave changes uncommitted for user review unless explicitly instructed otherwise.** Do not read or modify secrets or unrelated local files.

### Definition of done

- Immutable `OCRPage` and `OCRLine` models exist, with validated provenance, line data, geometry, and confidence.
- `save_ocr_page()` and `load_ocr_page()` implement schema-v1 deterministic, UTF-8, text-preserving JSON round trips.
- Errors are explicit; malformed lines/pages are never silently fixed or dropped.
- Focused tests cover successful round trips and relevant failure cases; regression results are reported accurately.
- No Surya dependency/execution, storage framework, or later-phase code has been added.

## 9. Next milestone after acceptance (do not implement now)

**Phase A, Step 3: Surya 0.17.1 JSON adapter.** It will translate actual engine output into these already-validated page/line objects, map to the existing `AnalysisSource` provenance, retain the original engine results for later artifact storage, and preserve engine ordering. External execution and persistence remain separate subsequent steps.
