# dzsrip handoff — 2026-12-09 late evening (Pacific time)

## 1. Current checkpoint

User reports the working tree is **committed and clean**.

Latest confirmed targeted validator result:

- `python -m pytest tests/test_capture_validator.py -q --tb=short`
- **167 passed**

The full suite was last explicitly confirmed at **233 passed** immediately after Step 14 (session outcome reporting). Since then, 18 validator tests were added, so the expected full-suite total is likely **251**, but **the full suite has not been explicitly re-run/confirmed after the warning/timing work in this session**. Do not state 251 as confirmed until the user runs it.

The 401-screen reference capture was revalidated repeatedly during this session and remained valid. The latest reported real-run output was:

```json
{
  "valid": true,
  "run_status": "completed",
  "stop_reason": "end_of_document",
  "requested_count": 2000,
  "session_completed": true,
  "end_of_document_reached": true,
  "screens_saved": 401,
  "manifest_records": 401,
  "image_checks_enabled": true,
  "verification_checks_enabled": true,
  "timing": {
    "run_duration_seconds": 1014.294175,
    "capture_span_seconds": 996.000263,
    "inter_capture_count": 400,
    "inter_capture_min_seconds": 2.120462,
    "inter_capture_max_seconds": 11.48725,
    "inter_capture_mean_seconds": 2.4900006575,
    "inter_capture_median_seconds": 2.4770944999999998
  },
  "warnings": [],
  "errors": []
}
```

Latest real-run wall time was about **5.8 seconds**.

### Important next-session instruction

The user will upload a fresh source-tree ZIP in the next chat. **Treat that ZIP as authoritative. Inspect the actual source before suggesting edits.**

Do **not** continue blindly from any code snippet in this handoff. The current repository advanced through many manual edits after the source tree originally uploaded at the start of this session, and late in the session the assistant's “existing code should look like...” snippets began to drift from the user's actual file. That is why this handoff/new-chat reset is happening.

Manual edits with exact before/after context remain the preferred workflow.

---

## 2. Project goal and standing design decisions

Project goal remains a personal, offline-after-capture ebook archival pipeline:

`capture -> validation -> OCR/layout analysis -> reconstruction/recollation -> EPUB and optional archival export`

Current capture target is Kindle Cloud Reader; Kobo remains deferred.

General philosophy:

- Prefer fail-closed behavior for genuine integrity failures.
- Keep suspicious-but-not-invalid observations in `warnings`.
- Keep factual diagnostics/statistics separate from hard validity.
- Avoid guessing ebook semantics when reader behavior may legitimately vary.
- Validation should rely on evidence inside the capture directory rather than external services.

### Recovery/resumption remains DROPPED

The user explicitly abandoned recovery/resumption. Recapturing a failed run is cheap enough (~17 minutes for the 401-screen reference book), while cross-session pixel matching is brittle due to font, theme, layout, rendering, window geometry, etc.

Do not design stitching, interrupted-run merging, position recovery, or settings restoration.

### Beginning of book remains user-controlled

No automatic beginning-of-book detection. `Location 1 of xxxx` is common but not universal and does not define what the user considers the desired beginning.

No automated `book_complete` claim. Reaching end proves only that the run reached the end from where the user started.

### Window-size work remains low priority

Configurable/locked viewport geometry may be useful later, but is not a current priority.

---

## 3. Existing capture/verification baseline

Verified transition remains:

`A -> Next -> B1 -> Previous -> A' -> Next -> B2`

Accept B2 only when:

- A and A' are visually equivalent
- B1 and B2 are visually equivalent

Pixel equivalence policy remains:

- `different_pixels <= 10`
- `max_channel_delta <= 64`

Hashes identify encoded PNG bytes; decoded pixel equivalence is a separate property.

Fast mode still advances forward only.

End-of-document behavior remains:

- missing Next is only a candidate
- persistence + stable content + configured progress corroboration are required
- Kindle requires 100% progress, but 100% alone is insufficient
- `UnconfirmedEnd` stops rather than succeeds

Run directory remains:

- `run.json`
- `manifest.jsonl`
- `raw/`
- `content/`
- optional `diagnostics/`

---

## 4. Validator work completed before this session

The validator already checked:

- manifest readability / JSON structure
- sequential record indexing
- expected raw/content paths
- PNG readability / PNG format
- content SHA-256
- verification chain
- verification flags
- shared decoded-pixel equivalence policy
- recorded pixel-difference metric validity
- hash/metric consistency
- orphaned raw/content PNG detection
- per-directory image-dimension consistency
- recorded pixel totals vs content dimensions
- run status / stop reason vocabulary
- requested_count / screens_saved consistency

Reference capture before this session:

- 401 saved screens
- 400 verified transitions
- 800 pixel comparisons
- all 800 exact in the reference run
- 401 distinct saved content hashes

---

## 5. Step 12 completed: run timestamp validation

Implemented and committed during this session.

Run timestamps use strict UTC semantics.

Rules:

- `started_utc` required for all run statuses
- terminal statuses require `finished_utc`
- running status must not have `finished_utc`
- timestamps must parse as ISO datetimes
- timezone-less values are rejected
- non-zero UTC offsets such as `-08:00` are rejected
- UTC `+00:00` accepted
- `Z` accepted
- `finished_utc >= started_utc`
- equality is allowed
- no comparison to current wall clock, NTP, file mtimes, or any external “true time”

Design principle established:

> Timestamps are sequencing/interval evidence, not proof of real-world wall-clock truth.

A system clock can be consistently wrong and still yield internally useful timestamps. We care if time moves inconsistently, not whether the machine is synchronized to an external reference.

Focused validator tests after Step 12: **128 passed**.
Full suite at that point: **212 passed**.
Real 401-screen reference capture passed.

---

## 6. Step 13 completed: manifest capture timestamps

Implemented and committed during this session.

Each manifest record's `timestamp_utc` is now validated.

Rules:

- required on valid manifest records
- must parse
- must be UTC
- capture timestamps may be equal
- capture timestamps must not move backward
- captures must be `>= started_utc`
- for terminal runs captures must be `<= finished_utc`
- running runs have no finish upper bound
- if the run timestamp window itself is impossible (`finish < start`), report that root error and do not cascade bogus manifest-bound errors

Malformed/invalid run bounds skip dependent bound checks rather than generating nonsense secondary errors.

Focused validator tests after Step 13: **140 passed**.
Full suite: **224 passed**.
Real 401-screen reference capture passed in ~5.8 s.

---

## 7. Step 14 completed: session outcome reporting

Implemented and committed during this session.

The report now separates internal validity from how the capture session ended.

Added raw report fields:

- `stop_reason`
- `requested_count`

Added derived fields:

- `session_completed`
- `end_of_document_reached`

Semantics:

- valid `completed/requested_count_reached`
  - `session_completed = true`
  - `end_of_document_reached = false`
- valid `completed/end_of_document`
  - `session_completed = true`
  - `end_of_document_reached = true`
- valid running/stopped/interrupted/failed outcomes
  - both flags false
- malformed status/reason combinations
  - both flags `None`

Important: `valid` still means the recorded dataset/evidence is internally consistent. It does **not** mean “whole book captured.”

Focused validator tests after Step 14: **149 passed**.
Full suite: **233 passed**.
Real 401-screen capture reported:

- valid true
- completed/end_of_document
- requested_count 2000
- screens_saved 401
- session_completed true
- end_of_document_reached true

---

## 8. Warning channel and reader-metadata diagnostics completed

### Warning channel

Added a top-level:

```json
"warnings": []
```

Warnings do not affect `valid`.

Hard integrity problems remain in `errors`.

### Progress reversal warning

Reader metadata `progress_percent` is used when available.

Policy:

- no metadata -> silent
- missing `progress_percent` -> silent
- `progress_percent: null` -> silent
- valid numeric value in 0..100 -> use it
- progress may remain equal
- progress moving backward -> warning
- missing observations do not erase the last usable observation

Example:

`10 -> missing -> 9`

warns against the last usable 10.

This is intentionally Kobo-friendly because Kobo may not expose progress unless the user activates that UI.

### Malformed-present progress warning

If `progress_percent` is explicitly present but malformed, warn:

Examples:

- `"42"` -> warning
- `True` -> warning
- `-1` -> warning
- `101` -> warning

Missing and explicit null remain silent.

### Duplicate content-hash warning

The validator tracks the first occurrence of each string `content_sha256`.

If the same hash appears again, warn:

```text
capture 3: content_sha256 duplicates capture 1
```

Both adjacent and non-adjacent duplicates warn.

If a page repeats more than twice, later repeats point back to the first occurrence.

This is a warning, not an error, because legitimate ebooks may contain repeated/blank/duplicated pages.

The 401-screen reference capture produced:

```json
"warnings": []
```

as expected because all 401 saved content hashes are distinct.

Focused validator tests after:
- progress warning work: 153 passed
- duplicate warning work: 157 passed
- malformed-present progress warning work: 163 passed

These warning changes were committed in small units.

---

## 9. Timing statistics completed and committed

The validator now reports factual timing diagnostics.

Top-level report contains:

```json
"timing": {
  "run_duration_seconds": ...,
  "capture_span_seconds": ...,
  "inter_capture_count": ...,
  "inter_capture_min_seconds": ...,
  "inter_capture_max_seconds": ...,
  "inter_capture_mean_seconds": ...,
  "inter_capture_median_seconds": ...
}
```

### Definitions

`run_duration_seconds`

- terminal run only
- `finished_utc - started_utc`
- running run -> `None`

`capture_span_seconds`

- last successfully parsed manifest capture timestamp minus first
- one capture -> `0.0`
- empty run -> `None`
- only computed if all manifest timestamps parsed and timestamp count matches record count
- not manufactured from a partial subset of valid timestamps
- not computed when ordering is broken

Inter-capture stats use the gaps between consecutive saved captures:

- count
- minimum
- maximum
- arithmetic mean via `statistics.fmean`
- median via `statistics.median`

One-screen/empty cases:

- interval count = 0
- min/max/mean/median = `None`

No threshold-based “slow capture” warnings were added. The statistics are descriptive only.

### Reference-run timing

Latest real reference output:

```json
"timing": {
  "run_duration_seconds": 1014.294175,
  "capture_span_seconds": 996.000263,
  "inter_capture_count": 400,
  "inter_capture_min_seconds": 2.120462,
  "inter_capture_max_seconds": 11.48725,
  "inter_capture_mean_seconds": 2.4900006575,
  "inter_capture_median_seconds": 2.4770944999999998
}
```

This is sensible:

- 401 captures -> 400 intervals
- mean and median are close (~2.49 s)
- max ~11.5 s is interesting diagnostic data, but **not automatically suspicious**
- run duration exceeds capture span by ~18.3 s, representing startup/manual positioning/other non-capture time

Latest focused validator result after timing/inter-capture work: **167 passed**.

---

## 10. Current report shape

The report currently includes at least:

```json
{
  "valid": true,
  "run_status": "...",
  "stop_reason": "...",
  "requested_count": 0,
  "session_completed": true,
  "end_of_document_reached": false,
  "screens_saved": 0,
  "manifest_records": 0,
  "image_checks_enabled": false,
  "verification_checks_enabled": false,
  "timing": {
    "run_duration_seconds": null,
    "capture_span_seconds": null,
    "inter_capture_count": 0,
    "inter_capture_min_seconds": null,
    "inter_capture_max_seconds": null,
    "inter_capture_mean_seconds": null,
    "inter_capture_median_seconds": null
  },
  "warnings": [],
  "errors": []
}
```

Exact current source is authoritative; inspect fresh ZIP before relying on this schematic shape.

---

## 11. Next task: verification summary statistics

This was about to begin when the user decided to hand off because assistant snippets were drifting from current code.

**No Step 17 verification-summary code should be assumed implemented.**

The proposed goal is purely factual reporting of the recorded round-trip pixel comparisons, for example:

- number of recorded pixel comparisons
- exact comparisons (`different_pixels == 0`)
- comparisons accepted within tolerance but nonzero
- worst observed `different_pixels`
- worst observed `max_channel_delta`

Potential reference-run expected values:

- 400 round-trip transitions
- 2 comparisons per transition
- 800 comparisons total
- 800 exact
- 0 tolerated-but-nonzero
- worst different pixels = 0
- worst channel delta = 0

### Important implementation note

The assistant had started proposing a refactor where:

- `_check_pixel_difference()` would return `PixelDifference | None`
- `_check_verification()` would return `list[PixelDifference]`
- `validate_manifest()` would collect those already-parsed metrics

But **do not copy that proposal blindly**. It was not implemented/confirmed, and the current source may differ from the stale snippet. Inspect fresh `validator.py` first and choose the cleanest implementation against the actual code.

The intent is good: reuse already-parsed metrics rather than reparsing verification objects solely for statistics.

No new validation semantics should be introduced here. Stats are descriptive.

---

## 12. After verification statistics: remaining validator roadmap

The validator is in the finishing phase.

Estimated status at handoff:

- core integrity validator: ~90% done
- user-facing validator tool overall: ~75–85% done

Remaining meaningful chunks:

### A. Verification summary statistics

See Section 11.

### B. Report/schema cleanup

Do a sanity pass over:

- field naming
- errors vs warnings vs factual statistics
- timing shape
- verification-stat shape
- outcome fields
- behavior when prerequisite data is malformed/missing
- stable/minimal JSON suitable for sharing without book text/images

Avoid overengineering a formal versioned schema unless useful.

### C. CLI integration

Proposed command:

```bash
dzsrip validate <run-dir>
```

Decide:

- default checks
- exit status
- human-readable vs JSON output
- whether full image checks are default
- how verified-mode checking is selected

A likely prerequisite is capture provenance.

### D. Capture-mode / provenance recording

Current `run.json` may not record enough information for a CLI to safely infer whether verification checks should be required.

Consider recording:

- capture mode (`fast` / `verified`)
- reader/adapter identifier
- possibly config/version provenance

Keep this compact and factual.

---

## 13. Things intentionally NOT worth pursuing now

Do not burn time on speculative heuristics unless real data demonstrates need:

- Kindle/Kobo printed-page jump rules
- location-number heuristics
- arbitrary “large progress jump” thresholds
- arbitrary “capture took too long” thresholds
- book-completeness inference
- beginning-of-book inference
- recovery/resumption
- exotic symlink/untrusted-filesystem hardening for this personal-use tool

Printed pages can legitimately repeat or skip because ebook pagination/front matter/columns are reader-specific.

Missing progress values are explicitly acceptable.

Warnings should remain conservative and reader-generic.

---

## 14. Recommended next-session startup

User should open a fresh chat and upload:

1. this handoff
2. the freshly committed source-tree ZIP

Then:

1. inspect the actual current tree before proposing any edit
2. confirm `git log`/tests if useful
3. treat fresh source as authoritative
4. continue with verification summary statistics
5. use small manual edits with exact current-file context
6. run the focused validator suite after each small step

Suggested baseline commands:

```bash
python -m pytest tests/test_capture_validator.py -q --tb=short
python -m pytest -q
git diff --check
git status --short
git log -5 --oneline
```

Known confirmed focused checkpoint:

```text
167 passed
```

Do not claim the post-Step-14 full-suite total until rerun. Expected arithmetic total is 251, but this is not confirmed.

---

## 15. Suggested opening message for next chat

> Here is tonight's handoff and the freshly committed dzsrip source tree. Treat the ZIP as authoritative and inspect it before suggesting edits. Current confirmed focused validator checkpoint: 167 passed; working tree was committed and clean. Steps 12-14 are complete (run timestamps, manifest timestamps, session outcome reporting). Warning support is in place for progress reversals, malformed-present progress values, and duplicate content hashes. Timing stats are implemented, including run duration, capture span, and min/max/mean/median inter-capture gaps. The 401-screen reference run remains valid with no warnings/errors and ~5.8 s validator runtime. Next task is factual verification-summary statistics; no Step 17 implementation should be assumed from the prior chat. Continue with small manual edits and exact current-source context.
