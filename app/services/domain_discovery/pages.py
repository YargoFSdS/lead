"""Leitura das páginas de identidade (spec 03, R12, R14)."""

from collections.abc import Callable
from dataclasses import dataclass, field
from enum import StrEnum

from app.domain.enums import FetchStatus
from app.domain.ports import PageFetcher


class PageKind(StrEnum):
    HOME = "HOME"
    CONTACT = "CONTACT"
    ABOUT = "ABOUT"
    PRIVACY = "PRIVACY"


@dataclass(frozen=True, slots=True)
class PageText:
    title: str
    site_name: str
    headings: tuple[str, ...]
    body: str


def plain_text(text: PageText) -> str:
    raise NotImplementedError("T3: plain_text")


@dataclass(frozen=True, slots=True)
class IdentityPage:
    kind: PageKind
    url: str  # final_url sem query nem fragmento
    text: PageText


class ReadStatus(StrEnum):
    READ = "READ"
    UNREADABLE = "UNREADABLE"
    TRANSIENT = "TRANSIENT"


@dataclass(frozen=True, slots=True)
class HomeRead:
    status: ReadStatus
    page: IdentityPage | None
    final_url: str | None
    fetch_status: FetchStatus
    needs_js: bool
    retry_after_seconds: float | None
    html: str | None = field(default=None, repr=False)


def extract_visible_text(html: str) -> PageText:
    raise NotImplementedError("T3: extract_visible_text")


def find_identity_links(html: str, base_url: str) -> list[tuple[PageKind, str]]:
    raise NotImplementedError("T3: find_identity_links")


async def read_home(
    fetcher: PageFetcher, fqdn: str, *, host: str | None = None, allow_http_retry: bool
) -> HomeRead:
    raise NotImplementedError("T3: read_home")


async def read_secondary(
    fetcher: PageFetcher,
    home: HomeRead,
    *,
    max_pages: int,
    stop: Callable[[PageText], bool],
) -> tuple[IdentityPage, ...]:
    raise NotImplementedError("T3: read_secondary")


__all__ = [
    "HomeRead",
    "IdentityPage",
    "PageKind",
    "PageText",
    "ReadStatus",
    "extract_visible_text",
    "find_identity_links",
    "plain_text",
    "read_home",
    "read_secondary",
]
