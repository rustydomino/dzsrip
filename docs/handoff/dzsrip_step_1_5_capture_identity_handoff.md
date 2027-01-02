# dzsrip — Codex implementation handoff
## Phase A, Step 1.5: Persistent capture identity

**Date:** 2026-12-31  
**Status:** Architecture decisions settled; implementation not yet authorized or performed by this document.  
**Source checkpoint reviewed:** Uploaded repository archive at commit `d5fedf7` (2026-12-31), plus `dzsrip_handoff_2026-12-31.md` and the discussion with ChatGPT.

## 1. Purpose

Before proceeding to Phase A, Step 2 (normalized OCR models and deterministic serialization), give every capture run a **persistent UUIDv4 identity** that is independent of its directory path.

Currently, `AnalysisSource` knows the absolute path to its capture run, but paths can change when archives are moved or copied. A run's timestamp-based directory name is a useful locator, not a durable identity. The intended future OCR-page identity is based on `(run_id, capture_index)`, with the existing content SHA-256 used to verify the exact source-image bytes.

**This is a small, standalone prerequisite, not a general migration framework or an OCR milestone.**

## 2. Decisions already made

1. Every capture run **must** have a `run_id` in `run.json`, represented as a canonical lowercase, hyphenated UUIDv4 string. Generate it once at run creation; never regenerate it during status updates.
2. `run_id` is **mandatory**, including for validation and `AnalysisSource`. There is **no backward-compatibility mode** for UUID-less runs. This project is early enough in development that accepting two provenance contracts would add needless complexity.
3. A missing, malformed, non-string, or non-v4 `run_id` makes a capture run invalid. Normal validation and analysis loading must be read-only; do **not** manufacture or repair IDs on load.
4. Keep capture directory names, image filenames, manifest entries, image contents, and existing SHA-256 hashes unchanged. **Do not rehash images as part of migration**; ordinary validation may of course recompute/check existing hashes.
5. There is currently **one completed reference capture** (401 screens) to migrate. Use a **temporary, one-off tool or script** for it; do not add a permanent `migrate-run`, bulk migration, or migration CLI command.
6. Do not overwrite an existing valid UUID. Do not silently rewrite an invalid existing UUID; fail with a clear explanation.
7. `AnalysisSource` must expose `run_id` as a required string, not `str | None`.
8. Keep the change focused. No OCR models, Surya integration, execution, artifact directories, reconstruction, or unrelated refactoring.

## 3. Source code checkpoints

The following locations were verified against the uploaded snapshot. Read the **current local checkout** before editing; it is authoritative if it has advanced beyond this archive.

- `src/dzsrip/capture/live_test.py`
  - `run_capture_test()` creates a run directory, then makes the first `CaptureStore.write_run_status(...)` call with `run_status="running"`.
  - That initial write is the natural place to establish one UUIDv4 and persist it, before browser capture begins. Subsequent completion, stop, interrupt, and failure writes must retain it.
- `src/dzsrip/capture/engine.py`
  - `CaptureStore.write_run_status()` merges fields into the existing `run.json` object and atomically replaces it via `run.json.tmp`. Reuse this behavior where appropriate; do not introduce a second persistence framework.
- `src/dzsrip/capture/validator.py`
  - `validate_manifest()` loads `run.json`, accumulates errors, checks run provenance, and returns a report dictionary. Require and validate `run_id` here, with a precise `run.json` error. Expose the validated ID in the report so analysis can consume it without parsing `run.json` again.
- `src/dzsrip/analysis/source.py`
  - `AnalysisSource` is a frozen, slotted dataclass. `load_analysis_source()` first validates the capture and then returns its read-only source record. Add required `run_id: str` and populate it from the validated report.
- Test touchpoints: `tests/test_capture_validator.py`, `tests/test_analysis_source.py`, `tests/test_live_runner.py`, `tests/test_run_status.py`, and any other fixtures or assertions that construct or inspect `run.json`.
- Documentation: `docs/dzsrip_analysis_roadmap.md` currently lists Step 1 complete and Step 2 next. Insert/update this small Step 1.5 prerequisite without rewriting the rest of the roadmap.

## 4. Contract and expected behavior

### New capture runs

At initialization, assign a new UUIDv4, e.g.:

```json
{
  "run_id": "550e8400-e29b-41d4-a716-446655440000",
  "run_status": "running",
  "stop_reason": null
}
```

Example is abbreviated; retain all existing `run.json` fields. Use the Python standard library (`uuid.uuid4()`). Store the ID in the first run-status record, and ensure subsequent writes never replace it. The ID is also required when a run ultimately ends in a stopped, interrupted, or failed state; it identifies the capture attempt, not just successful runs.

### Validation

- A valid `run_id` is a JSON **string** in canonical UUID form (`xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx`), with UUID version **4**. Reject missing values, `null`, numbers, arbitrary strings, and UUIDs of other versions. The canonical form requirement avoids multiple spellings of one identifier.
- Integrate errors into the existing validator report, e.g. `run.json: missing run_id` or `run.json: invalid run_id (expected UUIDv4)`.
- Return `run_id` in `validate_manifest()`'s report for use by downstream code. Invalid or missing IDs should make `valid` false. Follow existing report conventions for values on invalid runs.
- Keep validation read-only. The validator must never create a UUID or alter `run.json`.
- Other validation behavior, including warning semantics, hashes, timestamps, session completion checks, and capture/verification rules, must remain unchanged.

### AnalysisSource

- Add a mandatory `run_id: str` on the frozen `AnalysisSource` record.
- Populate it from the validated capture report in `load_analysis_source()`.
- A UUID-less or malformed run fails validation and is rejected as an `AnalysisSourceError`; there is no optional ID or path-derived fallback.
- Leave `SourceScreen` unchanged. Each screen's identity is conceptually `(AnalysisSource.run_id, SourceScreen.capture_index)`; its `content_sha256` continues to verify source bytes.
- Moving an intact capture directory should not change its identity. The `run_dir`/`content_path` attributes remain useful *locators* resolved at load time.

## 5. One-time migration of the reference capture

Only one completed reference capture needs conversion. The reference capture data is **not included** in the Git repository archive, so do not assume it is present in a fresh checkout or invent a path. Coordinate with the user for the exact local run directory when migration is to be performed.

Recommended controlled sequence:

1. **Back up `run.json`** from the reference run.
2. **Validate the existing capture before imposing the new mandatory-ID check**, using the pre-change validator, with full image checks and automatic verification checking. Do not use successful JSON parsing alone as a substitute for capture validation.
3. Use a temporary one-off script to read `run.json`, verify it lacks `run_id` (refuse to overwrite any existing ID), generate one UUIDv4, and atomically write the updated JSON while preserving the other field values.
4. After the strict validator is implemented, **revalidate the capture**, including image hashes and verification evidence. Confirm `load_analysis_source()` accepts it and exposes the UUID.
5. Confirm `manifest.jsonl`, images, and existing content hashes did not change. Keep the original `run.json` backup until success is confirmed.
6. Remove the temporary migration script when finished; **do not commit a permanent migration command or framework**.

If the reference capture is not accessible during implementation, **do not claim it was migrated**. Supply an exact one-time migration procedure and report that applying it on the user's machine remains outstanding. Because UUID-less runs are intentionally invalid under the new validator, sequence the migration and code rollout accordingly.

## 6. Tests and acceptance criteria

Update existing synthetic fixtures that write `run.json`; all otherwise-valid fixtures must now contain valid UUIDv4 strings. This is an intentional test-contract change, not a request to retain a legacy path.

Required focused tests:

1. A newly created capture has a valid UUIDv4 immediately in its initial `run.json`; later status writes retain exactly the same ID for completed, stopped, interrupted, and failed outcomes as applicable to existing test harnesses.
2. A valid UUID is accepted by `validate_manifest()` and surfaced through its report.
3. Missing, `null`, non-string, malformed, noncanonical, and non-v4 IDs fail validation with clear errors. No file is modified during validation.
4. `load_analysis_source()` exposes the same `run_id` on a valid completed run and rejects missing/invalid IDs through the existing error mechanism.
5. Two independent runs can have the same `capture_index` values but different `run_id` values. Duplicate screenshots inside one run still remain distinct `SourceScreen` records.
6. Copying or moving a valid run directory preserves its `run_id` after loading it at the new path. Existing hashes and image checks still pass.
7. Existing capture behavior and tests remain otherwise unchanged; tests must not sidestep UUID validation by silently generating IDs in the validator/loader.
8. If the reference capture is accessible, migration validation passes before and after modification, only `run.json` changes, and the original UUID is never overwritten on rerun.

Do not require the real 401-screen capture for unit tests. Use synthetic fixtures. Do not turn Playwright or sandbox launch failures into claims about this change's correctness.

## 7. Scope limits

**In scope:** New-run UUIDv4 generation; mandatory validation; validator report propagation; required `AnalysisSource.run_id`; tests/fixtures; concise roadmap update; temporary one-off migration procedure/tool for the single reference capture.

**Out of scope:** Screenshot renaming, directory renaming, manifest schema changes, UUIDs on individual screen records, a registry/database of runs, archive-signing or whole-archive checksums, an OCR-run UUID, permanent migration CLI, bulk migration, automatic repair, backward compatibility, Surya, OCR schemas, layout, EPUB export.

A UUID identifies the capture run; it is **not** a cryptographic authenticity guarantee. The existing image SHA-256 checks still serve their separate integrity purpose.

## 8. Execution and reporting expectations

Follow repository `AGENTS.md` conventions:

```bash
PLAYWRIGHT_BROWSERS_PATH="$PWD/.playwright-browsers" .venv/bin/pytest -q
PLAYWRIGHT_BROWSERS_PATH="$PWD/.playwright-browsers" .venv/bin/python
```

Use `.venv/bin/python` and `.venv/bin/pytest`. Run focused tests, then the full suite if practical; distinguish real assertion failures from Chromium/sandbox setup errors. Run `git diff --check`.

Report back with:

- Modified files and the key implementation decisions.
- Focused/full test results, including environmental limitations.
- Whether the real reference capture was actually migrated, or whether the one-off migration is still pending.
- Any unresolved issues.

**Leave changes uncommitted for review unless explicitly instructed otherwise.** Do not touch unrelated files, credentials, browser profiles, or the untracked `secrets` directory.

## 9. Next milestone (not part of this assignment)

Once Step 1.5 is complete and the reference capture validates, resume **Phase A, Step 2: vendor-neutral normalized OCR page/line models and deterministic serialization**. At that point OCR pages can carry the stable `run_id` rather than relying on directory paths for provenance. Keep Surya execution and OCR artifact storage for their already-planned later steps.
