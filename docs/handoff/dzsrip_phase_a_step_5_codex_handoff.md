# dzsrip — Codex implementation handoff
## Phase A, Step 5: Per-screenshot OCR artifact storage and integrity validation

**Date:** 2027-01-01 (Pacific time)  
**Status:** Architecture settled; bounded implementation assignment  
**Repository:** `/home/mike/src/dzsrip`  
**Authority:** Inspect the current local checkout, its `AGENTS.md`, and existing tests before editing. This handoff was checked against the latest user-supplied source archive (`dzsrip(10).zip`); the live checkout may be newer.

## 1. Goal and architectural boundary

Implement a small, **engine-neutral storage layer** that persists the results of OCR **one screenshot at a time**, inside the corresponding completed capture directory. Each file must be self-contained: the normalized `OCRPage`, the original engine-specific raw JSON *data* for that screenshot, and minimal engine provenance. Provide strict save/load validation and a read-only inventory.

The agreed pipeline is:

```text
Validated AnalysisSource + selected SourceScreen(s)
             |
             v
Step 4: run_surya_batch(...)       [already implemented; stays separate]
             |
             v
OCRPage(s) + in-memory batch raw JSON
             |
             v
Step 5: save_ocr_artifact(...)     [one independent commit per screenshot]
             |
             v
capture-run/analysis/ocr/000123.json
             |
             v
Step 5: load_ocr_artifact(...) / inspect_ocr_artifacts(...)
             |
             v
Future layout / orchestration
```

**Storage is independent of the OCR engine and the execution batch size.** The selected operating batch size for Surya on the user's RTX 5050 is **10** (30 was GPU out-of-memory); that is an *orchestration choice*, not a Step 5 storage constraint or a hardcoded limit.

**Do not** add a whole-book OCR runner, an OCR CLI, a resume scheduler, a GPU dependency, or an OCR plugin framework in this step. Step 6/later orchestration will process selected batches, then immediately call the Step 5 save API for each successful page.

## 2. Existing implementation to reuse, not duplicate

From the inspected source:

- `src/dzsrip/analysis/source.py`: `load_analysis_source(run_dir)` returns a validated immutable `AnalysisSource` with `run_dir`, canonical UUIDv4 `run_id`, and ordered `screens: tuple[SourceScreen, ...]`; each `SourceScreen` has `capture_index`, `content_path`, `content_sha256`, `width`, `height`.
- `src/dzsrip/analysis/ocr.py`: frozen `OCRPage(run_id, capture_index, content_sha256, width, height, raw_evidence_ref, lines)` and `OCRLine` enforce strict source-image geometry, contiguous engine line indices and exact text preservation. `raw_evidence_ref` is **opaque**, not a filesystem path.
- `src/dzsrip/analysis/ocr_serialization.py`: `save_ocr_page` / `load_ocr_page` implement the existing **standalone normalized-page schema v1**, including strict fields, duplicate-key rejection, UTF-8 JSON, deterministic output, and model validation. Their current flat-file format must remain supported and their public behavior/tests must not regress.
- `src/dzsrip/analysis/surya_execution.py`: `run_surya_batch(...)` returns `SuryaBatchResult` with `pages`, `raw_json: bytes` for the entire batch, and `raw_references: tuple[(opaque_ref, top_level_json_key), ...]`. `dict(result.raw_references)[page.raw_evidence_ref]` identifies a page's raw batch entry. These references are **batch-scoped**, not durable paths. Its executor remains unchanged.
- `src/dzsrip/analysis/__init__.py`: export the new public storage functions/types here, following existing conventions.

Recommended implementation module: `src/dzsrip/analysis/ocr_artifacts.py`. Share/refactor internal OCRPage JSON encode/decode helpers with `ocr_serialization.py` **only if needed**; do not create a second, subtly different normalized OCR validator. Preserve the old standalone serializer's version-1 behavior.

## 3. Settled storage layout

```text
<completed-capture>/
  run.json                   # capture evidence: never change
  manifest.jsonl             # capture evidence: never change
  content/                   # screenshots: never change
  raw/                       # capture evidence: never change
  analysis/
    ocr/
      000001.json
      000002.json
      000003.json
      ...
```

- A single artifact per `SourceScreen`, named by its capture index, zero-padded to **at least six digits** (`f"{capture_index:06d}.json"`). Capture index, not the content hash, is the filename key.
- Create `analysis/ocr/` when first needed for saving. Loading and inventory are read-only. An absent OCR directory means all screenshot artifacts are missing.
- Do not alter `run.json`, `manifest.jsonl`, `content/`, `raw/`, or existing capture validation behavior. Capture validation must not require OCR artifacts to exist.
- No separate OCR-run UUID, `manifest.json`, database, status file, history, backup directory, or batch-based output layout.
- Do not follow a symlinked `analysis`/`ocr` directory or symlinked artifact into another location; reject unsafe/unexpected filesystem entries rather than writing outside the capture tree.

## 4. Artifact schema v1

Use a strict JSON **envelope** around the existing normalized OCRPage shape. The following is illustrative (synthetic empty page), not actual book data:

```json
{
  "schema_version": 1,
  "engine": "surya",
  "engine_version": "0.17.1",
  "configuration": {},
  "normalized": {
    "schema_version": 1,
    "run_id": "a2f3a24c-68bd-4b8c-9aba-c4448c2580bb",
    "capture_index": 123,
    "content_sha256": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
    "width": 1025,
    "height": 570,
    "raw_evidence_ref": "surya:000123",
    "lines": []
  },
  "raw": [
    {"text_lines": [], "image_bbox": [0, 0, 1025, 570], "page": 1}
  ]
}
```

**Two independent schema versions:** outer `schema_version` identifies the **OCR artifact envelope**; `normalized.schema_version` identifies the existing standalone OCRPage schema. Both start at integer 1. This redundancy is intentional and lets existing normalized serialization logic remain authoritative. If internal factoring makes a different nested representation demonstrably simpler, document it before implementing rather than silently changing Step 2's on-disk format.

**Required envelope fields:** exactly `schema_version`, `engine`, `engine_version`, `configuration`, `normalized`, `raw`. Reject missing or unknown envelope keys, unsupported versions, duplicate JSON object keys (including nested raw JSON), malformed UTF-8, and non-finite numbers (including overflowing float literals).

- `engine`, `engine_version`: nonempty UTF-8 strings supplied by the caller; do not guess a version based on file contents or import Surya. A future artifact may name another engine.
- `configuration`: JSON object with only relevant **explicitly selected** OCR settings supplied by the caller (e.g., `{"disable_math": true}` when actually selected). Empty `{}` is correct if no settings were explicitly supplied. No exhaustive CUDA/driver/OS/hardware snapshot; do not invent model revisions that cannot be established.
- `normalized`: a complete strict `OCRPage` record using the existing normalized schema and validation, including all text, line geometry, confidence, image/source provenance and opaque `raw_evidence_ref`.
- `raw`: exactly the **JSON data value for this screenshot** from the engine, preserving all nested keys, values, lines, character data, and array ordering. The value should be a structured non-null JSON object or array; do not truncate/simplify it, strip text, or normalize OCR quality. **Original batch JSON whitespace, key ordering, and numeric spellings need not be byte-identical.** Do not put the entire ten-screen batch raw JSON into each individual artifact.
- One `normalized` page and one co-located `raw` value form the self-contained evidence pair. The normalized `raw_evidence_ref` remains opaque: **do not treat it as a path or try to resolve it using Surya during loading**. Its raw evidence is carried in the same artifact.
- Serialize deterministically as UTF-8 JSON (prefer the Step 2 convention: sorted keys, two-space indentation, readable Unicode, one trailing newline, no NaN/Infinity). Saving the same logical artifact twice should produce the same bytes.

This schema contains *engine provenance per screenshot*, **not** a capture-wide `"ocr_engine"` property in `run.json`. A future capture can contain a mix of Surya and another engine's artifacts through explicit per-file replacement.

## 5. Suggested small public API

Names/types can be adjusted to established repository style, but preserve these semantics:

```python
save_ocr_artifact(
    source: AnalysisSource,
    page: OCRPage,
    *,
    raw_evidence: object,           # one JSON-decoded screenshot result, not a whole batch
    engine: str,
    engine_version: str,
    configuration: dict,            # JSON object; {} when no settings explicitly chosen
    replace: bool = False,
) -> Path

load_ocr_artifact(
    source: AnalysisSource,
    capture_index: int,
) -> OCRArtifact                 # includes page, raw, engine/version/configuration

inspect_ocr_artifacts(
    source: AnalysisSource,
) -> OCRInventory                # read-only: valid / missing / invalid per source screen
```

A small structured return type such as `OCRArtifact` and a compact inventory result are appropriate. Avoid a generic persistence framework, heavyweight result hierarchy, or an engine-specific storage API. Public errors should identify capture index, path and reason without dumping OCR text or huge raw structures.

All APIs take the already validated `AnalysisSource`; they **do not call `load_analysis_source()` again**. Validate exact source membership and ownership: a saved/loaded page's `(run_id, capture_index, content_sha256, width, height)` must match **one unique** screen from `source.screens`, with the run UUID matching `source.run_id`. This is a metadata comparison; **do not reopen or rehash screenshots** on every OCR artifact read. The capture validator owns physical image verification.

**Engine-neutrality requirement:** This new module must not import `SuryaBatchResult`, `surya_adapter`, Surya packages, or special-case Surya's output keys. It simply stores raw JSON data and the matching normalized `OCRPage` provided by the caller.

## 6. Persistence, replacement and failure policy

1. **Never overwrite by default.** If `000123.json` already exists, raise a clear existing-artifact error regardless of whether it is valid. An invalid existing artifact should be reported, not silently repaired.
2. **Explicit replacement only.** `replace=True` intentionally replaces that screenshot's existing artifact (whether valid or corrupt), with no history/backup copies. Do not auto-replace merely because engine/version changed.
3. **One screenshot = one atomic commit.** Fully validate and encode in memory, write a unique temporary file in the same destination directory, then atomically publish it. On replacement, use an atomic same-filesystem rename/replace. For no-overwrite creation, use an atomic no-clobber publish strategy where supported, so the default cannot accidentally overwrite a competing file. Clean temporary files on handled failures; do not truncate target files in place.
4. **A failed replacement preserves the prior complete file.** A failed first save leaves no accepted partial target. Errors must surface explicitly; do not report success after partial write.
5. **No whole-batch storage transaction.** If six artifacts from a completed 10-screen OCR batch save successfully and the seventh save fails, the first six remain valid. The caller gets a failure for the seventh; no batch rollback, no auto-retry.
6. **Do not weaken Step 4's all-or-nothing OCR execution.** That applies *before* storage: only a completely successful `SuryaBatchResult` is eligible to be saved by a later caller.
7. Treat disk-full, permissions, malformed input, and invalid metadata as errors. No hidden fallback storage location. Do not follow artifact symlinks or accept special files as stored JSON artifacts.
8. Ordinary Step 5 operations need no lock manager, database, background sweeper, or persistent journal. Keep the implementation suitable for a single local writer; document any concurrency assumption instead of building a scheduler.

## 7. Load-time integrity: deliberately limited to structure + provenance

On load:

- Require a regular file at the canonical per-screen path; reject malformed/unsupported outer and normalized schemas, duplicate keys, invalid JSON types, missing raw evidence, and invalid metadata.
- Reconstitute an `OCRPage` using the **existing normalized-page validation**, preserving exact text, whitespace, Unicode, original line order, empty lines, polygons, confidences, and empty pages.
- Compare its run UUID, capture index, source image SHA-256 and dimensions against the given `AnalysisSource`/`SourceScreen`.
- Require valid engine/version/configuration metadata and a present, JSON-compatible raw payload.
- Reject mismatches and corruption with useful context. Do not return a partial, repaired or silently skipped artifact.

**Do not** rerun the engine-specific adapter against raw evidence on load, rerun OCR, verify semantic OCR accuracy, calculate an additional artifact checksum/manifest, or rehash original PNGs. This policy intentionally does not detect every theoretically possible silent corruption; it is our agreed strict **structural and provenance** check.

## 8. Read-only inventory

Provide a simple `inspect_ocr_artifacts(source)` function that examines each expected `SourceScreen` and reports:

- **valid** — file exists and passes Step 5 load validation;
- **missing** — canonical artifact file does not exist;
- **invalid** — expected file exists but fails validation (include concise capture-index + reason).

It must not create directories, perform OCR, correct artifacts, remove files, add a manifest, or change capture evidence. Absence of the whole `analysis/ocr` directory means all screens are missing; an unreadable/inaccessible directory is an error, not evidence that all files are missing. An empty but structurally valid OCR page counts as **valid**, not missing. This is the foundation for future resume orchestration; **do not implement resume or processing loops yet**.

Keep inventory representation small and clear (e.g. immutable lists/tuples of indices plus invalid-reason entries). Classification is for **screens in the validated source**; don't fabricate `SourceScreen` identities for stray files. If unexpected `.json` files are encountered while inspecting the directory, a concise diagnostic is acceptable; no new orphan-management subsystem is needed.

## 9. Step 4 integration contract: example only, not new orchestration code

Step 4's raw JSON contains multiple top-level entries. The future caller is responsible for selecting each one before saving:

```python
# Illustrative only; do NOT introduce a new persistent batch runner in Step 5.
result = run_surya_batch(source=source, screens=selected, executable=exe, timeout_seconds=600)
raw_batch = json.loads(result.raw_json)
by_reference = dict(result.raw_references)

for page in result.pages:
    key = by_reference[page.raw_evidence_ref]
    save_ocr_artifact(
        source, page,
        raw_evidence=raw_batch[key],  # exactly this screenshot's raw result
        engine="surya",
        engine_version="0.17.1",    # actual configured version; caller supplies it
        configuration={},            # CLI used no explicit OCR setting overrides
    )
```

That example saves immediately after a successful batch, so it holds only ~10 screenshots of OCR output in memory at a time. The storage API itself must not need to know what a `SuryaBatchResult` is. An externally failed OCR batch is **not** passed into this code.

## 10. Acceptance tests (offline, synthetic, no book content)

Add focused tests (for example, `tests/test_analysis_ocr_artifacts.py`) using temporary directories, synthetic `AnalysisSource`/`SourceScreen` records and representative `OCRPage`/`OCRLine` values. No real capture, GPU, Surya install, model weights, browser, network, or copyrighted OCR data are needed. Cover at least:

1. **Save/load round trip:** full normalized page, raw nested data (including character/word arrays), engine/version/configuration and deterministic JSON; path `analysis/ocr/000123.json`.
2. **Source binding:** valid UUIDv4/index/hash/dimensions; reject wrong run, wrong screen, hash, dimensions, nonexistent or duplicate source membership; filename cannot substitute for internal provenance.
3. **Engine-neutrality:** same API with `surya` and an invented second engine; distinct raw JSON shapes; mixed-engine artifacts in one capture; engine identity preserved in each file.
4. **Exact OCR fidelity:** empty page, empty/whitespace-only lines, mixed scripts (including Traditional Chinese), punctuation, newline-sensitive strings, line order, geometry and confidence preserved across save/load.
5. **Raw fidelity:** original per-page JSON data, nested extra fields, text/character arrays, array order and numeric values survive; no requirement for byte-equivalence to the original batch JSON.
6. **Strict schema:** reject unsupported outer and nested versions, unknown/missing fields, duplicate JSON keys at all depths, malformed UTF-8, nonfinite numbers, malformed configuration/engine metadata and invalid raw types.
7. **Existing file policy:** default save cannot overwrite an existing artifact (valid or corrupt); explicit replace updates only that screenshot; no history/manifest files are created.
8. **Atomicity/failure:** simulate write/serialization/replace failures and confirm the previous artifact bytes remain unchanged; first-write failure exposes no accepted partial artifact; temporary files cleaned on handled failures.
9. **Multi-artifact partial failure:** saving screen 1 and screen 2 separately, then failing screen 3, leaves the first two valid; do not roll back previous independent commits.
10. **Inventory:** all missing when OCR directory absent; mixed valid/missing/invalid; invalid reason and index; empty-text page valid; no directory/manifest creation or source changes from inventory.
11. **Filesystem safety:** reject symlinked storage directories, symlinked target artifacts, directories/special files at target paths, permission errors, without touching unrelated files.
12. **Regression:** existing Step 2 serializer tests, Step 3 adapter tests, Step 4 executor tests, and the broader applicable analysis suite must still pass. No changes to Step 4 behavior or file format.

If you add tests that simulate failures, use precise monkeypatches / local temp directories rather than requiring privileged filesystem operations or actual disk exhaustion.

## 11. Documentation and delivery

- Update `docs/dzsrip_analysis_roadmap.md` **Step 5** to reflect the user's *final* decisions. **The current roadmap's old proposal is obsolete:** it says each OCR execution needs a separate OCR-run ID, never overwrite artifacts, and uses an OCR manifest/raw-batch directory. Those were superseded by *per-screenshot files*, **explicit replacement**, **no manifest**, and **no OCR-run ID**. Do not implement the outdated proposal.
- Document new public functions, exact schema, path layout, validation/failure rules and their limits. Update Step 4/5 milestone statuses accurately, based on the known host smoke test and benchmark (batch 10 worked; batch 30 failed CUDA OOM).
- Write a short implementation record under `docs/handoff/` stating changed files, chosen API shape, test commands/results, remaining limitations and one small example of save/load/inventory. Do not imply a real GPU or book-capture persistence test was run unless actually run.
- Keep changes within Step 5 and necessary shared serialization helpers/docs; leave implementation uncommitted for review unless repository/user instructions explicitly say otherwise. Do not modify or commit real book screenshots, OCR corpus, secrets or virtual environments.

## 12. Definition of done

Step 5 is ready for review when one synthetic screenshot's normalized OCR + unmodified raw JSON *data* + engine provenance can be saved atomically to `analysis/ocr/000123.json`, loaded only when it matches the validated capture, deliberately replaced but never overwritten by default, and found by a read-only valid/missing/invalid inventory. All existing analysis contracts remain intact. No OCR is launched and no whole-book processing is added.

**Stop at this boundary.** The subsequent orchestration/CLI milestone will decide which screenshots need OCR, invoke batches of 10, and immediately save each successful page using this engine-neutral storage layer.
