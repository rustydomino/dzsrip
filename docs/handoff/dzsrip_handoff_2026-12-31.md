# dzsrip handoff for architecture discussion — 2026-12-31

Date: December 31, 2026, Pacific time.

## Purpose and immediate next step

The user is returning from vacation and wants to discuss the next implementation
milestone with ChatGPT before assigning coding work to Codex.

Capture and capture validation are complete for this development phase. The first
analysis milestone, a validated capture source interface, is implemented and
committed. The next proposed task is **Phase A, Step 2: vendor-neutral OCR models
and deterministic serialization**. No Step 2 implementation is present or
authorized by this handoff. First settle the data contract and error policy, then
produce a bounded implementation assignment.

The local source is authoritative. Historical handoffs and legacy code provide
context, not exact current-file editing instructions.

## Project objective and progress

The goal is a personal ebook archival pipeline, offline after capture and any
necessary OCR model provisioning:

`capture -> validation -> OCR -> layout -> structural analysis -> reconstruction -> EPUB / archival export`

| Stage | Current state |
| --- | --- |
| Browser capture | Implemented; Kindle is the current reader target |
| Capture validation | Implemented, including CLI and diagnostics/statistics |
| Validated analysis input | Implemented in `dzsrip.analysis` |
| Normalized OCR model and serialization | Next proposed milestone |
| Surya adapter, execution and OCR artifact storage | Planned subsequent milestones |
| Layout and structural analysis | Legacy code exists; not integrated into dzsrip |
| Reconstruction and export | Future work |

The earlier DZS project contains analysis code worth migrating selectively. It
was set aside while reliable capture and validation were established in dzsrip.

## Repository checkpoint

Repository root: `/home/mike/src/dzsrip`.

Latest commits inspected:

- `d5fedf7` — 2026-12-31 — Fix diagnostics checkout and preserve project documentation.
- `5e6ea51` — 2026-12-11 — Add validated capture source interface for analysis.
- `eed6b45` — 2026-12-10 — change validate timing displays to 1 decimal place.

At inspection, `main` and the local `origin/main` reference both pointed to
`d5fedf7`. The remote was not independently queried during this handoff task.
The checkout fixes, existing documentation and `AGENTS.md` are now committed.
Before this new handoff was created, there were no tracked-file modifications;
untracked entries were `.codex/`, `dzs_old.zip` and `secrets`.
`secrets` is outside the task scope and was not read.

The checkout issue was an overly broad `diagnostics/` ignore rule: it hid the
source package imported unconditionally by the CLI. The rule is now
`/diagnostics/`, and `src/dzsrip/diagnostics/__init__.py` and
`reader_diagnostic.py` are committed. Generated diagnostics and Python bytecode
remain ignored. The roadmap now marks Step 1 complete and Step 2 next.

The older `docs/handoff.md` is a December 11 checkpoint. Its statements about
untracked documentation and being one commit ahead are historical; use this
document for the newer repository state.

## Existing capture and validation foundation

Capture supports forward-only fast mode and round-trip verified mode. Verified
transitions follow `A -> Next -> B1 -> Previous -> A' -> Next -> B2` and accept
the new screen only when A agrees with A' and B1 agrees with B2. Pixel equivalence
permits at most 10 different pixels and a maximum channel delta of 64. Encoded
PNG hashes and decoded pixel equivalence are distinct checks.

A run contains `run.json`, `manifest.jsonl`, `raw/`, `content/` and optional
`diagnostics/`. The validator checks manifest structure and sequence, image
readability/format, content hashes, dimensions, orphan images, recorded
verification evidence, run outcome/count consistency and UTC timestamp
consistency. It reports progress/duplicate warnings, timing statistics and
verification comparison summaries. Warnings do not make a run invalid.

`dzsrip validate <run-directory>` enables image checks and chooses verification
checks from capture provenance. It supports JSON output and explicit
verification overrides. Legacy runs without capture mode receive a warning and
do not automatically require round-trip checks.

End detection requires persistent reader evidence and stable content; Kindle
also requires corroborating 100% progress. Unconfirmed end stops capture without
claiming success. A completed session does not establish whole-book coverage:
the user chooses the starting position.

The documented reference capture has 401 screens and 400 verified transitions
(800 comparisons, previously all exact), with no warnings/errors in prior
validation. Capture took about 17 minutes. These are historical observations;
the reference capture was not revalidated during the December 31 assessment.

Recovery/resumption, stitching interrupted runs, automatic beginning detection
and whole-book completeness inference remain out of scope. Kobo is deferred.

## Implemented analysis source contract

Files: `src/dzsrip/analysis/source.py`, its package exports, and
`tests/test_analysis_source.py`.

`load_analysis_source(run_dir)` reuses the existing validator with full image
checks and automatic verification selection. Invalid runs and incomplete
sessions raise `AnalysisSourceError`. Both successful stop reasons,
`requested_count_reached` and `end_of_document`, are accepted.

Frozen `SourceScreen` records expose:

- `capture_index`;
- resolved `content_path`;
- `content_sha256`;
- integer `width` and `height`.

Frozen `AnalysisSource` records expose the run directory, an ordered tuple of
screens, run status, stop reason, requested count, capture mode, reader, warnings
and end-of-document outcome. Loaded sources represent completed sessions.
Manifest order and indices define screen identity. Duplicate hashes remain
distinct screens. The loader does not modify capture evidence.

Use this contract as the input to OCR rather than inventing another capture
loader or reimplementing capture validation.

## Step 2: intended scope

Define normalized OCR pages and physical text lines, plus deterministic
serialization/deserialization. The contract needs source screen identity, image
hash and dimensions, a reference to raw OCR evidence, engine line index, exact
recognized text, bounding box, polygon and confidence. Required versus optional
fields and validation behavior still need agreement.

Standing requirements:

- Geometry uses source-image pixel coordinates.
- Preserve engine line order; logical reading order is a later layout concern.
- Preserve text exactly, including whitespace and Unicode. Do not strip text,
  normalize Unicode, silently correct recognition or assume word boundaries.
- Do not silently discard malformed records. Define a visible error policy.
- Preserve raw engine output independently of normalized data.
- Keep engine-specific character/word structures in raw evidence.
- Support horizontal English and Traditional Chinese, including mixed scripts.
  Vertical right-to-left text is deferred and must not be silently misinterpreted.
- Distinguish integrity failures from recognition quality and confidence.
- Keep OCR execution independent from later layout tuning.

No Surya execution, GPU dependency, OCR artifact directory implementation, new
CLI command, column inference or reconstruction belongs in Step 2.

## Questions to resolve in discussion

1. What are the minimal page and line fields, and which are optional? How does
   page identity incorporate its capture source when multiple runs use the same
   indices? How is the raw evidence reference represented without prematurely
   fixing the later OCR storage layout?
2. What bounding-box convention should be public: corner coordinates or origin
   plus dimensions? Are fractional pixels allowed? Define axes, bounds and
   treatment of edge coordinates and zero-area boxes.
3. What polygon shapes are accepted, and how should polygons and boxes relate?
   What constitutes a meaningful inconsistency?
4. How are missing geometry, non-finite numbers, out-of-bounds coordinates and
   malformed records handled? Choose explicit rejection and/or diagnostic
   behavior; avoid silent clipping or record loss.
5. How is missing confidence represented, and what numeric range is required?
   Confidence must remain diagnostic rather than automatically filtering text.
6. How are source line indices defined, including empty text records? How do we
   retain raw engine order without confusing it with inferred reading order?
7. What does deterministic serialization promise: stable key order, numeric
   representation, Unicode escaping, optional fields, newline policy and exact
   round trips? Is a schema version useful at this stage?
8. Which small public API, package paths and acceptance tests form a complete
   Step 2 assignment without introducing later milestones?

These questions are open design choices, not a request to add every possible
field or diagnostic framework.

## Legacy material and OCR backend context

`dzs_old.zip` is available locally but untracked. It will not arrive through a
fresh Git checkout. Relevant files inside it include:

- `src/dzs/ocr_model.py` and `src/dzs/model.py`;
- `src/dzs/serialization.py` and `src/dzs/ocr/surya.py`;
- corresponding tests;
- later migration candidates for layout, profiling, line/content analysis and
  reporting.

The legacy OCR models are frozen dataclasses but allow optional geometry and
store extra fields in mutable dictionaries. Their validation is not the new
contract. The old Surya parser calls `text.strip()` and skips some malformed or
empty records; copying that behavior would violate the new preservation rules.
Review and adapt selectively.

The recorded backend decision is **Surya 0.17.1 in a separate environment**,
invoked later through a configurable executable. Do not import Surya into the
main dzsrip environment or hardcode a machine-specific executable path.
The external environment has not been rechecked in this assessment.

Earlier qualitative samples produced 31 English lines and 50 Traditional
Chinese lines. Surya interleaved columns in approximate vertical screen order,
so layout must determine logical reading order. Character boxes were unreliable;
word arrays were empty in those samples. Recognition altered some English curly
quotes. Preserve actual engine output and raw evidence; these observations are
not a formal accuracy benchmark. See the roadmap for historical environment
details and dependency caveats.

After Step 2, the planned sequence is: Surya JSON adapter, external execution,
OCR artifact storage/integrity validation, then CLI and qualification on the
401-screen reference capture. Layout, structural analysis, reconstruction and
export follow afterward.

## Test evidence and environment limitations

Keep these results distinct:

- The December 11 handoff records a previous full pass: **303 tests passed in
  36.71 seconds**, including 11 analysis-source tests. This was not freshly
  reproduced on December 31.
- The December 31 full-suite attempt produced **278 passed, 25 setup errors**.
  Chromium was found at the configured path but could not launch in the sandbox:
  `sandbox_host_linux.cc:41`, `shutdown: Operation not permitted`.
- An elevated retry could not access `/home/mike/src/dzsrip` (`permission denied`).
- Checkout fixes were checked in an isolated temporary copy built from HEAD plus
  the proposed files: **259 tests passed** and CLI/analysis/diagnostics imports
  resolved inside that copy. Three browser-related test modules were excluded
  entirely, so this was not a full-suite pass. `git diff --check` also passed.

Repository instructions require these executable paths and environment setting:

```bash
PLAYWRIGHT_BROWSERS_PATH="$PWD/.playwright-browsers" .venv/bin/pytest -q
PLAYWRIGHT_BROWSERS_PATH="$PWD/.playwright-browsers" .venv/bin/python
```

Use `.venv/bin/python` for Python commands and `.venv/bin/pytest` for tests.
Do not interpret browser setup failures as OCR or capture assertion failures.

## Suggested opening message to ChatGPT

> I am resuming dzsrip after vacation. Capture and validation are complete for
> this phase, and the validated analysis source interface is committed. Please
> help me settle Phase A, Step 2: vendor-neutral OCR models and deterministic
> serialization. Use this handoff to distinguish current implementation from
> proposed design. Discuss the minimal page/line contract, geometry conventions,
> explicit malformed-data policy, raw-evidence references and text-preserving
> serialization. Then produce one bounded Codex implementation assignment with
> acceptance tests. Keep Surya execution, artifact storage, CLI, layout and
> reconstruction outside this milestone.

For source-aware discussion, also provide `analysis/source.py`, the analysis
roadmap and relevant legacy model/parser/test files or `dzs_old.zip`. ChatGPT
cannot inspect local paths from this document alone. Do not include credentials,
browser profile data or the `secrets` entry.
