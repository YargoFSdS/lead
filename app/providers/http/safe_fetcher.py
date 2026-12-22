"""R5-R14: SafeHttpFetcher (esqueleto; implementação nas próximas tarefas)."""

from __future__ import annotations

import httpx

from app.core.clock import Clock
from app.core.settings import Settings
from app.domain.models import FetchedPage
from app.domain.ports import DnsResolver, RateLimits
from app.providers.http.codes import FetchOutcome
from app.providers.http.ip_policy import IpPolicy
from app.providers.http.robots import RobotsPolicy


class SafeHttpFetcher:
    def __init__(
        self,
        *,
        dns: DnsResolver,
        rate_limits: RateLimits,
        settings: Settings,
        clock: Clock,
        ip_policy: IpPolicy | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._dns = dns
        self._rate_limits = rate_limits
        self._settings = settings
        self._clock = clock
        self._ip_policy = ip_policy if ip_policy is not None else IpPolicy()
        self._transport = transport

    async def fetch(self, url: str) -> FetchedPage:
        raise NotImplementedError("T4: SafeHttpFetcher.fetch")

    async def fetch_detailed(self, url: str) -> FetchOutcome:
        raise NotImplementedError("T4: SafeHttpFetcher.fetch_detailed")

    async def robots_policy(self, origin: str) -> RobotsPolicy:
        raise NotImplementedError("T4: SafeHttpFetcher.robots_policy")
