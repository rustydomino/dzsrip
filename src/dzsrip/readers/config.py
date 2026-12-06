from __future__ import annotations

import tomllib
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class ReaderConfig:
    name: str
    content_selector: str
    next_button_name: str
    footer_selector: str | None = None


def load_reader_config(path: str | Path) -> ReaderConfig:
    path = Path(path)
    with path.open("rb") as stream:
        values = tomllib.load(stream)

    required = ("name", "content_selector", "next_button_name")
    missing = [key for key in required if not isinstance(values.get(key), str)]
    if missing:
        names = ", ".join(missing)
        raise ValueError(f"{path}: missing string setting(s): {names}")

    footer_selector = values.get("footer_selector")
    if footer_selector is not None and not isinstance(footer_selector, str):
        raise ValueError(f"{path}: footer_selector must be a string or omitted")

    return ReaderConfig(
        name=values["name"],
        content_selector=values["content_selector"],
        next_button_name=values["next_button_name"],
        footer_selector=footer_selector,
    )
