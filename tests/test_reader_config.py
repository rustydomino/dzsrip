from pathlib import Path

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
