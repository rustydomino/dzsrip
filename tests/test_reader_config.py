from pathlib import Path

import pytest

from dzsrip.readers.config import ReaderConfig, load_reader_config


FIXTURES = Path(__file__).parent / "fixtures" / "synthetic_reader"


def test_synthetic_reader_config_loads():
    config = load_reader_config(FIXTURES / "synthetic.toml")

    assert config == ReaderConfig(
        name="synthetic",
        content_selector="#reader-content",
        next_button_name="Next",
        previous_button_name="Previous",
        footer_selector="#position",
        end_strategy="next_control_absent",
    )


def test_kindle_config_contains_verified_selectors():
    config_path = (
        Path(__file__).parents[1]
        / "src"
        / "dzsrip"
        / "readers"
        / "configs"
        / "kindle.toml"
    )
    config = load_reader_config(config_path)

    assert config.name == "kindle"
    assert config.content_selector == "#kr-renderer"
    assert config.next_button_name == "Next page"
    assert config.previous_button_name == "Previous page"
    assert config.end_min_progress_percent == 100


def test_previous_button_name_is_optional(tmp_path: Path):
    config_path = tmp_path / "forward-only.toml"
    config_path.write_text(
        'name = "forward-only"\n'
        'content_selector = "#content"\n'
        'next_button_name = "Next"\n',
        encoding="utf-8",
    )

    config = load_reader_config(config_path)

    assert config.previous_button_name is None
    assert config.end_min_progress_percent is None

@pytest.mark.parametrize("threshold", [0, 98, 100])
def test_valid_end_min_progress_percent(
    tmp_path: Path, threshold: int
):
    config_path = tmp_path / "reader.toml"
    config_path.write_text(
        'name = "test"\n'
        'content_selector = "#content"\n'
        'next_button_name = "Next"\n'
        f'end_min_progress_percent = {threshold}\n',
        encoding="utf-8",
    )

    config = load_reader_config(config_path)

    assert config.end_min_progress_percent == threshold

@pytest.mark.parametrize(
    "value", ["-1", "101", "98.5", "true", '"98"']
)
def test_invalid_end_min_progress_percent(
    tmp_path: Path, value: str
):
    config_path = tmp_path / "reader.toml"
    config_path.write_text(
        'name = "test"\n'
        'content_selector = "#content"\n'
        'next_button_name = "Next"\n'
        f'end_min_progress_percent = {value}\n',
        encoding="utf-8",
    )

    with pytest.raises(
        ValueError, match="end_min_progress_percent"
    ):
        load_reader_config(config_path)
