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

### Exit codes

- 0: validation passed, possibly with warnings.
- 1: validation failed.
- 2: invalid command-line arguments.

Validation establishes internal consistency within the
scope of the enabled checks. It does not establish that
an entire book was captured.

Reaching the end of a document does not establish that
capture began at the beginning.
