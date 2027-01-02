# dzsrip - Codex implementation handoff
## Phase A, Step 3: Surya 0.17.1 JSON adapter

**Date:** 2026-12-31 (Pacific time)  
**Status:** Bounded implementation assignment; discussion of Step 3 complete for the scope below.  
**Repository:** `/home/mike/src/dzsrip`  
**Authority:** The current local checkout and its `AGENTS.md` govern. The manually uploaded `dzsrip(6).zip` was reviewed for planning, but may be older than your working tree. Inspect actual signatures and tests before changing anything.

## 1. Purpose and boundary

The ebook archival pipeline is:

`capture -> validation -> OCR -> layout -> structural analysis -> reconstruction -> EPUB / archival export`

Phase A Steps 1, 1.5, and 2 are complete. `AnalysisSource` supplies validated capture provenance, including mandatory `run_id`, ordered `SourceScreen` records, image hashes and dimensions. `OCRPage` and `OCRLine` are immutable, vendor-neutral models. `save_ocr_page` and `load_ocr_page` provide deterministic schema-v1 JSON.

**Implement one small Surya-to-dzsrip adapter.** It translates one Surya 0.17.1 JSON result for one known captured screenshot into one validated `OCRPage`. It does not run OCR, manage an OCR batch, assign source identities by filename, write raw evidence, or decide reading order. A malformed or ambiguous result is a visible error; no text line is silently dropped or repaired.

The intended workflow is:

```
Surya output for one screenshot (parsed JSON)
       +
validated AnalysisSource + capture_index + raw_evidence_ref
       |
       v
Surya adapter (strict, faithful conversion)
       |
       v
OCRPage(lines=(OCRLine(...), ...))
```

## 2. Actual code baseline reviewed

Inspect these files in the current checkout:

- `src/dzsrip/analysis/source.py`: `AnalysisSource`, `SourceScreen`, `load_analysis_source`.
- `src/dzsrip/analysis/ocr.py`: frozen `OCRLine` and `OCRPage`, strict geometry and provenance validation.
- `src/dzsrip/analysis/ocr_serialization.py`: `save_ocr_page`, `load_ocr_page`.
- `src/dzsrip/analysis/__init__.py`: public exports.
- `tests/test_analysis_ocr.py`, `tests/test_analysis_ocr_serialization.py`, `tests/test_analysis_source.py`.
- `docs/dzsrip_analysis_roadmap.md`: Step 3 scope and longer-term sequence.

Important observed model fields:

```
OCRLine(source_index, text, bbox, polygon=None, confidence=None)
OCRPage(run_id, capture_index, content_sha256, width, height,
        raw_evidence_ref, lines)
```

`OCRLine.bbox` and polygon points are tuples of finite source-image pixel coordinates. The bounding box is required, polygon and confidence are optional. A `source_index` is a contiguous zero-based line ordinal. The page's `capture_index` is one-based. All validation already lives in the models; use it rather than reimplementing geometric checks.

## 3. Real Surya data inspected

The user supplied a historical, possibly incomplete *Lord of the Rings* OCR archive, `ocr_output_lotr.zip`. It is **not** a validated dzsrip capture and its filenames do not establish capture identity. It is useful for parsing/compatibility testing only.

We independently inspected the 410 JSON files in this archive:

- Each file has **one top-level string key**, such as `"00214-1179"`; the value is a list containing exactly **one** page object.
- The page object has `text_lines`, `image_bbox`, and `page`.
- `image_bbox` is `[0.0, 0.0, 1537.0, 930.0]` in all 410 files; `page` is `1` in these examples. Neither the top-level key nor `page` is the dzsrip capture index.
- Each line has `text`, `bbox`, `polygon`, `confidence`, `chars`, `words`, and `original_text_good`.
- There are **20,231 line objects** and **1,357,815 character records**. All line polygons have four points; all `words` arrays are empty. One line consists only of whitespace. No missing line geometry or confidence was found in this archive.
- We independently constructed current `OCRLine`/`OCRPage` objects for every line, using **synthetic provenance matching the 1537 x 930 image dimensions**: **410 pages accepted, 20,231 lines accepted, zero model validation errors**. This is a structural compatibility test, not OCR accuracy verification and not validation against the original screenshots.
- Several historical filenames share a numeric prefix with different suffixes; do **not** deduplicate or match results by numeric filename prefix. These files may belong to different capture contexts.

Illustrative, invented-text version of the observed shape:

```json
{
  "00214-1179": [
    {
      "text_lines": [
        {
          "text": "Hello world",
          "bbox": [17.0, 6.0, 749.0, 26.0],
          "polygon": [[17.0, 6.0], [749.0, 6.0], [749.0, 26.0], [17.0, 26.0]],
          "confidence": 0.98,
          "chars": [],
          "words": [],
          "original_text_good": false
        }
      ],
      "image_bbox": [0.0, 0.0, 1537.0, 930.0],
      "page": 1
    }
  ]
}
```

Use small synthetic fixtures committed to the repository. Do not commit the historical archive or its copyrighted OCR text. If the archive is available in the developer's local workspace, use it only for an optional local compatibility smoke test; do not make the automated suite depend on it.

## 4. Recommended small public interface

Implement one public conversion function, provisionally:

```python

def adapt_surya_page(
    payload: dict[str, object],
    *,
    source: AnalysisSource,
    capture_index: int,
    raw_evidence_ref: str,
) -> OCRPage:
    ...
```

Naming/module placement may follow local conventions (for example, `analysis/surya_adapter.py`), but keep the interface small and document it. `payload` is already JSON-decoded: the future execution/storage stages will handle reading files and invoking Surya. It is okay to use an appropriate mapping type hint instead of `dict` if it does not broaden scope.

- Use the provided, already validated `AnalysisSource` to obtain the mandatory `run_id`, and locate the matching `SourceScreen` by exact `capture_index`. Reject a missing or ambiguous match. Do not load/validate the capture a second time.
- Copy `capture_index`, `content_sha256`, `width`, and `height` from that `SourceScreen`. Never infer identity from Surya's top-level key, `page`, or historical output filenames.
- Require a nonempty `raw_evidence_ref` (validated by `OCRPage`); pass it through unchanged and treat it as opaque. The adapter does **not** write, hash, resolve or invent a path to raw OCR data.
- Return a valid `OCRPage` containing one `OCRLine` for every raw text-line object in the same array position. Do not accept a subset of the lines as success.
- The converter should not mutate `payload`, the source object, the source image, or any capture evidence.
- Export the function from `dzsrip.analysis` if consistent with existing package conventions. A focused adapter-specific `ValueError` subclass is optional if useful; do not create an elaborate diagnostics framework.

## 5. Parsing and validation policy

**Wrapper / page shape**

- Expect exactly one top-level result entry and exactly one page object for this per-screen API. Reject empty, multiple, wrong-type or ambiguous wrapper/page results explicitly. Do not pick the first of several results or infer a match from a key string.
- Require `text_lines` to be a list (including the empty list), `image_bbox` to be a four-number rectangle, and `page` to be a positive integer if present under this documented Surya shape. Do not use Surya `page` as `capture_index`; do not assume it equals `capture_index` or must always be 1.
- Require the reported `image_bbox` to describe the full input image in pixel-edge coordinates, `(0, 0, width, height)`, with values agreeing with the validated `SourceScreen`. Reject mismatches; do not silently rescale, translate, crop or clip coordinates. If a real supported Surya case contradicts this assumption, report it rather than inventing a transformation.
- Do not reject new engine-specific **extra metadata fields** merely because the normalized model does not represent them. Such information belongs to raw evidence; the adapter can ignore it for normalization. Do reject unexpected result *cardinality* or structural types.

**Lines**

- Require each text-line element to be an object with string `text` and required bounding box. Map exactly `line["text"]` to `OCRLine.text` without `.strip()`, Unicode normalization, markup stripping, spelling correction, or whitespace rewriting. Empty and whitespace-only strings are legitimate.
- Convert Surya JSON bbox lists to immutable tuple coordinates and validate using `OCRLine`/`OCRPage`. Preserve int-vs-float where possible. No rounding, clipping, bounding-box reordering or coordinate coercion from strings.
- When `polygon` is present and non-null, convert its vertex array to the nested tuple structure expected by `OCRLine`. When missing/null, use `None`. Preserve the vertices and their order. Never synthesize a polygon or remove an invalid one to make validation pass.
- When `confidence` is present, forward its finite numeric value as-is; when missing/null, use `None`. Do not filter low-confidence lines or silently rescale confidence.
- Set `source_index` to the **zero-based position within the original `text_lines` array**. Keep every record in that order even if column reading order appears incorrect. Do not infer reading order, paragraphs, word boundaries, orientation or artwork classification.
- Leave `chars`, `words`, `original_text_good` and other engine-specific values unmodified in the external raw payload; do **not** add normalized character or word models.

**Failures**

- Any malformed line or inconsistent page rejects the **entire** conversion with a contextual exception identifying at least the capture screen and offending raw line/field, when available. No partial result, silent line skipping or automatic repair.
- Distinguish structural failure from OCR quality: a low score, garbled recognized text or an empty `text_lines` array is not itself structural failure. In particular, zero detected lines does not prove a screenshot is actually blank.
- Do not mutate Step 2 model validation merely to accommodate unexpected Surya data; stop and report a real incompatibility if one appears.

The existing Step 2 serializer is **not** part of this adapter. Its tests remain regression coverage. Using the serializer in a test to check round trips is fine.

## 6. Acceptance tests

Add focused tests for the adapter using synthetic JSON-shaped Python objects, plus small synthetic JSON fixtures if helpful. At minimum test:

1. One valid Surya result with multiple lines -> one `OCRPage` with exact `AnalysisSource.run_id`, matching screen index/hash/dimensions and unchanged raw-evidence reference.
2. Exact text preservation: English, Traditional Chinese, mixed scripts, curly punctuation, combining marks, whitespace-only, empty strings, and literal strings containing markup-like characters.
3. Lines preserve engine order and contiguous indices even when bbox positions would suggest a different reading order (e.g. two interleaved columns).
4. Optional polygon/confidence missing or null; when present, exact values and orientation are retained. Include a valid diagonal polygon.
5. Empty `text_lines` -> valid zero-line `OCRPage`, not evidence of a blank source screen.
6. Nonempty `chars` and `words`, `original_text_good`, and unknown extra Surya metadata do not leak into normalized models or trigger unwanted filtering; the input object remains unchanged.
7. Invalid wrapper: no result key, several result keys, non-list page collection, zero pages, multiple pages, malformed page object.
8. Invalid/missing `text_lines`, bbox/text/polygon/confidence, non-finite/out-of-bounds values, and mismatched/invalid `image_bbox` -> clear whole-page failure, no partial output.
9. Surya `page` not equal to the dzsrip `capture_index`: correct capture provenance is still used; noninteger/bool/invalid `page` fails if required by the supported payload contract.
10. Unknown/duplicate requested capture index or mismatched source identity -> explicit error; no filename parsing, automatic source creation or arbitrary matching.
11. Construction of normalized objects followed by `save_ocr_page`/`load_ocr_page` yields stable values and unchanged text; these are compatibility tests, not a second serializer implementation.
12. No GPU, Surya import, browser, reference capture, network, or raw-book archive is required for the automated tests.

**Optional real-data qualification:** If `ocr_output_lotr.zip` is accessible locally, run a read-only adapter smoke test over all 410 pages using intentionally synthetic capture provenance with matching 1537 x 930 geometry. Report total pages, lines, and failures. Do **not** pretend the historical OCR filename keys identify validated dzsrip screenshots; do not commit the archive or copied book text.

## 7. Explicitly out of scope

- Installing or importing Surya, inference/model downloads, GPU setup, external process invocation, batch execution or OCR timing.
- Scanning capture directories for OCR files; automatic result-to-screen filename matching; global missing/duplicate **file** accounting, OCR job manifests or run orchestration. These belong in Steps 4-5. (The adapter **does** reject ambiguous structure within its single input result.)
- Raw OCR file writing, OCR artifact directory scheme, OCR run IDs, checksums of saved OCR artifacts, caching, or archival migration.
- Changes to image-capture filenames, `run.json`, `manifest.jsonl`, validators, or source identity rules.
- New CLI commands, layout inference, reading-order reconstruction, illustration extraction, EPUB generation, or alternative OCR engines.
- Rewriting `OCRPage`, `OCRLine`, or schema-v1 JSON unless a concrete blocking incompatibility is reported and discussed first.

## 8. Test/run instructions and deliverables

Follow the repository's `AGENTS.md` and use its existing local environment. The historical instructions use:

```bash
PLAYWRIGHT_BROWSERS_PATH="$PWD/.playwright-browsers" .venv/bin/pytest -q
```

Run the adapter-specific tests and relevant Step 1/2 regression tests, then the full suite when practical. Report browser sandbox/setup limitations separately from application test failures. Run `git diff --check`.

Deliver:

- One small adapter module and package export (as appropriate).
- Focused synthetic tests with explicit error-path coverage.
- A brief documentation/roadmap update marking Step 3 complete *only if* it meets the acceptance criteria.
- A completion report listing changed files, exact test commands/results, any optional real-corpus qualification, assumptions or deviations, and remaining concerns.

Do not expand into Steps 4-6. Leave implementation changes uncommitted for user review unless the user explicitly directs otherwise.
