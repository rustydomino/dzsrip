# Step 4 implementation and qualification — 2027-01-01

Status: executor implemented for review; live installed-Surya/GPU qualification
remains pending. No capture evidence, environments, dependencies or model caches
were changed. No benchmark, commit or push was performed.

## Public API and behavior

`dzsrip.analysis` exports `run_surya_batch`, immutable `SuryaBatchResult` and
`SuryaExecutionError`. Implementation: `analysis/surya_execution.py`.

```python
result = run_surya_batch(
    source=source,
    screens=source.screens[:10],
    executable="/configured/path/to/surya_ocr",
    timeout_seconds=600,
)
```

The caller supplies an explicitly ordered, nonempty sequence of distinct,
source-owned `SourceScreen` values from one already validated `AnalysisSource`.
All screen fields, including path/hash/dimensions/index, must match one unique
record in that source. The executor does not revalidate the capture, infer
identity from original image names, or deduplicate selected screens. Sets and
generators must first be converted to a sequence with the desired order.

One temporary workspace outside the capture directory contains only selected
input symlinks, controlled filenames (`000041.png`, etc.), temporary process logs
and output. One subprocess receives an argv list, with an explicit per-invocation
positive finite timeout and no shell. Relative executable paths are resolved
before changing the child's working directory; a bare command string can use
PATH lookup. No fallback copies, retries or automatic batch loops are performed.

On POSIX, a new session/process group scopes termination to this invocation.
The process group is killed and the direct child reaped on timeout or interrupted
waiting; leftover descendants are also terminated after normal parent exit.
On non-POSIX systems only direct-child termination is implemented; descendant
cleanup tests target the Linux/POSIX development host.

Every expected result key must appear exactly once, with no missing/extra keys.
The strict JSON reader rejects duplicate keys, malformed UTF-8/JSON, non-finite
constants and exponent overflow. Each result is wrapped individually and passed
to the existing adapter; any adapter failure rejects the whole batch. Empty
detections remain valid. Returned pages retain request order regardless of JSON
object order. Source/model/serializer/adapter contracts are unchanged.

`SuryaBatchResult` contains:

- `pages`: a tuple of complete, validated `OCRPage` records;
- `raw_json`: the exact original output bytes, including formatting;
- `raw_references`: immutable `(opaque_reference, result_key)` pairs in request order;
- `elapsed_seconds`: process launch through process-group cleanup, including
  startup/model loading/recognition, excluding staging and normalization;
- `stdout` and `stderr`: decoded tails of at most 4096 original log bytes each;
- `returncode`: zero for a successful batch;
- derived `screens_processed`: `len(pages)`.

Resolve a page's raw evidence after temporary cleanup with:

```python
import json

key = dict(result.raw_references)[page.raw_evidence_ref]
raw_page = json.loads(result.raw_json)[key][0]
```

References such as `surya:000041` are scoped to this in-memory batch result.
They are not durable paths or globally unique OCR artifact identities. Step 5
will establish persistence. No temporary path escapes as a required locator.

Errors carry capture indices, elapsed time, process return code when available,
and bounded stdout/stderr tails. Diagnostics do not dump the raw book payload.
Temporary workspaces are removed on success and failure, and no partial batch is
returned. The raw bytes are returned only when the entire batch succeeds.

## CLI/output and symlink verification evidence

The pinned upstream **v0.17.1** source was inspected:

- [`CLILoader`](https://raw.githubusercontent.com/datalab-to/surya/v0.17.1/surya/scripts/config.py)
  defines `INPUT_PATH --output_dir OUTPUT_DIR` and places results under
  `OUTPUT_DIR/<input-folder-basename>/`.
- [The OCR command](https://raw.githubusercontent.com/datalab-to/surya/v0.17.1/surya/scripts/ocr_text.py)
  writes `results.json` there, keyed by loader image names.
- [The input loader](https://raw.githubusercontent.com/datalab-to/surya/v0.17.1/surya/input/load.py)
  lists directory entries, opens images through Pillow and derives names from
  input filename stems rather than resolving target names.

The executor therefore reads exactly `output/inputs/results.json`; it never
searches recursively for an arbitrary JSON file. Fake-executable tests verify
this layout, controlled stem matching, symlink staging and Pillow reads through
those links, with original paths and executable names containing spaces and
shell metacharacters.

This is source inspection plus local simulated-subprocess evidence, **not** a
successful invocation of the installed Surya environment. The handoff records a
user-performed one-image real smoke test. This session cannot inspect/execute
the environment under `/home/mike/venvs/`: it lies outside the permitted readable
filesystem. No attempt was made to bypass that restriction. Actual installed-CLI
batch/symlink behavior, GPU memory, offline operation and real timing remain to
be qualified on the host. No Surya installation/import or weight download was
performed in dzsrip's environment.

## Automated verification

Synthetic fixture: `tests/fixtures/fake_surya.py`, copied to a temporary executable
with the repository Python interpreter in `tests/test_analysis_surya_execution.py`.
It runs through the real subprocess path without Surya/GPU/network access.

Coverage includes one/multiple selected screens, reordered result keys,
source membership, raw-byte/reference fidelity after cleanup, empty/whitespace
and mixed-script observations, invalid result cardinality/geometry/JSON,
duplicate keys/non-finite values, missing files, launch/permission failures,
bounded diagnostics, timeouts, POSIX descendants, staging failures and source
file immutability. Temporary source images/text are synthetic.

With `PLAYWRIGHT_BROWSERS_PATH="$PWD/.playwright-browsers"`, run:

```bash
.venv/bin/pytest -q tests/test_analysis_surya_execution.py --tb=short
.venv/bin/pytest -q tests/test_analysis_surya_execution.py tests/test_analysis_surya_adapter.py tests/test_analysis_ocr.py tests/test_analysis_ocr_serialization.py tests/test_analysis_source.py --tb=short
.venv/bin/pytest -q --tb=no
git diff --check
```

The combined analysis command passed **370 tests**, including **57 executor
tests**. The final full-suite run produced **668 passed, 25 setup errors in
12.91 seconds**; all errors were in the existing Chromium fixture tests. The
elevated retry could not access the repository (`permission denied`), so there
is no confirmed full-suite pass in this session. `git diff --check` passed.

## Concrete host qualification step

After reviewing the changes, run this from the repository root on the GPU host
with its already provisioned environment. The executable is runtime configuration
in this example, never an application constant. The timeout is a caller-selected
example, not a guaranteed performance bound. This makes one two-screen invocation;
it does not run the whole book or write persistent OCR artifacts.

```bash
PLAYWRIGHT_BROWSERS_PATH="$PWD/.playwright-browsers" .venv/bin/python - <<'PY'
import json
from pathlib import Path
from dzsrip.analysis import load_analysis_source, run_surya_batch

source = load_analysis_source("temp/Project Hail Mary")
result = run_surya_batch(
    source=source,
    screens=source.screens[:2],
    executable=Path("/home/mike/venvs/surya-0.17.1/bin/surya_ocr"),
    timeout_seconds=600,
)
raw = json.loads(result.raw_json)
references = dict(result.raw_references)
assert result.screens_processed == 2
assert {references[page.raw_evidence_ref] for page in result.pages} == set(raw)
print({
    "screens": result.screens_processed,
    "keys": list(raw),
    "raw_bytes": len(result.raw_json),
    "elapsed_seconds": result.elapsed_seconds,
    "returncode": result.returncode,
    "lines_per_screen": [len(page.lines) for page in result.pages],
})
PY
```

If that fails because of a real CLI/link/output/model incompatibility, report
the precise error before changing any contract. Do not copy/rename images or
weaken geometry validation to hide it. Once this qualification succeeds, update
Step 4's status. The optional 1/10/30 invocation comparison on the same 30 screens
is still a separate host-side measurement; no calibration subsystem was added.
