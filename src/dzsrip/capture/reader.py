from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Protocol

from playwright.sync_api import Locator, Page

from dzsrip.readers.config import ReaderConfig

@dataclass(frozen=True)
class ReaderMetadata:
    progress_percent: float | None = None
    raw: dict[str, str] = field(default_factory=dict)


def parse_progress_percent(text: str | None) -> float | None:
    if not text:
        return None

    matches = re.findall(
        r"(?<![\w.,+-])([0-9]+(?:\.[0-9]+)?)\s*%",
        text,
    )

    if len(matches) != 1:
        return None

    percent = float(matches[0])

    if not 0 <= percent <= 100:
        return None

    return percent

class ReaderOperationUnavailable(RuntimeError):
    """The configured reader does not support a requested operation."""

class ReaderAdapter(Protocol):
    """The reader-specific operations required by the generic engine."""

    def content_locator(self) -> Locator: ...

    def request_next(self) -> None: ...

    def request_previous(self) -> None: ...

    def next_button_locator(self) -> Locator: ...

    def at_end(self) -> bool: ...

    def footer_text(self) -> str | None: ...

    def read_metadata(self) -> ReaderMetadata: ...

    def end_min_progress_percent(self) -> int | None: ...


class SelectorReaderAdapter:
    """Adapter driven by a validated reader TOML configuration."""

    def __init__(self, page: Page, config: ReaderConfig):
        self.page = page
        self.config = config
        self.content = page.locator(config.content_selector)
        self.next_button = page.get_by_role(
            "button",
            name=config.next_button_name,
            exact=True,
        )
        self.previous_button = (
            page.get_by_role(
                "button",
                name=config.previous_button_name,
                exact=True,
            )
            if config.previous_button_name
            else None
        )
        self.footer = (
            page.locator(config.footer_selector)
            if config.footer_selector
            else None
        )

    def content_locator(self) -> Locator:
        return self.content

    def request_next(self) -> None:
        self.next_button.click()

    def request_previous(self) -> None:
        if self.previous_button is None:
            raise ReaderOperationUnavailable(
                "reader does not define a Previous control"
            )
        self.previous_button.click()

    def next_button_locator(self) -> Locator:
        return self.next_button

    def at_end(self) -> bool:
        if self.config.end_strategy == "next_control_absent":
            return self.next_button.count() == 0
        return False

    def end_min_progress_percent(self) -> int | None:
        return self.config.end_min_progress_percent

    def footer_text(self) -> str | None:
        if self.footer is None:
            return None
        try:
            return self.footer.inner_text(timeout=1000).strip()
        except Exception:
            return None

    def read_metadata(self) -> ReaderMetadata:
        footer = self.footer_text()

        return ReaderMetadata(
            progress_percent=parse_progress_percent(footer),
            raw={"footer": footer} if footer is not None else {},
        )
