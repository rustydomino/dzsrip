from __future__ import annotations

import argparse
import sys

from dzsrip.readers.registry import (
    available_reader_names,
    load_named_reader_config,
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="dzsrip")
    subparsers = parser.add_subparsers(dest="command", required=True)

    readers = subparsers.add_parser("readers", help="inspect reader definitions")
    reader_commands = readers.add_subparsers(dest="reader_command", required=True)

    reader_commands.add_parser("list", help="list available readers")

    show = reader_commands.add_parser("show", help="show one reader definition")
    show.add_argument("name")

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

    return 2


if __name__ == "__main__":
    raise SystemExit(main())
