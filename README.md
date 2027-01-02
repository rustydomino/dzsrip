## Capture validation

Validate a saved capture run:

```bash
dzsrip validate <run-directory>
```

Image integrity checking is enabled by default.
Round-trip verification checks are automatically selected
based on the recorded capture mode.

### Options

- `--json`: output the complete report as JSON.
- `--check-verification`: explicitly enable round-trip checks.
- `--no-check-verification`: explicitly disable round-trip checks.

Older captures without recorded capture mode require an
explicit verification override to check round-trip evidence.

Every run must have a canonical lowercase, hyphenated UUIDv4 `run_id`
in `run.json`. New captures record it before browser startup and retain
it through status updates. Validation never creates or repairs IDs;
older captures without one are invalid. Analysis identifies each screen
by `(run_id, capture_index)`, independently of its directory location.

### Exit codes

- 0: validation passed, possibly with warnings.
- 1: validation failed.
- 2: invalid command-line arguments.

Validation establishes internal consistency within the
scope of the enabled checks. It does not establish that
an entire book was captured.

Reaching the end of a document does not establish that
capture began at the beginning.

## OCR and OCR status

OCR requires a completed, validated capture. Surya runs in a separate,
already provisioned Python environment; do not install it in dzsrip's venv.

```bash
export DZSRIP_SURYA_EXECUTABLE="$HOME/venvs/surya-0.17.1/bin/surya_ocr"
dzsrip ocr-status "temp/Project Hail Mary"
dzsrip ocr "temp/Project Hail Mary" --range 1-12 --dry-run
dzsrip ocr "temp/Project Hail Mary" --range 2-3
dzsrip ocr "temp/Project Hail Mary" --range 1-3 --json
dzsrip ocr-status "temp/Project Hail Mary" --json
```

Use `.venv/bin/dzsrip` or `.venv/bin/python -m dzsrip.cli` if the installed
command is not on PATH. No command above starts a whole-book job implicitly:
only `ocr CAPTURE` without `--range` selects the entire capture.

`ocr` fills **missing** artifacts by default. Valid files are skipped;
invalid files are left untouched and reported. Rerunning inspects the current
files and resumes missing work, without checkpoints or an OCR-run manifest.
Invalid selected files make the final exit nonzero after unrelated selected
missing screens are processed. Missing/invalid artifacts outside the selected
range do not affect selection-scoped success.

Options:

- `--range 100,105,110-120`: inclusive **capture indices**, not book page numbers
  or zero-based offsets. Overlaps are combined; execution follows capture order.
  Malformed, reversed, empty and nonexistent ranges fail before OCR or writes.
- `--replace`: reprocess every selected screen, including existing valid or
  corrupt regular artifacts. Old files are never pre-deleted; each replacement
  is atomic. Unsafe symlinks/special files remain errors. Without a range this
  deliberately reprocesses the entire capture.
- `--batch-size N`: positive integer, default **10**. There is no fixed maximum
  or automatic fallback; batch 30 previously ran out of GPU memory on the host.
- `--timeout SECONDS`: positive finite per-invocation timeout, default **120**.
- `--surya-executable PATH`: overrides `DZSRIP_SURYA_EXECUTABLE`, which overrides
  `surya_ocr` on PATH. An invalid explicit selection fails without fallback.
- `--dry-run`: read-only plan with scope/counts, invalids, batch groupings and
  settings. It does not locate/probe Surya, execute OCR or create files. A valid
  plan exits 0 even if selected invalid artifacts are reported.
- `--json`: exactly one JSON result on stdout; flushed progress and diagnostics
  go to stderr. Reports contain indices/counts and bounded failures, not OCR text.

Surya's actual distribution version is queried through the Python interpreter
in the selected console script's shebang, not dzsrip's interpreter or an assumed
`--version` flag. Direct Python and simple `env`/`env -S` Python shebangs are
supported; ambiguous shell/binary wrappers fail explicitly. The interpreter's
venv path is retained even when it is a symlink. The CLI records that detected
version and `configuration={}` because it supplies no explicit OCR model flags.
Status, dry runs, and no-op OCR commands require no Surya installation/version.

Each successful batch is mapped by raw reference/key and saved immediately as
independent `analysis/ocr/000001.json` screenshot artifacts. A failed execution
batch saves nothing; a later per-file save failure preserves earlier commits.
The first execution/save failure stops further work. Ctrl+C gracefully terminates
the process group, then forces remaining workers to stop; confirmed saved files
are preserved. A rerun inventories the files again. One local writer is assumed.

`ocr-status` is read-only and reports total/valid/missing/invalid counts, invalid
reasons and compressed missing ranges such as `101-150,201,207-209`. Successful
inspection exits 0 even when coverage is incomplete. Complete OCR means coverage
of the selected captured screenshots, not proof of whole-book completeness.

### OCR reports and exit codes

`ocr --json` includes `command`, `outcome`, `exit_code`, `run_id`, selected/work/
skipped/invalid/saved/replaced indices, initial and final counts, planned batches,
attempted/completed batches, failures, settings and elapsed time. `planned` is
used for dry runs; execution outcomes are `complete`, `incomplete`, `failed` or
`interrupted`. Initial `invalid_indices` are distinct from final
`unresolved_invalid_indices`. Run elapsed time covers orchestration/execution/
saves; dry-run/status time covers inspection. Setup failures may omit fields
that cannot yet be known. ETA is approximate observed throughput, not a guarantee.

- `ocr`: 0 complete selected work (or a valid dry-run plan); 1 incomplete/failed
  execution or storage; 2 usage/setup/source errors; 130 user interruption.
- `ocr-status`: 0 successful inspection regardless of missing/invalid files;
  2 usage/inspection errors; 130 user interruption.

Host GPU/full-capture qualification of the new commands remains pending. See the
[Step 6 implementation record](docs/handoff/dzsrip_step_6_implementation_2027-01-01.md)
for the controlled smoke sequence; the examples above do not overwrite the
existing screenshot-1 artifact by default.
