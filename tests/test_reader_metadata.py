import pytest

from dzsrip.capture.reader import (
    ReaderMetadata,
    parse_progress_percent,
)


@pytest.mark.parametrize(
    "text, expected",
    [
        ("Page 202 of 481 ● 42%", 42.0),
        ("Page ii of 481 ● 100%", 100.0),
        ("Page 479 of 481\u2002●\u2002100%", 100.0),
        ("98.5%", 98.5),
        ("98 %", 98.0),
        ("0%", 0.0),
        ("100%", 100.0),
        ("105%", None),
        ("100.1%", None),
        ("-5%", None),
        ("42% 98%", None),
        ("Location 1 of 23453", None),
        ("38-39 / 323", None),
        ("", None),
        (None, None),
    ],
)
def test_parse_progress_percent(text, expected):
    assert parse_progress_percent(text) == expected


def test_reader_metadata_defaults():
    metadata = ReaderMetadata()

    assert metadata.progress_percent is None
    assert metadata.raw == {}


def test_reader_metadata_raw_is_independent():
    first = ReaderMetadata()
    second = ReaderMetadata()

    assert first.raw is not second.raw
