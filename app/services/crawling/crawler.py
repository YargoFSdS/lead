"""R15–R20: DomainCrawler (esqueleto da T4-19; implementação na T4-35 e T4-36)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Final

from app.core.settings import Settings
from app.domain.enums import PageKind
from app.domain.ports import PageFetcher


class CrawlStatus(StrEnum):
    CRAWLED = "CRAWLED"
    ROBOTS_DISALLOWED = "ROBOTS_DISALLOWED"
    HOME_UNAVAILABLE = "HOME_UNAVAILABLE"
    TEMPORARY_FAILURE = "TEMPORARY_FAILURE"


@dataclass(frozen=True, slots=True)
class CrawledPage:
    url: str
    kind: PageKind
    html: str
    fetched_at: datetime


@dataclass(frozen=True, slots=True)
class CrawlResult:
    status: CrawlStatus
    pages: tuple[CrawledPage, ...]
    needs_js: bool
    counters: Mapping[str, int]
    retry_after_seconds: float | None


DEFAULT_KINDS: Final = (
    PageKind.HOME,
    PageKind.CONTACT,
    PageKind.SUPPORT,
    PageKind.ABOUT,
    PageKind.CAREERS,
)


class DomainCrawler:
    def __init__(self, *, fetcher: PageFetcher, settings: Settings) -> None:
        self._fetcher = fetcher
        self._settings = settings

    async def crawl(
        self,
        fqdn: str,
        *,
        kinds: Sequence[PageKind] = DEFAULT_KINDS,
        max_pages: int | None = None,
    ) -> CrawlResult:
        raise NotImplementedError("T4: crawl")
