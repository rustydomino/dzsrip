from pathlib import Path

import pytest

from dzsrip.readers.registry import (
    available_reader_names,
    load_named_reader_config,
)


def test_packaged_registry_discovers_kindle():
    assert "kindle" in available_reader_names()
    config = load_named_reader_config("kindle")
    assert config.name == "kindle"


def test_custom_registry_directory(tmp_path: Path):
    (tmp_path / "library.toml").write_text(
        'name = "library"\n'
        'content_selector = "#book"\n'
        'next_button_name = "Continue"\n',
        encoding="utf-8",
    )

    assert available_reader_names(tmp_path) == ["library"]
    config = load_named_reader_config("library", tmp_path)
    assert config.next_button_name == "Continue"


def test_missing_reader_names_are_explained():
    with pytest.raises(FileNotFoundError, match="kindle"):
        load_named_reader_config("does-not-exist")
