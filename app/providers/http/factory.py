"""Fábrica do PageFetcher (stub da Fase 0; T4 substitui). Spec 00, §5.9."""

from app.core.clock import Clock
from app.core.settings import Settings
from app.domain.ports import DnsResolver, PageFetcher, RateLimits
from app.providers.fakes import FakePageFetcher


def build_page_fetcher(
    settings: Settings, *, dns: DnsResolver, rate_limits: RateLimits, clock: Clock
) -> PageFetcher:
    return FakePageFetcher()
