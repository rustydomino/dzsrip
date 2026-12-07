from __future__ import annotations

import argparse
import sys
from pathlib import Path

from dzsrip.readers.registry import (
    available_reader_names,
    load_named_reader_config,
)
from dzsrip.diagnostics.reader_diagnostic import run_diagnostic
from dzsrip.capture.live_test import run_capture_test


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

    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)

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

    return 2


if __name__ == "__main__":
    raise SystemExit(main())
