from __future__ import annotations

from typing import Protocol

from playwright.sync_api import Locator, Page


class ReaderAdapter(Protocol):
    """The reader-specific operations required by the generic engine."""

    def content_locator(self) -> Locator: ...

    def request_next(self) -> None: ...

    def footer_text(self) -> str | None: ...


class SelectorReaderAdapter:
    """Adapter for readers exposed through ordinary DOM selectors."""

    def __init__(
        self,
        page: Page,
        *,
        content_selector: str,
        next_button_name: str,
        footer_selector: str | None = None,
    ):
        self.page = page
        self.content = page.locator(content_selector)
        self.next_button = page.get_by_role(
            "button",
            name=next_button_name,
            exact=True,
        )
        self.footer = page.locator(footer_selector) if footer_selector else None

    def content_locator(self) -> Locator:
        return self.content

    def request_next(self) -> None:
        self.next_button.click()

    def footer_text(self) -> str | None:
        if self.footer is None:
            return None
        try:
            return self.footer.inner_text(timeout=1000).strip()
        except Exception:
            return None
