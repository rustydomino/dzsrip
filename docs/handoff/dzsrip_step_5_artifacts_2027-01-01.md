# Step 5 implementation record — 2027-01-01

Status: implemented, uncommitted for review. Qualification uses synthetic data
only; no real-book OCR persistence or GPU run was performed in this task.

## Files and public API

- `analysis/ocr_artifacts.py`: `save_ocr_artifact`, `load_ocr_artifact`,
  `inspect_ocr_artifacts`, `OCRArtifact`, `OCRInventory`, `OCRArtifactError`.
- `analysis/ocr_serialization.py`: factored private `_page_to_data` and
  `_page_from_data` helpers shared by standalone pages and artifact envelopes.
  Public standalone APIs, schema v1 and deterministic output remain supported.
- `analysis/__init__.py`: new public exports.
- `tests/test_analysis_ocr_artifacts.py`: offline synthetic coverage.
- Roadmap: replaced the obsolete OCR-run/manifest proposal and updated milestones.

All functions take the existing validated `AnalysisSource`; storage never calls
the capture loader/validator again or reads/hashes source PNGs. A page's UUID,
capture index, content hash and dimensions must match one unique source screen.
Errors are `OCRArtifactError` (`ValueError`) with capture index, canonical path
and bounded structural reason. Original exceptions are chained for diagnostics.

## Exact file contract

One file per screenshot: `analysis/ocr/{capture_index:06d}.json`, with at least
six digits. There are no OCR-run IDs, manifests, checksums, batch directories,
history/backup files or capture-level engine properties.

The outer JSON object has exactly these required keys:

| Field | Contract |
| --- | --- |
| `schema_version` | Integer 1, not a boolean |
| `engine` | Nonempty UTF-8 string supplied by the caller |
| `engine_version` | Nonempty UTF-8 string supplied by the caller |
| `configuration` | JSON object of caller-supplied selected settings; `{}` is valid |
| `normalized` | Complete existing OCRPage schema-v1 object, with its own required `schema_version: 1` |
| `raw` | Non-null JSON object or array containing this screenshot's original engine data |

Raw/configuration keys must be strings; values must be JSON types with finite
numbers and UTF-8 encodable strings. Arrays and text are preserved exactly.
Unsupported Python types, cycles, unknown/missing envelope/normalized fields,
duplicate JSON keys at every depth, non-finite constants/exponent overflow,
malformed UTF-8 and unsupported versions fail. Output uses sorted keys, two-space
indentation, readable UTF-8 without BOM and one final LF. Original batch JSON
whitespace/key order/numeric spelling is not a preservation guarantee.

`raw_evidence_ref` remains opaque and unchanged; its evidence is co-located in
the artifact. Storage does not resolve it, inspect engine-specific result keys,
or prove that the caller selected only one screenshot from a batch. The caller
must supply that per-screenshot value. No engine adapters or execution modules
are imported by the storage implementation.

## Publication, loading and inventory

Default saves fail if any regular target file already exists, even if corrupt.
`replace=True` intentionally replaces one regular artifact, including a corrupt
one. Existing symlinks, directories and special files are always rejected.

Save validates and encodes in memory before directory creation. POSIX directory
descriptors opened with `O_NOFOLLOW`/`O_DIRECTORY` anchor each storage component.
A unique temporary regular file in the destination directory is written,
flushed and synced. Creation uses atomic no-clobber `link`; explicit replacement
uses atomic `replace`. Temporary files are cleaned on handled failures. A failed
write/sync/publication leaves the old complete target unchanged, or no new target.
Earlier independently saved screenshots remain valid after a later save fails.

Loading requires a regular canonical file, uses no-follow/nonblocking open plus
descriptor type checks, validates both schemas and source metadata, and returns
`OCRArtifact(page, raw, engine, engine_version, configuration)`. The wrapper and
page are frozen; raw/configuration are detached ordinary JSON trees, so caller
edits to them do not mutate stored files.

`OCRInventory(valid, missing, invalid)` contains source-ordered tuples of valid
and missing indices, plus `(index, reason)` invalid pairs. Missing storage
directories mean all artifacts are missing. Unreadable/unsafe/nonsearchable
directories raise; corrupt or unreadable expected files are invalid. Empty OCR
pages are valid. Inventory creates/removes/repairs nothing. Stray files do not
create source identities and are not managed.

Assumptions/limits: local POSIX filesystem with no-follow directory descriptors,
same-filesystem atomic links/renames, one ordinary local writer and no concurrent
directory moves/permission changes. Default no-clobber publication also protects
against a competing creator. Unsupported operations fail without fallback. This
does not promise power-loss journal semantics, artifact checksums, semantic OCR
accuracy, raw-vs-normalized equivalence or verification that screenshots remain
unchanged since capture validation. No engine-specific adapter is rerun on load.

## Small example

```python
from dzsrip.analysis import save_ocr_artifact, load_ocr_artifact, inspect_ocr_artifacts

# source is already validated; page and raw_for_this_screen come from the caller.
path = save_ocr_artifact(
    source, page, raw_evidence=raw_for_this_screen,
    engine="surya", engine_version="0.17.1", configuration={},
)
artifact = load_ocr_artifact(source, page.capture_index)
assert artifact.page == page
inventory = inspect_ocr_artifacts(source)
# Deliberate rerun: pass replace=True to save_ocr_artifact; never implicit repair.
```

## Verification and checkpoint

Focused analysis regression command, with the repository Playwright environment
variable set (no browser is used):

```bash
PLAYWRIGHT_BROWSERS_PATH="$PWD/.playwright-browsers" .venv/bin/pytest -q tests/test_analysis_ocr_artifacts.py tests/test_analysis_ocr_serialization.py tests/test_analysis_ocr.py tests/test_analysis_source.py tests/test_analysis_surya_adapter.py tests/test_analysis_surya_execution.py --tb=short
```

For the broader suite, an in-memory pytest collection hook marked only tests
using the Chromium `page` fixture in `test_capture_engine.py`,
`test_end_detection.py` and `test_synthetic_reader.py` as skipped under AGENTS.md;
the other tests in those modules still ran. No persistent pytest configuration
or plugin was added. The command can be reproduced as:

```bash
PLAYWRIGHT_BROWSERS_PATH="$PWD/.playwright-browsers" .venv/bin/python - <<'PY'
import pytest
class BrowserScope:
    def pytest_collection_modifyitems(self, items):
        for item in items:
            if item.path.name in {"test_capture_engine.py", "test_end_detection.py", "test_synthetic_reader.py"} and "page" in item.fixturenames:
                item.add_marker(pytest.mark.skip(reason="Step 5 has no screen capture; AGENTS.md"))
raise SystemExit(pytest.main(["-q", "--tb=short"], plugins=[BrowserScope()]))
PY
```

Final regression result: **778 passed, 25 skipped in 4.35 seconds**, including
**110 artifact tests**. The 25 skips are the explicitly excluded Chromium tests;
this is not a full browser-inclusive pass. All applicable analysis regressions
are included in that result. Whitespace checks pass for both tracked changes
and new files.

Coverage includes exact normalized/raw round trips and deterministic output,
engine neutrality, source binding, schema failures, existing/corrupt targets,
no-clobber races, partial-write/fsync/publish failures, independent per-file
commits, missing/mixed inventory, inaccessible directories, symlinks and special
files. Standalone serializer, adapter, executor and capture regressions remain
in scope; real screenshots/OCR text are not test fixtures.

The latest handoff reports the real Step 4 host smoke succeeded, batch 10 worked
and batch 30 failed with CUDA OOM. These host findings were not independently
rerun here. Batch size 10 is an orchestration choice, never a storage limit.
Step 6 will separately select work, execute batches and save successful pages;
no CLI, resume scheduler or whole-book processing was added in Step 5.
