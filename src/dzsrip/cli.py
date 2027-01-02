from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

from dzsrip.readers.registry import (
    available_reader_names,
    load_named_reader_config,
)
from dzsrip.diagnostics.reader_diagnostic import run_diagnostic
from dzsrip.capture.live_test import run_capture_test
from dzsrip.capture.validator import validate_manifest
from dzsrip.analysis import (
    compress_indices, inspect_ocr_artifacts, load_analysis_source, plan_ocr, run_ocr,
)
from dzsrip.analysis.ocr_workflow import validate_timeout
from dzsrip.analysis.surya_environment import detect_surya_version, resolve_surya_executable


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="dzsrip")
    subparsers = parser.add_subparsers(dest="command", required=True)

    readers = subparsers.add_parser("readers", help="inspect reader definitions")
    reader_commands = readers.add_subparsers(dest="reader_command", required=True)

    reader_commands.add_parser("list", help="list available readers")

    show = reader_commands.add_parser("show", help="show one reader definition")
    show.add_argument("name")

    diagnostic = subparsers.add_parser(
        "diagnostic", help="inspect a live reader interactively"
    )
    diagnostic.add_argument("--reader", required=True)
    diagnostic.add_argument("--url")
    diagnostic.add_argument("--user-data-dir", default="user-data")
    diagnostic.add_argument("--output-dir", type=Path, default=Path("diagnostics"))
    diagnostic.add_argument("--settle-ms", type=int, default=1000)
    diagnostic.add_argument("--click-timeout-ms", type=int, default=3000)

    capture_test = subparsers.add_parser(
        "capture-test", help="capture one screen and verify one advance"
    )
    capture_test.add_argument("--reader", required=True)
    capture_test.add_argument(
        "--count",
        type=int,
        default=2,
        help="number of screens to save, including the initial screen",
    )
    capture_test.add_argument("--url")
    capture_test.add_argument("--user-data-dir", default="user-data")
    capture_test.add_argument("--output-dir", type=Path, default=Path("capture-test"))
    capture_test.add_argument("--timeout-ms", type=int, default=5000)
    capture_test.add_argument("--sample-interval-ms", type=int, default=200)
    capture_test.add_argument("--stable-samples", type=int, default=3)
    capture_test.add_argument(
        "--mode",
        choices=("fast", "verified"),
        default="fast",
        help="capture mode: forward-only fast mode or round-trip verified mode",
    )

    validate = subparsers.add_parser(
        "validate",
        help="validate a saved capture run",
    )
    validate.add_argument(
        "run_dir",
        type=Path,
        help="capture run directory",
    )
    validate.add_argument(
        "--json",
        action="store_true",
        help="output the validation report as JSON",
    )
    validate.add_argument(
        "--check-verification",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="override automatic round-trip verification selection",
    )

    ocr = subparsers.add_parser("ocr", help="fill missing OCR artifacts or explicitly replace selected artifacts")
    ocr.add_argument("capture", type=Path)
    ocr.add_argument("--range", dest="ranges", help="inclusive capture indices, e.g. 100,105,110-120")
    ocr.add_argument("--replace", action="store_true")
    ocr.add_argument("--batch-size", type=int, default=10)
    ocr.add_argument("--timeout", type=float, default=120)
    ocr.add_argument("--surya-executable")
    ocr.add_argument("--dry-run", action="store_true")
    ocr.add_argument("--json", action="store_true")
    status = subparsers.add_parser("ocr-status", help="inspect OCR artifacts without running OCR")
    status.add_argument("capture", type=Path)
    status.add_argument("--json", action="store_true")
    return parser


def _ocr_progress(event: dict) -> None:
    kind = event["event"]
    indices = compress_indices(event.get("capture_indices", ()))
    eta = event["eta_seconds"]
    progress = (
        f"saved {event['newly_saved']}/{event['total_work']} ({event['percent']:.1f}%); "
        f"ETA ~{eta:.1f}s" if eta is not None else
        f"saved {event['newly_saved']}/{event['total_work']} ({event['percent']:.1f}%); ETA unknown"
    )
    if kind == "batch_start":
        message = f"Batch {event['batch']} starting; captures {indices}; {progress}"
    elif kind == "batch_complete":
        message = (f"Batch {event['batch']} complete; captures {indices}; "
                   f"{event['batch_elapsed_seconds']:.2f}s, {event['seconds_per_screen']:.2f}s/screen; {progress}")
    elif kind == "saved":
        message = f"Saved capture {indices}; {progress}"
    else:
        message = f"OCR starting; {event.get('batches', 0)} batches; {progress}"
    print(message, file=sys.stderr, flush=True)


def _print_ocr_result(report: dict, json_mode: bool) -> None:
    if json_mode:
        print(json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False))
        return
    label = "OCR status" if report["command"] == "ocr-status" else "OCR"
    print(f"{label}: {report['outcome']}")
    counts = report.get("counts", {})
    if report["command"] == "ocr-status" and "total" in counts:
        print(f"Screens: {counts['total']}; valid: {counts['valid']}; missing: {counts['missing']}; invalid: {counts['invalid']}")
        print(f"Missing ranges: {report['missing_ranges'] or 'none'}")
    elif "selected" in counts:
        print(f"Selected: {counts['selected']}; previously valid: {counts['previously_valid']}; skipped: {counts['skipped_valid']}")
        if report.get("dry_run"):
            print(f"Planned OCR work: {counts['work']}; planned replacements: {counts['planned_replacements']}; "
                  f"selected invalid: {counts['invalid']}")
        else:
            print(f"Newly saved: {counts.get('newly_saved', 0)}; replaced: {counts.get('replaced', 0)}; "
                  f"invalid unresolved: {counts.get('unresolved_invalid', counts['invalid'])}")
        print(f"Batches attempted/completed: {report.get('batches_attempted', 0)}/{report.get('batches_completed', 0)}; "
              f"elapsed: {report.get('elapsed_seconds', 0):.2f}s")
    for invalid in report.get("invalid_reasons", []):
        if invalid["capture_index"] in report.get("unresolved_invalid_indices", report.get("invalid_indices", [])):
            print(f"Invalid capture {invalid['capture_index']}: {invalid['reason']}")
    for failure in report.get("failures", []):
        print(f"{failure['phase']}: captures {failure['capture_indices']}: {failure['reason']}")
        for field in ("stdout_tail", "stderr_tail"):
            if failure.get(field):
                print(f"{field}: {failure[field]}", file=sys.stderr, flush=True)


def _ocr_command(args) -> int:
    started = time.perf_counter()
    plan = None
    settings = None
    try:
        if args.command == "ocr":
            timeout = validate_timeout(args.timeout)
            if args.batch_size <= 0:
                raise ValueError("batch-size must be positive")
        print(f"Inspecting capture read-only: {args.capture}", file=sys.stderr, flush=True)
        source = load_analysis_source(args.capture)
        inventory = inspect_ocr_artifacts(source)
        if args.command == "ocr-status":
            report = {
                "command": "ocr-status", "run_id": source.run_id,
                "outcome": "incomplete" if inventory.missing or inventory.invalid else "complete",
                "exit_code": 0,
                "counts": {"total": len(source.screens), "valid": len(inventory.valid),
                           "missing": len(inventory.missing), "invalid": len(inventory.invalid)},
                "valid_indices": list(inventory.valid), "missing_indices": list(inventory.missing),
                "invalid_indices": [i for i, _ in inventory.invalid],
                "invalid_reasons": [{"capture_index": i, "reason": reason} for i, reason in inventory.invalid],
                "missing_ranges": compress_indices(inventory.missing),
                "elapsed_seconds": time.perf_counter() - started,
            }
        else:
            plan = plan_ocr(source, inventory, ranges=args.ranges, replace=args.replace, batch_size=args.batch_size)
            report = plan.report()
            settings = {"batch_size": args.batch_size, "timeout_seconds": timeout,
                        "surya_executable": args.surya_executable if args.surya_executable is not None else os.environ.get("DZSRIP_SURYA_EXECUTABLE", "surya_ocr"),
                        "executable_resolved": False, "engine_version": None}
            counts = report["counts"]
            print(f"Settings: batch size={plan.batch_size}, timeout={timeout:g}s per invocation, "
                  f"Surya={settings['surya_executable']} (lookup deferred until execution)",
                  file=sys.stderr, flush=True)
            print(
                f"Selected {counts['selected']}: valid={counts['previously_valid']}, "
                f"missing={counts['missing']}, invalid={counts['invalid']}; work={counts['work']}, "
                f"batch size={plan.batch_size}, planned batches={len(plan.batches)}",
                file=sys.stderr, flush=True,
            )
            if args.dry_run:
                for number, batch in enumerate(plan.batches, start=1):
                    print(f"Planned batch {number}: captures {compress_indices(s.capture_index for s in batch)}",
                          file=sys.stderr, flush=True)
                report.update(
                    command="ocr", outcome="planned", exit_code=0, dry_run=True, settings=settings,
                    saved_indices=[], replaced_indices=[], unresolved_invalid_indices=report["invalid_indices"],
                    batches_attempted=0, batches_completed=0, failures=[], elapsed_seconds=time.perf_counter() - started,
                )
                report["counts"].update(newly_saved=0, replaced=0, unresolved_invalid=len(plan.invalid))
            else:
                executable = version = None
                if plan.work:
                    executable = resolve_surya_executable(args.surya_executable)
                    print("Inspecting selected Surya environment version", file=sys.stderr, flush=True)
                    version = detect_surya_version(executable)
                    settings.update(surya_executable=str(executable), executable_resolved=True, engine_version=version)
                    print(f"Using Surya {version}: {executable}", file=sys.stderr, flush=True)
                result = run_ocr(source, plan, executable=executable, engine_version=version,
                                 timeout_seconds=timeout, on_progress=_ocr_progress)
                report = result.report()
                report.update(command="ocr", dry_run=False, settings=settings)
    except (ValueError, OSError, KeyboardInterrupt) as error:
        interrupted = isinstance(error, KeyboardInterrupt)
        report = plan.report() if plan else {}
        report.update(
            command=args.command, outcome="interrupted" if interrupted else "failed",
            exit_code=130 if interrupted else 2, elapsed_seconds=time.perf_counter() - started,
            failures=[{"capture_indices": [], "phase": "setup/inspection", "reason": "Interrupted by user" if interrupted else str(error)[:1500]}],
        )
        if plan is not None:
            report.update(saved_indices=[], replaced_indices=[], unresolved_invalid_indices=report["invalid_indices"],
                          batches_attempted=0, batches_completed=0, dry_run=args.dry_run)
            report["counts"].update(newly_saved=0, replaced=0, unresolved_invalid=len(plan.invalid))
        if settings is not None:
            report["settings"] = settings
    _print_ocr_result(report, args.json)
    return report["exit_code"]

def _format_seconds(value: object) -> str:
    if value is None:
        return "None"
    return f"{float(value):.1f}"


def _print_validation_report(report: dict) -> None:
    print(f"Validation: {'PASS' if report['valid'] else 'FAIL'}")
    print(f"Run status: {report['run_status']}")
    print(f"Stop reason: {report['stop_reason']}")
    print(f"Reader: {report['reader'] or 'unknown'}")
    print(f"Capture mode: {report['capture_mode'] or 'unknown'}")
    print(f"Requested screens: {report['requested_count']}")
    print(f"Screens saved: {report['screens_saved']}")
    print(f"Manifest records: {report['manifest_records']}")
    print(f"Session completed: {report.get('session_completed')}")
    print(
        "End of document reached: "
        f"{report.get('end_of_document_reached')}"
    )

    print(
        "Image checks: "
        + ("enabled" if report["image_checks_enabled"] else "disabled")
    )
    print(
        "Verification checks: "
        + ("enabled" if report["verification_checks_enabled"] else "disabled")
    )

    timing = report.get("timing")
    if timing is not None:
        print()
        print("Timing:")
        print(
            "  Run duration seconds: "
            f"{_format_seconds(timing.get('run_duration_seconds'))}"
        )
        print(
            "  Capture span seconds: "
            f"{_format_seconds(timing.get('capture_span_seconds'))}"
        )
        print(f"  Inter-capture count: {timing.get('inter_capture_count')}")
        print(
            "  Inter-capture min seconds: "
            f"{_format_seconds(timing.get('inter_capture_min_seconds'))}"
        )
        print(
            "  Inter-capture max seconds: "
            f"{_format_seconds(timing.get('inter_capture_max_seconds'))}"
        )
        print(
            "  Inter-capture mean seconds: "
            f"{_format_seconds(timing.get('inter_capture_mean_seconds'))}"
        )
        print(
            "  Inter-capture median seconds: "
            f"{_format_seconds(timing.get('inter_capture_median_seconds'))}"
        )

    verification = report["verification"]

    if verification is not None:
        print()
        print("Verification summary:")
        print(f"  Comparisons: {verification['comparison_count']}")
        print(f"  Exact: {verification['exact_count']}")
        print(f"  Within tolerance: {verification['within_tolerance_count']}")
        print(f"  Outside tolerance: {verification['outside_tolerance_count']}")
        print(f"  Max different pixels: {verification['max_different_pixels']}")
        print(f"  Max channel delta: {verification['max_channel_delta']}")

    print()
    print(f"Warnings: {len(report['warnings'])}")
    for warning in report["warnings"]:
        print(f"  - {warning}")

    print(f"Errors: {len(report['errors'])}")
    for error in report["errors"]:
        print(f"  - {error}")

def main(argv: list[str] | None = None) -> int:
    arguments = list(sys.argv[1:] if argv is None else argv)
    try:
        args = build_parser().parse_args(arguments)
    except SystemExit as error:
        if error.code == 2 and arguments[:1] in (["ocr"], ["ocr-status"]):
            if "--json" in arguments:
                _print_ocr_result({
                    "command": arguments[0], "outcome": "failed", "exit_code": 2,
                    "failures": [{"capture_indices": [], "phase": "arguments", "reason": "Invalid command-line arguments; see stderr"}],
                }, True)
            return 2
        raise

    if args.command in ("ocr", "ocr-status"):
        return _ocr_command(args)

    if args.command == "readers" and args.reader_command == "list":
        for name in available_reader_names():
            print(name)
        return 0

    if args.command == "readers" and args.reader_command == "show":
        try:
            config = load_named_reader_config(args.name)
        except (FileNotFoundError, ValueError) as error:
            print(f"error: {error}", file=sys.stderr)
            return 2

        print(f"name: {config.name}")
        print(f"content_selector: {config.content_selector}")
        print(f"next_button_name: {config.next_button_name}")
        print(f"footer_selector: {config.footer_selector or '<none>'}")
        return 0

    if args.command == "diagnostic":
        try:
            config = load_named_reader_config(args.reader)
            run_diagnostic(
                config,
                url=args.url,
                user_data_dir=args.user_data_dir,
                output_dir=args.output_dir,
                settle_ms=args.settle_ms,
                click_timeout_ms=args.click_timeout_ms,
            )
        except (FileNotFoundError, ValueError) as error:
            print(f"error: {error}", file=sys.stderr)
            return 2
        return 0

    if args.command == "capture-test":
        try:
            config = load_named_reader_config(args.reader)
            success = run_capture_test(
                config,
                count=args.count,
                url=args.url,
                user_data_dir=args.user_data_dir,
                output_dir=args.output_dir,
                timeout_ms=args.timeout_ms,
                sample_interval_ms=args.sample_interval_ms,
                stable_samples=args.stable_samples,
                mode=args.mode,
            )
        except (FileNotFoundError, ValueError) as error:
            print(f"error: {error}", file=sys.stderr)
            return 2
        return 0 if success else 1

    if args.command == "validate":
        report = validate_manifest(
            args.run_dir,
            check_images=True,
            check_verification=args.check_verification,
        )

        if args.json:
            print(json.dumps(report, indent=2))
        else:
            _print_validation_report(report)

        return 0 if report["valid"] else 1

    return 2


if __name__ == "__main__":
    raise SystemExit(main())
