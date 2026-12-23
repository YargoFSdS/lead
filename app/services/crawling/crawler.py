"""R15–R20: DomainCrawler.

O crawler só fala com a rede por `PageFetcher.fetch`. Não importa o fetcher real nem o
HTTPX: a política de robots.txt, o ritmo e o SSRF ficam no fetcher (spec 04 §1, §6.2).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from typing import Final
from urllib.parse import urlsplit, urlunsplit

from app.core.settings import Settings
from app.domain.enums import FetchStatus, PageKind
from app.domain.fetching import is_retryable
from app.domain.models import FetchedPage
from app.domain.ports import PageFetcher
from app.providers.http.html_worker import run_isolated
from app.services.crawling.links import SelectedLink, select_relevant_links


class CrawlStatus(StrEnum):
    CRAWLED = "CRAWLED"
    ROBOTS_DISALLOWED = "ROBOTS_DISALLOWED"
    HOME_UNAVAILABLE = "HOME_UNAVAILABLE"
    TEMPORARY_FAILURE = "TEMPORARY_FAILURE"


@dataclass(frozen=True, slots=True)
class CrawledPage:
    url: str
    kind: PageKind
    html: str = field(repr=False)
    fetched_at: datetime


@dataclass(frozen=True, slots=True)
class CrawlResult:
    status: CrawlStatus
    pages: tuple[CrawledPage, ...]
    needs_js: bool
    counters: Mapping[str, int]
    retry_after_seconds: float | None


_NO_LINKS: Final[tuple[SelectedLink, ...]] = ()  # R29: estouro no filho = sem páginas secundárias
DEFAULT_KINDS: Final = (
    PageKind.HOME,
    PageKind.CONTACT,
    PageKind.SUPPORT,
    PageKind.ABOUT,
    PageKind.CAREERS,
)

# R15 e R19 (D4-3): teto de comprimento da URL final, sem query e sem fragmento.
MAX_URL_LENGTH: Final = 300

_COUNTER_KEYS: Final = (
    "pages_fetched",
    "pages_robots_blocked",
    "pages_failed",
    "pages_offsite_discarded",
)


def _clean_url(url: str) -> str:
    """URL sem query e sem fragmento (contrato de `CrawledPage.url`)."""
    parts = urlsplit(url)
    return urlunsplit((parts.scheme, parts.netloc, parts.path, "", ""))


def _in_site(url: str, fqdn: str) -> bool:
    """R16: o host é o FQDN canônico ou `www.` + FQDN."""
    host = (urlsplit(url).hostname or "").lower()
    return host in {fqdn, f"www.{fqdn}"}


def _too_long(url: str) -> bool:
    return len(_clean_url(url)) > MAX_URL_LENGTH


def _is_rate_limited(page: FetchedPage) -> bool:
    """R19: 429 numa página secundária manda parar de requisitar as restantes."""
    return page.status is FetchStatus.HTTP_ERROR and page.http_status == 429


def _result(
    status: CrawlStatus,
    counters: Mapping[str, int],
    *,
    pages: tuple[CrawledPage, ...] = (),
    needs_js: bool = False,
    retry_after_seconds: float | None = None,
) -> CrawlResult:
    return CrawlResult(
        status=status,
        pages=pages,
        needs_js=needs_js,
        counters=dict(counters),
        retry_after_seconds=retry_after_seconds,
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
        counters = dict.fromkeys(_COUNTER_KEYS, 0)
        home = await self._fetch_home(fqdn)

        if home.status is FetchStatus.BLOCKED_ROBOTS:
            counters["pages_robots_blocked"] += 1
            return _result(CrawlStatus.ROBOTS_DISALLOWED, counters)

        if home.status is not FetchStatus.OK:
            counters["pages_failed"] += 1
            if is_retryable(home.status, home.http_status):
                return _result(
                    CrawlStatus.TEMPORARY_FAILURE,
                    counters,
                    retry_after_seconds=home.retry_after_seconds,
                )
            return _result(CrawlStatus.HOME_UNAVAILABLE, counters)

        if not _in_site(home.final_url, fqdn):
            counters["pages_offsite_discarded"] += 1
            return _result(CrawlStatus.HOME_UNAVAILABLE, counters)

        if _too_long(home.final_url):
            counters["pages_failed"] += 1
            return _result(CrawlStatus.HOME_UNAVAILABLE, counters)

        counters["pages_fetched"] += 1
        paginas = [_crawled_page(home, PageKind.HOME)]
        limite = min(
            max_pages or self._settings.max_pages_per_domain,
            self._settings.max_pages_per_domain,
        )
        # R29: CPU pura sobre HTML de terceiros; num processo filho (estouro = sem links).
        escolhidas = await run_isolated(
            select_relevant_links,
            home.text or "",
            default=_NO_LINKS,
            base_url=home.final_url,
            site_fqdn=fqdn,
            kinds=kinds,
        )
        for link in escolhidas[: max(limite - 1, 0)]:
            pagina_secundaria = await self._fetcher.fetch(link.url)
            # R16 (decisão do orquestrador, spec omissa): a checagem de site vem antes do
            # status; URL final fora do domínio é descarte, não falha (mesmo em erro de rede).
            if pagina_secundaria.status is not FetchStatus.BLOCKED_ROBOTS and not _in_site(
                pagina_secundaria.final_url, fqdn
            ):
                counters["pages_offsite_discarded"] += 1
                continue
            if pagina_secundaria.status is FetchStatus.BLOCKED_ROBOTS:
                counters["pages_robots_blocked"] += 1
                continue
            if pagina_secundaria.status is not FetchStatus.OK:
                counters["pages_failed"] += 1
                if _is_rate_limited(pagina_secundaria):
                    break
                continue
            if _too_long(pagina_secundaria.final_url):
                counters["pages_failed"] += 1
                continue
            counters["pages_fetched"] += 1
            paginas.append(_crawled_page(pagina_secundaria, link.kind))
        return _result(CrawlStatus.CRAWLED, counters, pages=tuple(paginas), needs_js=home.needs_js)

    async def _fetch_home(self, fqdn: str) -> FetchedPage:
        """R19 (spec 04) e R12 da spec 03: home em três chamadas no máximo.

        1. `https://<fqdn>/`.
        2. Se deu NETWORK_ERROR ou TIMEOUT, uma vez `https://www.<fqdn>/`; só vale se voltar OK.
        3. Qualquer outro resultado do www. é ignorado. Se a primeira deu NETWORK_ERROR, uma
           vez `http://<fqdn>/`, e vale ela. Senão vale a primeira chamada.
        """
        primeira = await self._fetcher.fetch(f"https://{fqdn}/")
        if primeira.status in (FetchStatus.NETWORK_ERROR, FetchStatus.TIMEOUT):
            com_www = await self._fetcher.fetch(f"https://www.{fqdn}/")
            if com_www.status is FetchStatus.OK:
                return com_www
        if primeira.status is FetchStatus.NETWORK_ERROR:
            return await self._fetcher.fetch(f"http://{fqdn}/")
        return primeira


def _crawled_page(page: FetchedPage, kind: PageKind) -> CrawledPage:
    return CrawledPage(
        url=_clean_url(page.final_url),
        kind=kind,
        html=page.text or "",
        fetched_at=page.fetched_at,
    )
