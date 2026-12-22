"""Fábrica do PageFetcher real (spec 04, §5; troca o stub da Fase 0 na T4-15)."""

from app.core.clock import Clock
from app.core.settings import Settings
from app.domain.ports import DnsResolver, PageFetcher, RateLimits
from app.providers.http.safe_fetcher import SafeHttpFetcher


def build_page_fetcher(
    settings: Settings, *, dns: DnsResolver, rate_limits: RateLimits, clock: Clock
) -> PageFetcher:
    return SafeHttpFetcher(dns=dns, rate_limits=rate_limits, settings=settings, clock=clock)
