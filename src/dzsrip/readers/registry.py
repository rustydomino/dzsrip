from __future__ import annotations

from importlib.resources import files
from pathlib import Path

from .config import ReaderConfig, load_reader_config, load_reader_config_stream


def _validate_name(name: str) -> None:
    if not name or "/" in name or "\\" in name or not name.endswith(('.toml',)) and not name.replace("-", "").replace("_", "").isalnum():
        raise ValueError(f"invalid reader name: {name!r}")


def available_reader_names(config_dir: str | Path | None = None) -> list[str]:
    """Return reader names from the custom or packaged configuration directory."""
    directory = (
        Path(config_dir)
        if config_dir is not None
        else files("dzsrip.readers").joinpath("configs")
    )
    return sorted(
        path.name.removesuffix(".toml")
        for path in directory.iterdir()
        if path.name.endswith(".toml")
    )


def load_named_reader_config(
    name: str,
    config_dir: str | Path | None = None,
) -> ReaderConfig:
    """Load a reader definition by name from custom or packaged configs."""
    _validate_name(name)
    filename = name if name.endswith(".toml") else f"{name}.toml"

    if config_dir is not None:
        path = Path(config_dir) / filename
        if not path.is_file():
            names = ", ".join(available_reader_names(config_dir)) or "none"
            raise FileNotFoundError(
                f"reader config not found: {path}; available: {names}"
            )
        return load_reader_config(path)

    resource = files("dzsrip.readers").joinpath("configs", filename)
    if not resource.is_file():
        names = ", ".join(available_reader_names()) or "none"
        raise FileNotFoundError(
            f"packaged reader config not found: {filename}; available: {names}"
        )
    with resource.open("rb") as stream:
        return load_reader_config_stream(stream, str(resource))
