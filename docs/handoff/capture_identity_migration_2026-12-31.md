# One-time reference capture migration — 2026-12-31

Status: migration completed and validated. The user supplied `temp/Project Hail Mary`, whose
status records 677 screens, completed/end-of-document and verified mode. The
original handoff described a historical 401-screen reference; the supplied run
is the explicit migration target. `/temp/` is already ignored by Git.

## Completed migration

- Assigned run ID: `f5f416e3-c01c-4625-b612-e7375e9e15da`.
- Original status backup: `temp/Project Hail Mary/run.json.before-run-id`.
- Pre-change and strict post-change validation passed, with image/hash checks
  and verification checks enabled.
- All 677 screens loaded through `AnalysisSource` with the same run ID.
- All 1,352 comparisons were exact; tolerated/outside-tolerance counts and both
  maximum difference metrics were zero before and after migration.
- Manifest bytes and image file sizes/mtimes were unchanged. Existing content
  hashes validated; no manifest, image, path or stored hash was rewritten.
- All pre-existing `run.json` field values were preserved. The status backup is
  retained for review.
- A second invocation validated the migrated run and preserved its existing UUID
  without rewriting status. The temporary migration script was then removed;
  the procedure below remains as documentation only.

Implementation checks: 265 focused tests passed; the full suite had 315 passes
and 25 Chromium setup errors caused by the execution sandbox. A targeted browser
retry confirmed `sandbox_host_linux.cc:41`, `shutdown: Operation not permitted`.
The elevated full-suite request was interrupted before completion.

## One-time procedure retained for review

The Step 1.5 validator intentionally rejects runs without `run_id`. Do not
recapture, rename images, change the manifest, or regenerate image hashes to
address this. The following is a one-time procedure for the known verified
677-screen run supplied by the user, not an application command or a bulk migration tool.

From the repository root, save the Python block below to a temporary file
outside the repository, such as `/tmp/dzsrip-reference-id.py`, and invoke it with
the exact run directory (the directory containing `run.json`):

```bash
PLAYWRIGHT_BROWSERS_PATH="$PWD/.playwright-browsers" \
  .venv/bin/python /tmp/dzsrip-reference-id.py 'temp/Project Hail Mary'
```

The script obtains the pre-change validator from commit `d5fedf7` without
changing the checkout. It backs up the original status, validates before adding
the ID, updates only `run.json` atomically, then runs strict validation and
analysis loading. It compares the manifest bytes, recorded content hashes and
image file sizes/mtimes before and after. Ordinary validation checks source image
hashes; the migration itself never writes an image or recalculates stored hashes.
This verified reference receives explicit round-trip checks if automatic checking
is disabled because its capture-mode metadata is absent.

```python
import json
import subprocess
import sys
import types
from pathlib import Path
from uuid import UUID, uuid4

from dzsrip.analysis import load_analysis_source
from dzsrip.capture.validator import validate_manifest


def require_reference(validator, run_dir):
    report = validator(run_dir, check_images=True, check_verification=None)
    if not report["verification_checks_enabled"]:
        report = validator(run_dir, check_images=True, check_verification=True)
    if not report["valid"]:
        raise SystemExit("Reference validation failed: " + "; ".join(report["errors"]))
    if report["session_completed"] is not True or report["screens_saved"] != 677:
        raise SystemExit("Expected the completed 677-screen capture supplied by the user")
    return report


def image_state(run_dir):
    return {
        str(path.relative_to(run_dir)): (path.stat().st_size, path.stat().st_mtime_ns)
        for directory in ("raw", "content")
        for path in (run_dir / directory).glob("*.png")
    }


def main():
    run_dir = Path(sys.argv[1]).resolve(strict=True)
    status_path = run_dir / "run.json"
    original = status_path.read_bytes()
    run = json.loads(original)
    if not isinstance(run, dict):
        raise SystemExit("run.json must contain an object")

    if "run_id" in run:
        value = run["run_id"]
        try:
            parsed = UUID(value) if isinstance(value, str) else None
        except ValueError:
            parsed = None
        if parsed is None or parsed.version != 4 or str(parsed) != value:
            raise SystemExit("Existing run_id is invalid; refusing to rewrite it")
        require_reference(validate_manifest, run_dir)
        source = load_analysis_source(run_dir)
        if source.run_id != value:
            raise SystemExit("Analysis identity differs from the stored UUID")
        print("Already migrated; existing run_id preserved:", value)
        return

    legacy_code = subprocess.check_output([
        "git", "show", "d5fedf7:src/dzsrip/capture/validator.py",
    ], text=True)
    legacy = types.ModuleType("dzsrip.capture._pre_identity_validator")
    legacy.__package__ = "dzsrip.capture"
    exec(compile(legacy_code, "pre-identity-validator", "exec"), legacy.__dict__)

    backup = run_dir / "run.json.before-run-id"
    with backup.open("xb") as stream:
        stream.write(original)
    print("Original status backed up:", backup)
    before = require_reference(legacy.validate_manifest, run_dir)
    manifest_path = run_dir / "manifest.jsonl"
    manifest_before = manifest_path.read_bytes()
    images_before = image_state(run_dir)
    if status_path.read_bytes() != original:
        raise SystemExit("run.json changed during validation; aborting")

    run["run_id"] = str(uuid4())
    temporary = run_dir / "run.json.tmp"
    with temporary.open("x", encoding="utf-8") as stream:
        stream.write(json.dumps(run, indent=2) + "\n")
    temporary.replace(status_path)

    after = require_reference(validate_manifest, run_dir)
    source = load_analysis_source(run_dir)
    if source.run_id != run["run_id"] or after["run_id"] != run["run_id"]:
        raise SystemExit("Stored, validated and loaded run IDs differ")
    if manifest_path.read_bytes() != manifest_before or image_state(run_dir) != images_before:
        raise SystemExit("Capture evidence changed; investigate using the backup")
    if before["verification"] != after["verification"]:
        raise SystemExit("Verification statistics changed; investigate using the backup")
    updated = json.loads(status_path.read_bytes())
    del updated["run_id"]
    if updated != json.loads(original):
        raise SystemExit("An existing run-status field changed")
    print("Migrated and validated:", source.run_id)
    print("Screens:", len(source.screens), "Verification:", after["verification"])
    print("Manifest and image file state unchanged; existing content hashes validated.")
    print("Retain the original status backup until the result is reviewed.")


if __name__ == "__main__":
    main()
```

If pre-validation fails, stop; the original `run.json` remains unchanged. If
post-validation fails, retain the original backup and report the failure rather
than generating another UUID or automatically repairing other evidence. A
pre-existing backup or temporary status file also causes an explicit failure;
inspect it before any retry. Running the procedure on an already valid migrated
run preserves its UUID and performs validation without rewriting status.

After successful review, delete the temporary script. Keep the original backup
until migration acceptance is confirmed. Do not commit the reference capture or
add a permanent migration CLI. Record the actual run ID and validation outcome
when the real migration has been performed.
