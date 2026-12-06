from pathlib import Path

from dzsrip.readers.config import ReaderConfig, load_reader_config


FIXTURES = Path(__file__).parent / "fixtures" / "synthetic_reader"


def test_synthetic_reader_config_loads():
    config = load_reader_config(FIXTURES / "synthetic.toml")

    assert config == ReaderConfig(
        name="synthetic",
        content_selector="#reader-content",
        next_button_name="Next",
        footer_selector="#position",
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
