from __future__ import annotations

import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO


@dataclass(frozen=True)
class ReaderConfig:
    name: str
    content_selector: str
    next_button_name: str
    previous_button_name: str | None = None
    footer_selector: str | None = None
    default_url: str | None = None
    end_strategy: str = "none"
    end_min_progress_percent: int | None = None


def reader_config_from_values(values: dict, source: str) -> ReaderConfig:
    required = ("name", "content_selector", "next_button_name")
    missing = [key for key in required if not isinstance(values.get(key), str)]
    if missing:
        names = ", ".join(missing)
        raise ValueError(f"{source}: missing string setting(s): {names}")

    previous_button_name = values.get("previous_button_name")
    if previous_button_name is not None and not isinstance(previous_button_name, str):
        raise ValueError(f"{source}: previous_button_name must be a string or omitted")

    footer_selector = values.get("footer_selector")
    if footer_selector is not None and not isinstance(footer_selector, str):
        raise ValueError(f"{source}: footer_selector must be a string or omitted")

    default_url = values.get("default_url")
    if default_url is not None and not isinstance(default_url, str):
        raise ValueError(f"{source}: default_url must be a string or omitted")

    end_strategy = values.get("end_strategy", "none")
    if end_strategy not in {"none", "next_control_absent"}:
        raise ValueError(f"{source}: unsupported end_strategy: {end_strategy}")

    end_min_progress_percent = values.get("end_min_progress_percent")

    if end_min_progress_percent is not None:
        if (
            type(end_min_progress_percent) is not int
            or not 0 <= end_min_progress_percent <= 100
        ):
            raise ValueError(
                f"{source}: end_min_progress_percent must be "
                "an integer between 0 and 100 or omitted"
            )

    return ReaderConfig(
        name=values["name"],
        content_selector=values["content_selector"],
        next_button_name=values["next_button_name"],
        previous_button_name=previous_button_name,
        footer_selector=footer_selector,
        default_url=default_url,
        end_strategy=end_strategy,
        end_min_progress_percent=end_min_progress_percent,
    )


def load_reader_config_stream(stream: BinaryIO, source: str) -> ReaderConfig:
    return reader_config_from_values(tomllib.load(stream), source)


def load_reader_config(path: str | Path) -> ReaderConfig:
    path = Path(path)
    with path.open("rb") as stream:
        return load_reader_config_stream(stream, str(path))
