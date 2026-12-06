from __future__ import annotations

from typing import Protocol

from playwright.sync_api import Locator, Page

from dzsrip.readers.config import ReaderConfig


class ReaderAdapter(Protocol):
    """The reader-specific operations required by the generic engine."""

    def content_locator(self) -> Locator: ...

    def request_next(self) -> None: ...

    def next_button_locator(self) -> Locator: ...

    def at_end(self) -> bool: ...

    def footer_text(self) -> str | None: ...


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
        self.footer = (
            page.locator(config.footer_selector)
            if config.footer_selector
            else None
        )

    def content_locator(self) -> Locator:
        return self.content

    def request_next(self) -> None:
        self.next_button.click()

    def next_button_locator(self) -> Locator:
        return self.next_button

    def at_end(self) -> bool:
        if self.config.end_strategy == "next_control_absent":
            return self.next_button.count() == 0
        return False

    def footer_text(self) -> str | None:
        if self.footer is None:
            return None
        try:
            return self.footer.inner_text(timeout=1000).strip()
        except Exception:
            return None
